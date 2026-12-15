"""Serializamos el renombrado y la ejecución RFC supervisada mediante un inode administrado por root."""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import pwd
import stat

PATH = Path('/run/netlab360-s08-identity.lock')
ACCOUNT = 'netlab360-s08-api'


class CoordinationDenied(ValueError):
    """La falta de exclusión verificable no permite continuar con la operación."""


def _check(condition):
    if not condition:
        raise CoordinationDenied('IDENTITY_COORDINATION_UNAVAILABLE')


def _open(path, owner, group):
    """Abrimos solo un archivo existente, sin enlaces y sin conceder escritura a la aplicación."""
    path = Path(path)
    fd = None
    # Contrastamos todos los padres y el inode abierto; ni la API ni el broker crean el bloqueo.
    try:
        _check(path.is_absolute() and path.resolve(strict=True)==path)
        parent = path.parent.lstat()
        _check(stat.S_ISDIR(parent.st_mode) and parent.st_uid==owner and not parent.st_mode&0o022)
        # Los padres de producción no son modificables; en fixtures admitimos el directorio temporal sticky de root.
        for ancestor in path.parent.parents:
            info=ancestor.lstat()
            _check(stat.S_ISDIR(info.st_mode) and not info.st_mode&0o022 or
                   stat.S_ISDIR(info.st_mode) and bool(info.st_mode&stat.S_ISVTX) and info.st_uid==0)
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
        info=os.fstat(fd)
        _check(stat.S_ISREG(info.st_mode) and info.st_uid==owner and info.st_gid==group
               and stat.S_IMODE(info.st_mode)==0o640 and info.st_nlink==1)
        current=path.lstat()
        _check((info.st_dev,info.st_ino)==(current.st_dev,current.st_ino))
        return fd
    except (OSError,RuntimeError,ValueError) as exc:
        if fd is not None: os.close(fd)
        raise CoordinationDenied('IDENTITY_COORDINATION_UNAVAILABLE') from exc


@contextmanager
def _exclusive(path, owner, group):
    """La exclusión es no bloqueante y se conserva hasta la finalización o excepción."""
    fd=_open(path,owner,group)
    try:
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise CoordinationDenied('IDENTITY_COORDINATION_BUSY') from exc
        try:
            current=Path(path).lstat(); info=os.fstat(fd)
        except OSError as exc:
            raise CoordinationDenied('IDENTITY_COORDINATION_UNAVAILABLE') from exc
        _check((current.st_dev,current.st_ino)==(info.st_dev,info.st_ino))
        yield fd
    finally:
        os.close(fd)


def _gid():
    """La identidad Unix de la aplicación es fija e independiente del nombre de acceso web."""
    try:
        user=pwd.getpwnam(ACCOUNT)
    except KeyError as exc:
        raise CoordinationDenied('IDENTITY_COORDINATION_UNAVAILABLE') from exc
    _check(user.pw_uid>0 and user.pw_gid>0)
    return user.pw_gid


def ready():
    """Comprobamos disponibilidad estructural, no prometemos que la siguiente operación esté libre."""
    try:
        fd=_open(PATH,0,_gid())
        os.close(fd)
        return True
    except CoordinationDenied:
        return False


def exclusive():
    """Usamos exclusivamente la ruta fija de producción, creada por systemd-tmpfiles."""
    return _exclusive(PATH,0,_gid())


def rename_self(*args):
    """Mantenemos la exclusión durante toda la transacción de identidad, incluidos sus factores."""
    from . import identity_names
    try:
        with exclusive():
            return identity_names.rename_self(*args)
    except CoordinationDenied:
        return False
