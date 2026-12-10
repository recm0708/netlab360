"""Política de contraseñas de aplicación y generación de credenciales temporales."""
import secrets
import string
import unicodedata
from random import SystemRandom

MIN_LENGTH = 15
MAX_LENGTH = 128
MAX_BYTES = 256
GENERATED_LENGTH = 24
GROUPS = (string.ascii_uppercase, string.ascii_lowercase, string.digits, "!@#$%&*+-_=?")


def validate_input(password):
    """Acotar cualquier secreto, incluso temporal, sin truncarlo ni normalizarlo."""
    if type(password) is not str or not 1 <= len(password) <= MAX_LENGTH:
        raise ValueError("INVALID_PASSWORD")
    if not password.strip() or any(unicodedata.category(c).startswith("C") for c in password):
        raise ValueError("INVALID_PASSWORD")
    if len(password.encode("utf-8")) > MAX_BYTES:
        raise ValueError("INVALID_PASSWORD")


def meets_policy(username, password):
    """Distinguir excepciones iniciales de las contraseñas personales permanentes."""
    validate_input(password)
    return len(password) >= MIN_LENGTH and password.strip().casefold() != username.casefold()


def require_permanent(username, password):
    """Exigir el mínimo en altas privilegiadas y todo cambio por el titular."""
    if not meets_policy(username, password):
        raise ValueError("PASSWORD_POLICY_REQUIRED")


def generate():
    """Generar 24 caracteres mediante CSPRNG y garantizar las cuatro familias."""
    chars = [secrets.choice(group) for group in GROUPS]
    alphabet = "".join(GROUPS)
    chars.extend(secrets.choice(alphabet) for _ in range(GENERATED_LENGTH - len(chars)))
    SystemRandom().shuffle(chars)
    return "".join(chars)
