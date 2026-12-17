"""Verificación de MASTER para la futura vía web; ejecutar solo como usuario de API."""
import json

from . import identity_accounts as accounts, identity_custody as custody
from . import identity_mfa as mfa, identity_sessions as sessions
from . import identity_storage as persistence
from .rfc_web_approval import validate, TOKEN
from .rfc_supervised_store import HEX_ID, HEX_DIGEST, valid


def master(actor):
    return (type(actor) is dict and actor.get('role') == 'MASTER'
            and actor.get('scope') == 'FULL' and actor.get('mfa_verified') is True)


def verify(directory, proof, consume):
    """Denegar expiración, recuperación, roles distintos de MASTER y CSRF incorrecto.

    Consumo de TOTP, intento y auditoría pertenecen a la misma transacción.
    La auditoría vincula la autorización al identificador y digest, no a los factores.
    """
    if type(consume) is not bool or type(proof) is not dict:
        return False
    if consume:
        try:
            validate(proof)
        except (ValueError, TypeError, UnicodeError):
            return False
    elif (set(proof) != {'id', 'digest', 'token', 'csrf'}
          or not valid(proof['id'], HEX_ID) or not valid(proof['digest'], HEX_DIGEST)
          or not valid(proof['token'], TOKEN) or not valid(proof['csrf'], TOKEN)):
        return False
    token, csrf = proof['token'], proof['csrf']
    if not consume:
        return master(sessions.resolve(directory, token, 'rfcs:audit',
                                       csrf=csrf, require_csrf=True))
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'rfcs:audit', csrf=csrf, require_csrf=True)
        if not master(actor):
            return False
        role = accounts._reauth(db, actor['username'], proof['password'], proof['code'],
                                custody.load_key(directory), 'rfcs:audit')
        if role != 'MASTER':
            return False
        db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
                   ('RFC_WEB_APPROVAL_AUTHENTICATED', persistence._stamp(),
                    json.dumps({'actor': actor['username'], 'id': proof['id'],
                                'digest': proof['digest']})))
        return True
