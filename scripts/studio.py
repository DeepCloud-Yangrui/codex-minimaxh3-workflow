"""Windows client for the private Qwen / H3 worker."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess as sp
import time
import tempfile
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
CONFIG = Path.home()/'.config/codex-minimaxh3/server.json'
BASE = 'ai-video/projects/qwen_h3_studio'
OPTIONS = ['-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=30',
           '-o','ServerAliveInterval=20','-o','ServerAliveCountMax=6']


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')


def connection():
    cfg = read(CONFIG)
    host, port = cfg['host'], str(int(cfg['port']))
    if not re.fullmatch(r'[a-z_][a-z0-9_-]*@[a-z0-9.:-]+',host) or cfg['home']!='/home/'+host.split('@')[0]:
        raise ValueError('Invalid server profile')
    return host,port,cfg['home']


def ssh(cmd):
    host,port,home = connection()
    guard = 'test "$(id -un)" = '+host.split('@')[0]+' && test "$PWD" = '+home+' || exit 91; '
    return sp.check_output(['ssh','-p',port,*OPTIONS,host,guard+cmd],encoding='utf8',errors='replace').strip()


def transfer(path, remote, download=False):
    host,port,_ = connection()
    pair = [str(path),host+':'+remote]
    sp.run(['scp','-q','-P',port,*OPTIONS,*(pair[::-1] if download else pair)], check=True)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def normalize(src, document=None):
    from copy import deepcopy
    j = read(src) if document is None else deepcopy(document)
    if '_compiled' in j:
        from h3compile import recheck
        recheck(j)
    if 'identity' in j:
        from h3project import identity
        identity(j['identity'])
    mode = j.setdefault('mode','first_frame')
    require(mode in ('first_frame','first_last_frame','existing_first_frame','existing_first_last_frame','existing_first_generate_last_frame','ref2va'), 'mode')
    name = j.setdefault('prefix',src.stem)
    require(re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,47}',name) and
            name.upper() not in ['AUX','NUL','CON','PRN',*[f'{n}{i}' for n in ('LPT','COM') for i in range(10)]], 'prefix')
    require(j.setdefault('backend','qwen21') in ('qwen21','z_turbo'),'backend')
    require(j.get('fps',24)==24, 'Only 24 fps')
    if 'duration' in j:
        require(0<float(j['duration'])<=15,'Duration must be in (0,15] seconds')
        require('frames' not in j, 'Choose duration or frames')
        j['frames'] = min(345,max(39, 5+17*round((24*float(j.pop('duration'))-5)/17)))
    for k,default,low,high in [('frames',73,39,345),('width',896,256,1920),('height',384,256,1920),
                               ('video_steps',20,8,20),('image_steps',40 if j['backend']=='qwen21' else 9,1,80),
                               ('image_seed',102,0,2**63-1),('last_image_seed',103,0,2**63-1),
                               ('video_seed',219,0,2**63-1)]:
        val = j.setdefault(k,default)
        require(type(val) is int and low<=val<=high,k)
    require(j['width']%16==j['height']%16==0 and (j['frames']-5)%17==0,'dimensions / 17k+5 frames')
    require(j['video_steps'] in (8,20),'video_steps')
    require(isinstance(j.get('video_prompt'),str) and j['video_prompt'].strip(),'video_prompt')
    if "_guide_link" in j:
        from h3guidelink import check_job
        check_job(j,src.parent)
    if mode=='ref2va':
        from h3refs import compile_refs
        return compile_refs(j,src.parent)
    require('refs' not in j,'refs require ref2va')
    assets = {}

    def source(value, dst):
        p = (src.parent/value).resolve()
        require(p.is_file() and p.suffix.lower() in ('.jpg','.jpeg','.png','.webp'),'Missing image '+str(p))
        from h3beats import reject_preview
        reject_preview(p)
        assets[dst] = p
        return dst

    if j.get('reference_image'):
        require(not mode.startswith('existing') and j['backend']=='qwen21','Reference requires generated Qwen first frame')
        j['reference_image'] = source(j['reference_image'],'reference.png')
    if mode == 'existing_first_generate_last_frame':
        require(j['backend']=='qwen21','Tail editing requires Qwen')
    if j['backend']=='qwen21' and mode not in ('existing_first_frame','existing_first_last_frame'):
        require(j['width']%32==j['height']%32==0,'Qwen dimensions must be multiples of 32')
    for label,lead in [('first',''),('last','last_')]:
        existing = mode.startswith('existing') and (label=='first' or 'generate' not in mode)
        pic,txt = label+'_frame_image',lead+'image_prompt'
        active = label=='first' or mode.endswith('last_frame')
        require(bool(j.get(pic))==(active and existing) and bool(j.get(txt))==(active and not existing),
                mode+' conflicts with '+pic+' / '+txt)
        if j.get(pic):
            j[pic] = source(j[pic],label+'.png')
        if j.get(txt):
            require(isinstance(j[txt],str) and j[txt].strip(),txt)
    guides = j.setdefault('guides',[])
    require(len(guides)<=16,'Max 16 guides')
    prev = 0
    for i,guide in enumerate(guides):
        idx = guide['frame_idx']
        require(type(idx) is int and prev<idx<j['frames']-1,'Guide order or bounds')
        prev = idx
        guide['image'] = source(guide['image'],f'pose{i}.png')
    # Project notes, private references and arbitrary metadata stay local.
    allowed = {'mode','prefix','backend','fps','frames','width','height','video_steps',
               'image_steps','image_seed','last_image_seed','video_seed','video_prompt',
               'image_prompt','last_image_prompt','first_frame_image','last_frame_image',
               'reference_image','guides'}
    wire = {k:v for k,v in j.items() if k in allowed}
    wire['guides'] = [dict(image=g['image'],frame_idx=g['frame_idx']) for g in guides]
    return wire,assets


def prepare_jobs(paths):
    sources = [read(src) for src in paths]
    jobs = [normalize(p.resolve(), src) for p,src in zip(paths,sources)]
    names = [j['prefix'] for j,_ in jobs]
    require(len(set(n.lower() for n in names))==len(names),'duplicate prefix')
    identities = {}
    if any('identity' in src for src in sources):
        from h3project import identity
        identities = {name: identity(src.get('identity')) for name, src in zip(names, sources)}
        require(len({(i['project_id'], i['sequence_id']) for i in identities.values()}) == 1,
                'Use a separate batch per project and sequence')
        require(len({(i['shot_id'], i['take_id']) for i in identities.values()}) == len(names),
                'Use distinct takes for parallel versions')
    return jobs,names,identities,sources


def launch(args, before_dispatch=None):
    jobs,names,identities,sources = prepare_jobs(args.jobs)
    for j,_ in jobs:
        print(j['prefix'], j['mode'],j['backend'],j['width'],j['height'],j['frames'],'frames',flush=True)
        for ref in j.get('refs',[]):
            print(ref)
    if args.cmd=='validate':
        return
    parents = getattr(args, 'reuse', [])
    known = {}
    if parents:
        import h3transfer
        known = h3transfer.catalog(parents, identities)
    require(args.stage!='frames' or all(j['mode']!='ref2va' for j,_ in jobs),'Ref2VA needs video stage')
    require(not args.film or (args.stage=='all' and len({(j['width'],j['height']) for j,_ in jobs})==1),
            'Film requires same-size video jobs')
    ledger = getattr(args,'ledger',None)
    if ledger is not None and before_dispatch is None:
        from h3quota import charge_dispatch
        before_dispatch = charge_dispatch(ledger)
    if before_dispatch is None:
        print('独立任务，未计入项目额度。受管项目须提供 --ledger。',flush=True)
    else:
        print('本批使用项目额度，派发后即使断线也请先查回执。',flush=True)
    from h3first import dispatch
    for src in sources:
        dispatch(src,args.stage,before_dispatch is not None)
    from h3quota import LedgerCharge
    if any('_runplan' in s or '_managed' in s for s in sources) or ledger is not None:
        require(type(before_dispatch) is LedgerCharge and ledger is not None and
                before_dispatch.ledger==Path(ledger).resolve(),'Managed jobs need a real h3quota ledger')
    if any('_runplan' in s for s in sources):
        require(all('_runplan' in s for s in sources),'Mixed bound and independent batch')
    out = args.out.resolve()
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    # Finish local validation and packaging before touching the shared allowance.
    with tempfile.TemporaryDirectory(dir=out.parent) as work:
        staged = Path(work)/'ready'
        staged.mkdir()
        tag = package(staged,names,identities,sources,jobs,args,before_dispatch is not None,known)
        from h3guidelink import check_packed
        for source,(_,assets) in zip(sources,jobs):
            check_packed(source,assets)
        if type(before_dispatch) is LedgerCharge:
            state=before_dispatch(jobs,identities,args.stage,out,staged)
        elif before_dispatch is not None:
            before_dispatch(jobs,identities,args.stage,out)
        staged.rename(out)
    if type(before_dispatch) is LedgerCharge:
        from h3attempt import mark_sent
        for source,(_,assets) in zip(sources,jobs):
            check_packed(source,assets)
        mark_sent(before_dispatch.ledger,state['reservation_id'])
    dest = BASE+'/'+tag
    print(tag,flush=True)
    try:
        ssh(f'umask 077; mkdir -p {BASE} && mkdir {dest}')
        if parents:
            h3transfer.upload(out,known)
        else:
            transfer(out/'request.zip',dest+'/request.zip')
        print(ssh(f'umask 077; cd {dest} && python3 -m zipfile -e request.zip . || exit 92; '
                  'nohup python3 -u worker.py > run.log 2>&1 < /dev/null & echo $!'),flush=True)
    except (OSError,sp.SubprocessError):
        print(f'提交状态不明，先查 {out}/receipt.json 和 studio.py status，再用 fetch。请勿直接重发。',flush=True)
        raise
    if not args.detach:
        fetch(out,True)


def package(out,names,identities,sources,jobs,args,budgeted,known=None):
    from h3project import digest
    tag = 'run_'+uuid.uuid4().hex
    batch = dict(names=names,stage=args.stage,parallel=args.parallel,gpus=args.gpus,film=args.film)
    if identities:
        batch.update(identities=identities, batch_id=tag)
    save(out/'receipt.json',dict(tag=tag,queued=time.time(),budgeted=budgeted,**batch))
    local = {j['prefix']:dict(job=src,digests={k:digest(p) for k,p in assets.items()})
             for src,(j,assets) in zip(sources,jobs)}
    save(out/'local-inputs.json',local)
    with zipfile.ZipFile(out/'request.zip','x') as z:
        z.writestr('batch.json',json.dumps(dict(batch,budgeted=budgeted)))
        for f in ('worker.py','stills.py'):
            z.write(HERE/f,f)
        for j,assets in jobs:
            root = j['prefix']+'/'
            z.writestr(root+'job.json',json.dumps(j,ensure_ascii=False,indent=2))
            z.writestr(root+'input/',b'')
            for dst,p in assets.items():
                if known and dst.endswith('.png') and digest(p) in known:
                    z.write(p,root+'input/'+dst)
                    continue
                if dst.endswith('.mp4'):
                    z.write(p,root+'input/'+dst)
                    continue
                png = sp.check_output(['ffmpeg','-v','error','-nostdin','-i',str(p),'-frames:v','1',
                                       '-c:v','png','-f','image2pipe','-'])
                require(png.startswith(b'\x89PNG\r\n\x1a\n'),'No usable image '+str(p))
                z.writestr(root+'input/'+dst,png)
    for src,(j,assets) in zip(sources,jobs):
        require(all(digest(p)==local[j['prefix']]['digests'][key] for key,p in assets.items()),
                'Source changed while packing')
        if '_compiled' in src:
            from h3compile import recheck
            recheck(src)
    return tag


def status(out):
    """Read only this batch's private queue. Never resubmit an uncertain job."""
    tag = read(out/'receipt.json')['tag']
    require(re.fullmatch('run_[0-9a-f]{32}',tag),'Invalid receipt')
    program = """import json, pathlib, urllib.request
root=pathlib.Path('.')
print('results ready' if (root/'results.zip').exists() else 'inspect run.log before retry')
for file in root.glob('*/queue.txt'):
    item=json.loads(file.read_text())
    pid=item.get('prompt_id')
    print(file.parent.name, 'submitted' if pid else 'response missing', pid or item['client_id'])
    try:
        def get(endpoint):
            with urllib.request.urlopen('http://127.0.0.1:'+str(int(item['port']))+'/'+endpoint,timeout=3) as r:
                return json.load(r)
        for state,rows in get('queue').items():
            for row in rows:
                if row[1]==pid or item['client_id'] in str(row[3]):
                    print(state,row[1])
        for k,v in get('history/'+(pid or '')).items():
            if k==pid or item['client_id'] in str(v.get('prompt',[])):
                print(k,v.get('status',{}).get('status_str'))
    except OSError:
        print('private worker ended, see batch log')
"""
    print(ssh(f"cd {BASE}/{tag} || exit 93; tail -5 run.log; python3 - <<'H3STATUS'\n"+program+"\nH3STATUS"))


def resume_zip(out, tag):
    """Resume only a verified prefix. Never dispatch a job when fetching."""
    require(re.fullmatch('run_[0-9a-f]{32}',tag), 'Invalid receipt')
    tmp = out/'download.part'
    require(not tmp.is_symlink(), 'Unexpected download link')
    remote = BASE+'/'+tag+'/results.zip'
    n = tmp.stat().st_size if tmp.exists() else 0
    digest = hashlib.sha256()
    if n:
        with tmp.open('rb') as src:
            for block in iter(lambda: src.read(1024*1024),b''):
                digest.update(block)
    meta = ssh(f'test -f {remote} || exit 93; wc -c < {remote}; '
               f'head -c {n} {remote} | sha256sum; sha256sum {remote}').splitlines()
    total = int(meta[0])
    require(0 <= n <= total and digest.hexdigest()==meta[1].split()[0],
            'Partial data differs. Keep it for inspection and use a fresh output copy.')
    expected = meta[2].split()[0]
    if n < total:
        host,port,_ = connection()
        # No user-provided local path appears in the SFTP batch language.
        sp.run(['sftp','-q','-P',port,*OPTIONS,'-b','-',host],
               input=('reget '+remote+' download.part\n' if n else 'get '+remote+' download.part\n').encode(),
               cwd=out,check=True)
    with tmp.open('rb') as src:
        src.seek(n)
        for block in iter(lambda: src.read(1024*1024),b''):
            digest.update(block)
    require(tmp.stat().st_size==total and digest.hexdigest()==expected, 'Incomplete resumed archive')


def fetch(out,wait,resume=False,parts=False):
    receipt = read(out/'receipt.json')
    tag = receipt['tag']
    require(re.fullmatch('run_[0-9a-f]{32}',tag),'Invalid receipt')
    dest = BASE+'/'+tag
    deadline = time.monotonic()+10800
    last = None
    while True:
        state = ssh(f'cd {dest} || exit 93; if test -f results.zip; then echo READY; elif test -f run.log; then tail -5 run.log; else echo "Waiting for upload or worker startup"; fi')
        if state=='READY':
            break
        if state!=last:
            print(state,flush=True)
            last = state
        if not wait:
            return
        if time.monotonic()>deadline or 'Traceback' in state:
            raise RuntimeError('Check remote run.log and use fetch, do not resubmit')
        time.sleep(20)
    tmp = out/'download.part'
    if parts:
        require(not resume, 'Choose either --resume or --parts')
        import h3transfer
        h3transfer.recover(out,receipt)
    elif resume:
        resume_zip(out,tag)
    else:
        transfer(tmp,dest+'/results.zip',True)
    with zipfile.ZipFile(tmp) as z:
        errors = json.loads(z.read('errors.json'))
        for name in receipt['names']:
            require(re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,47}',name),'prefix')
            if name in errors:
                print(name,errors[name])
                continue
            raw = z.read(name+'/manifest.json')
            manifest = json.loads(raw)
            target = out/name
            target.mkdir(exist_ok=True)
            require(target.resolve().parent==out.resolve(),'Unexpected link')
            for file,digest in manifest['sha256'].items():
                require(re.fullmatch(r'(first|last|reference|pose\d+|ref[0-8])\.png|(take|motion[0-2])\.mp4|(job|images|graph)\.json',file),'file')
                data = z.read(name+'/'+file)
                require(hashlib.sha256(data).hexdigest()==digest,'Checksum '+file)
                write_once(target/file,data)
            write_once(target/'manifest.json',raw)
            print(name,'verified',manifest['seconds'],'s')
        if 'tasks.json' in z.namelist():
            task_data = z.read('tasks.json')
            if receipt.get('identities'):
                rows = json.loads(task_data)['tasks']
                require(len(rows)==len(receipt['names']), 'Incomplete task list')
                for name, row in zip(receipt['names'], rows):
                    expected = dict(receipt['identities'][name], batch_id=tag)
                    require(all(row.get(k)==v for k,v in expected.items()), 'Wrong task identity '+name)
            write_once(out/'tasks.json',task_data)
        else:
            require(not receipt.get('identities'), 'Missing task records')
    if (out/'reservation.json').is_file():
        from h3attempt import reconcile
        record=read(out/'reservation.json')
        if Path(record['ledger']).is_file():
            reconcile(out,record['ledger'])
        else:
            print('账本不在原位置，保留本地回执，请用 h3attempt 核对。')
    tmp.unlink()
    save(out/'errors.json',errors)
    if errors:
        raise RuntimeError('Partial failure. Inspect errors.json and remote logs')
    if receipt.get('film'):
        from finish import review, assemble, render
        movies = []
        for name in receipt['names']:
            root = out/name
            movie = root/'take.mp4'
            j = read(root/'job.json')
            if not (root/'qa').exists():
                review(movie,root/'qa',(j['width'],j['height'],j['frames']))
            require(not read(root/'qa/qa.json')['alerts'],name+' requires manual review')
            movies.append(movie)
        if not (out/'edit').exists():
            assemble(movies,out/'edit')
            render((out/'edit').resolve())
        require((out/'edit/review/qa.json').exists(),'Inspect existing edit logs')


def write_once(path,data):
    if path.exists():
        require(path.read_bytes()==data,'Local content changed '+str(path))
    else:
        with path.open('xb') as f:
            f.write(data)


def main():
    import sys
    if sys.argv[1:2]==["workflow"]:
        from h3workflow import main as workflow
        return workflow(sys.argv[2:])
    parser = argparse.ArgumentParser(epilog="For projects: studio.py workflow --help")
    sub = parser.add_subparsers(dest='cmd',required=True)
    for name in ['validate','run']:
        p = sub.add_parser(name)
        p.add_argument('jobs',type=Path,nargs='+')
        if name=='run':
            p.add_argument('--out',type=Path,required=True)
            p.add_argument('--reuse',action='append',type=Path,default=[])
            p.add_argument('--ledger',type=Path,help='Use the same SQLite allowance as h3quota run')
            p.add_argument('--parallel',type=int,choices=range(1,9),default=4)
            p.add_argument('--gpus',type=int,choices=range(8),nargs='+',default=[])
            p.add_argument('--stage',choices=['frames','all'],default='all')
            p.add_argument('--film',action='store_true',help='QA, assemble in argument order and render locally after fetch')
            p.add_argument('--detach',action='store_true')
    p = sub.add_parser('fetch')
    p.add_argument('out',type=Path)
    p.add_argument('--wait',action='store_true')
    p.add_argument('--parts',action='store_true')
    p.add_argument('--resume',action='store_true',help='Verify partial zip and continue via SFTP')
    p = sub.add_parser('status')
    p.add_argument('out',type=Path)
    sub.add_parser('doctor')
    args = parser.parse_args()
    if args.cmd=='doctor':
        for tool in ('ffmpeg','ffprobe','ssh','scp'):
            require(shutil.which(tool),tool+' missing')
        print(ssh('whoami; pwd; nvidia-smi --query-gpu=index,name,memory.free,utilization.gpu --format=csv; '
                  'df -h .; free -h; '
                  'for f in my_software/miniconda3/envs/{comfy-h3,Qwen-image2.1}/bin/python '
                  'Qwen-image2.1/model_index.json ai-video/ComfyUI/main.py '
                  'ai-video/ComfyUI/models/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors '
                  'ai-video/ComfyUI/models/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors '
                  'ai-video/ComfyUI/models/vae/minimax_h3_video_vae_fp16.safetensors; '
                  'do test -s "$f" || { echo "MISSING $f" >&2; exit 94; }; done; echo "Required paths OK"'))
        return
    if args.cmd=='status':
        status(args.out)
    elif args.cmd=='fetch':
        fetch(args.out,args.wait,args.resume,args.parts)
    else:
        launch(args)


if __name__=='__main__':
    main()
