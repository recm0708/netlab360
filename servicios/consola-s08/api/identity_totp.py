"""Primitivas TOTP aisladas; el consumidor debe proteger semillas y persistir el contador."""
import hashlib
import hmac
import re
import secrets
import struct

PERIOD = 30
DIGITS = 6


def new_seed() -> bytes:
    """Generar 160 bits aleatorios; no registrar ni persistir este valor en claro."""
    return secrets.token_bytes(20)


def code_for(seed: bytes, counter: int) -> str:
    """Aplicar HOTP con HMAC-SHA1 y truncamiento dinámico conforme a RFC 4226/6238."""
    if type(seed) is not bytes or len(seed) != 20:
        raise ValueError("TOTP_SEED_INVALID")
    if type(counter) is not int or not 0 <= counter < 2**64:
        raise ValueError("TOTP_COUNTER_INVALID")
    digest = hmac.new(seed, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 15
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7fffffff
    return str(number % (10**DIGITS)).zfill(DIGITS)


def matching_counter(seed: bytes, code: str, *, now: int, last_counter: int = -1) -> int | None:
    """Aceptar una ventana de un paso; devolver el contador nuevo o rechazar reutilización."""
    if type(now) is not int or now < 0 or now // PERIOD >= 2**64 - 1:
        raise ValueError("TOTP_TIME_INVALID")
    if type(last_counter) is not int or not -1 <= last_counter < 2**64:
        raise ValueError("TOTP_COUNTER_INVALID")
    if type(code) is not str or not re.fullmatch(r"[0-9]{6}", code):
        return None
    current = now // PERIOD
    # Comparamos toda la ventana con comparación constante. La persistencia debe realizar
    # una actualización condicional atómica antes de emitir una sesión autenticada.
    matched = [counter for counter in range(max(0, current - 1), current + 2)
               if hmac.compare_digest(code_for(seed, counter), code) and counter > last_counter]
    return max(matched, default=None)
