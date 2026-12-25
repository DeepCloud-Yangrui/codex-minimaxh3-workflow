"""Candidate comparison, append-only review decisions and explicit release gate."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import subprocess
import uuid

import h3notes
from h3edit import check_sources, load, render, sha, validate
from h3project import dump, require
from h3lock import key, normalized, snapshot, differences, protection


def checked(folder):
    folder = Path(folder)
    report = load(folder/'report.json')
    for field, path in [('reference','reference.mkv'), ('preview','preview.mp4'),
                        ('mapping','cuts.json'), ('frames','frames.json')]:
        require(sha(folder/path) == report[field+'_sha256'], 'Changed '+path+'; re-render first')
    cuts = load(folder/'cuts.json')
    validate(cuts)
    hashes = load(folder/'frames.json')
    require(report['reference_verified'] and len(hashes) == len(cuts['frames']) == report['frames'],
            'Incomplete render')
    return cuts, hashes


def fingerprints(cuts, hashes, local=True):
    """Keep unchanged shots approved but invalidate affected boundaries and linked events."""
    out = {}
    groups = defaultdict(list)
    rows = cuts['frames']
    meta = [cuts[k] for k in ('project_id','width','height','fps')]
    for i, row in enumerate(rows):
        groups[row['shot']].append([normalized(row) if local else row, hashes[i]])
    for sid, group in groups.items():
        out['shot/'+sid] = key([meta, group])
    for i in range(1,len(rows)):
        a,b = (rows[j]['shot'] for j in (i-1,i))
        if a != b:
            label = f"cut/{rows[i]['frame']}/{a}-{b}"
            out[label] = key([meta, out['shot/'+a], out['shot/'+b]])
    for event, ids in cuts.get('events',{}).items():
        out['event/'+event] = key([event, [(s,out['shot/'+s]) for s in ids]])
    return out


def _review(folder, ledger):
    cuts, hashes = checked(folder)
    refs = fingerprints(cuts, hashes)
    legacy = fingerprints(cuts, hashes, local=False)
    states = {k:{} for k in refs}
    decisions, lock = {}, None
    if ledger.exists():
        for file in sorted(ledger.glob('*.json')):
            record = load(file)
            if record['project'] != cuts['project_id']:
                continue
            if record['kind'] == 'film':
                lock = record
                continue
            for item, sig in record['targets'].items():
                if item in refs and sig in (refs[item], legacy[item]):
                    states[item][record['kind']] = record['decision']
                    decisions[item, record['kind']] = [file.name, key(record)]
    missing = {item:[k for k in ('technical','visual','selection') if state.get(k) != 'pass']
               for item,state in states.items()}
    missing = {k:v for k,v in missing.items() if v}
    film = snapshot(cuts, hashes)
    version = key(film)
    unresolved, history = h3notes.pending(cuts, ledger, version)
    missing.update(unresolved)
    proof = key(sorted(decisions.items()))
    if history is not None:
        proof = key([proof, history])
    status = dict(version=version, decisions=proof, diff=None, protection=None, pending=[])
    if not lock:
        status['pending'].append('confirm full film')
    else:
        base = lock['snapshot']
        require(key(base) == lock['version'], 'Damaged cut lock')
        if lock['decision'] != 'pass':
            status['pending'].append('film approval withdrawn')
        if lock['decisions'] != proof:
            status['pending'].append('review decisions changed')
        if lock['version'] != status['version']:
            diff = differences(base, film)
            status['diff'] = diff
            status['pending'].append('film changed')
            for field in ('deleted','added','removed_cuts','added_cuts','events','delta','reordered','fields'):
                if diff[field]:
                    status['pending'].append(f'{field}: {diff[field]}')
            change = cuts.get('change', {})
            if change.get('parent') == base['edit'] and 'interval' in change:
                status['protection'] = protection(base, film, change['interval'])
                if not status['protection']['passed']:
                    status['pending'].append('protected source or picture changed')
    if status['pending']:
        missing['film'] = status['pending']
    return cuts, refs, missing, film, status


def inspect(folder, ledger):
    return _review(folder,ledger)[:3]


def film_status(folder, ledger):
    return _review(folder,ledger)[4]


def confirm(folder, ledger, evidence, actor, reason='', value='pass'):
    require(value in ('pass','withdraw') and actor.strip() and evidence.strip(),
            'Explicit film decision, actor and evidence required')
    cuts, _, missing, film, status = _review(folder,ledger)
    if value == 'pass':
        require(not missing.keys() - {'film'}, 'Complete local reviews before film confirmation')
        if status['diff'] is not None:
            require(reason.strip(), 'Describe the intended revision, timing and sync review')
        if status['protection'] is not None:
            require(status['protection']['passed'], 'Changed protected frames')
    else:
        require(not status['diff'], 'Withdraw the locked film, not a different candidate')
    return log(ledger,dict(project=cuts['project_id'],edit=cuts['edit_id'],kind='film',actor=actor,
                           targets={},evidence=evidence,decision=value,reason=reason,snapshot=film,
                           version=status['version'],decisions=status['decisions'],
                           changes=status['diff'],protection=status['protection']))



def log(ledger, obj):
    ledger.mkdir(exist_ok=True,parents=True)
    now = datetime.now(timezone.utc)
    suffix = '-cut-lock.json' if obj['kind']=='film' else '.json'
    path = ledger/(now.strftime('%Y%m%dT%H%M%S%f')+'-'+uuid.uuid4().hex+suffix)
    dump(path,dict(obj, recorded=now.isoformat()))
    return path


def decision(folder, ledger, targets, kind, value, evidence, actor, reason=''):
    require(kind in ('technical','visual','selection') and value in ('pass','reject','withdraw'),
            'unknown decision')
    require(evidence.strip() and actor.strip(), 'Record evidence and responsible reviewer')
    cuts, refs, missing = inspect(folder,ledger)
    chosen = list(refs) if targets == ['all'] else targets
    require(chosen and set(chosen) <= refs.keys(),'unknown review target')
    if value == 'pass' and kind == 'selection':
        require(all(not (set(missing.get(k,[])) - {'selection'}) for k in chosen),
                'Resolve technical and visual review before selection')
    alerts = []
    if value == 'pass' and kind == 'technical':
        proc = subprocess.run(['ffmpeg','-hide_banner','-nostdin','-v','info','-xerror',
            '-i',str(folder/'reference.mkv'),'-vf',
            'blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-50dB:d=0.4',
            '-f','null','-'],capture_output=True,check=True)
        alerts = [s for s in proc.stderr.decode(errors='replace').splitlines()
                  if 'black_start:' in s or 'lavfi.freezedetect.' in s]
        require(not alerts or reason.strip(), f'Review intentional pauses / blackout first: {alerts[:3]}')
    return log(ledger,dict(project=cuts['project_id'],edit=cuts['edit_id'],kind=kind,actor=actor,
                           evidence=evidence,decision=value,alerts=alerts,reason=reason,
                           targets={k:refs[k] for k in chosen}))


def release(folder, ledger, root, out):
    cuts, refs, missing = inspect(folder,ledger)
    require(not missing, 'Pending, changed or rejected: '+json.dumps(missing,ensure_ascii=False))
    evidence = [(str(f.relative_to(ledger)),sha(f)) for f in sorted(ledger.rglob('*.json'))]
    check_sources(cuts, root)
    out.mkdir(parents=True,exist_ok=False)
    for name in ['reference.mkv','preview.mp4','cuts.json','frames.json','report.json']:
        shutil.copyfile(folder/name,out/name)
    require(checked(out) == checked(folder), 'Copied cut differs')
    require(inspect(out,ledger) == (cuts, refs, {}), 'Review changed during release')
    require(evidence == [(str(f.relative_to(ledger)),sha(f)) for f in sorted(ledger.rglob('*.json'))],
            'Approval ledger changed during release')
    marker = out/'release.pending'
    dump(marker,dict(project=cuts['project_id'],edit=cuts['edit_id'],targets=refs,
                                 evidence=evidence))
    marker.replace(out/'release.json')


def restore(folder, ledger, root, out):
    cuts, hashes = checked(folder)
    render(cuts,root,out)
    old, result = checked(out)
    require(old == cuts and hashes == result,'Restored frame mismatch')
    return log(ledger,dict(project=cuts['project_id'],edit=cuts['edit_id'],targets={},
                           kind='restore',decision='restored',frames=len(result),path=out.name))


def page(left, right, out, ledger=None, actor="", scope="all"):
    pair = [checked(p) for p in (left,right)]
    a,b = [c for c,h in pair]
    for k in ('project_id','width','height','fps','start'):
        require(a[k]==b[k], 'compare '+k)
    require(len(a['frames']) == len(b['frames']), 'compare same duration only')
    out.mkdir(parents=True,exist_ok=False)
    for i,folder in enumerate((left,right)):
        shutil.copyfile(folder/'preview.mp4',out/f'{i}.mp4')
    data = [dict(project=c['project_id'],edit=c['edit_id'],fps=c['fps'],
                 rows=[[f[k] for k in ('frame','shot','take','source_frame')]+[h[i]]
                       for i,f in enumerate(c['frames'])]) for c,h in pair]
    if ledger is not None:
        data[1]['session'] = h3notes.open_session(right,ledger,actor,scope)
        dump(out/'session.json',data[1]['session'])
    (out/'index.html').write_text(HTML.replace('@@',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c')),
                                  encoding='utf8')


HTML = r"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>逐帧对照</title><style>body{margin:3vw;background:#12232a;color:#e8efee;font:16px system-ui}
main{display:flex;gap:12px}section{width:50%}video,input[type=range]{width:100%}
button,select,input{padding:9px;margin:4px;border:0;border-radius:5px}button{background:#80e0c9;cursor:pointer}
p{color:#cdd}.warn{color:#fc9}@media(max-width:700px){main{display:block}section{width:100%}}</style>
<h2>新旧镜头对照　/　候选审片</h2><main><section><video muted preload="auto" src="0.mp4"></video><p></p></section>
<section><video muted preload="auto" src="1.mp4"></video><p></p></section></main>
<input type="range" id="bar" min="0" value="0"><button id="prev">上一帧</button><button id="play">播放 / 暂停</button>
<button id="next">下一帧</button><select id="speed"><option value="1">原速</option><option value="0.25">四分之一速</option></select>
<select id="cut"><option value="-1">全片循环</option></select><span id="delta"></span>
<p>左右键逐帧。选择切点循环查看前后六帧。浏览器预览有解码误差，精确证据请核对无损片。</p>
<input id="where" placeholder="部位"><select id="level"><option>阻断</option><option>建议</option></select>
<input id="issue" placeholder="问题及修改建议"><button id="save">记录本帧</button><button id="download">导出批注</button>
<p id="info"></p><p id="warning" class="warn">请导出批注。必要审片即使零意见也需交回。</p>
<pre id="notes"></pre><script>
const data=@@, v=[...document.querySelectorAll('video')], p=[...document.querySelectorAll('section p')];
const el=id=>document.getElementById(id), bar=el('bar'), cut=el('cut'),fps=data[0].fps, rows=data[0].rows, n=rows.length, mem=[];
let i=0,run=false,start=0,end=n,t=0,base=0;bar.max=n-1;
for(let j=1;j<n;j++)if(data.some(d=>d.rows[j][1]!=d.rows[j-1][1]))cut.add(new Option('切点 F'+rows[j][0],j));
function show(j){i=Math.max(0,Math.min(n-1,j));bar.value=i;
v.forEach((item,k)=>{let [f,s,a,b]=data[k].rows[i];if(!run){item.pause();item.currentTime=(i+.25)/fps}
p[k].textContent=data[k].edit+' · F'+f+' · '+s+' / '+a+' · 底片 '+b});
el('delta').textContent=rows[i][4]===data[1].rows[i][4]?' 无损画面一致':' 画面有变化'}
function resume(j){v.forEach(x=>{x.currentTime=(j+.25)/fps;x.playbackRate=+el('speed').value;x.play().catch(()=>{run=false})})}
function tick(){if(run){let frame=Math.floor(v[0].currentTime*fps);
if(frame>=end||v[0].ended){resume(start);frame=start}
if(Math.abs(v[1].currentTime-v[0].currentTime)>1/fps)v[1].currentTime=v[0].currentTime;
if(frame!==i)show(frame)}requestAnimationFrame(tick)}requestAnimationFrame(tick);
function step(d){run=false;show(i+d)}
bar.oninput=()=>{run=false;show(+bar.value)};el('prev').onclick=()=>step(-1);el('next').onclick=()=>step(1);
el('play').onclick=()=>{run=!run;if(run)resume(i>=start&&i<end?i:start);else show(i)};
el('speed').onchange=()=>v.forEach(x=>x.playbackRate=+el('speed').value);
cut.onchange=()=>{run=false;let j=+cut.value;start=j<0?0:Math.max(0,j-6);end=j<0?n:Math.min(n,j+6);show(start)};
document.onkeydown=e=>{if(e.target.closest('input,select,textarea,[contenteditable]')||!['ArrowLeft','ArrowRight'].includes(e.key))return;
e.preventDefault();step(e.key==='ArrowLeft'?-1:1)};
const session=data[1].session,info=el('info'),warning=el('warning');
let dirty=false,storage=!!session,locked=false;
const draftId=session?'h3-review-v1/'+session.session:null;
info.textContent=session?'必要审片 · '+session.actor+' · '+session.scope+' · '+session.session:
'仅供浏览 · 未登记会话，批注只能手工核对，无法作为正式回执。';
function display(){el('notes').textContent=mem.map(x=>x.id+' '+x.severity+' F'+x.evidence[0]+' '+x.part+' '+x.note).join('\n')}
function unavailable(){storage=false;warning.textContent='本地存储不可用。请先导出 JSON，刷新会丢失未导出的批注。'}
function persist(){
 if(!draftId||!storage)return;
 try{localStorage.setItem(draftId,JSON.stringify({version:session.version,notes:mem,locked}))}
 catch(e){unavailable()}}
function closeForm(){locked=true;el('save').disabled=true;el('download').textContent='再次导出回执';
 warning.textContent='本轮已封存。请将回执交回导入。补充意见请另开一轮。'}
if(session){
 el('download').textContent='结束本轮并导出回执';
 try{const raw=localStorage.getItem(draftId);
 if(raw){const draft=JSON.parse(raw);
 if(draft.version!==session.version||!Array.isArray(draft.notes))throw Error('draft mismatch');
 mem.push(...draft.notes);display();dirty=mem.length>0&&!draft.locked;
 if(draft.locked)closeForm();else warning.textContent='已恢复本轮草稿。请导出完整回执后交回。'}}
 catch(e){unavailable()}}
window.addEventListener('beforeunload',e=>{if(dirty&&!storage){e.preventDefault();e.returnValue=''}});
el('save').onclick=()=>{
 step(0);if(locked||!el('issue').value.trim())return;
 const note={id:(session?session.session:'local')+'-'+(mem.length+1),project:data[1].project,
 edit:data[1].edit,evidence:data[1].rows[i],part:el('where').value,severity:el('level').value,
 note:el('issue').value.trim(),status:'pending'};
 mem.push(note);display();dirty=true;persist();el('issue').value=''};
el('download').onclick=()=>{
 if(el('issue').value.trim()){warning.textContent='还有未记录的输入，请先点击“记录本帧”。';return}
 let dataOut=mem;
 if(session){
 if(!mem.length&&!locked&&!confirm('本轮没有意见，确认提交零意见回执？'))return;
 dataOut={project:session.project,edit:session.edit,version:session.version,session:session.session,count:mem.length,notes:mem};
 closeForm();persist()}
 let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(dataOut,null,2)],{type:'application/json'}));
 a.download=session?'review-'+session.session+'.json':'review-notes.json';a.click();
 setTimeout(()=>URL.revokeObjectURL(a.href),1000);dirty=false};show(0)</script></html>"""


def preview_gaps(report):
    """Explain missing animation, never promote a drawing to filmed evidence."""
    return [dict(phase=p["id"], frame=p["first_missing"], reason="coverage")
            for p in report if p["visible"] < p["minimum"]]


def action_page(reports, path):
    from html import escape
    names={'pass':'有证据','fail':'存在冲突','pending':'待核','omitted':'已批准省略'}
    columns=('action','seam','quality','space','story','length')
    body = ['<!doctype html><html lang="zh"><meta charset="UTF-8"><title>逐镜复核</title>',
            '<style>body{max-width:1100px;margin:3rem auto;font:16px/1.7 "Microsoft YaHei",sans-serif;',
            'color:#15324b}table{width:100%;border-collapse:collapse}td,th{padding:.6em;text-align:left;',
            'border-bottom:1px solid #c4d8e4}th{background:#15324b;color:white}tr:nth-child(even){background:#eff5fa}',
            '.pending{color:#9a5510}.fail{color:#a1131b}.pass{color:#166447}small{display:block}</style>',
            '<h1>逐镜复核</h1><p>按实际选帧核对。动作和接缝分列，技术结论不代表内容签收。</p>',
            '<table><tr><th>镜号与画面范围</th><th>动作</th><th>接缝</th><th>画质</th>',
            '<th>空间</th><th>叙事</th><th>时长</th><th>依据和缺口</th></tr>']
    for report in reports:
        note=report['checks'].get('reason','')
        body.append('<tr><td>'+escape(report['shot_id'])+f'<small>F{report["start"]}–{report["end"]-1}</small></td>')
        for column in columns:
            state=report['tracks'][column]
            body.append(f'<td class="{state}">{names[state]}</td>')
        body.append('<td>'+escape(note))
        for step in report['profiles']:
            indices=', '.join('F'+str(i['frame']) for i in step['samples'])
            body.append('<small>'+escape(step['id']+' · '+names[step['status']]+' · '+indices)+'</small>')
        body.append('</td></tr>')
    with Path(path).open('x',encoding='utf8') as f:
        f.write(''.join(body)+'</table></html>')


def recut_page(report, path):
    from html import escape
    f = escape
    html=['<!doctype html><html lang="zh"><meta charset="utf-8"><title>剪辑方案对照</title>',
          '<style>body{max-width:900px;margin:2rem auto;font:16px/1.7 "Microsoft YaHei",sans-serif;',
          'color:#142f40}h2{color:#14695d}td,th{padding:.7em;border-bottom:1px solid #cee1df}',
          'table{border-collapse:collapse;width:100%;text-align:left}th{background:#173648;color:#fff}</style>',
          '<h1>剪辑方案对照</h1><p>原版保持不动。所有建议都要看过实际画面和声音后决定。</p>',
          '<table><tr><th>方案</th><th>总帧</th><th>秒数</th><th>新增模型任务</th></tr>']
    for option in report['options']:
        html.append('<tr><td>'+f(option['label'])+'</td><td>'+str(option['frames'])+'</td><td>'+
                    format(option['seconds'],'.3f')+'</td><td>'+f(str(option['extra_requests']))+'</td></tr>')
    html.append('</table><h2>需要复看的变化</h2>')
    for line in report['summary']:
        html.append('<p>'+f(line)+'</p>')
    for event in report['events']:
        html.append('<p>'+f(event['event_id'])+'　'+f(str(event['before']['frames']))+' → '+
                    f(str(event['after']['frames']))+'　'+f(event['after']['reason'] or event['after']['evidence'])+'</p>')
    with Path(path).open('x',encoding='utf8') as stream:
        stream.write(''.join(html)+'</html>')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=['page','status','record','release','restore','diff','confirm',
                      'session','notes','ingest','issue','preview-notes'])
    parser.add_argument('folder',type=Path)
    parser.add_argument('--other',type=Path)
    parser.add_argument('--ledger',type=Path)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--root',type=Path)
    parser.add_argument('--kind')
    parser.add_argument('--value')
    parser.add_argument('--targets',nargs='+')
    parser.add_argument('--actor',default='')
    parser.add_argument('--evidence',default='')
    parser.add_argument('--reason',default='')
    parser.add_argument('--scope',default='all')
    parser.add_argument('--file',type=Path)
    parser.add_argument('--issue')
    a = parser.parse_args()
    if a.action=='page':
        require(a.other and a.out,'--other and --out required')
        require(bool(a.ledger)==bool(a.actor.strip()),'Pass both --ledger and --actor for required review')
        page(a.folder,a.other,a.out,a.ledger,a.actor,a.scope)
    elif a.action=='preview-notes':
        require(a.file,'--file required')
        print(json.dumps(h3notes.preview_legacy(a.folder,load(a.file)),ensure_ascii=False,indent=2))
    else:
        require(a.ledger,'--ledger required')
        if a.action=='session':
            print(json.dumps(h3notes.open_session(a.folder,a.ledger,a.actor,a.scope),ensure_ascii=False))
        elif a.action=='notes':
            print(json.dumps(h3notes.status(a.folder,a.ledger),ensure_ascii=False,indent=2))
        elif a.action=='ingest':
            require(a.file,'--file required')
            print(json.dumps(h3notes.ingest(a.folder,a.ledger,load(a.file)),ensure_ascii=False))
        elif a.action=='issue':
            print(h3notes.update(a.folder,a.ledger,a.issue,a.value,a.actor,a.evidence,a.reason))
        elif a.action=='status':
            print(json.dumps(inspect(a.folder,a.ledger)[2],ensure_ascii=False,indent=2))
        elif a.action=='diff':
            print(json.dumps(film_status(a.folder,a.ledger),ensure_ascii=False,indent=2))
        elif a.action=='confirm':
            print(confirm(a.folder,a.ledger,a.evidence,a.actor,a.reason,a.value))
        elif a.action=='record':
            print(decision(a.folder,a.ledger,a.targets,a.kind,a.value,a.evidence,a.actor,a.reason))
        else:
            require(a.root and a.out,'--root and --out required')
            globals()[a.action](a.folder,a.ledger,a.root,a.out)
