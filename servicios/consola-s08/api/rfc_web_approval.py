"""Núcleo candidato de aprobación RFC web; no abre un endpoint ni un socket."""
import re

from . import identity_coordination
from . import rfc_supervised_admin as admin
from .rfc_supervised_store import HEX_ID, HEX_DIGEST, require, valid

TOKEN = re.compile(r'[A-Za-z0-9_-]{43}\Z')
TOTP = re.compile(r'[0-9]{6}\Z')

# Compartimos la lista de ejecutores con el contrato HTTP.
EXECUTABLE_ACTIONS = frozenset((
    "HTTP_HA", "LACP_MEMBER", "SDN_PORT",
    "WAN_PRIMARY", "HQ_LATENCY", "WAN_BACKUP_S1",
))



def validate(payload):
    """Admitir solo una propuesta vinculada y factores existentes, nunca una acción libre."""
    require(type(payload) is dict, 'INVALID_APPROVAL')
    require(set(payload) == {'id', 'digest', 'token', 'csrf', 'password', 'code'},
            'INVALID_APPROVAL')
    require(valid(payload['id'], HEX_ID) and valid(payload['digest'], HEX_DIGEST)
            and valid(payload['token'], TOKEN) and valid(payload['csrf'], TOKEN)
            and valid(payload['code'], TOTP), 'INVALID_APPROVAL')
    pw = payload['password']
    require(type(pw) is str and 1 <= len(pw) <= 128
            and len(pw.encode('utf-8', errors='replace')) <= 256, 'INVALID_APPROVAL')


def approve(store, payload, *, verify_master, verify_requester=admin.session_valid,
            controller=admin.admin, exclusive=identity_coordination.exclusive):
    """Consumir autorización vigente y reutilizar el ciclo protegido sin modificarlo.

    El adaptador de producción debe verificar MASTER fuera del proceso privilegiado,
    aplicar identidad Unix del par y entregar exclusivamente datos del contrato.
    verify_master(payload, consume) retorna True solo tras reautenticación real
    (consume=True) o comprobación vigente posterior (consume=False).
    """
    validate(payload)
    rid, binding = payload['id'], payload['digest']
    # Excluir ejecución CLI, otros aprobadores y cambios de nombre.
    with exclusive() as fd:
        require(verify_master(payload, True) is True, 'APPROVAL_DENIED')

        def verify(actor, session):
            # La propuesta y la aprobación pueden pertenecer a dos sesiones distintas.
            # No reenviar contraseña ni TOTP al verificador de vigencia.
            proof = {k: payload[k] for k in ('id', 'digest', 'token', 'csrf')}
            return (verify_master(proof, False) is True
                    and verify_requester(actor, session) is True)

        return admin.execute(
            store, rid, binding, verify=verify,
            controller=lambda *args: controller(*args, coordination_fd=fd),
            allowed_actions=EXECUTABLE_ACTIONS,
        )
