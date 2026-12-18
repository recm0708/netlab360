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
        rename_flag=os.environ.get('NETLAB360_S08_IDENTITY_RENAME','0')
        if rename_flag not in ('0','1') or (rename_flag=='1' and (not identity_v4 or port!=9140)):
            raise ValueError('INVALID_IDENTITY_RENAME_MODE')
        # Verificamos la custodia de identidad y las precondiciones de las
        # capacidades opcionales antes de crear la aplicación, sin migrar la
        # base durante el arranque.
        if identity_v4:
            from . import identity_custody as custody, identity_storage as persistence
            key=custody.load_key(directory)
            with closing(storage._connect(storage._directory(directory,create=False),readonly=True)) as db:
                db.execute('BEGIN')
                version=persistence.validate_current(db)
                custody.verify_material(db,key)
            # No migramos durante el arranque. La activación explícita exige v7 y el inode administrado por root.
            if rename_flag=='1':
                from . import identity_coordination
                if version!=7 or not identity_coordination.ready():
                    raise ValueError('IDENTITY_RENAME_PRECONDITIONS')
            flag=os.environ.get('NETLAB360_S08_SUPERVISED_RFC','0')
            if flag not in ('0','1'):
                raise ValueError('INVALID_RFC_MODE')
            if flag=='1' and port==9140:
                from .rfc_supervised_client import request as rfc
        approval_transport=None
        approval_flag=os.environ.get('NETLAB360_S08_WEB_APPROVAL','0')
        if approval_flag not in ('0','1'):
            raise ValueError('INVALID_WEB_APPROVAL_MODE')
        if approval_flag=='1':
            if not identity_v4 or port!=9140 or rfc is None:
                raise ValueError('INVALID_WEB_APPROVAL_CONFIGURATION')
            from .rfc_web_transport import request as approval_transport

        jobs.recover_interrupted(directory)
        yield create_app(directory, job_transport=broker_client.request,
                         job_stream=broker_client.request_stream, console_port=port,
                         identity_key=key,rfc_transport=rfc,identity_rename_enabled=rename_flag=='1',
                         rfc_approval_transport=approval_transport)
    finally:
        os.close(fd)
