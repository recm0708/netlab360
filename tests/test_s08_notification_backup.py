"""Comprobar copias SQLite privadas con datos sintéticos, sin leer bases operacionales."""
from contextlib import closing
import os
from pathlib import Path
import runpy
import sqlite3
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
B=runpy.run_path(str(ROOT/'scripts/s08/respaldo_notificaciones.py'))


# Construimos bases privadas sintéticas para comprobar copias independientes, ausencia de sobrescritura y rechazo de esquemas o rutas inválidos.
@unittest.skipIf(os.geteuid()==0,'Respaldo bajo identidad no root')
class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.source=root/'source';self.dest=root/'dest'
        self.source.mkdir(mode=0o700);self.dest.mkdir(mode=0o700)

    def make(self,name):
        path=self.source/name
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        app,tables=B['DATABASES'][name]
        with closing(sqlite3.connect(path)) as db, db:
            for table in tables: db.execute('CREATE TABLE '+table+'(value TEXT)');db.execute('INSERT INTO '+table+' VALUES (?)',('synthetic',))
            db.execute(f'PRAGMA application_id={app}');db.execute('PRAGMA user_version=1')
        return path

    def test_absent_is_not_created(self):
        out,result=B['backup'](self.source,self.dest)
        self.assertEqual([r['status'] for r in result['records']],['ABSENT','ABSENT'])
        self.assertEqual(list(self.source.iterdir()),[]);self.assertTrue((out/'manifest.json').is_file())
        self.assertFalse(result['cross_database_quiescence_verified'])

    def test_copies_and_no_overwrite(self):
        for name in B['DATABASES']:self.make(name)
        a,result=B['backup'](self.source,self.dest);b,_=B['backup'](self.source,self.dest)
        self.assertNotEqual(a,b)
        for row in result['records']:
            path=a/row['database'];self.assertEqual(row['status'],'COPIED');self.assertEqual(path.stat().st_mode&0o777,0o600)
            with closing(sqlite3.connect(path)) as db, db:
                for table in B['DATABASES'][row['database']][1]:self.assertEqual(db.execute('SELECT value FROM '+table).fetchall(),[('synthetic',)])

    def test_copy_version_two_with_read_log(self):
        name='notificaciones-personales.sqlite3';path=self.make(name)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE read_log(value TEXT)');db.execute("INSERT INTO read_log VALUES ('synthetic')")
            db.execute('PRAGMA user_version=2')
        out,result=B['backup'](self.source,self.dest)
        record=next(r for r in result['records'] if r['database']==name)
        self.assertEqual(record['schema_version'],2)
        with closing(sqlite3.connect(out/name)) as db:
            self.assertEqual(db.execute('SELECT value FROM read_log').fetchall(),[('synthetic',)])

    def test_symlink_and_bad_schema(self):
        name=next(iter(B['DATABASES']));path=self.source/name
        path.symlink_to(self.dest/'missing')
        with self.assertRaises(ValueError): B['backup'](self.source,self.dest)
        path.unlink();self.make(name)
        with closing(sqlite3.connect(path)) as db, db:db.execute('PRAGMA user_version=999')
        with self.assertRaises(ValueError):B['backup'](self.source,self.dest)
        self.assertFalse(any(p.name=='manifest.json' for p in self.dest.rglob('manifest.json')))

    def test_private_directories(self):
        self.dest.chmod(0o755)
        with self.assertRaises(ValueError):B['backup'](self.source,self.dest)
