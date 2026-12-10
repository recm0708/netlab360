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


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--changed-from',help='Limitar a archivos añadidos o modificados respecto de una revisión')
    args=parser.parse_args();out=args.output.expanduser().resolve()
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


if __name__=='__main__':main()
