"""Pruebas de la guarda sin conexión a GitHub ni cambios sobre registros reales."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('control_cierre_test', ROOT / 'scripts/validacion/control_cierre.py')
C = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = C
spec.loader.exec_module(C)


class FakeApi:
    """Modelar cambios mínimos y registrar llamadas para verificar efectos."""
    def __init__(self, body='- [ ] validar', state='open', merged=False, draft=False):
        meta = {'title': '[S08] Prueba', 'labels': [{'name': 'tipo:pruebas'}, {'name': 'fase:08'}],
                'assignees': [{'login': 'test'}], 'milestone': {'number': 8}}
        self.pr = dict(meta, number=7, body=body, state=state, merged=merged,
                       draft=draft, head={'sha': 'a' * 40})
        self.issue = dict(meta, number=8, body=body, state=state, type={'name': 'Task'})
        self.calls = []
        self.followups = []
        self.comments = []
        self.duplicate = False
        self.deny_reopen = False

    def pages(self, path, **query):
        if path == '/pulls':
            if self.pr['state'] == 'open':
                yield dict(self.pr)
                if self.duplicate:
                    yield dict(self.pr, number=9)
        elif path.endswith('/comments'):
            yield from self.comments
        else:
            yield from self.followups

    def request(self, path, method='GET', payload=None):
        """Simulamos respuestas y mutaciones autorizadas sin conectar con GitHub."""
        self.calls.append((path, method, payload))
        if path == '/pulls/7':
            if method == 'PATCH':
                if self.deny_reopen:
                    raise C.ApiError(422)
                self.pr.update(payload)
            return dict(self.pr)
        if path == '/issues/8':
            if method == 'PATCH':
                self.issue.update(payload)
            return dict(self.issue)
        if path == '/issues' and method == 'POST':
            row = dict(payload, number=99)
            self.followups.append(row)
            return row
        if path.endswith('/comments'):
            if method == 'POST':
                self.comments.append(dict(payload))
            return {}
        if path.startswith('/statuses/'):
            return {}
        raise AssertionError(path)

    def states(self):
        return [p['state'] for path, method, p in self.calls if path.startswith('/statuses/')]


class ChecklistTests(unittest.TestCase):
    """Comprobamos tareas reales y distinguimos ejemplos, citas y texto no confiable."""
    def test_checked_and_nested(self):
        self.assertEqual(C.checklist('- [x] uno\n  * [X] dos\n  1. [ ] tres'), C.Checklist(3, 1))
        self.assertTrue(C.checklist('- [x] comprobado').complete)

    def test_empty_and_missing(self):
        for body in (None, '', 'sin criterios', '- [x] ', '- [ ] '):
            self.assertFalse(C.checklist(body).complete)

    def test_examples_and_comments(self):
        body = '- [x] real\n<!--\n- [ ] ejemplo\n-->\n```md\n- [ ] ejemplo\n```\n> - [ ] cita\n~~~\n- [ ] ejemplo\n~~~'
        self.assertEqual(C.checklist(body), C.Checklist(1, 0))
        self.assertFalse(C.checklist('- [x] real\n```\n- [ ] oculto').complete)
        self.assertFalse(C.checklist('- [x] real\n<!-- sin fin').complete)

    def test_untrusted_text_is_data(self):
        self.assertTrue(C.checklist('- [x] $(command) `shell` <tag> ${SECRET}').complete)


class EventTests(unittest.TestCase):
    """Contrastamos estados, metadatos, reaperturas e idempotencia con una API sintética."""
    def test_pr_status(self):
        a = FakeApi()
        self.assertFalse(C.gate_pr(a, 7)); self.assertEqual(a.states(), ['pending', 'failure'])
        a = FakeApi(body='- [x] listo')
        self.assertTrue(C.gate_pr(a, 7)); self.assertEqual(a.states(), ['pending', 'success'])
        a.pr['draft'] = True
        self.assertFalse(C.gate_pr(a, 7)); self.assertEqual(a.states()[-1], 'failure')

    def test_missing_metadata_blocks_complete_pr(self):
        a = FakeApi(body='- [x] listo')
        a.pr['labels'] = [{'name': 'fase:08'}]
        self.assertFalse(C.gate_pr(a, 7)); self.assertEqual(a.states()[-1], 'failure')
        self.assertTrue(any(p.endswith('/comments') for p, _, _ in a.calls))

    def test_open_issue_requires_structure_not_completion(self):
        a = FakeApi(body='- [ ] validar')
        self.assertTrue(C.run(a, 'issues', {'issue': {'number': 8}}))
        a.issue['type'] = None
        self.assertFalse(C.run(a, 'issues', {'issue': {'number': 8}}))
        self.assertEqual(a.issue['state'], 'open')
        self.assertFalse(any(m == 'PATCH' for _, m, _ in a.calls))

    def test_missing_checklist_and_metadata(self):
        a = FakeApi(body='sin tareas', state='closed')
        self.assertFalse(C.closed_issue(a, 8)); self.assertEqual(a.issue['state'], 'open')
        a = FakeApi(body='- [x] listo', state='closed')
        a.issue['assignees'] = []
        self.assertFalse(C.closed_issue(a, 8)); self.assertEqual(a.issue['state'], 'open')

    def test_topic_phase_and_transversal(self):
        a = FakeApi(body='- [x] listo')
        a.pr['labels'] = [{'name': 'tipo:inventado'}]
        self.assertGreaterEqual(len(C.metadata(a.pr, pr=True)), 2)
        a.pr['title'] = '[CI] Prueba'; a.pr['labels'] = [{'name': 'tipo:automatización'}]
        a.pr['milestone'] = None
        self.assertEqual(C.metadata(a.pr, pr=True), [])

    def test_shared_head(self):
        a = FakeApi(body='- [x] listo'); a.duplicate = True
        self.assertFalse(C.gate_pr(a, 7)); self.assertEqual(a.states()[-1], 'failure')

    def test_issue_reopen_once(self):
        a = FakeApi(state='closed')
        self.assertFalse(C.closed_issue(a, 8)); self.assertEqual(a.issue['state'], 'open')
        self.assertTrue(C.closed_issue(a, 8))
        self.assertEqual(sum(m == 'PATCH' for _, m, _ in a.calls), 1)
        a = FakeApi(body='- [x] listo', state='closed')
        self.assertTrue(C.closed_issue(a, 8)); self.assertEqual(a.issue['state'], 'closed')

    def test_closed_pr_reopen(self):
        a = FakeApi(state='closed')
        self.assertFalse(C.gate_pr(a, 7)); self.assertEqual(a.pr['state'], 'open')
        self.assertEqual(a.states(), ['pending', 'failure'])
        self.assertEqual(a.followups, [])

    def test_merge_followup_idempotent(self):
        a = FakeApi(state='closed', merged=True)
        self.assertFalse(C.gate_pr(a, 7)); self.assertFalse(C.gate_pr(a, 7))
        self.assertEqual(len(a.followups), 1)
        self.assertFalse(any(m == 'PATCH' for _, m, _ in a.calls))

    def test_transversal_followup_does_not_invent_metadata(self):
        # Un PR transversal sin fase ni hito requiere seguimiento manual y aviso único.
        a = FakeApi(state='closed', merged=True)
        a.pr.update(title='[CI] Prueba', labels=[{'name': 'tipo:automatización'}], milestone=None)
        self.assertFalse(C.gate_pr(a, 7)); self.assertFalse(C.gate_pr(a, 7))
        self.assertEqual(a.followups, [])
        self.assertEqual(len(a.comments), 1)
        self.assertIn('netlab360-cierre-manual:7', a.comments[0]['body'])

    def test_followup_requires_responsible(self):
        # Conservamos el aviso sin crear una issue carente de responsable.
        a = FakeApi(state='closed', merged=True)
        a.pr['assignees'] = []
        self.assertFalse(C.gate_pr(a, 7))
        self.assertEqual(a.followups, [])
        self.assertEqual(len(a.comments), 1)

    def test_reopen_denied(self):
        a = FakeApi(state='closed'); a.deny_reopen = True
        self.assertFalse(C.gate_pr(a, 7)); self.assertEqual(len(a.followups), 1)

    def test_manual_open_only(self):
        a = FakeApi(state='closed', merged=True)
        self.assertTrue(C.run(a, 'workflow_dispatch', {})); self.assertFalse(a.calls)
        a = FakeApi(body='- [x] listo')
        self.assertTrue(C.run(a, 'workflow_dispatch', {}))


if __name__ == '__main__':
    unittest.main()
