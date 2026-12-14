#!/usr/bin/env python3
"""Comprueba tareas Markdown y concilia cierres mediante datos de la API de GitHub."""
from dataclasses import dataclass
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CONTEXT = 'netlab360/cierre'
TASK = re.compile(r'^\s*(?:[-+*]|\d+[.)])\s+\[([ xX])\](?:\s|$)(.*)$')
FENCE = re.compile(r'^\s*(`{3,}|~{3,})(.*)$')
SHA = re.compile(r'[0-9a-f]{40}')
REPO = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')


@dataclass(frozen=True)
class Checklist:
    total: int
    pending: int

    @property
    def complete(self):
        return self.total > 0 and self.pending == 0


def checklist(body):
    """Ignorar ejemplos cercados, comentarios HTML y citas; contar tareas anidadas."""
    if body is None:
        body = ''
    if not isinstance(body, str):
        raise ValueError('INVALID_BODY')
    total = pending = 0
    fence = None
    comment = False
    # Excluimos ejemplos cercados, citas y comentarios HTML antes de contabilizar tareas reales de la descripción.
    for raw in body.splitlines():
        if fence:
            m = FENCE.match(raw)
            if m and m[1][0] == fence[0] and len(m[1]) >= len(fence) and not m[2].strip():
                fence = None
            continue
        if not comment and raw.lstrip().startswith('>'):
            continue
        # Retirar comentarios de presentación sin interpretar su contenido.
        parts = []
        while raw:
            if comment:
                end = raw.find('-->')
                if end < 0:
                    break
                raw = raw[end + 3:]
                comment = False
            else:
                start = raw.find('<!--')
                if start < 0:
                    parts.append(raw)
                    break
                parts.append(raw[:start])
                raw = raw[start + 4:]
                comment = True
        line = ''.join(parts)
        if line.lstrip().startswith('>'):
            continue
        match = FENCE.match(line)
        if match:
            fence = match[1]
            continue
        task = TASK.match(line)
        if task:
            total += 1
            pending += task[1] == ' ' or not task[2].strip()
    # Un bloque no terminado puede ocultar criterios: no aprobarlo automáticamente.
    if fence or comment:
        pending += 1
    return Checklist(total, pending)


# La etiqueta temática debe pertenecer al catálogo mantenido por el equipo.
TOPICS = frozenset('accesibilidad automatización consulta datos disponibilidad documentación enrutamiento entrega error gestión-académica infraestructura inteligencia-artificial mejora observabilidad pruebas sdn seguridad telemetría visualización'.split())


def metadata(item, *, pr):
    """Validar estructura y clasificación, sin inferir etiquetas desde palabras clave."""
    errors = []
    labels = {x['name'] for x in item.get('labels', [])}
    if not any('tipo:' + name in labels for name in TOPICS):
        errors.append('etiqueta temática del catálogo')
    if any(x.startswith('tipo:') and x[5:] not in TOPICS for x in labels):
        errors.append('etiqueta temática fuera del catálogo')
    title = item.get('title') or ''
    phase = re.match(r'^\[S(0[1-9]|10)\]\s+\S', title)
    if not phase and not (pr and re.match(r'^\[(CI|GESTIÓN)\]\s+\S', title)):
        errors.append('título con fase o prefijo transversal autorizado')
    if phase and 'fase:' + phase[1] not in labels:
        errors.append('etiqueta de fase')
    if not item.get('assignees'):
        errors.append('responsable')
    # Las issues tienen hito obligatorio; PR transversales conservan la excepción documentada.
    if not pr and not item.get('milestone'):
        errors.append('hito')
    if not pr and (item.get('type') or {}).get('name') not in ('Feature', 'Task', 'Bug'):
        errors.append('Type nativo')
    if pr and phase and not item.get('milestone'):
        errors.append('hito o justificación transversal en descripción')
        if re.search(r'^Hito transversal: sin milestone\. Justificación: \S', item.get('body') or '', re.M):
            errors.pop()
    return errors


def structure(item, *, pr):
    errors = metadata(item, pr=pr)
    if not checklist(item.get('body')).total:
        errors.append('lista de criterios')
    return errors


class ApiError(RuntimeError):
    def __init__(self, code):
        super().__init__(f'GITHUB_HTTP_{code}')
        self.code = code


class Api:
    """Consumir únicamente rutas propias del repositorio y credenciales del entorno."""
    def __init__(self, repository, token):
        if not REPO.fullmatch(repository) or not token:
            raise ValueError('INVALID_REPOSITORY_OR_TOKEN')
        self.repository = repository
        self.root = 'https://api.github.com/repos/' + repository
        self.token = token

    def request(self, path, method='GET', payload=None):
        """Limitamos rutas, credenciales, tamaño y tiempo de las consultas a GitHub."""
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('INVALID_API_PATH')
        data = None if payload is None else json.dumps(payload).encode()
        req = Request(self.root + path, data=data, method=method, headers={
            'Authorization': 'Bearer ' + self.token,
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
            'Content-Type': 'application/json',
        })
        try:
            with urlopen(req, timeout=20) as response:
                raw = response.read(16_000_001)
        except HTTPError as error:
            raise ApiError(error.code) from None
        if len(raw) > 16_000_000:
            raise ValueError('API_LIMIT')
        return json.loads(raw) if raw else None

    def pages(self, path, **query):
        for page in range(1, 101):
            rows = self.request(path + '?' + urlencode(dict(query, per_page=100, page=page)))
            if not isinstance(rows, list):
                raise ValueError('API_LIST_INVALID')
            yield from rows
            if len(rows) < 100:
                return
        raise ValueError('API_PAGINATION_LIMIT')


def number(value):
    if type(value) is not int or value <= 0:
        raise ValueError('INVALID_NUMBER')
    return value


def status(api, sha, state, description):
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError('INVALID_HEAD')
    api.request('/statuses/' + sha, 'POST', {
        'context': CONTEXT, 'state': state, 'description': description,
    })


def comment(api, n, message):
    api.request(f'/issues/{number(n)}/comments', 'POST', {'body': message})


def message(result):
    if result.total == 0:
        return 'No hay una lista de criterios verificables.'
    return f'Criterios detectados: {result.total}; pendientes o inválidos: {result.pending}.'


def report_structure(api, item, *, pr):
    """Avisar una vez por conjunto de carencias, sin modificar criterios ni clasificación."""
    errors = structure(item, pr=pr)
    if not errors:
        return True
    n = number(item['number'])
    marker = '<!-- netlab360-estructura:' + '|'.join(errors) + ' -->'
    if not any(marker in (row.get('body') or '') for row in api.pages(f'/issues/{n}/comments')):
        comment(api, n, marker + '\n\nControl de estructura: falta revisar ' + ', '.join(errors) +
                '. Complete los datos según el alcance real; no se asignan etiquetas ni se marcan tareas automáticamente.')
    return False


def followup(api, pr, result):
    """Preservar la historia de una fusión o cierre no reversible, sin duplicar incidencias."""
    n = number(pr['number'])
    marker = f'<!-- netlab360-cierre-pr:{n} -->'
    for item in api.pages('/issues', state='all', labels='tipo:automatización'):
        if 'pull_request' not in item and marker in (item.get('body') or ''):
            return number(item['number'])
    # Heredamos fase, hito y responsable solo cuando satisfacen el contrato de una issue.
    phases = sorted({label['name'] for label in pr.get('labels', [])
                     if re.fullmatch(r'fase:[0-9]{2}', label['name'])})
    prefix = '[S' + phases[0][-2:] + ']' if len(phases) == 1 else '[CI]'
    payload = {
        'title': f'{prefix} Conciliamos el cierre no acreditado del PR #{n}',
        'body': marker + f'\n\nEl PR #{n} se cerró sin superar la guarda documental. ' + message(result) +
                '\n\n- [ ] Conciliar los criterios originales con sus evidencias y corregir el cierre.\n'
                '- [ ] Registrar el resultado y las acciones correctivas sin reescribir la historia.\n',
        'labels': ['tipo:automatización', *phases],
        'type': 'Task',
        'assignees': [u['login'] for u in pr.get('assignees', [])],
    }
    if pr.get('milestone'):
        payload['milestone'] = number(pr['milestone']['number'])
    # La representación de lectura permite validar el payload con el contrato existente.
    item = dict(payload, labels=[{'name': label} for label in payload['labels']],
                assignees=[{'login': login} for login in payload['assignees']],
                milestone=pr.get('milestone'), type={'name': 'Task'})
    errors = structure(item, pr=False)
    if len(phases) != 1 or errors:
        # No inventamos una fase ni creamos registros que la propia guarda rechazaría.
        manual = f'<!-- netlab360-cierre-manual:{n} -->'
        if not any(manual in (row.get('body') or '') for row in api.pages(f'/issues/{n}/comments')):
            comment(api, n, manual + '\n\nControl de cierre: detectamos una fusión o cierre no acreditado. ' +
                    message(result) + ' Falta conciliar los metadatos del seguimiento; debemos abrirlo manualmente sin inventar fase, hito ni responsable.')
        return None
    created = api.request('/issues', 'POST', payload)
    tracking = number(created['number'])
    comment(api, n, f'Control de cierre: seguimiento abierto en #{tracking}. No se revierte ni se modifica código automáticamente.')
    return tracking


def closed_issue(api, n):
    """Reabrir solo el registro actual que permanece cerrado y no cumple la guarda."""
    n = number(n)
    item = api.request(f'/issues/{n}')
    if 'pull_request' in item or item['state'] != 'closed':
        return True
    result = checklist(item.get('body'))
    if result.complete and not structure(item, pr=False):
        return True
    item = api.request(f'/issues/{n}', 'PATCH', {'state': 'open', 'state_reason': 'reopened'})
    if item['state'] != 'open':
        raise ValueError('REOPEN_NOT_CONFIRMED')
    comment(api, n, 'Control de cierre: issue reabierta. ' + message(result) +
            ' Complete los criterios o documente su traslado/cancelación de forma explícita; no marque pruebas sin evidencia.')
    return False


# Reabrimos cierres incompletos cuando es posible; si ya hubo fusión o no puede reabrirse, registramos seguimiento.
def closed_pr(api, pr):
    n = number(pr['number'])
    result = checklist(pr.get('body'))
    if result.complete and not structure(pr, pr=True):
        return True
    if not pr['merged']:
        try:
            reopened = api.request(f'/pulls/{n}', 'PATCH', {'state': 'open'})
        except ApiError as error:
            if error.code not in (403, 404, 409, 422):
                raise
        else:
            if reopened['state'] != 'open':
                raise ValueError('REOPEN_NOT_CONFIRMED')
            comment(api, n, 'Control de cierre: PR reabierto. ' + message(result))
            # El token de Actions puede no generar otro evento de reapertura.
            gate_pr(api, n)
            return False
    followup(api, pr, result)
    return False


def gate_pr(api, n):
    """Consultar el estado vivo y publicar una comprobación del head, no del commit base."""
    n = number(n)
    pr = api.request(f'/pulls/{n}')
    if pr['state'] != 'open':
        return closed_pr(api, pr)
    head = pr['head']['sha']
    status(api, head, 'pending', 'Conciliando los criterios de cierre')
    # Un estado de commit es compartido por PR con el mismo head. No aceptar esa ambigüedad.
    others = [p for p in api.pages('/pulls', state='open') if p['head']['sha'] == head]
    current = api.request(f'/pulls/{n}')
    if current['state'] != 'open':
        status(api, head, 'failure', 'El PR cambió de estado durante la revisión')
        return closed_pr(api, current)
    if current['head']['sha'] != head:
        status(api, head, 'failure', 'La revisión cambió; se exige una nueva comprobación')
        return False
    result = checklist(current.get('body'))
    structured = report_structure(api, current, pr=True)
    ok = result.complete and structured and not current['draft'] and len(others) == 1 and others[0]['number'] == n
    description = ('Lista de cierre completa' if ok else 'Criterios o metadatos pendientes, borrador o head compartido')
    status(api, head, 'success' if ok else 'failure', description)
    print(f'PR={n} TOTAL={result.total} PENDIENTES={result.pending} GUARDA={"OK" if ok else "BLOQUEADO"}')
    return ok


def run(api, event_name, event):
    if event_name == 'issues':
        n = number(event['issue']['number'])
        item = api.request(f'/issues/{n}')
        return closed_issue(api, n) if item['state'] == 'closed' else report_structure(api, item, pr=False)
    if event_name == 'pull_request_target':
        return gate_pr(api, number(event['pull_request']['number']))
    if event_name == 'workflow_dispatch':
        # El modo manual revisa PR abiertos, no reabre registros históricos en masa.
        results = [gate_pr(api, number(pr['number'])) for pr in api.pages('/pulls', state='open')]
        return all(results)
    raise ValueError('UNSUPPORTED_EVENT')


def main():
    api = Api(os.environ['GITHUB_REPOSITORY'], os.environ['GITHUB_TOKEN'])
    with open(os.environ['GITHUB_EVENT_PATH'], encoding='utf-8') as stream:
        event = json.load(stream)
    return 0 if run(api, os.environ['GITHUB_EVENT_NAME'], event) else 1


if __name__ == '__main__':
    raise SystemExit(main())
