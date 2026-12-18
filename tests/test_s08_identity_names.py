"""Probamos la migración y el cambio de nombre únicamente en SQLite temporal con cuentas sintéticas."""
from contextlib import closing
import os
import sqlite3
import unittest
from unittest.mock import patch

import test_s08_identity_sessions as fixture
from netlab360_accounts_candidate import identity_accounts as accounts, identity_archive as archive
from netlab360_accounts_candidate import identity_audit as audit, identity_custody as custody
from netlab360_accounts_candidate import identity_idle as idle, identity_mfa as mfa
from netlab360_accounts_candidate import identity_names as names, identity_profiles as profiles
from netlab360_accounts_candidate import identity_sessions as sessions, identity_storage as persistence
from netlab360_accounts_candidate import notification_preferences as prefs, notification_attention as attention, storage


@unittest.skipIf(os.geteuid()==0,'La persistencia exige usuario no root')
class NameTests(unittest.TestCase):
    """Conservamos los fixtures existentes y probamos exclusivamente identidades de laboratorio."""
    P,Q,M=fixture.SessionProfileTests.P,fixture.SessionProfileTests.Q,fixture.SessionProfileTests.M
    setUp=fixture.SessionProfileTests.setUp
    rows=fixture.SessionProfileTests.rows
    fresh=fixture.SessionProfileTests.fresh
    ordinary=fixture.SessionProfileTests.ordinary

    def migrate(self):
        """Preparamos v6 y migramos explícitamente la copia sintética."""
        archive.migrate_v5(self.directory)
        idle.migrate_v6(self.directory)
        return names.migrate_v7(self.directory,self.key)

    def master(self, username=None):
        return sessions.login(self.directory,username or self.M,self.P,self.fresh(),self.key)

    def rename(self, grant, new, password=None, code=None):
        return names.rename_self(self.directory,grant['token'],grant['csrf_token'],password or self.P,code,self.key,new)

    def test_migration_idempotent_and_session(self):
        """La migración inicial no modifica credenciales ni plazos de sesiones vigentes."""
        grant=self.ordinary()
        old=prefs.owner(self.directory,grant)
        result=self.migrate()
        self.assertEqual(result,names.migrate_v7(self.directory,self.key))
        self.assertEqual(result['schema_version'],7)
        self.assertEqual(result['aliases'],2)
        self.assertEqual(persistence.inspect(self.directory)['schema_version'],7)
        self.assertEqual(sessions.resume(self.directory,grant['token'])['expires_at'],grant['expires_at'])
        self.assertEqual(old,prefs.owner(self.directory,grant))

    def test_master_preserves_mfa_recovery_and_profile(self):
        """Reciframos la misma semilla, mantenemos códigos, contraseña y atributos, y revocamos la sesión previa."""
        self.migrate()
        grant=self.master()
        self.assertIsNotNone(profiles.update_self(self.directory,grant['token'],grant['csrf_token'],display_name='Cuenta Sintética',email='',theme='dark'))
        with mfa.transaction(self.directory) as db:
            db.execute('INSERT INTO identity_recovery VALUES (?,?)',(self.M,mfa._recovery_digest('ab'*16)))
            db.execute('INSERT INTO identity_idle_policy VALUES (?,?)',(self.M,600))
        before=self.rows('SELECT password_salt,password_digest,created_at_utc FROM users WHERE username=\'test-master\'')
        saved=self.rows('SELECT digest FROM identity_recovery')
        owner=prefs.owner(self.directory,grant)
        # Las bases auxiliares conservan su clave original y su atribución, incluso al renombrar MASTER.
        row={'rule':'NETLAB360S08ProbeFailed','resource':'synthetic-probe','started_at_utc':'2026-12-13T00:00:00+00:00','state':'firing'}
        key=prefs.event_key('current',row)
        prefs.mark(self.directory,owner,key,'read',actor=grant,kind='current',row=row)
        prefs.mark(self.directory,owner,key,'acknowledge')
        attention.change(self.directory,owner,'MASTER',key,'request-attention')
        attention.change(self.directory,owner,'MASTER',key,'claim-attention')
        original_log=prefs.journal(self.directory,owner,'MASTER')['records']
        self.assertEqual(original_log[0]['actor'],self.M)
        self.assertTrue(self.rename(grant,'renamed-master',code=self.fresh()))
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertIsNone(sessions.login(self.directory,self.M,self.P,self.fresh(),self.key))
        new=self.master('renamed-master')
        self.assertEqual(new['role'],'MASTER')
        self.assertEqual(new['warning_at']-new['server_now'],600)
        self.assertEqual(prefs.owner(self.directory,new),owner)
        self.assertEqual(prefs.journal(self.directory,owner,'MASTER')['records'],original_log)
        projected=prefs.personalize(self.directory,owner,'MASTER',{'current':{'transport':'OK','records':[dict(row)]},'history':{'transport':'OK','records':[]}})
        projected=attention.decorate(self.directory,owner,'MASTER',projected)
        active=projected['current']['records'][0]
        self.assertTrue(active['read'] and active['acknowledged'])
        self.assertEqual(active['attention_state'],'OWNED')
        self.assertEqual(active['state'],'firing')
        self.assertEqual(profiles.read_self(self.directory,new['token'])['display_name'],'Cuenta Sintética')
        self.assertEqual(before,self.rows("SELECT password_salt,password_digest,created_at_utc FROM users WHERE username='renamed-master'"))
        self.assertEqual(saved,self.rows('SELECT digest FROM identity_recovery'))
        with closing(storage._connect(self.path,readonly=True)) as db:
            self.assertEqual(custody.verify_material(db,self.key),1)
            self.assertEqual(mfa.unseal(self.key,'renamed-master',db.execute('SELECT encrypted_seed FROM identity_mfa').fetchone()[0]),self.seed)
            self.assertEqual(names.aliases(db,'renamed-master'),('renamed-master',self.M))

    def test_four_ordinary_roles(self):
        """El rol no cambia al renombrar las cuatro cuentas ordinarias con contraseña propia."""
        self.migrate()
        for index,role in enumerate(('VIEWER','OPERATOR','SUPPORT','AUDITOR')):
            old,new=f'old-role-{index}',f'new-role-{index}'
            grant=self.ordinary(old,role)
            original=prefs.owner(self.directory,grant)
            self.assertTrue(self.rename(grant,new))
            replacement=sessions.login(self.directory,new,self.P,None,self.key)
            self.assertEqual(replacement['role'],role)
            self.assertEqual(prefs.owner(self.directory,replacement),original)
            self.assertIsNone(sessions.resume(self.directory,grant['token']))

    def test_admin_keeps_role_and_mfa(self):
        """El cambio propio de ADMIN no concede lectura operacional ni modifica el factor."""
        self.migrate()
        self.assertIsNotNone(accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,'test-admin','ADMIN',mode='manual',initial_password=self.P))
        seed=accounts.start_enrollment(self.directory,'test-admin',self.P,self.key)
        self.assertIsNotNone(accounts.confirm_enrollment(self.directory,'test-admin',self.P,self.fresh(seed),self.key))
        grant=sessions.login(self.directory,'test-admin',self.P,self.fresh(seed),self.key)
        self.assertTrue(self.rename(grant,'renamed-admin',code=self.fresh(seed)))
        new=sessions.login(self.directory,'renamed-admin',self.P,self.fresh(seed),self.key)
        self.assertEqual(new['role'],'ADMIN')
        self.assertIsNone(sessions.resolve(self.directory,new['token'],'alerts:read'))
        self.assertIsNotNone(sessions.resolve(self.directory,new['token'],'security:audit'))

    def test_reserved_alias_collision_and_return(self):
        """Un alias permanece reservado a su generación; el titular puede volver a usarlo."""
        self.migrate()
        first=self.ordinary('test-one')
        second=self.ordinary('test-two')
        self.assertFalse(self.rename(first,'test-two'))
        self.assertTrue(self.rename(first,'test-renamed'))
        self.assertFalse(self.rename(second,'test-one'))
        self.assertIsNone(accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,'test-one','VIEWER',mode='manual',initial_password=self.P))
        renewed=sessions.login(self.directory,'test-renamed',self.P,None,self.key)
        self.assertTrue(self.rename(renewed,'test-one'))
        self.assertIsNotNone(sessions.login(self.directory,'test-one',self.P,None,self.key))

    def test_denials_and_replay(self):
        """CSRF inválido, contraseña incorrecta, factor reutilizado y sesión restringida no renombran cuentas."""
        self.migrate()
        grant=self.master()
        code=self.fresh()
        self.assertFalse(names.rename_self(self.directory,grant['token'],'bad',self.P,code,self.key,'changed-master'))
        self.assertFalse(self.rename(grant,'changed-master',password='synthetic wrong password only',code=code))
        self.assertFalse(self.rename(grant,'changed-master',code='invalid'))
        good=self.fresh()
        self.assertTrue(self.rename(grant,'changed-master',code=good))
        self.assertIsNone(sessions.login(self.directory,'changed-master',self.P,good,self.key))
        # El fixture provisiona bajo el nombre anterior; usamos directamente la identidad nueva.
        self.assertIsNotNone(accounts.provision_account(self.directory,'changed-master',self.P,self.fresh(),self.key,'temp-view','VIEWER',mode='manual',initial_password=self.P,force_change=True))
        restricted=sessions.login(self.directory,'temp-view',self.P,None,self.key)
        self.assertEqual(restricted['scope'],'PASSWORD_CHANGE_REQUIRED')
        self.assertFalse(self.rename(restricted,'other-view'))

    def test_history_keeps_old_attribution(self):
        """La vista propia conserva eventos de sus alias, sin revelar eventos de otra generación."""
        self.migrate()
        grant=self.ordinary('old-view')
        other=self.ordinary('unrelated-view')
        self.assertTrue(self.rename(grant,'new-view'))
        new=sessions.login(self.directory,'new-view',self.P,None,self.key)
        history=audit.read(self.directory,new['token'])
        self.assertTrue(any(r['event']=='ACCOUNT_USERNAME_CHANGED' and r['actor']=='old-view' and r['target']=='new-view' for r in history))
        self.assertTrue(any(r['event']=='LOGIN_ACCEPTED' and r['actor']=='old-view' for r in history))
        self.assertFalse(any('unrelated-view' in (r['actor'],r['target']) for r in history))
        self.assertFalse(any(r['event']=='ACCOUNT_USERNAME_CHANGED' for r in audit.read(self.directory,other['token'])))

    def test_rollback_preserves_original(self):
        """Una excepción posterior a los cambios revierte nombre, factor, sesión y alias juntos."""
        self.migrate()
        grant=self.master()
        with patch.object(custody,'verify_material',side_effect=ValueError('SYNTHETIC_FAILURE')):
            with self.assertRaises(ValueError):
                self.rename(grant,'failed-master',code=self.fresh())
        self.assertIsNotNone(sessions.resume(self.directory,grant['token']))
        self.assertEqual(self.rows('SELECT username FROM users'),[(self.M,)])
        self.assertEqual(self.rows('SELECT username FROM identity_names'),[(self.M,)])

    def test_challenge_cannot_follow_rename(self):
        """Un desafío emitido para el nombre previo no se convierte en autenticación del nuevo nombre."""
        self.migrate()
        grant=self.master()
        challenge=sessions.LoginChallenges()
        pending=challenge.begin(self.directory,self.M,self.P)
        self.assertIsNotNone(pending)
        self.assertTrue(self.rename(grant,'renamed-master',code=self.fresh()))
        self.assertIsNone(challenge.finish(self.directory,pending['challenge_token'],self.fresh(),self.key))

    def test_immutable_alias_and_archive(self):
        """La escritura directa no permite eliminar alias ni reutilizar una cuenta archivada."""
        self.migrate()
        grant=self.ordinary('old-view')
        self.assertTrue(self.rename(grant,'new-view'))
        with mfa.transaction(self.directory) as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM identity_names WHERE username='old-view'")
        master=self.master()
        self.assertTrue(archive.archive_account(self.directory,self.M,self.P,self.fresh(),self.key,'new-view',_binding=(master['token'],master['csrf_token'])))
        self.assertEqual(persistence.inspect(self.directory)['schema_version'],7)
        self.assertIsNone(sessions.login(self.directory,'new-view',self.P,None,self.key))
