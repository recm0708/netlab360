"""Proyecciones mínimas de seguridad y contexto; no fabricamos transiciones."""
from datetime import datetime, timedelta, timezone
import re
import sqlite3

from . import alerts_reader as A

SECURITY_ROLES = frozenset({'MASTER', 'ADMIN', 'AUDITOR'})
SECURITY_EVENTS = {
    'LOGIN_FAILED': 'Intento de acceso rechazado',
    'MFA_FAILED': 'Segundo factor rechazado',
    'REAUTH_FAILED': 'Reautenticación rechazada',
    'MFA_CONFIRM_FAILED': 'Confirmación de autenticador rechazada',
    'MFA_ROTATION_FAILED': 'Renovación de autenticador rechazada',
    'MFA_SUPERVISED_FAILED': 'Recuperación supervisada rechazada',
    'ACCOUNT_CREATED': 'Cuenta creada',
    'ACCOUNT_CREATED_RANDOM': 'Cuenta creada',
    'ACCOUNT_CREATED_MANUAL': 'Cuenta creada',
    'ACCOUNT_CREATED_MANUAL_TEMPORARY': 'Cuenta temporal creada',
    'ACCOUNT_DISABLED': 'Cuenta deshabilitada',
    'ACCOUNT_ENABLED': 'Cuenta habilitada',
    'ACCOUNT_ARCHIVED': 'Cuenta archivada',
    'ACCOUNT_ROLE_CHANGED': 'Rol modificado',
    'PASSWORD_RESET': 'Contraseña restablecida',
    'PASSWORD_RESET_RANDOM': 'Contraseña restablecida',
    'PASSWORD_RESET_EXCEPTION': 'Excepción de contraseña registrada',
    'SESSIONS_REVOKED': 'Sesiones revocadas',
    'RECOVERY_CODE_CONSUMED': 'Código de recuperación utilizado',
    'LOGIN_RECOVERY_RESTRICTED': 'Acceso restringido de recuperación',
    'MFA_SUPERVISED_CONFIRMED': 'Recuperación supervisada confirmada',
    'MFA_ROTATION_CONFIRMED': 'Autenticador renovado',
}
SECURITY_LIMIT = 100
SECURITY_MAX_PAGES = 20
SCHEMA = 'NETLAB360_NOTIFICATION_CONTEXT_V1'


def empty(transport='UNAVAILABLE'):
    return {'transport': transport, 'records': [], 'truncated': False}


def security_projection(rows, now=None):
    """Solo eventos de auditoría ya sanitizados, recientes y de catálogo fijo."""
    now = now or datetime.now(timezone.utc)
    out = empty()
    if rows is None:
        return out
    # La proyección de seguridad rechaza catálogos malformados o superiores al límite de página.
    try:
        if not isinstance(rows,list) or len(rows)>SECURITY_LIMIT:
            raise ValueError('SECURITY_CATALOG')
        result=[]; seen=set()
        # Comprobamos identificadores únicos y fechas de los eventos antes de proyectar el registro de seguridad.
        for row in rows:
            eid=row['id']; kind=row['event']
            stamp=A.timestamp(row['observed_at_utc']); when=datetime.fromisoformat(stamp)
            if type(eid) is not int or eid<=0 or eid in seen or when>now:
                raise ValueError('SECURITY_EVENT_IDENTITY')
            seen.add(eid)
            if kind not in SECURITY_EVENTS or when<now-timedelta(days=90):
                continue
            target=row['target']
            if not isinstance(target,str) or not re.fullmatch(r'[a-z][a-z0-9_-]{2,31}',target):
                raise ValueError('SECURITY_TARGET')
            result.append({'id':eid,'rule':kind,'title':SECURITY_EVENTS[kind],
                           'resource':target,'event':'security','started_at_utc':stamp,
                           'severity':'warning' if kind.endswith('FAILED') else 'info',
                           'route':'/administration'})
        return {'transport':'OK','records':result,'truncated':len(rows)==SECURITY_LIMIT}
    except (TypeError,KeyError,ValueError,AttributeError,OverflowError):
        return empty('INVALID')


def collect_security(directory, token):
    """Recorrer páginas autorizadas y acotadas, conservando cobertura parcial ante el límite."""
    from . import identity_audit
    # Recorremos páginas descendentes sin duplicados; si se alcanza el límite se informa cobertura parcial.
    try:
        now=datetime.now(timezone.utc)
        records=[];before=None
        for _ in range(SECURITY_MAX_PAGES):
            page=identity_audit.read(directory,token,global_view=True,before=before,limit=SECURITY_LIMIT)
            section=security_projection(page,now)
            if section['transport']!='OK':
                return section
            ids=[row['id'] for row in page]
            if ids!=sorted(set(ids),reverse=True) or (before is not None and any(i>=before for i in ids)):
                return empty('INVALID')
            records.extend(section['records'])
            if len(page)<SECURITY_LIMIT:
                return {'transport':'OK','records':records,'truncated':False}
            before=ids[-1]
        return {'transport':'OK','records':records,'truncated':True}
    except (OSError,ValueError,TypeError,RuntimeError,KeyError,sqlite3.Error):
        return empty()


def service_projection(status, snapshot):
    """El estado de una unidad no equivale a disponibilidad de red."""
    from . import health_summary as H
    # Los servicios solo se proyectan a partir de un corte de salud todavía vigente.
    try:
        if not snapshot or status.get('valid_for_ms',0)<=0:
            return empty()
        stamp=A.timestamp(status['observed_at_utc'])
        units=snapshot['services']
        states={'ACTIVE','COMPLETED','WAITING','STOPPED','FAILED','TRANSITION','UNKNOWN'}
        if set(units)!=set(H.UNITS) or any(v not in states for v in units.values()):
            return empty('INVALID')
        # Las esperas legítimas no aparecen como incidencias; informamos los estados observados.
        rows=[{'title':name,'detail':state} for name,state in sorted(units.items())
              if state in ('FAILED','STOPPED','TRANSITION','UNKNOWN')]
        return {'transport':'OK','records':rows,'truncated':False,'observed_at_utc':stamp,
                'valid_for_ms':status['valid_for_ms'],'total_units':len(units),'route':'/home'}
    except (KeyError,TypeError,ValueError,AttributeError):
        return empty('INVALID')


def collect_services():
    from . import health_http
    try:
        return service_projection(*health_http.collect())
    except (OSError,ValueError,TypeError,KeyError):
        return empty()


def advisory_projection(data):
    """Preservar abstención y antigüedad; no transformar hipótesis en incidentes."""
    states={'RECENT_WINDOW','HISTORICAL','ABSTAIN_WINDOW','FUTURE','NOT_STARTED','INVALID','UNAVAILABLE'}
    intent=states|{'CUT_MISMATCH','NO_RCA'}
    try:
        if (data.get('network_mutations_authorized') is not False or data.get('confirmed_incidents')!=0
                or data['status'] not in states or data['intent_status'] not in intent):
            return empty('INVALID')
        stamp=A.timestamp(data['checked_at_utc'])
        for field,limit in [('valid_for_ms',60000),('intent_valid_for_ms',30000)]:
            if type(data[field]) is not int or not 0<=data[field]<=limit:
                return empty('INVALID')
        return {'transport':'OK','records':[{'title':'RCA / AIOps','detail':data['status']},
                {'title':'Intent Assurance','detail':data['intent_status']}], 'truncated':False,
                'observed_at_utc':stamp,'valid_for_ms':data['valid_for_ms'],
                'intent_valid_for_ms':data['intent_valid_for_ms'],'route':'/incidents'}
    except (TypeError,KeyError,ValueError,AttributeError):
        return empty('INVALID')


def collect_advisory():
    from . import aiops_reader
    try:
        return advisory_projection(aiops_reader.collect())
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        return empty()


def rfc_permission(role):
    if role=='SUPPORT':
        return 'rfcs:read:limited','summary'
    if role in ('MASTER','AUDITOR'):
        return 'rfcs:audit','full'
    return None


def rfc_projection(reply,scope):
    from . import rfc_trace
    try:
        if (reply.get('schema')!='NETLAB360_S08_RFC_SUPERVISED_V1' or reply.get('ok') is not True
                or any(reply.get(k) is not False for k in ('approval_granted','execution_enabled','network_mutations_authorized'))):
            return empty('INVALID')
        page=rfc_trace.projection(reply,scope,0)
        # Ni el resumen de cabecera ni los contadores necesitan nombres o comprobantes RFC.
        rows=[{'title':r['action'],'detail':r['state']+(' · '+str(r['count']) if scope=='summary' else '')}
              for r in page['records']]
        return {'transport':'OK','records':rows,'truncated':page['next_offset'] is not None,
                'route':'/rfcs','scope':scope}
    except (TypeError,KeyError,ValueError,AttributeError):
        return empty('INVALID')


def collect_rfc(transport,actor,session_digest,scope):
    if transport is None or not isinstance(session_digest,str) or not re.fullmatch('[a-f0-9]{64}',session_digest):
        return empty()
    try:
        return rfc_projection(transport({'op':'supervised_audit','actor':actor,'session':session_digest,
                                         'scope':scope,'offset':0}),scope)
    except (OSError,ValueError,TypeError,KeyError):
        return empty()
