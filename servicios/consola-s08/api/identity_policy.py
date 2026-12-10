"""Catálogo de permisos de aplicación; no concede autoridad Unix ni de red."""
from types import MappingProxyType

# Separamos permisos propios, lectura operacional y administración delegable.
SELF = frozenset({"home:read", "profile:read:self", "profile:write:self",
                  "password:change:self", "mfa:manage:self", "sessions:manage:self"})
READ = frozenset({"network:read", "history:read", "alerts:read", "rag:query"})
SUPPORT = frozenset({"rca:read", "debug:read", "probes:limited",
                     "rfcs:read:limited", "evidence:export:limited"})
OPERATE = frozenset({"rca:read", "debug:read", "probes:execute", "rfcs:create",
                     "rfcs:read:self", "evidence:export"})
AUDIT = frozenset({"rca:read", "rfcs:audit", "evidence:export", "accounts:audit",
                   "security:audit"})
ADMINISTER = frozenset({"accounts:read", "accounts:create", "accounts:enable",
                        "accounts:assign", "accounts:recover", "sessions:revoke:others",
                        "security:audit"})
MASTER_ONLY = frozenset({"admins:manage", "policy:manage"})
ORDINARY = frozenset({"VIEWER", "OPERATOR", "SUPPORT", "AUDITOR"})
PRIVILEGED = frozenset({"ADMIN", "MASTER"})
ROLES = ORDINARY | PRIVILEGED
PERMISSIONS = MappingProxyType({
    "VIEWER": SELF | READ,
    "OPERATOR": SELF | READ | OPERATE,
    "SUPPORT": SELF | READ | SUPPORT,
    "AUDITOR": SELF | READ | AUDIT,
    "ADMIN": SELF | ADMINISTER,
    "MASTER": SELF | READ | SUPPORT | OPERATE | AUDIT | ADMINISTER | MASTER_ONLY,
})


def allows(role: str, permission: str, *, mfa_verified: bool = False) -> bool:
    """Denegar roles y permisos desconocidos; exigir MFA a toda sesión privilegiada."""
    if type(role) is not str or type(permission) is not str:
        return False
    if role in PRIVILEGED and mfa_verified is not True:
        return False
    return permission in PERMISSIONS.get(role, frozenset())


def may_manage(actor_role: str, target_role: str, *, mfa_verified: bool = False,
               reauthenticated: bool = False) -> bool:
    """Autorizar el alcance de cuenta, no una mutación concreta ni su persistencia."""
    if not allows(actor_role, "accounts:assign", mfa_verified=mfa_verified):
        return False
    if reauthenticated is not True or type(target_role) is not str:
        return False
    # MASTER se provisiona fuera del portal; ADMIN solo administra roles ordinarios.
    return target_role in ORDINARY or (actor_role == "MASTER" and target_role == "ADMIN")


def may_transition(actor_role: str, current_role: str, new_role: str, *,
                   mfa_verified: bool = False, reauthenticated: bool = False) -> bool:
    """Verificar ambos extremos para impedir escalación o degradación de MASTER por HTTP."""
    return all(may_manage(actor_role, role, mfa_verified=mfa_verified,
                          reauthenticated=reauthenticated)
               for role in (current_role, new_role))
