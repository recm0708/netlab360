#!/usr/bin/python3
"""Entrada instalada root para listar y autorizar propuestas fijas."""
import os
from pathlib import Path
import stat
import sys

ROOT=Path('/opt/netlab360-s08-rfc')
ENTRY=Path('/usr/local/libexec/netlab360/s08-rfc-supervised.py')


def trusted(path,directory=False):
    if path.resolve(strict=True)!=path:
        raise ValueError('UNSAFE_PATH')
    for p in (path,*path.parents):
        s=p.lstat()
        kind=stat.S_ISDIR if p!=path or directory else stat.S_ISREG
        if not kind(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022 or (not directory and p==path and s.st_nlink!=1):
            raise ValueError('UNSAFE_OWNER')


if __name__=='__main__':
    if os.geteuid()!=0 or Path(__file__).resolve()!=ENTRY:
        raise SystemExit('INSTALLED_ROOT_REQUIRED')
    trusted(ENTRY); trusted(ROOT,True); trusted(ROOT/'api',True)
    for f in ('__init__.py','rfc_contract.py','rfc_store.py','rfc_supervised_store.py','rfc_supervised_admin.py'):
        trusted(ROOT/'api'/f)
    sys.path.insert(0,str(ROOT))
    from api.rfc_supervised_admin import main
    main()
