"""Proveedor documental aislado mediante socket Unix."""

from pathlib import Path
import json
import os
import pwd
import socket
import struct
import subprocess
import sys
import time
import urllib.request

# La ruta proviene exclusivamente del release protegido.
sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[2]),
)

from scripts.s08 import rag_fundamentado as rag

ENGINE = "/opt/netlab360-s08-rag/motor/bin/ollama"
MAX_REQUEST = 4096
MAX_REPLY = 65536


def read_local(path):
    """Consultar únicamente metadatos fijos del motor."""
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        rag.NoRedirect(),
    )

    with opener.open(
        "http://127.0.0.1:11434" + path,
        timeout=3,
    ) as response:

        raw = response.read(MAX_REPLY + 1)

    if len(raw) > MAX_REPLY:
        raise ValueError("ENGINE_METADATA_SIZE")

    return json.loads(raw)


def process_request(request):
    """Aceptar solamente una pregunta documental."""
    if (
        type(request) is not dict
        or set(request) != {"question"}
        or type(request["question"]) is not str
        or not 0 < len(request["question"].strip()) <= 300
    ):
        raise ValueError("REQUEST_CONTRACT")

    original, result = rag.generate(request["question"])

    return {
        "result": result,
        "generative_model_used": original is not None,
    }


def serve_connection(connection, allowed_uid):
    """Validar identidad del proceso y limitar el transporte."""
    connection.settimeout(5)

    credentials = connection.getsockopt(
        socket.SOL_SOCKET,
        socket.SO_PEERCRED,
        struct.calcsize("3i"),
    )

    _, uid, _ = struct.unpack("3i", credentials)

    if uid != allowed_uid:
        return

    # El broker limita el tamaño y formato de cada mensaje antes de procesar la consulta; las excepciones devuelven un resultado no válido.
    try:
        with connection.makefile("rb") as stream:
            raw = stream.readline(MAX_REQUEST + 1)

        if len(raw) > MAX_REQUEST or not raw.endswith(b"\n"):
            raise ValueError("REQUEST_SIZE")

        request = json.loads(
            raw,
            object_pairs_hook=rag.unique_object,
        )

        reply = process_request(request)

    except Exception:
        # No reflejamos preguntas, errores internos ni secretos.
        reply = {
            "result": rag.result("INVALID", "PROVIDER_ERROR"),
            "generative_model_used": False,
        }

    payload = (
        json.dumps(reply, ensure_ascii=False).encode()
        + b"\n"
    )

    if len(payload) <= MAX_REPLY:
        connection.sendall(payload)


def main():
    """Usar el socket entregado por systemd y motor local fijo."""
    if os.geteuid() == 0:
        raise RuntimeError("ROOT_FORBIDDEN")

    if (
        os.environ.get("LISTEN_PID") != str(os.getpid())
        or os.environ.get("LISTEN_FDS") != "1"
    ):
        raise RuntimeError("SOCKET_ACTIVATION_REQUIRED")

    listener = socket.socket(fileno=3)

    if listener.family != socket.AF_UNIX:
        raise RuntimeError("UNIX_SOCKET_REQUIRED")

    # El entorno y los argumentos del motor son administrados
    # por la unidad systemd, no por el usuario de la consola.
    child = subprocess.Popen(
        [ENGINE, "serve"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )

    # El motor local debe estar listo dentro del plazo y el proceso hijo se recoge incluso si falla la consulta.
    try:
        deadline = time.monotonic() + 45

        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError("ENGINE_EXITED")

            try:
                version = read_local("/api/version")
                models = read_local("/api/tags")["models"]
                break
            except (OSError, ValueError):
                time.sleep(1)

        else:
            raise RuntimeError("ENGINE_NOT_READY")

        if version["version"] != "0.40.22":
            raise RuntimeError("ENGINE_VERSION")

        if (
            len(models) != 1
            or models[0]["name"] != rag.MODEL
            or models[0]["digest"] != os.environ.get(
                "NETLAB360_MODEL_DIGEST"
            )
        ):
            raise RuntimeError("MODEL_IDENTITY")

        rag.index()

        allowed_uid = pwd.getpwnam(
            "netlab360-s08-api"
        ).pw_uid

        while child.poll() is None:

            listener.settimeout(5)

            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue

            with connection:
                try:
                    serve_connection(connection, allowed_uid)
                except (OSError, ValueError):
                    continue

    finally:
        listener.close()

        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
