"""CLI de custodia y recuperación: exclusivamente servicio dedicado y terminal interactiva."""
import argparse
import getpass
import os
from pathlib import Path
import pwd
import sys

from . import identity_custody as custody, identity_mfa as mfa, identity_supervised as supervised
from .identity_rotation import provisioning_uri

DIRECTORY = Path('/var/lib/netlab360-s08-console/estado')


def _terminal():
    """No entregar secretos a tuberías, archivos, usuarios ordinarios ni procesos root."""
    uid = pwd.getpwnam('netlab360-s08-api').pw_uid
    if uid <= 0 or os.getuid() != uid or os.geteuid() != uid:
        raise RuntimeError('SERVICE_IDENTITY_REQUIRED')
    if not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        raise RuntimeError('INTERACTIVE_TERMINAL_REQUIRED')
    if not os.isatty(sys.stdin.fileno()):
        raise RuntimeError('INTERACTIVE_TERMINAL_REQUIRED')


def _show_qr(username, seed):
    """Mostrar el QR directamente en terminal, sin escribir archivos ni usar servicios remotos."""
    import qrcode
    qr = qrcode.QRCode(border=4)
    qr.add_data(provisioning_uri(username, seed))
    qr.make(fit=True)
    print('Escanee el QR con su aplicación autenticadora. No capture ni registre esta pantalla.')
    qr.print_ascii(tty=False, invert=True)


def _show_codes(codes):
    """Entregar una sola vez los códigos al titular presente."""
    if codes is None:
        raise RuntimeError('MFA_CONFIRMATION_REJECTED')
    print('Guarde los códigos de recuperación fuera del laboratorio:')
    for code in codes:
        print(code)
    print('Configuración confirmada. Inicie sesión de nuevo.')


def main():
    """Seleccionar operaciones locales explícitas; ningún secreto viaja en argumentos."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('initialize-key', 'bootstrap-master', 'recover-mfa'))
    parser.add_argument('--username')
    args = parser.parse_args()
    _terminal()
    os.umask(0o077)
    if input('Confirme supervisión local autorizada escribiendo AUTORIZAR: ') != 'AUTORIZAR':
        raise RuntimeError('SUPERVISION_NOT_CONFIRMED')
    if args.operation == 'initialize-key':
        if args.username is not None:
            raise ValueError('UNEXPECTED_USERNAME')
        custody.initialize_key(DIRECTORY)
        print('CLAVE_MFA_CREADA=OK')
        return
    key = custody.load_key(DIRECTORY)
    if args.operation == 'bootstrap-master':
        if args.username != 'netlab-master':
            raise ValueError('MASTER_USERNAME_REQUIRED')
        # Comprobamos disponibilidad de QR antes de crear una cuenta pendiente.
        import qrcode
        password, seed = mfa.bootstrap_generated_master(DIRECTORY, args.username, key)
        print('Usuario: netlab-master')
        print('Contraseña temporal (sustitución obligatoria): '+password)
        _show_qr(args.username, seed)
        code = getpass.getpass('Código TOTP nuevo: ')
        _show_codes(mfa.confirm_master(DIRECTORY, args.username, password, code, key))
        return
    if args.username is None:
        raise ValueError('USERNAME_REQUIRED')
    import qrcode
    password = getpass.getpass('Contraseña vigente del titular: ')
    pending = supervised.prepare(DIRECTORY, args.username, password, key)
    if pending is None:
        raise RuntimeError('RECOVERY_REJECTED')
    completed = False
    try:
        _show_qr(args.username, pending.seed)
        code = getpass.getpass('Código del nuevo autenticador: ')
        codes = supervised.confirm(DIRECTORY, pending, password, code, key)
        completed = codes is not None
        _show_codes(codes)
    finally:
        if not completed:
            supervised.cancel(DIRECTORY, pending)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError, OSError, EOFError, KeyboardInterrupt):
        # No propagamos detalles internos, rutas o material sensible a la consola.
        print('OPERACION_LOCAL_NO_CONFIRMADA', file=sys.stderr)
        raise SystemExit(1)
