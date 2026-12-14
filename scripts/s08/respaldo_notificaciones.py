#!/usr/bin/env python3
"""Respaldo auxiliar local bajo la identidad propietaria; nunca desde HTTP."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile

DATABASES = {
    'notificaciones-personales.sqlite3': (0x4E4C4E43, {'preferences'}),
    'notificaciones-atencion.sqlite3': (0x4E4C4154, {'attention','attention_events'}),
}


def private_dir(path):
    if not path.is_absolute() or '..' in path.parts or path.resolve(strict=True)!=path:
        raise ValueError('BACKUP_DIRECTORY_PATH')
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o700:
        raise ValueError('BACKUP_DIRECTORY_PERMISSIONS')


def check_file(path):
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_uid!=os.geteuid() or stat.S_IMODE(info.st_mode)!=0o600:
        raise ValueError('BACKUP_DATABASE_PERMISSIONS')


def verify(db, app_id, tables):
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if db.execute('PRAGMA application_id').fetchone()[0]!=app_id or (version!=1 and not (app_id==0x4E4C4E43 and version==2)):
        raise ValueError('BACKUP_SCHEMA_IDENTITY')
    if version==2:
        tables=tables|{'read_log'}
    if {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}!=tables:
        raise ValueError('BACKUP_SCHEMA_TABLES')
    if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or db.execute('PRAGMA foreign_key_check').fetchall():
        raise ValueError('BACKUP_INTEGRITY')


def backup(source, destination):
    """Crear copias individuales; el operador debe garantizar quiescencia entre bases."""
    if os.geteuid()==0:
        raise ValueError('BACKUP_ROOT_FORBIDDEN')
    source,destination=Path(source),Path(destination)
    private_dir(source);private_dir(destination)
    if destination==source or source in destination.parents or destination in source.parents:
        raise ValueError('BACKUP_SEPARATION')
    output=Path(tempfile.mkdtemp(prefix='notificaciones-',dir=destination))
    records=[]
    # El respaldo abre la base fuente en solo lectura, registra las ausentes y verifica la copia y su esquema antes de aceptarla.
    for name,(app_id,tables) in DATABASES.items():
        path=source/name
        try: check_file(path)
        except FileNotFoundError:
            records.append({'database':name,'status':'ABSENT'})
            continue
        target=output/name
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=5)) as src, closing(sqlite3.connect(target.as_uri()+'?mode=rw',uri=True,timeout=5)) as dst:
            src.execute('PRAGMA query_only=ON')
            verify(src,app_id,tables)
            src.backup(dst)
            verify(dst,app_id,tables)
            version=src.execute('PRAGMA user_version').fetchone()[0]
        check_file(target)
        records.append({'database':name,'status':'COPIED','schema_version':version,'integrity':'OK'})
    # Solo una ejecución íntegra publica el manifiesto de aceptación; los parciales no se restauran.
    manifest={'schema':'NETLAB360_NOTIFICATION_BACKUP_V1','records':records,'consistent_per_database':True,
              'cross_database_quiescence_verified':False,'restore_authorized':False}
    fd=os.open(output/'manifest.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w',encoding='utf-8') as stream:
        json.dump(manifest,stream,ensure_ascii=False,indent=2);stream.write('\n')
    return output,manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',required=True,type=Path)
    parser.add_argument('--destination',required=True,type=Path)
    args=parser.parse_args()
    os.umask(0o077)
    output,result=backup(args.source,args.destination)
    print(json.dumps({'directory':str(output),**result},ensure_ascii=False))


if __name__=='__main__':
    main()
