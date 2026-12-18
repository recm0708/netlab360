"""Persistencia transaccional de trabajos, progreso e historial de operadores."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import uuid

from . import storage
from .job_contract import select

ACTIVE = ("QUEUED", "RUNNING")
MAX_RESULT = 2_000_000


def stamp():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


@contextmanager
def transaction(directory):
    path = storage._directory(directory, create=False)
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            if (db.execute("PRAGMA application_id").fetchone()[0] != storage.APPLICATION_ID
                    or db.execute("PRAGMA user_version").fetchone()[0] not in (3, 4, 5, 6, 7)):
                raise ValueError("UNSUPPORTED_STORAGE_SCHEMA")
            yield db
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise


def limited_selection(selection):
    """Limitar SUPPORT a sondas cortas; los destinos y perfiles siguen en el catálogo cerrado."""
    return (type(selection) is dict and selection.get('profile') == 'default'
            and selection.get('action') in ('test.ping.short', 'test.http'))


def operator(db, actor, *, auth=None, selection=None, write=False):
    """V3 conserva OPERATOR; v4 exige una sesión completa y un permiso de selección."""
    if type(actor) is not str or not actor or len(actor) > 128:
        raise ValueError('OPERATOR_REQUIRED')
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if version == 3:
        if db.execute('SELECT role,enabled FROM users WHERE username=?', (actor,)).fetchone() != ('OPERATOR', 1):
            raise ValueError('OPERATOR_REQUIRED')
        return 'OPERATOR'
    if version not in (4, 5, 6, 7) or type(auth) is not tuple or len(auth) != 2:
        raise ValueError('OPERATOR_REQUIRED')
    from . import identity_sessions
    token, csrf = auth
    # Los comprobantes se reciben en memoria; jamás se escriben en jobs ni en auditoría.
    grant = identity_sessions.authorized(db, token, 'probes:execute', csrf=csrf, require_csrf=write)
    if grant is None and (selection is None or limited_selection(selection)):
        grant = identity_sessions.authorized(db, token, 'probes:limited', csrf=csrf, require_csrf=write)
    if grant is None or grant['username'] != actor:
        raise ValueError('OPERATOR_REQUIRED')
    return grant['role']


def historical_actors(db, actor):
    """Resolvemos alias solo después de autorizar la sesión actual; v3-v6 conservan su alcance."""
    if db.execute('PRAGMA user_version').fetchone()[0] != 7:
        return (actor,)
    from . import identity_names
    return identity_names.aliases(db,actor)


def audit(db, event, job_id, actor, timestamp):
    db.execute("INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)",
               (event, timestamp, encode({"job_id": job_id, "actor_id": actor})))


def record(db, job_id):
    row = db.execute("SELECT job_id,action_id,actor_id,created_at_utc,status,finished_at_utc,result_json "
                     "FROM jobs WHERE job_id=?", (job_id,)).fetchone()
    if row is None:
        raise ValueError("JOB_NOT_FOUND")
    keys = ("job_id", "action_id", "actor_id", "created_at_utc", "status", "finished_at_utc", "data")
    result = dict(zip(keys, row))
    result["data"] = json.loads(result["data"])
    if result["data"].get("schema") != "NETLAB360_S08_JOB_V1":
        raise ValueError("JOB_SCHEMA_UNSUPPORTED")
    selection = select(result["data"]["selection"])
    if selection.action != result["action_id"]:
        raise ValueError("JOB_SELECTION_MISMATCH")
    return result


def enqueue(directory, actor, payload, *, stream_enabled=False, auth=None):
    """Reservar una única plaza global para trabajos activos de esta base."""
    from .stream_protocol import STREAM_ACTIONS
    selection = select(payload)
    job_id, now = str(uuid.uuid4()), stamp()
    data = {"schema": "NETLAB360_S08_JOB_V1", "selection": selection.parameters(),
            "deadline_s": selection.deadline_s, "started_at_utc": None, "result": None,
            "stream_enabled": stream_enabled is True and selection.action in STREAM_ACTIONS,
            "cancel_requested": False, "progress": []}
    with transaction(directory) as db:
        operator(db, actor, auth=auth, selection=selection.parameters(), write=True)
        if db.execute("SELECT 1 FROM jobs WHERE status IN ('QUEUED','RUNNING') LIMIT 1").fetchone():
            raise ValueError("JOB_BUSY")
        db.execute("INSERT INTO jobs(job_id,action_id,actor_id,created_at_utc,status,result_json) "
                   "VALUES (?,?,?,?,?,?)", (job_id, selection.action, actor, now, "QUEUED", encode(data)))
        audit(db, "JOB_QUEUED", job_id, actor, now)
        return record(db, job_id)


def get(directory, actor, job_id, *, auth=None):
    """Consultar exclusivamente trabajos propios de un operador habilitado."""
    path = storage._directory(directory, create=False)
    with closing(storage._connect(path, readonly=True)) as db:
        db.execute("BEGIN")
        operator(db, actor, auth=auth)
        result = record(db, job_id)
        if result["actor_id"] not in historical_actors(db,actor):
            raise ValueError("JOB_NOT_FOUND")
        operator(db, actor, auth=auth, selection=result["data"]["selection"])
        return result


def claim(directory, job_id, *, auth=None):
    """Transición interna; no se expone al navegador ni inicia tráfico."""
    # Solo un trabajo QUEUED puede iniciar la transición a ejecución dentro de la transacción.
    with transaction(directory) as db:
        job = record(db, job_id)
        if job["status"] != "QUEUED":
            raise ValueError("INVALID_JOB_TRANSITION")
        try:
            operator(db, job["actor_id"], auth=auth, selection=job["data"]["selection"], write=True)
        except ValueError:
            # Si la autorización v4 caduca antes de reclamar, cerramos solo la reserva QUEUED.
            # No se ha llamado al broker; no atribuimos limpieza ni resultado de ejecución.
            if db.execute("PRAGMA user_version").fetchone()[0] not in (4, 5, 6, 7):
                raise
            now = stamp()
            db.execute("UPDATE jobs SET status='CANCELLED',finished_at_utc=? WHERE job_id=?", (now, job_id))
            audit(db, 'JOB_QUEUE_AUTH_REVOKED', job_id, job['actor_id'], now)
            return None
        now = stamp()
        job["data"]["started_at_utc"] = now
        db.execute("UPDATE jobs SET status='RUNNING',result_json=? WHERE job_id=?",
                   (encode(job["data"]), job_id))
        audit(db, "JOB_RUNNING", job_id, job["actor_id"], now)
        return record(db, job_id)


def cancel_queued(directory, actor, job_id, *, auth=None):
    """Cancelar solo trabajos no iniciados; los activos requieren limpieza del broker."""
    with transaction(directory) as db:
        operator(db, actor, auth=auth, write=True)
        job = record(db, job_id)
        if job["actor_id"] != actor:
            raise ValueError("JOB_NOT_FOUND")
        operator(db, actor, auth=auth, selection=job["data"]["selection"], write=True)
        if job["status"] != "QUEUED":
            raise ValueError("INVALID_JOB_TRANSITION")
        now = stamp()
        db.execute("UPDATE jobs SET status='CANCELLED',finished_at_utc=? WHERE job_id=?", (now, job_id))
        audit(db, "JOB_CANCELLED", job_id, actor, now)
        return record(db, job_id)


def finish(directory, job_id, result, *, cleanup_verified):
    """Registrar resultado interno solo después de confirmar limpieza del ejecutor."""
    if cleanup_verified is not True:
        raise ValueError("CLEANUP_NOT_VERIFIED")
    if type(result) is not dict or result.get("transport") not in ("OK", "ERROR", "TIMEOUT"):
        raise ValueError("INVALID_JOB_RESULT")
    if len(encode(result).encode()) > MAX_RESULT:
        raise ValueError("JOB_RESULT_TOO_LARGE")
    # La finalización exige un trabajo RUNNING y utiliza su selección persistida para validar el resultado.
    with transaction(directory) as db:
        job = record(db, job_id)
        if job["status"] != "RUNNING":
            raise ValueError("INVALID_JOB_TRANSITION")
        selection = job["data"]["selection"]
        action = selection["action"]
        is_probe = selection["profile"] == "default"
        expected_schema = ("NETLAB360_S08_PROBE_V1" if is_probe else
                           "NETLAB360_S08_CONTENT_V1" if action == "test.content.tcp" else
                           "NETLAB360_S08_TRANSFER_V1")
        field = "action" if is_probe else "profile"
        if (result.get("schema") != expected_schema or result.get("route") != selection["route"]
                or result.get(field) != selection[field]):
            raise ValueError("JOB_RESULT_SELECTION_MISMATCH")
        measurement = result.get("measurement")
        if result["transport"] == "OK":
            if type(measurement) is not dict or type(measurement.get("status")) is not str:
                raise ValueError("INVALID_JOB_RESULT")
        elif measurement is not None:
            raise ValueError("INVALID_JOB_RESULT")
        # SUCCEEDED indica que la medición se obtuvo, no que la red esté saludable.
        status = "SUCCEEDED" if result["transport"] == "OK" else "FAILED"
        now = stamp()
        job["data"]["result"] = result
        db.execute("UPDATE jobs SET status=?,finished_at_utc=?,result_json=? WHERE job_id=?",
                   (status, now, encode(job["data"]), job_id))
        audit(db, "JOB_" + status, job_id, job["actor_id"], now)
        return record(db, job_id)


def note_uncertain(directory, job_id, reason):
    """Conservar la plaza activa ante pérdida de confirmación; no liberar por tiempo."""
    if reason not in ("BROKER_UNCONFIRMED", "EXECUTION_UNCONFIRMED"):
        raise ValueError("INVALID_UNCERTAINTY")
    with transaction(directory) as db:
        job = record(db, job_id)
        if job["status"] != "RUNNING":
            raise ValueError("INVALID_JOB_TRANSITION")
        job["data"]["execution_quality"] = "UNCERTAIN"
        job["data"]["uncertainty_reason"] = reason
        db.execute("UPDATE jobs SET result_json=? WHERE job_id=?", (encode(job["data"]), job_id))
        audit(db, "JOB_UNCERTAIN", job_id, job["actor_id"], stamp())
        return record(db, job_id)



def history(directory, actor, *, auth=None):
    """Consultar metadatos propios acotados; priorizar trabajos activos."""
    path = storage._directory(directory, create=False)
    # La lectura de trabajos aplica el alcance del actor dentro de una instantánea de SQLite.
    with closing(storage._connect(path, readonly=True)) as db:
        db.execute("BEGIN")
        role = operator(db, actor, auth=auth)
        # Consultamos la pertenencia estable sin reescribir las atribuciones de los trabajos.
        owners=historical_actors(db,actor)
        placeholders=','.join('?' for _ in owners)
        rows = db.execute("SELECT job_id FROM jobs WHERE actor_id IN ("+placeholders+") "
                          "ORDER BY CASE WHEN status IN ('QUEUED','RUNNING') THEN 0 ELSE 1 END, "
                          "created_at_utc DESC, job_id DESC LIMIT 50", owners).fetchall()
        result = []
        for (identifier,) in rows:
            job = record(db, identifier)
            if role == "SUPPORT" and not limited_selection(job["data"]["selection"]):
                continue
            result.append({key: job[key] for key in ("job_id", "created_at_utc", "status", "finished_at_utc")}
                          | {"selection": job["data"]["selection"],
                             "execution_quality": job["data"].get("execution_quality"),
                             "cancel_requested": job["data"].get("cancel_requested", False)})
        return result


def append_progress(directory, job_id, raw):
    """Persistir solo muestras reales del transporte de transferencias configurado."""
    from .stream_protocol import MAX_EVENTS, sample
    with transaction(directory) as db:
        job = record(db, job_id)
        data = job["data"]
        if job["status"] != "RUNNING" or data.get("stream_enabled") is not True:
            raise ValueError("INVALID_JOB_TRANSITION")
        events = data["progress"]
        if len(events) >= MAX_EVENTS:
            raise ValueError("PROGRESS_EVENT_LIMIT")
        role = raw.get("role") if type(raw) is dict else None
        previous = next((item for item in reversed(events) if item["role"] == role), None)
        events.append(sample(raw, data["selection"]["profile"], previous))
        db.execute("UPDATE jobs SET result_json=? WHERE job_id=?", (encode(data), job_id))


def cancellation_requested(directory, job_id):
    """Consulta interna del supervisor; no renueva sesiones."""
    path = storage._directory(directory, create=False)
    with closing(storage._connect(path, readonly=True)) as db:
        job = record(db, job_id)
        return job["status"] == "RUNNING" and job["data"].get("cancel_requested") is True


def request_cancel(directory, actor, job_id, *, auth=None):
    """Cancelar en cola o registrar una petición activa de transferencia, no su éxito."""
    # La modificación de un trabajo requiere permiso de escritura y pertenencia al actor que lo solicitó.
    with transaction(directory) as db:
        operator(db, actor, auth=auth, write=True)
        job = record(db, job_id)
        if job["actor_id"] != actor:
            raise ValueError("JOB_NOT_FOUND")
        operator(db, actor, auth=auth, selection=job["data"]["selection"], write=True)
        data = job["data"]
        now = stamp()
        if job["status"] == "QUEUED":
            db.execute("UPDATE jobs SET status='CANCELLED',finished_at_utc=? WHERE job_id=?", (now, job_id))
            audit(db, "JOB_CANCELLED", job_id, actor, now)
        elif (job["status"] == "RUNNING" and data.get("stream_enabled") is True
              and data.get("execution_quality") != "UNCERTAIN"):
            if data.get("cancel_requested") is not True:
                data["cancel_requested"] = True
                db.execute("UPDATE jobs SET result_json=? WHERE job_id=?", (encode(data), job_id))
                audit(db, "JOB_CANCEL_REQUESTED", job_id, actor, now)
        else:
            raise ValueError("INVALID_JOB_TRANSITION")
        return record(db, job_id)


def finish_cancelled(directory, job_id, *, cleanup_verified):
    """Cerrar solo una cancelación solicitada con confirmación del broker."""
    if cleanup_verified is not True:
        raise ValueError("CLEANUP_NOT_VERIFIED")
    with transaction(directory) as db:
        job = record(db, job_id)
        if (job["status"] != "RUNNING" or job["data"].get("cancel_requested") is not True
                or job["data"].get("stream_enabled") is not True):
            raise ValueError("INVALID_JOB_TRANSITION")
        now = stamp()
        job["data"]["cleanup_verified"] = True
        db.execute("UPDATE jobs SET status='CANCELLED',finished_at_utc=?,result_json=? WHERE job_id=?",
                   (now, encode(job["data"]), job_id))
        audit(db, "JOB_CANCELLED", job_id, job["actor_id"], now)
        return record(db, job_id)


def recover_interrupted(directory):
    """Solo bajo la exclusión del servicio al arrancar: nunca reintentar tráfico."""
    # Recuperamos trabajos interrumpidos QUEUED o RUNNING sin tratarlos como ejecuciones terminadas correctamente.
    with transaction(directory) as db:
        rows = db.execute("SELECT job_id FROM jobs WHERE status IN ('QUEUED','RUNNING')").fetchall()
        recovered = []
        for (job_id,) in rows:
            job = record(db, job_id)
            data = job["data"]
            if job["status"] == "QUEUED":
                now = stamp()
                db.execute("UPDATE jobs SET status='CANCELLED',finished_at_utc=? WHERE job_id=?", (now, job_id))
                audit(db, "JOB_QUEUE_INTERRUPTED", job_id, job["actor_id"], now)
            elif data.get("execution_quality") != "UNCERTAIN":
                data["execution_quality"] = "UNCERTAIN"
                data["uncertainty_reason"] = "EXECUTION_UNCONFIRMED"
                db.execute("UPDATE jobs SET result_json=? WHERE job_id=?", (encode(data), job_id))
                audit(db, "JOB_UNCERTAIN", job_id, job["actor_id"], stamp())
            recovered.append(record(db, job_id)["status"])
        return recovered
