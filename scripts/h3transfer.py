"""Verified project-local PNG reuse and per-file recovery for the H3 worker."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
import zipfile

import studio
from studio import require

NAME = r'[A-Za-z][A-Za-z0-9_-]{0,47}'
RESULT = r'(?:first|last|reference|pose\d+|ref[0-8])\.png|(?:take|motion[0-2])\.mp4|(?:job|images|graph)\.json'


def sha(body):
    return hashlib.sha256(body).hexdigest()


def receipt_key(receipt):
    key = receipt['tag']
    require(re.fullmatch(r'run_[0-9a-f]{32}', key) and receipt.get("batch_id")==key, "Invalid batch")
    names = receipt['names']
    require(names and len(set(names))==len(names) and all(re.fullmatch(NAME,s) for s in names),
            "Invalid names")
    return key


def catalog(parents, identities):
    """Only explicitly granted receipts, never an unrestricted remote path."""
    project = {x['project_id'] for x in identities.values()}
    require(len(project)==1, "Reuse needs project identities")
    known = {}
    for parent in parents:
        meta = studio.read(parent/'receipt.json')
        key = receipt_key(meta)
        require({meta['identities'][n]['project_id'] for n in meta['names']}==project,
                "Wrong project for reuse")
        for name in meta['names']:
            manifest = parent/name/'manifest.json'
            if not manifest.exists():
                # Legacy partial retrieval stores the hash of the first frame separately.
                proof = parent/'image-proof.json'
                if proof.is_file() and name in studio.read(proof):
                    digest = studio.read(proof)[name]
                    require(re.fullmatch(r'[0-9a-f]{64}',digest), 'Bad recovered image hash')
                    known[digest] = (key,name+'/first.png')
                continue
            for file,digest in studio.read(manifest)['sha256'].items():
                if file in ('first.png','last.png'):
                    require(re.fullmatch(r'[0-9a-f]{64}', digest), "Invalid source digest")
                    known[digest] = (key, name+'/'+file)
    return known


def remote(command, data=b'', sink=sp.PIPE):
    host,port,home = studio.connection()
    cmd = 'test "$(id -un)" = '+shlex.quote(host.split('@')[0])+' && test "$PWD" = '+shlex.quote(home)
    return sp.run(['ssh','-T','-p',port,*studio.OPTIONS,host,
                   cmd+' && python3 -c '+shlex.quote(command)],
                  input=data,stdout=sink,check=True).stdout


def compact(path, known):
    buffer = io.BytesIO()
    links = {}
    with zipfile.ZipFile(path) as src, zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as z:
        for file in src.namelist():
            body = src.read(file)
            digest = sha(body)
            if digest in known and re.fullmatch(NAME+r'/input/(first|last|reference)\.png',file):
                links[file] = (*known[digest],digest)
            else:
                z.writestr(file,body)
    return buffer.getvalue(),links


# The remote directory must have just been created for this receipt. Only copy
# entries from previous immutable result archives with a matching project.
REBUILD = """
from pathlib import Path
import sys,hashlib,zipfile,io,json
def verify(ok):
    if not ok: raise ValueError('Mismatched request or parent archive')
body=sys.stdin.buffer.read()
verify(hashlib.sha256(body).hexdigest()==digest)
target=Path(base)/key/'request.zip'
with zipfile.ZipFile(io.BytesIO(body)) as src,zipfile.ZipFile(target,'x',zipfile.ZIP_STORED) as out:
    current=json.loads(src.read('batch.json'))
    verify(current['batch_id']==key)
    for file in src.namelist():out.writestr(file,src.read(file))
    for dst,(tag,name,expected) in links.items():
        d=Path(base)/tag
        old=json.loads((d/'batch.json').read_text())
        verify(old['batch_id']==tag)
        verify(old['identities'][name.split('/')[0]]['project_id']==current['identities'][dst.split('/')[0]]['project_id'])
        with zipfile.ZipFile(d/'results.zip') as z:
            raw=z.read(name)
            verify(hashlib.sha256(raw).hexdigest()==expected)
            out.writestr(dst,raw)
print('validated',len(links))
"""


def upload(out, known):
    key = receipt_key(studio.read(out/'receipt.json'))
    body,links = compact(out/'request.zip',known)
    cmd = 'base,key,digest,links='+repr((studio.BASE,key,sha(body),links))+'\n'+REBUILD
    remote(cmd,body)
    studio.save(out/'transport.json',dict(reused=sorted(links),sent_bytes=len(body)))


def verify_index(receipt, index):
    tag = receipt_key(receipt)
    names = receipt['names']
    require(set(index['errors.json']) <= set(names), "Unexpected failed task")
    tasks = index['tasks.json']['tasks']
    require(len(tasks)==len(names),"Incomplete tasks")
    files = {}
    for name,row in zip(names,tasks):
        expected = dict(receipt['identities'][name],batch_id=tag)
        require(all(row.get(k)==v for k,v in expected.items()), "Mismatched identity "+name)
        if name in index['errors.json']:
            continue
        sha_map = index[name+'/manifest.json']['sha256']
        require(bool(sha_map), "Empty manifest")
        if receipt['stage']=='all':
            require(sha_map.get('take.mp4') and row.get('source_sha256')==sha_map['take.mp4'],
                    "Missing or changed video")
        for f,h in sha_map.items():
            require(re.fullmatch(RESULT,f) and re.fullmatch('[a-f0-9]{64}',h),"Invalid file")
            files[name+'/'+f] = h
    return files


def get_file(path, expected, command, transport=None):
    if transport is None:
        transport = remote
    require(not path.is_symlink(), "Unexpected cache link")
    prefix = path.read_bytes() if path.exists() else b''
    if sha(prefix)==expected:
        return prefix
    # The server checks the existing prefix before appending any data.
    with path.open('ab') as f:
        transport(command+'\noffset,prefix='+repr((len(prefix),sha(prefix)))+
                  "\nif hashlib.sha256(data[:offset]).hexdigest()!=prefix: raise ValueError('Wrong prefix')"+
                  "\nsys.stdout.buffer.write(data[offset:])",sink=f)
    raw = path.read_bytes()
    require(sha(raw)==expected,"Partial file differs. Isolate this cache entry before retrying.")
    return raw


def recover(out, receipt):
    """Restore a local results zip; studio.fetch still verifies all outputs."""
    key = receipt_key(receipt)
    cache = out/'.parts'
    require(not cache.is_symlink() and cache.resolve().parent==out.resolve(), "Unexpected cache path")
    cache.mkdir(exist_ok=True)
    head = ("import hashlib,sys,zipfile,json\nz=zipfile.ZipFile("+
            repr(studio.BASE+'/'+key+'/results.zip')+")\n")
    wanted = ['tasks.json','errors.json']+[n+'/manifest.json' for n in receipt['names']]
    meta = json.loads(remote(head+"import base64\nprint(json.dumps({n:base64.b64encode(z.read(n)).decode() "
                             "for n in z.namelist() if n.endswith('.json')}))"))
    original = {n:base64.b64decode(v,validate=True) for n,v in meta.items()}
    index = {n:json.loads(original[n]) for n in wanted if n in original}
    files = verify_index(receipt,index)
    request = out/'request.zip'
    staging = cache/'verified.zip'
    require(not staging.is_symlink() and not (out/'download.part').exists(),
            'Keep any existing archive. Use a separate receipt folder for --parts.')
    with zipfile.ZipFile(staging,'w') as z:
        for n in wanted:
            if n in index:
                z.writestr(n,original[n])
        saved = set()
        if request.is_file():
            with zipfile.ZipFile(request) as inputs:
                for n in inputs.namelist():
                    if '/input/' in n and not n.endswith('/'):
                        raw = inputs.read(n)
                        h = sha(raw)
                        if h in files.values():
                            require(not (cache/h).is_symlink(), 'Unexpected cache link')
                            if not (cache/h).exists():
                                saved.add(h)
                                studio.write_once(cache/h,raw)
        for name,h in files.items():
            cmd = head+'data=z.read('+repr(name)+')'
            if name in original:
                raw = original[name]
                require(sha(raw)==h, 'Incorrect metadata checksum')
            else:
                raw = get_file(cache/h,h,cmd)
            z.writestr(name,raw)
            print(name,len(raw),'verified',flush=True)
    staging.rename(out/'download.part')
    studio.save(out/'parts.json',dict(batch=key,files=files,from_input=sorted(saved)))
