"""Comprobamos ayudas de entrada propias y límites de la navegación entre cuentas."""
from html.parser import HTMLParser
from pathlib import Path
import unittest

UI=Path(__file__).resolve().parents[1]/'servicios/consola-s08/ui'

class Inputs(HTMLParser):
    def __init__(self):
        super().__init__(); self.inputs=[]

    def handle_starttag(self, tag, attrs):
        if tag in ('input','textarea'):
            self.inputs.append((tag,dict(attrs)))

# Comprobamos ayudas, estabilidad y navegación sin convertir la interfaz en autorización.
class FormTests(unittest.TestCase):
    def test_textual_fields_have_help(self):
        for file in ('index.html','identity-access.html','login.html'):
            parser=Inputs(); parser.feed((UI/file).read_text())
            for tag,attrs in parser.inputs:
                if attrs.get('type','text') in ('text','password','number','email','search','tel','url') or tag=='textarea':
                    with self.subTest(file=file,field=attrs.get('name',attrs.get('id'))):
                        self.assertTrue(attrs.get('placeholder'))

    def test_rename_starts_empty(self):
        js=(UI/'static/identity-access.js').read_text()
        self.assertIn('form.elements.new_username.value="";',js)
        self.assertNotIn('form.elements.new_username.value=session.username;',js)

    def test_switch_requires_confirmed_logout(self):
        html=(UI/'index.html').read_text(); js=(UI/'static/app.js').read_text()
        self.assertEqual(html.count('id="console-switch-user"'),1)
        self.assertIn('consoleSwitch.hidden = !identityV4 || session === null',js)
        self.assertIn('if(window.confirm(',js)
        close=js.split('async function closeSession(switchAccount=false)',1)[1].split('// El cierre voluntario',1)[0]
        self.assertLess(close.index('logged_out === true'),close.index('location.replace("/login?switch=1")'))

    def test_read_only_poll_does_not_disable_job_selectors(self):
        js=(UI/'static/jobs.js').read_text()
        self.assertIn('const fieldDisabled=!permitted()||!configured||occupied',js)
        self.assertIn('JSON.stringify(Array.from(field.options',js)
        self.assertIn('start.disabled = !enabled || occupied || !selection()',js)

    def test_login_compact_and_without_redundant_notice(self):
        """Conservamos estados de seguridad y limitamos el ancho al panel de acceso inicial."""
        identity=(UI/'static/identity-access.js').read_text()
        css=(UI/'static/identity-access.css').read_text()
        legacy=(UI/'login.html').read_text()
        self.assertIn('show("login"); notice("");',identity)
        self.assertNotIn('Ingrese su cuenta local.',identity)
        self.assertIn('element.hidden = !message;',identity)
        self.assertIn('> :is(#login-panel,#notice) { max-width:400px;',css)
        self.assertIn('padding-block-end:calc(clamp(1.5rem,5vw,5rem) + 1.5rem)',css)
        self.assertNotIn('Ingrese su cuenta local.',legacy)
        self.assertNotIn('Ingrese sus credenciales para acceder a la consola.',legacy)
        self.assertIn('id="auth-notice" role="status" aria-live="polite"></p>',legacy)

    def test_policy_messages_are_shared_and_accessible(self):
        """Preservamos restricciones nativas y vinculamos los mensajes locales al campo sin almacenar valores."""
        js=(UI/'static/ui-polish.js').read_text()
        html=(UI/'identity-access.html').read_text()
        css=(UI/'static/styles.css').read_text()
        self.assertIn('document.addEventListener("invalid"',js)
        self.assertIn('fieldPolicyMessage(field)',js)
        self.assertIn('aria-describedby',js)
        self.assertIn('clearFieldError(field)',js)
        self.assertIn('3 a 32 caracteres',js)
        self.assertIn('exactamente 6 dígitos',js)
        self.assertIn('aria-describedby="username-policy-help"',html)
        self.assertIn('.nl-field-error',css)
