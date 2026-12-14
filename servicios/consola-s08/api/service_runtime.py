"""Arranque exclusivo del servicio web dedicado, con recuperación conservadora."""
from contextlib import contextmanager, closing
import fcntl
import os
import stat

from . import broker_client, jobs, storage
from .main import create_app


@contextmanager
def dedicated_app(directory, port=9145, *, identity_v4=False):
    """No recuperar trabajos mientras otro proceso conserve la instancia."""
    broker_client.check_identity()
    if type(identity_v4) is not bool:
        raise ValueError("INVALID_IDENTITY_MODE")
    if identity_v4:
        storage._directory(directory,create=False)
    else:
        storage.inspect(directory)
    lock_path = directory / "web-instance.lock"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    # Comprobamos propietario, modo y enlaces del archivo de bloqueo antes de adquirir exclusión mutua para inicializar el servicio web.
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise ValueError("UNSAFE_WEB_INSTANCE_LOCK")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Bajo el mismo lock comprobamos esquema y material criptográfico antes de recuperar trabajos.
        key=None
        rfc=None
        if identity_v4:
            from . import identity_custody as custody, identity_storage as persistence
            key=custody.load_key(directory)
            with closing(storage._connect(storage._directory(directory,create=False),readonly=True)) as db:
                db.execute('BEGIN')
                persistence.validate_current(db)
                custody.verify_material(db,key)
            flag=os.environ.get('NETLAB360_S08_SUPERVISED_RFC','0')
            if flag not in ('0','1'):
                raise ValueError('INVALID_RFC_MODE')
            if flag=='1' and port==9140:
                from .rfc_supervised_client import request as rfc
        jobs.recover_interrupted(directory)
        yield create_app(directory, job_transport=broker_client.request,
                         job_stream=broker_client.request_stream, console_port=port,
                         identity_key=key,rfc_transport=rfc)
    finally:
        os.close(fd)
