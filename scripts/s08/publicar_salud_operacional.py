#!/usr/bin/env python3
"""Publicamos un corte acotado desde una copia administrativa independiente."""
from datetime import datetime, timezone
import grp
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

ROOT = Path('/opt/netlab360-s08-health')
RUNTIME = Path('/run/netlab360-s08-health')

# Ninguna fuente del operador se importa con privilegios administrativos.
def verify_source():
    if os.geteuid() != 0 or Path(__file__).resolve() != ROOT / 'scripts/s08/publicar_salud_operacional.py':
        raise RuntimeError('PROTECTED_EXECUTION_REQUIRED')
    for path in (*ROOT.parents, ROOT, *ROOT.rglob('*')):
        info = path.lstat()
        if (path.is_symlink() or info.st_uid != 0 or info.st_gid != 0
                or info.st_mode & 0o022 or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
            raise RuntimeError('UNTRUSTED_SOURCE')


# El publicador verifica su origen y obtiene observaciones de salud y servicios antes de publicar el snapshot de forma protegida.
def main():
    verify_source()
    if len(sys.argv) != 1:
        raise RuntimeError('ARGUMENTS_FORBIDDEN')
    sys.path.insert(0, str(ROOT / 'servicios/consola-s08'))
    sys.path.insert(0, str(ROOT / 'scripts/s08'))
    import adquirir_salud_operacional as acquisition
    from api import readers, observability_reader, health_summary as H

    # El colector usa las mismas operaciones fijas del piloto; no acepta parámetros externos.
    cut = acquisition.collect()
    observations = readers.collect()
    probes = observability_reader.collect()
    units = {}
    for unit in H.UNITS:
        def inspect():
            raw = acquisition.read('/usr/bin/systemctl', 'show', unit,
                '-p', 'LoadState', '-p', 'ActiveState', '-p', 'SubState', '-p', 'Result')
            return dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
        units[unit] = acquisition.safe(inspect)
    stamp = datetime.now(timezone.utc)
    snapshot = H.build(cut, observations, probes, units, stamp,
                       Path('/proc/sys/kernel/random/boot_id').read_text().strip())

    # Publicamos atómicamente en un directorio que el portal solo puede leer.
    gid = grp.getgrnam('netlab360-s08-api').gr_gid
    info = RUNTIME.lstat()
    if RUNTIME.is_symlink() or not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) != (0, gid, 0o750):
        raise RuntimeError('UNTRUSTED_RUNTIME')
    fd, name = tempfile.mkstemp(prefix='.health-', dir=RUNTIME)
    try:
        with os.fdopen(fd, 'w') as stream:
            os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), 0o640)
            json.dump(snapshot, stream, allow_nan=False, separators=(',', ':'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, RUNTIME / 'health.json')
    finally:
        if os.path.exists(name):
            os.unlink(name)
    print('HEALTH_PUBLICADA=' + snapshot['state'])
    print('SERVICIOS_CONTRASTADOS=' + str(len(units)))


if __name__ == '__main__':
    main()
