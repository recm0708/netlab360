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


class PoliticaComentariosTests(unittest.TestCase):
    """Comprobamos cobertura estructural, excepciones y comparación con una base Git real."""

    @staticmethod
    def function(name='calcular', value=1, doc=''):
        # Generamos un bloque extenso para distinguirlo de los auxiliares triviales.
        return 'def '+name+'():\n'+('    '+repr(doc)+'\n' if doc else '')+''.join(f'    v{i} = {value+i}\n' for i in range(16))+'    return v15\n'

    def test_policy_formats(self):
        # Cada formato conserva su sintaxis y los datos no reciben comentarios artificiales.
        for path in ('a.ps','a.ps1','a.psm1','a.js','a.cjs','a.ts','a.css','a.html','a.yaml','a.yml','a.tf','a.sql','a.service','a.j2'):
            self.assertEqual(audit.policy_kind(path),'FUENTE',path)
        for path in ('a.json','a.jsonl','requirements-identidad.txt','LICENSE','a.png','evidencias/registros/a.txt','vendor/a.js'):
            self.assertTrue(audit.policy_kind(path).startswith('EXCLUIDO'),path)
        self.assertEqual(audit.policy_kind('manual.txt'),'DOCUMENTO')
        self.assertEqual(audit.policy_kind('README.md'),'DOCUMENTO')

    def test_policy_purpose(self):
        for path,text in [('a.ps1','# Conservamos permisos\nGet-Item .'),('a.css','/* Definimos tokens */\n:root {}'),('a.html','<!-- Panel operacional -->\n<section></section>'),('a.yml','# Definimos dependencias\na: 1'),('a.tf','// Definimos recursos\nresource "x" "y" {}')]:
            self.assertTrue(audit.policy_inspect(path,text)['purpose'],path)
        for text in ('x = "# comentario falso"','#!/usr/bin/env python3\n# TODO: añadir\nx=1','# SPDX-License-Identifier: MIT\nx=1'):
            self.assertFalse(audit.policy_inspect('a.py',text)['purpose'])
        self.assertFalse(audit.policy_inspect('a.css','// comentario invalido\n:root {}')['purpose'])

    def test_inline_script_comment_context(self):
        """Distinguimos JavaScript incrustado, marcado y bloques de datos."""
        code = (
            '<!-- Propósito del documento -->\n'
            '<script>\n'
            '// Contrastamos el contrato de consulta\n'
            'function query() {}\n'
            '</script>\n'
            '// No es un comentario HTML\n'
            '<script type="application/json">\n'
            '// No es JavaScript ejecutable\n'
            '</script>\n'
            '<script src="external.js">\n'
            '// No constituye un script local\n'
            '</script>\n'
        )
        notes = audit.lexical_notes('a.html', code)
        self.assertEqual(notes, [1, 3])

    def test_inline_script_negative_coverage(self):
        """Una función sin explicación local sigue siendo candidata."""
        code = (
            '<!-- Propósito del documento -->\n'
            '<script>\n' + '\n' * 20
            + 'function query() {}\n</script>\n'
        )
        row = audit.policy_inspect('a.html', code)
        self.assertTrue(row['review'])
        explained = code.replace(
            'function query()',
            '// Consultamos el recurso autorizado\nfunction query()'
        )
        row = audit.policy_inspect('a.html', explained)
        self.assertFalse(row['review'])

    def test_policy_blocks(self):
        source='"""Calculamos valores."""\n\n'+self.function()
        row=audit.policy_inspect('a.py',source)
        self.assertTrue(row['purpose']);self.assertEqual(len(row['missing']),1)
        self.assertFalse(audit.policy_inspect('a.py','"""Calculamos valores."""\n\n'+self.function(doc='Calculamos el resultado acumulado.'))['missing'])
        self.assertTrue(audit.policy_inspect('a.py','def roto(:')['error'])

    def test_policy_nested_comments(self):
        # La explicación de un hijo no acredita la función contenedora.
        source='"""Preparamos valores."""\n\n'+'def externa():\n    def interna():\n        # Calculamos valores locales\n        return 2\n'+''.join(f'    x{i}={i}\n' for i in range(20))+'    return interna()\n'
        self.assertEqual([x['name'] for x in audit.policy_inspect('a.py',source)['missing']],['externa'])

    def test_policy_git_comparison(self):
        # La carencia heredada no bloquea una modificación ajena; un bloque nuevo sí.
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp).resolve()
            def git(*args):
                return subprocess.check_output(['git',*args],cwd=root,stderr=subprocess.DEVNULL,text=True).strip()
            git('init','-q');git('config','user.name','Equipo');git('config','user.email','equipo@example.invalid')
            path=root/'a.py';base_text='"""Calculamos valores."""\n\n'+self.function()
            path.write_text(base_text);git('add','a.py');git('commit','-qm','base');base=git('rev-parse','HEAD')
            path.write_text(base_text+'\n# Conservamos contexto\nx=1\n')
            self.assertFalse(audit.policy_compare(root,base)[1])
            path.write_text(base_text+'\n'+self.function('nuevo'))
            self.assertEqual(audit.policy_compare(root,base)[1][0]['name'],'nuevo')
            path.write_text('"""Calculamos valores."""\n\n'+self.function(value=2))
            self.assertEqual(audit.policy_compare(root,base)[1][0]['name'],'calcular')
            path.write_text(base_text+'\n'+self.function('nuevo',doc='Calculamos otro resultado.'))
            self.assertFalse(audit.policy_compare(root,base)[1])
            (root/'nuevo.css').write_text(':root {}\n');git('add','nuevo.css')
            self.assertTrue(any(x['path']=='nuevo.css' and x['reason']=='PROPOSITO_AUSENTE' for x in audit.policy_compare(root,base)[1]))
            (root/'nuevo.css').write_text('/* Definimos tokens */\n:root {}\n')
            self.assertFalse(audit.policy_compare(root,base)[1])
            self.assertEqual(len(audit.policy_inventory(root)),2)

if __name__=='__main__':unittest.main()
