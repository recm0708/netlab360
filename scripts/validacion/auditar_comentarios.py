#!/usr/bin/env python3
"""Inventariamos documentación de bloques de código sin alterar fuentes ni servicios."""
from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import tokenize
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXT = frozenset({'.py', '.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.java', '.css', '.scss',
                 '.html', '.htm', '.xml', '.svg', '.sh', '.bash', '.ps1', '.yaml', '.yml',
                 '.tf', '.tfvars', '.service', '.socket', '.timer', '.ini', '.conf', '.cfg',
                 '.j2', '.sudoers', '.toml', '.c', '.h', '.cpp', '.go', '.rs', '.properties', '.mk'})
NAMES = frozenset({'.editorconfig', '.gitattributes', '.gitignore', 'Makefile', 'Dockerfile', 'netlab360-observer'})
SECRET = re.compile(r'-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9_]{25,}|github_pat_[A-Za-z0-9_]{30,}|sk-(?:proj-)?[A-Za-z0-9_-]{24,})\b')
NONCOMMENT = re.compile(r'^(?:!|#|//|/\*|\*|<!--|;|\{#)\s*(?:-+|=+|\*+|!+)?\s*$')


def is_source(path):
    """Excluimos recursos generados, evidencias, datos y código de terceros."""
    p = Path(path)
    return (not path.startswith('evidencias/') and not any(x in p.parts for x in ('vendor','node_modules','third_party','__pycache__'))
            and not p.name.endswith(('.min.js','.min.css')) and (p.suffix.lower() in EXT or p.name in NAMES))


def python_blocks(text):
    """Localizamos comentarios reales y docstrings; no confundimos cadenas con comentarios."""
    tree = ast.parse(text)
    notes = {t.start[0] for t in tokenize.generate_tokens(io.StringIO(text).readline)
             if t.type == tokenize.COMMENT and not t.string.startswith(('#!', '# coding', '# -*-')) and not NONCOMMENT.fullmatch(t.string)}
    for n in ast.walk(tree):
        if isinstance(n,(ast.Module,ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef)) and ast.get_docstring(n):
            notes.add(n.body[0].lineno)
    blocks = []
    for n in sorted((n for n in ast.walk(tree) if isinstance(n,(ast.ClassDef,ast.FunctionDef,ast.AsyncFunctionDef))), key=lambda n:n.lineno):
        # Una función pequeña y autoexplicativa puede compartir el comentario de su familia.
        # Los bloques extensos sin señal local se revisan aunque el módulo tenga encabezado.
        start=n.lineno;end=n.end_lineno or start
        first=min([start,*[d.lineno for d in n.decorator_list]])
        attached=bool(ast.get_docstring(n)) or any(first-3<=i<first for i in notes)
        internal=sum(start<=i<=end for i in notes)
        blocks.append({'name':n.name,'kind':type(n).__name__,'start':start,'end':end,
                       'attached':attached,'internal':internal,'review':end-start>=15 and not (attached or internal)})
    return sorted(notes),blocks


def other_blocks(path,text):
    """Extraemos señales léxicas por lenguaje; no sustituimos un analizador sintáctico."""
    suffix=Path(path).suffix.lower();lines=text.splitlines();notes=[];blocks=[]
    for i,line in enumerate(lines,1):
        s=line.strip()
        if not s or s.startswith('#!') or NONCOMMENT.fullmatch(s):continue
        if suffix in {'.html','.htm','.xml','.svg'}:
            comment=s.startswith(('<!--','//','/*','*'))
            candidate=bool(re.match(r'<(?:main|section|article|aside|header|nav|form|script|style)\b',s,re.I)) or bool(re.match(r'(?:async\s+)?function\s+\w+',s))
        elif suffix in {'.js','.mjs','.cjs','.ts','.tsx','.jsx','.java','.css','.scss','.c','.h','.cpp','.go','.rs'}:
            comment=s.startswith(('//','/*','*'))
            candidate=bool(re.match(r'(?:export\s+)?(?:(?:async\s+)?function\s+|class\s+|@media\b|:root\b)',s))
        else:
            comment=s.startswith(('#',';','!','{#','//','/*'))
            candidate=bool(re.match(r'\[[^]]+\]$|(?:function\s+)?[\w-]+\s*\(\)\s*\{|(?:interface|router ospf|resource|module|provider|data)\s+',s))
        if comment:notes.append(i)
        elif candidate:blocks.append({'start':i,'name':s[:160],'kind':'lexical','review':not any(i-12<=j<i for j in notes)})
    return notes,blocks


def inspect(path,text):
    """Distinguimos archivos triviales y señales insuficientes de cobertura."""
    notes,blocks=python_blocks(text) if path.endswith('.py') else other_blocks(path,text)
    total=len(text.splitlines());count=sum(b['review'] for b in blocks)
    return {'path':path,'lines':total,'comments':len(notes),'blocks':blocks,'review_blocks':count,
            'status':'TRIVIAL_REVISAR_FORMATO' if total<=4 else 'SIN_COMENTARIOS' if not notes else 'REVISAR_BLOQUES' if count or (total>=80 and len(notes)<=1) else 'COBERTURA_ESTRUCTURAL'}


def audit(root, paths):
    """Leemos solo rutas versionadas y conservamos los diagnósticos por archivo."""
    rows=[];sources={};omitted=[]
    for path in sorted(set(paths)):
        if not is_source(path):continue
        f=root/path
        if not f.is_file() or f.is_symlink():raise ValueError('SOURCE_PATH:'+path)
        text=f.read_text(encoding='utf-8')
        if SECRET.search(text):omitted.append(path)
        else:sources[path]=text
        rows.append(inspect(path,text))
    return rows,sources,omitted


# Contrastamos señales estructurales sin convertir una heurística en aceptación semántica.
POLICY_EXT = EXT | frozenset({'.ps', '.psm1', '.psd1', '.zsh', '.sql', '.hcl', '.vbs', '.bat', '.cmd', '.rb', '.php', '.lua', '.kt', '.kts', '.cs', '.vue', '.svelte'})
PLACEHOLDER = re.compile(r'^(?:todo|fixme|comentario|comment|pendiente|descripción|spdx-license-identifier|copyright|coding)(?:\b|:)', re.I)


def policy_kind(path):
    """Separamos fuentes propias, documentos y excepciones por consumidor e integridad."""
    p = Path(path)
    if p.parts and p.parts[0] == 'evidencias' or any(x in p.parts for x in ('vendor', 'node_modules', 'third_party', '__pycache__')) or p.name.endswith(('.min.js', '.min.css')):
        return 'EXCLUIDO_INTEGRIDAD'
    if p.suffix.lower() == '.md' or (p.suffix.lower() == '.txt' and not p.name.startswith('requirements')):
        return 'DOCUMENTO'
    if is_source(path) or p.suffix.lower() in POLICY_EXT:
        return 'FUENTE'
    return 'EXCLUIDO_FORMATO'


def meaningful(text):
    """Descartamos separadores, licencias y marcadores sin explicación técnica."""
    value = text.strip().lstrip('#!;/*-<>{} ').strip()
    return bool(len(re.findall(r'\w+', value)) >= 2 and not PLACEHOLDER.match(value))


def inline_script_lines(text):
    """Identificamos comentarios JavaScript dentro de scripts HTML reales."""
    from html.parser import HTMLParser

    class InlineScripts(HTMLParser):
        """Conservamos los límites del script y su tipo declarado."""

        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.in_script = False
            self.javascript = False
            self.script_lines = set()
            self.notes = set()

        def handle_starttag(self, tag, attrs):
            if tag != 'script':
                return
            values = dict(attrs)
            self.in_script = True
            kind = (values.get('type') or '').strip().lower()
            self.javascript = (
                'src' not in values
                and kind in (
                    '', 'module', 'text/javascript',
                    'application/javascript',
                    'text/ecmascript', 'application/ecmascript'
                )
            )

        def handle_endtag(self, tag):
            if tag == 'script':
                self.in_script = False
                self.javascript = False

        def handle_data(self, data):
            if not self.in_script:
                return
            start = self.getpos()[0]
            # Solo reconocemos señales léxicas al inicio de cada línea.
            for number, line in enumerate(data.splitlines(), start):
                self.script_lines.add(number)
                value = line.lstrip()
                if self.javascript and value.startswith(('//', '/*')) and meaningful(value):
                    self.notes.add(number)

    parser = InlineScripts()
    parser.feed(text)
    parser.close()
    return parser.script_lines, parser.notes

def lexical_notes(path, text):
    """Reconocemos señales de comentario por sintaxis; no interpretamos cadenas como prueba semántica."""
    suffix = Path(path).suffix.lower()
    if suffix in {'.html', '.htm'}:
        # Distinguimos el marcado HTML de los scripts JavaScript incrustados.
        script_lines, js_notes = inline_script_lines(text)
        html_notes = {
            i for i, line in enumerate(text.splitlines(), 1)
            if i not in script_lines
            and line.lstrip().startswith('<!--')
            and meaningful(line.lstrip().removeprefix('<!--'))
        }
        return sorted(html_notes | js_notes)
    if suffix in {'.xml', '.svg', '.vue', '.svelte'}:
        prefixes = ('<!--',)
    elif suffix in {'.css', '.scss'}:
        prefixes = ('/*',) if suffix == '.css' else ('/*', '//')
    elif suffix in {'.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.java', '.c', '.h', '.cpp', '.go', '.rs', '.kt', '.kts', '.cs', '.php'}:
        prefixes = ('//', '/*')
    elif suffix in {'.ps', '.ps1', '.psm1', '.psd1'}:
        prefixes = ('#', '<#')
    elif suffix in {'.sql', '.lua'}:
        prefixes = ('--', '/*')
    elif suffix in {'.bat', '.cmd'}:
        prefixes = ('rem ', '::')
    else:
        prefixes = ('#', ';', '!', '{#', '//', '/*')
    return [i for i, line in enumerate(text.splitlines(), 1)
            if line.lstrip().lower().startswith(prefixes) and not line.lstrip().startswith(('#!', '# coding', '# -*-')) and meaningful(line.lstrip().removeprefix('<!--'))]


def policy_python(text):
    """Contrastamos docstrings y comentarios reales, con identidad AST para bloques heredados."""
    import hashlib
    tree = ast.parse(text)
    notes = {t.start[0] for t in tokenize.generate_tokens(io.StringIO(text).readline)
             if t.type == tokenize.COMMENT and not t.string.startswith(('#!', '# coding', '# -*-')) and meaningful(t.string)}
    definitions = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    controls = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.With, ast.AsyncWith, ast.Match)
    missing, review = [], []
    # Separamos definiciones y controles: la cobertura de una función no acredita automáticamente sus ramas extensas.
    for node in ast.walk(tree):
        if not isinstance(node, definitions + controls):
            continue
        start, end = node.lineno, node.end_lineno or node.lineno
        first = min([start, *[d.lineno for d in getattr(node, 'decorator_list', [])]])
        # Los bloques breves comparten el contexto del grupo; las ramas largas requieren revisión propia.
        if end - start < 14:
            continue
        doc = ast.get_docstring(node) if isinstance(node, definitions) else None
        attached = bool(doc and meaningful(doc)) or any(first - 3 <= i < first for i in notes)
        local = any(start <= i <= min(end, start + 4) for i in notes)
        name = getattr(node, 'name', type(node).__name__)
        if isinstance(node, definitions):
            # Un comentario exclusivo de una función anidada no documenta la función contenedora.
            descendants = [x for x in ast.walk(node) if x is not node and isinstance(x, definitions)]
            internal = any(start <= i <= end and not any(d.lineno <= i <= (d.end_lineno or d.lineno) for d in descendants) for i in notes)
            if not (attached or internal):
                identity = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()
                missing.append({'name': name, 'line': start, 'identity': identity})
            elif not (attached or local):
                review.append({'name': name, 'line': start, 'reason': 'EXPLICACION_DE_ENTRADA'})
        elif not (attached or local):
            review.append({'name': name, 'line': start, 'reason': 'BLOQUE_DE_CONTROL'})
    purpose = bool(meaningful(ast.get_docstring(tree) or '') or any(i <= 40 for i in notes))
    return purpose, missing, review


def policy_inspect(path, text):
    """Producimos hallazgos sin incluir código, comentarios textuales ni valores de configuración."""
    kind = policy_kind(path)
    row = {'path': path, 'kind': kind, 'purpose': None, 'missing': [], 'review': [], 'error': None}
    if kind == 'DOCUMENTO':
        row['purpose'] = bool(text.strip())
        return row
    if kind != 'FUENTE':
        return row
    if not text.strip():
        row['purpose'] = True
        row['review'].append({'line': 1, 'reason': 'ARCHIVO_VACIO_REVISAR_CONTRATO'})
        return row
    try:
        if path.lower().endswith('.py'):
            row['purpose'], row['missing'], row['review'] = policy_python(text)
        else:
            # Las expresiones léxicas de otros formatos son candidatas de revisión, no un parser completo.
            notes = lexical_notes(path, text)
            row['purpose'] = any(i <= 40 for i in notes)
            _, blocks = other_blocks(path, text)
            row['review'] = [{'line': b['start'], 'reason': 'BLOQUE_LEXICO'} for b in blocks if not any(b['start'] - 12 <= i <= b['start'] for i in notes)]
    except (SyntaxError, tokenize.TokenError, UnicodeError, ValueError) as error:
        row['error'] = type(error).__name__
    return row


def policy_paths(root, args):
    """Leemos nombres delimitados por NUL, sin interpolarlos en un shell."""
    return [x for x in subprocess.check_output(['git', *args], cwd=root).decode().split('\0') if x]


def policy_read(root, path):
    """No seguimos enlaces ni inspeccionamos recursos ajenos a los archivos versionados."""
    p = root / path
    if p.is_symlink() or not p.is_file() or root not in p.resolve().parents:
        raise ValueError('RUTA_NO_REGULAR')
    return p.read_text(encoding='utf-8')


def policy_inventory(root):
    """Inventariamos todo el árbol, incluidas excepciones y candidatos heredados."""
    rows = []
    for path in sorted(set(policy_paths(root, ['ls-files', '-z']))):
        kind = policy_kind(path)
        if kind not in ('FUENTE', 'DOCUMENTO'):
            rows.append(policy_inspect(path, ''))
            continue
        try:
            rows.append(policy_inspect(path, policy_read(root, path)))
        except (OSError, UnicodeError, ValueError) as error:
            rows.append({'path': path, 'kind': kind, 'purpose': None, 'missing': [], 'review': [], 'error': type(error).__name__})
    return rows


def policy_compare(root, base):
    """Bloqueamos carencias introducidas, sin exigir que una modificación menor arregle deuda histórica ajena."""
    # Resolvemos la base como commit y verificamos su relación con el árbol de trabajo.
    revision = subprocess.check_output(['git', 'rev-parse', '--verify', base + '^{commit}'], cwd=root, text=True).strip()
    subprocess.run(['git', 'merge-base', '--is-ancestor', revision, 'HEAD'], cwd=root, check=True)
    paths = policy_paths(root, ['diff', '--name-only', '--no-renames', '--diff-filter=ACM', '-z', revision, '--'])
    old_paths = set(policy_paths(root, ['ls-tree', '-r', '--name-only', '-z', revision]))
    rows, failures = [], []
    # Contrastamos cada fuente modificada con su versión base; solo bloqueamos carencias nuevas o sin equivalencia AST.
    for path in sorted(set(paths)):
        if policy_kind(path) != 'FUENTE':
            continue
        current = policy_inspect(path, policy_read(root, path))
        rows.append(current)
        if current['error'] or not current['purpose']:
            failures.append({'path': path, 'reason': current['error'] or 'PROPOSITO_AUSENTE'})
        previous = []
        if path in old_paths:
            original = subprocess.check_output(['git', 'show', revision + ':' + path], cwd=root).decode()
            previous = policy_inspect(path, original)['missing']
        # La identidad AST conserva las carencias heredadas sin aprobar bloques nuevos o modificados.
        available = Counter(x['identity'] for x in previous)
        for block in current['missing']:
            if available[block['identity']]:
                available[block['identity']] -= 1
            else:
                failures.append({'path': path, 'line': block['line'], 'name': block['name'], 'reason': 'BLOQUE_PYTHON_SIN_EXPLICACION'})
    return rows, failures


def policy_summary(rows):
    """Resumimos inventario y revisión pendiente sin atribuir calidad semántica a coincidencias."""
    return {'files': len(rows), 'kinds': dict(Counter(r['kind'] for r in rows)),
            'missing_purpose': sum(r['purpose'] is False for r in rows), 'missing_python_blocks': sum(len(r['missing']) for r in rows),
            'review_blocks': sum(len(r['review']) for r in rows), 'read_errors': sum(bool(r['error']) for r in rows), 'semantic_acceptance': False}


def policy_run(args):
    """Aplicamos el inventario privado o la comprobación comparativa de CI, sin generar archivos en Git."""
    import os
    root = args.policy_root.resolve() if args.policy_root else ROOT
    if args.policy_base and args.policy_report:
        raise ValueError('MODOS_INCOMPATIBLES')
    if args.policy_base:
        rows, failures = policy_compare(root, args.policy_base)
    else:
        rows, failures = policy_inventory(root), []
    result = {'summary': policy_summary(rows), 'failures': failures, 'files': rows}
    print(json.dumps(result['summary'], ensure_ascii=False))
    for failure in failures:
        print(json.dumps(failure, ensure_ascii=False))
    if args.output:
        out = args.output.expanduser().resolve()
        if out == root or root in out.parents:
            raise ValueError('Guardar informe fuera del repositorio')
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(result, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
    return 1 if failures else 0


def main():
    """Conservamos el informe histórico y añadimos el inventario y la guarda comparativa."""
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--policy-report',action='store_true',help='Inventario completo de la política de comentarios')
    parser.add_argument('--policy-base',help='Exigir cobertura de las fuentes cambiadas respecto de la base Git')
    parser.add_argument('--policy-root',type=Path,help='Worktree versionado para inventario de solo lectura')
    parser.add_argument('--changed-from',help='Limitar a archivos añadidos o modificados respecto de una revisión')
    args=parser.parse_args()
    if args.policy_report or args.policy_base:
        return policy_run(args)
    if args.output is None or args.policy_root is not None:
        parser.error('El informe histórico requiere --output y no admite --policy-root')
    out=args.output.expanduser().resolve()
    if ROOT==out or ROOT in out.parents:parser.error('Guardar el informe fuera del repositorio')
    command=['git','ls-files','-z'] if args.changed_from is None else ['git','diff','--name-only','--diff-filter=ACM','-z',args.changed_from,'--']
    paths=[x for x in subprocess.check_output(command,cwd=ROOT).decode().split('\0') if x]
    rows,sources,omitted=audit(ROOT,paths)
    summary={'files':len(rows),'states':dict(Counter(x['status'] for x in rows)),'review_blocks':sum(x['review_blocks'] for x in rows),'omitted_sources':omitted,'semantic_acceptance':False}
    # El paquete privado facilita revisar comentarios con el código completo, no fragmentos aislados.
    with zipfile.ZipFile(out,'x',compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr('cobertura.json',json.dumps({'summary':summary,'files':rows},ensure_ascii=False,indent=2))
        for path,text in sources.items():z.writestr('fuentes/'+path,text)
    print(json.dumps(summary,ensure_ascii=False));print('INFORME_COMENTARIOS='+str(out))
    print('COBERTURA_ESTRUCTURAL=OK; REVISION_SEMANTICA=INDEPENDIENTE')


if __name__=='__main__':
    raise SystemExit(main())
