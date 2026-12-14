"""Persistencia de ensayos RFC NOOP; no ejecuta ni autoriza cambios de red."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from .rfc_contract import preview

SCHEMA = "NETLAB360_S08_RFC_NOOP_V1"
TTL_NS = 120 * 1_000_000_000
CAPACITY = 1024
APP_ID = 0x4e4c5246
HEX_ID = re.compile(r"[0-9a-f]{32}")
HEX_DIGEST = re.compile(r"[0-9a-f]{64}")


def canonical(value):
    """Serialización estable de los datos vinculados a cada solicitud."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def response(ok, **fields):
    return {"schema": SCHEMA, "ok": ok, **fields, "approval_granted": False,
            "network_mutations_authorized": False, "execution_enabled": False}


def denied(reason):
    return response(False, reason=reason)


def secure(path, mode, kind):
    """Exigir propietario del proceso y permisos privados, sin enlaces."""
    info = path.lstat()
    if (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != mode
            or not kind(info.st_mode) or (kind is stat.S_ISREG and info.st_nlink != 1)):
        raise ValueError("UNSAFE_RFC_STORAGE")


class Store:
    """Almacén transaccional privado con reloj monotónico y boot ID confiables.

    El UID solicitante se configura fuera del mensaje. La simulación usa
    identidades inyectadas por pruebas; el transporte obtiene UID del kernel.
    """
    # La base no-op queda vinculada al solicitante y al arranque, con directorio privado y validación de su identidad persistente.
    def __init__(self, directory, requester_uid, *, boot_id=None, clock=time.monotonic_ns):
        if type(requester_uid) is not int or requester_uid <= 0:
            raise ValueError("INVALID_REQUESTER_UID")
        self.directory = Path(directory)
        secure(self.directory, 0o700, stat.S_ISDIR)
        self.path = self.directory / "rfcs-noop.sqlite3"
        self.uid = requester_uid
        self.clock = clock
        self.boot = boot_id if boot_id is not None else Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        if not isinstance(self.boot, str) or not self.boot:
            raise ValueError("INVALID_BOOT_ID")
        # Solo inicializamos una base nueva; una base ajena nunca se adopta.
        new = False
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            new = True
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            if new:
                db.execute(f"PRAGMA application_id={APP_ID}")
                db.execute("PRAGMA user_version=1")
                db.execute("CREATE TABLE requests(id TEXT PRIMARY KEY, uid INTEGER NOT NULL, action TEXT NOT NULL, boot TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL, digest TEXT NOT NULL, state TEXT NOT NULL)")
                db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY, rid TEXT NOT NULL, uid INTEGER NOT NULL, event TEXT NOT NULL, boot TEXT NOT NULL, tick INTEGER NOT NULL)")
            elif (db.execute("PRAGMA application_id").fetchone()[0] != APP_ID
                  or db.execute("PRAGMA user_version").fetchone()[0] != 1):
                raise ValueError("FOREIGN_RFC_DATABASE")
            db.commit()

    def connect(self):
        secure(self.directory, 0o700, stat.S_ISDIR)
        secure(self.path, 0o600, stat.S_ISREG)
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        return db

    def record(self, db, rid, uid, event, tick):
        db.execute("INSERT INTO audit(rid,uid,event,boot,tick) VALUES(?,?,?,?,?)",
                   (rid, uid, event, self.boot, tick))

    def view(self, row):
        return response(True, request={"id": row["id"], "action": row["action"],
            "requester_uid": row["uid"], "state": row["state"], "digest": row["digest"],
            "ttl_seconds": TTL_NS // 1_000_000_000,
            "administrative_noop_consumed": row["state"] == "CONSUMED_NOOP"})

    def binding_matches(self, row):
        # No consumir una solicitud si la definición del escenario cambió.
        try:
            selection = preview({"action": row["action"]})["selection"]
        except ValueError:
            return False
        bound = {"id": row["id"], "uid": row["uid"], "boot": row["boot"],
                 "created": row["created"], "expires": row["expires"], "selection": selection}
        return hashlib.sha256(canonical(bound).encode()).hexdigest() == row["digest"]

    def dispatch(self, uid, message):
        """Validar forma y privilegios antes de acceder a la base protegida."""
        if type(uid) is not int or uid not in (0, self.uid):
            return denied("PEER_DENIED")
        if type(message) is not dict or type(message.get("op")) is not str:
            return denied("INVALID_REQUEST")
        op = message["op"]
        keys = {"request": {"op", "id", "action"}, "get": {"op", "id"},
                "cancel": {"op", "id"}, "approve_noop": {"op", "id", "digest"}}
        if op not in keys or set(message) != keys[op]:
            return denied("INVALID_REQUEST")
        rid = message["id"]
        if type(rid) is not str or not HEX_ID.fullmatch(rid):
            return denied("INVALID_ID")
        if (op in ("request", "cancel") and uid != self.uid) or (op == "approve_noop" and uid != 0):
            return denied("ROLE_DENIED")
        if op == "request":
            try:
                selection = preview({"action": message["action"]})["selection"]
            except ValueError:
                return denied("INVALID_SELECTION")
        if op == "approve_noop" and (type(message["digest"]) is not str or not HEX_DIGEST.fullmatch(message["digest"])):
            return denied("INVALID_DIGEST")
        # Cada transición y su auditoría se confirman en una misma transacción.
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            tick = self.clock()
            if type(tick) is not int or tick < 0:
                raise ValueError("INVALID_CLOCK")
            row = db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
            if row is not None and row["uid"] != self.uid:
                return denied("NOT_FOUND")
            if row is not None and row["state"] == "PENDING" and (
                    row["boot"] != self.boot or tick < row["created"] or tick >= row["expires"]):
                db.execute("UPDATE requests SET state='EXPIRED' WHERE id=?", (rid,))
                self.record(db, rid, uid, "EXPIRED", tick)
                row = db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
            # La solicitud es idempotente para la misma acción e identificador; una nueva reserva queda vinculada al catálogo y a su caducidad.
            if op == "request":
                if row is not None:
                    result = self.view(row) if row["action"] == message["action"] else denied("ID_CONFLICT")
                elif db.execute("SELECT COUNT(*) FROM requests").fetchone()[0] >= CAPACITY:
                    result = denied("CAPACITY")
                else:
                    expiry = tick + TTL_NS
                    bound = {"id": rid, "uid": uid, "boot": self.boot, "created": tick,
                             "expires": expiry, "selection": selection}
                    digest = hashlib.sha256(canonical(bound).encode()).hexdigest()
                    db.execute("INSERT INTO requests VALUES(?,?,?,?,?,?,?,?)",
                               (rid, uid, message["action"], self.boot, tick, expiry, digest, "PENDING"))
                    self.record(db, rid, uid, "REQUESTED", tick)
                    result = self.view(db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone())
            # La aprobación no-op exige una solicitud pendiente y el digest correspondiente; una acción consumida no puede repetirse.
            elif row is None:
                result = denied("NOT_FOUND")
            elif op == "get":
                result = self.view(row)
            elif row["state"] != "PENDING":
                result = denied("NOT_PENDING")
            elif op == "approve_noop" and message["digest"] != row["digest"]:
                result = denied("DIGEST_MISMATCH")
            elif op == "approve_noop" and not self.binding_matches(row):
                result = denied("CATALOG_CHANGED")
            else:
                # No existe callback, shell, backend de red ni permiso real.
                state = "CANCELLED" if op == "cancel" else "CONSUMED_NOOP"
                db.execute("UPDATE requests SET state=? WHERE id=?", (state, rid))
                self.record(db, rid, uid, state, tick)
                result = self.view(db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone())
            db.commit()
            return result
