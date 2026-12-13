"""Distinguimos al operador de la ejecución administrativa protegida."""

import json
import os
from pathlib import Path
import stat

ADMIN = Path('/var/lib/netlab360/s08-recovery/autonomous')
SOURCE = ADMIN / 'source'
HOME = ADMIN / 'home'


def secure_path(path, directory):
    """Rechazamos enlaces, propietarios ajenos y escritura no administrativa."""
    path = Path(path)
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (path.resolve(strict=True) != path or not kind(info.st_mode)
            or info.st_uid != 0 or info.st_gid != 0 or info.st_mode & 0o022):
        raise RuntimeError('PROTECTED_PATH_INVALID:' + str(path))
    for parent in path.parents:
        info = parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
                or info.st_gid != 0 or info.st_mode & 0o022):
            raise RuntimeError('PROTECTED_PARENT_INVALID:' + str(parent))


def protected_context(root):
    """No basta una variable de entorno para activar el modo administrativo."""
    if os.geteuid() != 0 or Path(root) != SOURCE or Path.home() != HOME:
        return False
    for directory in (ADMIN, SOURCE, HOME):
        secure_path(directory, True)
        if stat.S_IMODE(directory.stat().st_mode) != 0o700:
            raise RuntimeError('PROTECTED_MODE_INVALID:' + str(directory))
    return True


def protected_revision(root):
    """Consultamos la revisión custodiada; el lanzador verifica todos sus archivos."""
    if not protected_context(root):
        raise RuntimeError('PROTECTED_CONTEXT_REQUIRED')
    path = ADMIN / 'source-manifest.json'
    secure_path(path, False)
    return json.loads(path.read_text())['revision']
