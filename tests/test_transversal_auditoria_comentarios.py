"""Comprobamos el auditor editorial con fuentes sintéticas, sin modificar el repositorio."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/validacion'))
import auditar_comentarios as audit


class AuditorComentariosTests(unittest.TestCase):
    # Distinguimos los formatos propios y las excepciones que conservamos por integridad.
    def test_inventory(self):
        for path in ('a.py','a.js','a.java','a.css','a.html','a.yml','a.timer','a.j2','.editorconfig'):
            self.assertTrue(audit.is_source(path),path)
        for path in ('data.json','LICENSE','evidencias/registros/a.py','vendor/a.js','a.min.js'):
            self.assertFalse(audit.is_source(path),path)

    # No atribuimos cobertura a una cadena de texto que imita un comentario.
    def test_python_tokens(self):
        notes,blocks=audit.python_blocks('"""Propósito."""\nvalue="# no es comentario"\n# Control real\ndef f():\n    return value\n')
        self.assertEqual(notes,[1,3]);self.assertTrue(blocks[0]['attached'])

    def test_uncovered_long_function(self):
        code='"""Propósito."""\n\n\n\n\ndef f():\n'+''.join(f'    x{i}={i}\n' for i in range(20))
        self.assertTrue(audit.inspect('a.py',code)['blocks'][0]['review'])

    def test_small_format_exception(self):
        self.assertEqual(audit.inspect('a.py','')['status'],'TRIVIAL_REVISAR_FORMATO')

    # La configuración FRR y los estilos utilizan delimitadores distintos.
    def test_frr_comment(self):
        self.assertEqual(audit.other_blocks('a.conf','! Explicamos la interfaz\ninterface eth0\n')[0],[1])

    def test_js_css_html(self):
        for path,code in [('a.js','// Control\nfunction f(){}'),('a.css','/* Tema */\n:root {}'),('a.html','<!-- Panel -->\n<section></section>')]:
            self.assertEqual(audit.inspect(path,code)['comments'],1,path)


if __name__=='__main__':unittest.main()
