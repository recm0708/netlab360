"""Preparamos un árbol de instalación RAG sin modificar el sistema activo."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys

DIGEST = '0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0'
FILES = (
    'scripts/s07/__init__.py', 'scripts/s07/recuperacion_documental.py',
    'scripts/s08/indice_rag.json', 'scripts/s08/identidad_corpus.py',
    'scripts/s08/rag_fundamentado.py', 'scripts/s08/rag_broker.py',
)
UNITS = ('netlab360-s08-rag.service', 'netlab360-s08-rag.socket')
MARKER = b'"""Marcador de paquete del release operacional NETLAB360."""\n'


def tree_identity(root):
    """Contrastamos contenido, tipo, enlaces internos y permisos de ejecución."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError('ORIGEN_NO_DIRECTORIO')
    rows = []
    # El manifiesto de release distingue directorios, archivos y enlaces; rechaza enlaces que escapen del árbol de distribución.
    for path in sorted(root.rglob('*')):
        name = path.relative_to(root).as_posix()
        mode = path.lstat().st_mode
        if stat.S_ISLNK(mode):
            target = os.readlink(path)
            if os.path.isabs(target) or not path.resolve(strict=True).is_relative_to(root):
                raise ValueError('ENLACE_EXTERNO: ' + name)
            rows.append((name, 'link', target))
        elif stat.S_ISDIR(mode):
            rows.append((name, 'dir'))
        elif stat.S_ISREG(mode):
            with path.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            rows.append((name, 'file', bool(mode & 0o111), digest))
        else:
            raise ValueError('ARCHIVO_ESPECIAL: ' + name)
    return rows


def git_file(repo, revision, path):
    return subprocess.check_output(['git', '-C', str(repo), 'show', revision + ':' + path])


def verify_model(code, models, digest):
    proc = subprocess.run([sys.executable, '-I', '-S', '-B', '-', str(models), digest],
                          input=code, stdout=subprocess.PIPE, check=True)
    result = json.loads(proc.stdout)
    if result['digest'] != digest:
        raise ValueError('IDENTIDAD_MODELO')
    return result


def prepare(repo, revision, motor, models, destination, digest=DIGEST):
    """Construimos únicamente un destino nuevo y verificamos las copias."""
    if os.geteuid() == 0:
        raise ValueError('EJECUTAR_SIN_ROOT')
    if not re.fullmatch('[0-9a-f]{40}', revision):
        raise ValueError('REVISION_COMPLETA_REQUERIDA')
    repo, motor, models = (Path(p).resolve(strict=True) for p in (repo, motor, models))
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    destination = destination.parent.resolve(strict=True) / destination.name
    for origin in (repo, motor, models):
        if destination.is_relative_to(origin) or origin.is_relative_to(destination):
            raise ValueError('DESTINO_SOLAPADO')
    engine = motor / 'bin/ollama'
    if not engine.is_file() or not os.access(engine, os.X_OK):
        raise ValueError('MOTOR_INVALIDO')
    verifier = git_file(repo, revision, 'scripts/s08/verificar_modelo_rag.py')
    model_before = verify_model(verifier, models, digest)
    engine_before = tree_identity(motor)
    # No confiamos en rutas de archivos proporcionadas por terceros.
    payload = {path: git_file(repo, revision, path) for path in FILES}
    units = {name: git_file(repo, revision, 'servicios/consola-s08/systemd/' + name)
             for name in UNITS}
    destination.mkdir(mode=0o700)
    root = destination / 'opt/netlab360-s08-rag'
    state = destination / 'var/lib/netlab360-s08-rag'
    conf = destination / 'etc/netlab360-s08-rag'
    # La preparación construye una copia separada del corpus y del motor, conservando su estructura antes de validar el release.
    try:
        for path in (root, state, conf, destination / 'etc/systemd/system'):
            path.mkdir(parents=True, exist_ok=True)
        for rel, data in {**payload, 'scripts/__init__.py': MARKER,
                          'scripts/s08/__init__.py': MARKER}.items():
            path = root / 'repo' / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o644)
        # Copiamos sin seguir enlaces y conservamos el formato del motor y del modelo.
        subprocess.run(['cp', '-a', '--reflink=auto', str(motor), str(root / 'motor')], check=True)
        subprocess.run(['cp', '-a', '--reflink=auto', str(models), str(state / 'models')], check=True)
        if tree_identity(root / 'motor') != engine_before:
            raise ValueError('MOTOR_COPIA_DIFERENTE')
        model_after = verify_model(verifier, state / 'models', digest)
        if model_after != model_before:
            raise ValueError('MODELO_COPIA_DIFERENTE')
        for name, data in units.items():
            path = destination / 'etc/systemd/system' / name
            path.write_bytes(data)
            path.chmod(0o644)
        env = conf / 'model.env'
        env.write_text('NETLAB360_MODEL_DIGEST=' + digest + '\n', encoding='ascii')
        env.chmod(0o600)
        for path in (root, root / 'repo', root / 'repo/scripts', root / 'repo/scripts/s07',
                     root / 'repo/scripts/s08', conf):
            path.chmod(0o755)
        state.chmod(0o700)
        (state / 'models').chmod(0o700)
        return {'revision': revision, 'provider_files': len(payload), 'package_markers': 2,
                'units': len(units), 'model_blobs': len(model_after['blobs']),
                'motor_entries': len(engine_before), 'destination': str(destination)}
    except BaseException:
        # Retiramos exclusivamente el árbol que acabamos de crear.
        shutil.rmtree(destination)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--motor', required=True, type=Path)
    parser.add_argument('--models', required=True, type=Path)
    parser.add_argument('--destino', required=True, type=Path)
    args = parser.parse_args()
    result = prepare(args.repo, args.revision, args.motor, args.models, args.destino)
    print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
