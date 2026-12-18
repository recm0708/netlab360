#!/usr/bin/env python3
"""Preparamos ejecutables oficiales en un destino nuevo, sin instalar ni iniciar servicios."""
import argparse
import csv
import hashlib
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
from urllib.parse import urlparse
from urllib.request import Request, urlopen

CATALOG = {"prometheus": ("prometheus", "promtool"), "alertmanager": ("alertmanager", "amtool"),
           "blackbox_exporter": ("blackbox_exporter",)}


def digest(path):
    """Calculamos el resumen sin cargar el binario completo en memoria."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(repo, component):
    """Leemos únicamente componentes y URLs oficiales del catálogo revisado."""
    if component not in CATALOG:
        raise ValueError("COMPONENT_NOT_ALLOWED")
    with (repo / "operacion/artefactos-externos.tsv").open() as stream:
        rows = [r for r in csv.DictReader(stream, delimiter="\t") if r["componente"] == component]
    if len(rows) != 1:
        raise ValueError("RELEASE_CATALOG")
    row = rows[0]
    version, sha = row["version_objetivo"], row["sha256"]
    if (row["arquitectura"] != "amd64" or not re.fullmatch(r"\d+\.\d+\.\d+", version)
            or not re.fullmatch(r"[0-9a-f]{64}", sha)):
        raise ValueError("RELEASE_IDENTITY")
    prefix = f"{component}-{version}.linux-amd64"
    url = f"https://github.com/prometheus/{component}/releases/download/v{version}/{prefix}.tar.gz"
    if row["url"] != url:
        raise ValueError("RELEASE_URL")
    return prefix, sha, url


def archive_for(cache, prefix, sha, url):
    """Reutilizamos la copia local o descargamos por HTTPS con límite e integridad."""
    cache.mkdir(parents=True, exist_ok=True)
    if cache.resolve() != cache:
        raise ValueError("CACHE_PATH")
    archive = cache / (prefix + ".tar.gz")
    if not os.path.lexists(archive):
        with tempfile.NamedTemporaryFile(dir=cache, prefix=".download-", delete=False) as stream:
            temp = Path(stream.name)
            try:
                # Nunca extraemos ni publicamos un archivo sin validar su SHA-256.
                with urlopen(Request(url, headers={"User-Agent": "NETLAB360"}), timeout=60) as response:
                    if urlparse(response.geturl()).scheme != "https":
                        raise ValueError("INSECURE_REDIRECT")
                    total = 0
                    while chunk := response.read(1024 * 1024):
                        total += len(chunk)
                        if total > 600_000_000:
                            raise ValueError("RELEASE_SIZE")
                        stream.write(chunk)
                stream.flush()
                if digest(temp) != sha:
                    raise ValueError("RELEASE_SHA256")
                os.link(temp, archive)
            finally:
                temp.unlink(missing_ok=True)
    if not archive.is_file() or archive.is_symlink() or digest(archive) != sha:
        raise ValueError("RELEASE_SHA256")
    return archive


def extract_one(archive, prefix, name, destination):
    """Extraemos exclusivamente un archivo regular de nombre exacto y sin sobreescritura."""
    if destination.parent.resolve() != destination.parent or os.path.lexists(destination):
        raise ValueError("DESTINATION_NOT_NEW")
    with tarfile.open(archive, "r:gz") as tar:
        matches = [m for m in tar if m.name == prefix + "/" + name]
        if len(matches) != 1 or not matches[0].isfile() or not 0 < matches[0].size < 500_000_000:
            raise ValueError("RELEASE_MEMBER")
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".binary-", delete=False) as stream:
            temp = Path(stream.name)
            try:
                with tar.extractfile(matches[0]) as source:
                    shutil.copyfileobj(source, stream)
                stream.flush()
                temp.chmod(0o755)
                os.link(temp, destination)
            finally:
                temp.unlink(missing_ok=True)
    return destination


def prepare(repo, component, destination, override_name=None):
    """La ruta de preparación nunca es una instalación operacional preexistente."""
    if os.geteuid() == 0:
        raise ValueError("PREPARE_WITHOUT_ROOT")
    destination = destination.absolute()
    if not destination.is_dir() or destination.resolve() != destination:
        raise ValueError("DESTINATION_DIRECTORY")
    if override_name is not None and (component, override_name) != ("alertmanager", "alertmanager.oficial"):
        raise ValueError("OVERRIDE_NOT_ALLOWED")
    prefix, sha, url = identity(repo, component)
    cache = Path.home() / "netlab360-bootstrap/s08/paquetes/artefactos-externos"
    archive = archive_for(cache, prefix, sha, url)
    names = ("alertmanager",) if override_name else CATALOG[component]
    return [extract_one(archive, prefix, name, destination / (override_name or name)) for name in names]


def main():
    """Exponemos la preparación manual para una reconstrucción independiente."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--component", choices=CATALOG, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    for path in prepare(Path(__file__).resolve().parents[2], args.component, args.destination):
        print(f"ARTEFACTO={path} SHA256={digest(path)}")


if __name__ == "__main__":
    main()
