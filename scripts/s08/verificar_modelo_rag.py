"""Comprobación reproducible del despliegue protegido de Copilot RAG."""

from pathlib import Path
import hashlib,json,os,re,stat,sys
root=Path(sys.argv[1]).resolve(strict=True)
expected=sys.argv[2]
legacy=root/'manifests/registry.ollama.ai/library/qwen3/4b-instruct-2507-q4_K_M'
v2=root/'manifests-v2/ollama.com/library/qwen3/4b-instruct-2507-q4_K_M'
blobs=root/'blobs'

def req(ok,reason):
    if not ok: raise SystemExit(reason)

def log(*args): print(*args,file=sys.stderr,flush=True)

def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def parse(p):
    req(p.stat().st_size<=8*1024*1024,'MANIFIESTO_EXCESIVO')
    return json.loads(p.read_bytes())

req(re.fullmatch('[0-9a-f]{64}',expected) is not None,'DIGEST_INVALIDO')
req(blobs.is_dir() and not blobs.is_symlink(),'BLOBS_DIRECTORIO_INVALIDO')
for p in root.rglob('*'):
    if p.is_symlink():
        req(p==v2,'ENLACE_NO_AUTORIZADO='+str(p.relative_to(root)))
    else: req(p.is_dir() or p.is_file(),'ARCHIVO_ESPECIAL='+str(p.relative_to(root)))
req(legacy.is_file() and not legacy.is_symlink(),'MANIFIESTO_LEGADO_INVALIDO')
req(v2.is_symlink(),'ENLACE_V2_AUSENTE')
link=os.readlink(v2)
log('DESTINO_ENLACE_V2='+link)
req(not os.path.isabs(link),'ENLACE_ABSOLUTO_REQUIERE_REVISION')
target=v2.resolve(strict=True)
req(target.parent==blobs and re.fullmatch(r'sha256-[0-9a-f]{64}',target.name),'ENLACE_FUERA_DE_BLOBS')
req(target.is_file() and not target.is_symlink(),'DESTINO_ENLACE_INVALIDO')
# Rechazar cualquier otra etiqueta que pudiera cambiar la selección del motor.
for folder,allowed in [(root/'manifests',legacy),(root/'manifests-v2',v2)]:
    req([p for p in folder.rglob('*') if p.is_file() or p.is_symlink()]==[allowed],'ETIQUETAS_NO_AUTORIZADAS')
verified={}
for p in sorted(blobs.iterdir()):
    req(p.is_file() and not p.is_symlink() and re.fullmatch(r'sha256-[0-9a-f]{64}',p.name),'BLOB_NO_AUTORIZADO='+p.name)
    h=p.name[7:]; req(sha(p)==h,'BLOB_SHA256_INVALIDO='+h)
    verified[h]=p.stat().st_size
    log('BLOB_SHA256=OK '+h+' BYTES='+str(verified[h]))
req(target.name[7:] in verified,'DESTINO_NO_VERIFICADO')
seen=set(); leaves=set()
manifest_types={'application/vnd.docker.distribution.manifest.v2+json','application/vnd.oci.image.manifest.v1+json','application/vnd.ollama.manifest.list.v2+json','application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json'}
# Recorremos el manifiesto del modelo sin repetir identidades y exigimos el esquema esperado.
def walk(p):
    h=sha(p) if p==legacy else p.name[7:]
    if h in seen: return
    seen.add(h)
    obj=parse(p); req(type(obj) is dict and obj.get('schemaVersion')==2,'ESQUEMA_MANIFIESTO_INVALIDO')
    log('MANIFIESTO_SHA256='+h+' MEDIA_TYPE='+str(obj.get('mediaType')))
    req(obj.get('mediaType') in manifest_types,'TIPO_MANIFIESTO_DESCONOCIDO')
    if 'manifests' in obj:
        rows=obj['manifests']; req(type(rows) is list and rows,'LISTA_MANIFIESTOS_VACIA')
    else:
        leaves.add(h)
        req(type(obj.get('config')) is dict and type(obj.get('layers')) is list and obj['layers'],'CAPAS_INVALIDAS')
        rows=[obj['config'],*obj['layers']]
    for row in rows:
        d=row.get('digest',''); req(re.fullmatch(r'sha256:[0-9a-f]{64}',d),'REFERENCIA_INVALIDA')
        digest=d[7:]; req(digest in verified,'REFERENCIA_AUSENTE='+digest)
        if 'size' in row: req(type(row['size']) is int and row['size']==verified[digest],'TAMANO_INVALIDO='+digest)
        log('REFERENCIA='+digest+' TIPO='+str(row.get('mediaType'))+' RUNNER='+str(row.get('runner','')))
        if 'manifests' in obj or row.get('mediaType') in manifest_types:
            walk(blobs/('sha256-'+digest))
walk(target)
v2_seen=set(seen)
walk(legacy)
log('MANIFIESTO_LEGADO_SHA256='+sha(legacy))
log('MANIFIESTO_V2_SHA256='+target.name[7:])
log('BLOBS_VERIFICADOS='+str(len(verified)))
log('IDENTIDAD_HISTORICA_EN_GRAFO_V2='+('MATCH' if expected in v2_seen else 'NO'))
req(expected in v2_seen,'IDENTIDAD_HISTORICA_NO_LOCALIZADA_EN_V2')
log('IDENTIDAD_MODELO=OK')
print(json.dumps({'digest':expected,'manifest':str(v2.relative_to(root)),'legacy_sha256':sha(legacy),'v2_sha256':target.name[7:],'link':link,'blobs':verified,'manifests':sorted(seen)},sort_keys=True))
