#!/usr/bin/env python3
"""Adaptadores de preflight de solo lectura y contrato de retorno para RFC.

Los resultados no constituyen aprobación ni se aceptan como evidencia de
identidad para una intervención futura. No existe operación de escritura.
"""
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
LIB = '/usr/local/libexec/netlab360/'
SUDO = ('/usr/bin/sudo', '-n', '/usr/bin/python3', '-I', '-B')


@dataclass(frozen=True)
class Adapter:
    action: str
    resource: str
    watchdog_seconds: int
    source: str
    argv: tuple
    markers: tuple = ()
    timeout: int = 120


# Los destinos y comandos de lectura son fijos, no proceden de la solicitud.
ADAPTERS = (
    Adapter('WAN_PRIMARY', 'R-HQ/s1p', 180, 'scripts/s07/wan_trial_guard.py',
            SUDO + (LIB+'s07-wan-trial.py', 'check')),
    Adapter('OSPF_COST', 'R-S1/s1b', 90, 'scripts/s07/preflight_protegido.py',
            SUDO + (LIB+'s07-preflight.py', 'check')),
    Adapter('HTTP_HA', 'netlab360-s05-ha-backend-hq.service', 120,
            'scripts/laboratorio/s05_ha_http_failover.py',
            (sys.executable, '-B', str(ROOT/'scripts/laboratorio/s05_ha_http_failover.py'), '--precheck'),
            ('S05_HTTP_PRECHECK=OK_PRINCIPAL_HQ', 'S05_HTTP_WAN_SIN_CAMBIOS=S1:s1p,S2:s2p')),
    Adapter('LACP_MEMBER', 'S1: miembro cliente s5c1', 120,
            'scripts/laboratorio/s05_lacp_s1_falla_retorno.py',
            (sys.executable, '-B', str(ROOT/'scripts/laboratorio/s05_lacp_s1_falla_retorno.py'), 'precheck'),
            ('S05_LACP_S1_FALLA_PRECHECK=OK_SIN_CAMBIOS',), 180),
    Adapter('SDN_PORT', 'SDN/sdna0', 120,
            'scripts/laboratorio/s05_sdn_falla_retorno_puerto_a.py',
            (sys.executable, '-B', str(ROOT/'scripts/laboratorio/s05_sdn_falla_retorno_puerto_a.py'), 'precheck'),
            ('S05_SDN_FAULT_PRECHECK=OK_SIN_MODIFICACIONES',), 180),
    Adapter('HQ_LATENCY', 'nl360-s02-h-hq-120/eth0', 35, 'scripts/s06/controlador_hq_protegido.py',
            SUDO + (LIB+'s06-hq-controlador.py', 'audit'),
            ('S06_042_GUARD_AUDIT=OK_READONLY', 'S06_042_QDISC=BASELINE',
             'S06_042_TARGET=nl360-s02-h-hq-120/eth0', 'S06_042_HOST_MANAGEMENT_TARGETED=NO')),
)


def select(action):
    """Rechazar cualquier destino, acción o argumento fuera del catálogo."""
    if type(action) is not str:
        raise ValueError('UNKNOWN_ACTION')
    for adapter in ADAPTERS:
        if adapter.action == action:
            return adapter
    raise ValueError('UNKNOWN_ACTION')


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('DUPLICATE_KEY')
        result[key] = value
    return result


def verify_output(adapter, stdout):
    """Verificar observaciones positivas, no solo el código de salida."""
    if type(stdout) is not str or len(stdout) > 1_048_576:
        raise ValueError('INVALID_OBSERVATION')
    # Los adaptadores WAN y OSPF validan observaciones estructuradas; los demás requieren los marcadores exactos de línea base.
    if adapter.action in ('WAN_PRIMARY', 'OSPF_COST'):
        value = json.loads(stdout, object_pairs_hook=unique)
        if type(value) is not dict:
            raise ValueError('INVALID_OBSERVATION')
        if adapter.action == 'WAN_PRIMARY':
            valid = (value.get('ok') is True and value.get('mode') == 'READ_ONLY'
                     and value.get('target') == 'HQ/s1p' and value.get('admin_up') is True
                     and isinstance(value.get('identity'), dict) and bool(value['identity']))
        else:
            costs = value.get('costs')
            target = [r for r in costs if isinstance(r, dict) and r.get('site') == 'S1'
                      and r.get('interface') == 's1b'] if isinstance(costs, list) else []
            valid = (value.get('ok') is True and value.get('identity_verified') is True
                     and value.get('configuration_status') == 'MET' and len(target) == 1
                     and target[0].get('desired') == 100 and target[0].get('observed') == 100
                     and value.get('execution_authorized') is False
                     and value.get('network_mutations_authorized') is False)
        if not valid:
            raise ValueError('BASELINE_NOT_VERIFIED')
    elif not all(stdout.splitlines().count(marker) == 1 for marker in adapter.markers):
        raise ValueError('BASELINE_NOT_VERIFIED')


def observe(action, *, runner=subprocess.run):
    """Invocar exclusivamente la comprobación de lectura del adaptador fijo."""
    adapter = select(action)
    start = time.monotonic()
    try:
        result = runner(adapter.argv, cwd=ROOT, text=True, capture_output=True,
                        timeout=adapter.timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError('OBSERVATION_UNAVAILABLE') from exc
    if result.returncode != 0:
        raise ValueError('PRECHECK_FAILED: '+str(result.returncode))
    verify_output(adapter, result.stdout)
    return {'action': action, 'resource': adapter.resource, 'baseline': 'VERIFIED_READ_ONLY',
            'watchdog_seconds_reference': adapter.watchdog_seconds,
            'elapsed_seconds': round(time.monotonic()-start, 3),
            'execution_authorized': False, 'network_mutations_authorized': False}


def validate_trace(action, events):
    """Validar una traza sintética del contrato de retorno, sin ejecutar nada.

    Exigimos identidad constante, orden y plazo del watchdog. Una traza
    aceptada no autentica las observaciones ni habilita una intervención.
    """
    plan = select(action)
    expected = ('BASELINE', 'ARMED', 'APPLYING', 'FAULT_OBSERVED',
                'RESTORING', 'RESTORED', 'VERIFIED', 'WATCHDOG_CANCELLED')
    if type(events) is not list or len(events) != len(expected):
        raise ValueError('TRACE_INCOMPLETE')
    prior = -1
    identity = None
    armed = None
    # La traza del ensayo debe respetar el orden temporal, la identidad de recurso y el plazo cubierto por el watchdog.
    for event, stage in zip(events, expected):
        if (type(event) is not dict or set(event) != {'stage', 'tick_ms', 'identity', 'watchdog_active'}
                or event['stage'] != stage or type(event['tick_ms']) is not int
                or event['tick_ms'] <= prior or type(event['identity']) is not str
                or not event['identity'] or type(event['watchdog_active']) is not bool):
            raise ValueError('TRACE_INVALID')
        prior = event['tick_ms']
        if identity is None:
            identity = event['identity']
        if identity != event['identity']:
            raise ValueError('RESOURCE_CHANGED')
        if event['watchdog_active'] != (stage not in ('BASELINE', 'WATCHDOG_CANCELLED')):
            raise ValueError('WATCHDOG_NOT_VERIFIED')
        if stage == 'ARMED':
            armed = prior
        if stage in ('APPLYING', 'FAULT_OBSERVED', 'RESTORING') and prior >= armed + plan.watchdog_seconds*1000:
            raise ValueError('WATCHDOG_DEADLINE')
    return {'mode': 'SYNTHETIC_TRACE_ONLY', 'action': action, 'trace_valid': True,
            'execution_authorized': False, 'network_mutations_authorized': False}


def main():
    """Evaluar todos los adaptadores; no admitir argumentos del cliente."""
    if len(sys.argv) != 1:
        raise SystemExit('ARGUMENTS_NOT_ALLOWED')
    for adapter in ADAPTERS:
        try:
            print(json.dumps(observe(adapter.action), ensure_ascii=False), flush=True)
        except (ValueError, TypeError, KeyError) as exc:
            raise SystemExit(f'ADAPTER_NOT_READY={adapter.action}: {exc}') from None
    print('ADAPTADORES_LECTURA=6/6', flush=True)


if __name__ == '__main__':
    main()
