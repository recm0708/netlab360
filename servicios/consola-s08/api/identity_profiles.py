"""Perfiles propios v4, preferencias y fotografías normalizadas sin metadatos."""
from contextlib import closing
from io import BytesIO
import re
import unicodedata
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

from . import identity_mfa as mfa, identity_sessions as sessions, identity_storage as persistence

MAX_UPLOAD = 2 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_PHOTO = 300_000
THEMES = frozenset({'system', 'light', 'dark'})


def _validated(display_name, email, theme):
    """Validar campos de perfil, sin utilizar sus valores como identificadores de autorización."""
    for value, limit in ((display_name, 100), (email, 254)):
        if type(value) is not str or len(value) > limit or any(unicodedata.category(c).startswith('C') for c in value):
            raise ValueError('INVALID_PROFILE')
    name, address = display_name.strip(), email.strip()
    if address and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', address):
        raise ValueError('INVALID_PROFILE')
    if type(theme) is not str or theme not in THEMES:
        raise ValueError('INVALID_THEME')
    return name, address


def normalize_photo(data):
    """Decodificar JPEG/PNG acotado; reconstruir PNG RGB sin EXIF, SVG ni contenido animado."""
    if type(data) is not bytes or not 0 < len(data) <= MAX_UPLOAD:
        raise ValueError('INVALID_PHOTO')
    # La decodificación de avatar trata avisos de descompresión como errores y restringe formatos y dimensiones.
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as original:
                if (original.format not in ('JPEG','PNG') or getattr(original, 'n_frames', 1) != 1 or
                        min(original.size) < 1 or original.width*original.height > MAX_PIXELS):
                    raise ValueError('INVALID_PHOTO')
                original.load()
                image = ImageOps.exif_transpose(original).convert('RGB')
                image.thumbnail((256, 256))
                # Una imagen nueva descarta atributos y metadatos del archivo recibido.
                clean = Image.new('RGB', image.size)
                clean.paste(image)
                output = BytesIO()
                clean.save(output, format='PNG')
                result = output.getvalue()
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError('INVALID_PHOTO') from None
    if len(result) > MAX_PHOTO:
        raise ValueError('INVALID_PHOTO')
    return result


def _read(db, actor):
    """Separar los datos de perfil de los secretos y del recurso fotográfico."""
    row = db.execute('SELECT p.display_name,p.email,p.updated_at_utc,COALESCE(x.theme,\'system\'),'
                     'x.photo IS NOT NULL FROM profiles p LEFT JOIN identity_profile_options x USING(username) '
                     'WHERE p.username=?', (actor['username'],)).fetchone()
    if row is None:
        raise ValueError('PROFILE_MISSING')
    return {'username':actor['username'], 'role':actor['role'], 'display_name':row[0],
            'email':row[1], 'updated_at_utc':row[2], 'theme':row[3], 'has_photo':bool(row[4]),
            'network_mutations_authorized':False}


def read_self(directory, token):
    """Seleccionar exclusivamente el perfil del actor resuelto por sesión."""
    with closing(sessions._read(directory)) as db:
        db.execute('BEGIN')
        actor = sessions.authorized(db, token, 'profile:read:self')
        return _read(db, actor) if actor is not None else None


def update_self(directory, token, csrf, *, display_name, email, theme):
    """Actualizar el perfil y la preferencia dentro de la autorización de escritura."""
    name, address = _validated(display_name, email, theme)
    # Los cambios de perfil se aplican solo a la identidad autorizada con CSRF y se auditan sin copiar valores personales.
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'profile:write:self', csrf=csrf, require_csrf=True)
        if actor is None:
            return None
        current = _read(db, actor)
        if (current['display_name'], current['email'], current['theme']) != (name, address, theme):
            username = actor['username']
            db.execute('UPDATE profiles SET display_name=?,email=?,updated_at_utc=? WHERE username=?', (name,address,persistence._stamp(),username))
            db.execute('INSERT INTO identity_profile_options(username,theme) VALUES (?,?) ON CONFLICT(username) DO UPDATE SET theme=excluded.theme', (username,theme))
            # Identificamos cada campo cambiado sin copiar sus valores a la auditoría.
            for field, value, event in (('display_name', name, 'PROFILE_NAME_UPDATED'),
                                        ('email', address, 'PROFILE_EMAIL_UPDATED'),
                                        ('theme', theme, 'PROFILE_THEME_UPDATED')):
                if current[field] != value:
                    mfa.event(db, event, username)
            mfa.event(db, 'PROFILE_UPDATED', username)
        return _read(db, actor)


def set_photo(directory, token, csrf, data):
    """Normalizar antes de persistir y volver a verificar la sesión dentro de la escritura."""
    if sessions.resolve(directory, token, 'profile:write:self', csrf=csrf, require_csrf=True) is None:
        return False
    normalized = None if data is None else normalize_photo(data)
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'profile:write:self', csrf=csrf, require_csrf=True)
        if actor is None:
            return False
        username = actor['username']
        db.execute('INSERT INTO identity_profile_options(username,photo) VALUES (?,?) ON CONFLICT(username) DO UPDATE SET photo=excluded.photo', (username,normalized))
        mfa.event(db, 'PROFILE_PHOTO_REMOVED' if normalized is None else 'PROFILE_PHOTO_UPDATED', username)
        return True


def read_photo(directory, token):
    """Devolver solo la fotografía propia normalizada; no aceptar rutas ni IDs de terceros."""
    with closing(sessions._read(directory)) as db:
        db.execute('BEGIN')
        actor = sessions.authorized(db, token, 'profile:read:self')
        if actor is None:
            return None
        row = db.execute('SELECT photo FROM identity_profile_options WHERE username=?', (actor['username'],)).fetchone()
        return row[0] if row else None
