"""Extract exact risk frames and source regions without granting any decisions."""
import argparse
import hashlib
import json
import math
import re
import subprocess
from itertools import groupby
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

import h3edit as edit
from h3edit import must
from h3review import checked


def bands(rows):
    """Half-open contiguous shot spans in local playback order."""
    i = 0
    for shot, group in groupby(rows, key=lambda r: (r["shot"], r.get("segment_id"))):
        j = i + sum(1 for _ in group)
        yield i, j
        i = j


def windows(rows, events, radius=6):
    """Map local event indices to their own side of a cut, even for repeated shots."""
    reasons = {}
    for a, b in bands(rows):
        for f, tag in ((a, "起幅"), ((a+b)//2, "中段"), (b-1, "落幅")):
            reasons.setdefault(f, []).append(tag)
        points = [(n, label) for n, label in events if a <= n < b]
        if a:
            points.append((a, "切点后"))
        if b < len(rows):
            points.append((b-1, "切点前"))
        for f, tag in points:
            for n in range(max(a, f-radius), min(b, f+radius+1)):
                reasons.setdefault(n, []).append(tag + " " + format(n-f, "+d"))
    return reasons


def spans(values, rows, minimum):
    """Find runs of true values. Never merge an alert across a cut."""
    for a, b in bands(rows):
        i = a
        for active, group in groupby(values[a:b]):
            j = i + sum(1 for _ in group)
            if active and j-i >= minimum:
                yield i, j
            i = j


def near_still(path, fps, rows):
    # This uses the original technical QA filter. Per-frame RGB deltas below
    # are independent of FFmpeg's luma and chroma noise estimator.
    res = subprocess.run(["ffmpeg", "-nostdin", "-v", "info", "-xerror", "-i", str(path),
                          "-map", "0:v:0", "-vf", "freezedetect=n=-50dB:d=0.4",
                          "-f", "null", "-"], capture_output=True, check=True)
    start = None
    for event, sec in re.findall(r"lavfi\.freezedetect\.freeze_(start|end): ([0-9.]+)",
                                  res.stderr.decode(errors="replace")) + [("end", len(rows)/fps)]:
        frame = round(float(sec) * fps)
        if event == "start":
            start = frame
        elif start is not None:
            for a, b in bands(rows):
                lo, hi = max(a, start), min(b, frame)
                if hi-lo >= math.ceil(.4*fps):
                    yield lo, hi
            start = None


def evaluate(report, labels):
    """Score separately from extraction. Labels never influence the detector."""
    marks = {r["frame"] for r in report["rows"] if "image" in r}
    results = []
    for case in labels:
        a, b, bad = case["from"], case["to"], case["problem"]
        must(type(bad) is bool and type(a) is int and type(b) is int and
             report["start"] <= a < b <= report["start"]+len(report["rows"]), "bad label")
        found = any(i["from"] < b and i["to"] > a for i in report["alerts"])
        results.append(dict(case, sampled=any(a <= f < b for f in marks), alerted=found,
                            result=("hit" if bad else "false_alarm") if found else
                                   ("miss" if bad else "quiet")))
    return dict(cases=results, sampled=sum(r["sampled"] for r in results),
                **{k: sum(r["result"] == k for r in results)
                   for k in ("hit", "miss", "false_alarm", "quiet")})


def crop_box(box, size):
    v = box.get("xywh")
    if edit.integers(v, 4):
        x, y, w, h = v
        if min(w, h) > 0 and x+w <= size[0] and y+h <= size[1]:
            return x, y, x+w, y+h


def source_stills(root, rows, out, warnings):
    """Keep actual source files distinct from edited pixels and never invent lost frames."""
    paths = {}
    for row in rows:
        if "image" in row:
            paths.setdefault(row["source"], {}).setdefault(row["source_frame"], []).append(row)
    for index, (name, needs) in enumerate(paths.items()):
        path = (root/name).resolve() if root else None
        if not path or not path.is_relative_to(root) or not path.is_file():
            warnings.append(f"缺底片或未提供素材根目录，无法核对 {name}")
            continue
        if edit.sha(path) != next(iter(needs.values()))[0]["source_sha256"]:
            warnings.append(f"底片摘要不符，未导出原图 {name}")
            continue
        w, h, fps, n = edit.probe(path)
        must(max(needs) < n and all(r["source_fps"] == fps for group in needs.values()
                                    for r in group), "invalid source map")
        for i, rgb in enumerate(edit.decode(path, w, h, max(needs)+1)):
            if i in needs:
                target = f"source-{index}-{i}.png"
                Image.frombytes("RGB", (w, h), rgb).save(out/target)
                for row in needs[i]:
                    row["original"] = target


def measure(path, cuts, expected, boxes, warnings):
    fps, size = cuts["fps"], (cuts["width"], cuts["height"])
    data = cuts["frames"]
    must(edit.probe(path) == (*size, fps, len(data)), "cut size or duration mismatch")
    areas = []
    for box in boxes:
        area = crop_box(box, size)
        if not area:
            warnings.append(f"{box['name']} 框选无效，需看全帧")
        areas.append(area)
    if not any(areas):
        warnings.append("没有可靠局部框选，人物和道具需人工核对")
    prev, shot = None, None
    rows = []
    for i, rgb in enumerate(edit.decode(path, *size, len(data))):
        row = data[i]
        frame = row["frame"]
        digest = hashlib.sha256(rgb).hexdigest()
        if expected is not None:
            must(digest == expected[i], f"F{frame} edited pixels changed")
        img = Image.frombytes("RGB", size, rgb).convert("L")
        key = row["shot"], row.get("segment_id")
        delta = ImageChops.difference(img, prev) if shot == key else None
        prev, shot = img, key
        local = {}
        for idx, (box, area) in enumerate(zip(boxes, areas)):
            if area and box.get("from", frame) <= frame < box.get("to", frame+1):
                local[idx] = (round(ImageStat.Stat(delta.crop(area)).mean[0], 5)
                              if delta is not None and rows and idx in rows[-1]["local"] else None)
        rows.append(dict(row, sha256=digest, local=local,
                         delta=round(ImageStat.Stat(delta).mean[0], 5) if delta else None,
                         black=round(sum(img.histogram()[:21]) / (size[0]*size[1]), 6),
                         repeat=bool(delta and digest == rows[-1]["sha256"])))
    return rows, areas


def extract(source, out, cfg, root=None, session=None, trial=False):
    source, out = Path(source), Path(out)
    raw = source.is_file()
    if raw:
        must(not session, "review sessions require the verified edit folder")
        w, h, fps, n = edit.probe(source)
        digest = edit.sha(source)
        must(cfg.get("sha256", digest) == digest, "candidate digest changed")
        cuts = dict(start=0, width=w, height=h, fps=fps, project_id=cfg["project"],
                    edit_id=cfg["take"], frames=[dict(frame=i, shot=cfg["shot"], take=cfg["take"],
                    source_frame=i, source=source.name, source_fps=fps, source_sha256=digest)
                    for i in range(n)])
        expected, path = None, source
    else:
        cuts, expected = checked(source)
        path = source/"reference.mkv"
        digest = edit.sha(path)
        if session:
            must((session["project"], session["edit"]) == (cuts["project_id"], cuts["edit_id"]),
                 "session project or edit mismatch")
            from h3lock import key, snapshot
            must(session["version"] == key(snapshot(cuts, expected)), "stale review session")
    fps, offset = cuts["fps"], cuts["start"]
    boxes, warnings = cfg.get("boxes", []), []
    rows, areas = measure(path, cuts, expected, boxes, warnings)
    n = len(rows)
    events = []
    for e in cfg.get("events", []):
        f = e["frame"]
        must(type(f) is int and offset <= f < offset+n and e["label"].strip(), "bad event")
        must(e.get("shot", rows[f-offset]["shot"]) == rows[f-offset]["shot"], "wrong event shot")
        events.append((f-offset, e["label"]))
    alerts = []

    def add(kind, intervals):
        for a, b in intervals:
            alerts.append(dict(kind=kind, **{"from": a+offset, "to": b+offset}))
            events.extend(((a, kind+"开始"), (b-1, kind+"末尾")))

    add("黑帧", spans([r["black"] >= .98 for r in rows], rows, 1))
    add("重复帧", spans([r["repeat"] for r in rows], rows, 2))
    add("近静止", near_still(path, fps, rows))
    for idx, box in enumerate(boxes):
        values = [r["local"].get(idx) for r in rows]
        add(box["name"]+" 局部停顿", spans([x is not None and x <= 0.8 for x in values],
                                           rows, math.ceil(.4*fps)))
    mode = "marked" if cfg.get("events") else ("assisted" if boxes else "blind")
    watch = None
    if trial:
        import h3watch
        must(not cfg.get("events"), "separate known events from experimental detection")
        watch = h3watch.inspect(path, dict(cuts, frames=rows), cfg.get("watch"))
        mode = "assisted"
        warnings.append("实验提示只供人工复核，未自动批准或补拍")
        for index, item in enumerate(watch["alerts"] + watch["pending"]):
            f = item["frame"]
            label = f"#{index} " + item["part"] + " · 待核 · " + item["reason"]
            alerts.append(dict(kind=label, **{"from": f, "to": f+1}))
            events.append((f-offset, label))
    elif cfg.get("watch"):
        warnings.append("实验检查未开启。常规结果不含持物语义判断")
    reasons = windows(rows, events)
    out.mkdir(parents=True, exist_ok=False)
    for i, rgb in enumerate(edit.decode(path, cuts["width"], cuts["height"], n)):
        if i not in reasons:
            continue
        row = rows[i]
        must(hashlib.sha256(rgb).hexdigest() == row["sha256"], "input changed between passes")
        frame = row["frame"]
        img = Image.frombytes("RGB", (cuts["width"], cuts["height"]), rgb)
        row.update(image=f"frame-{frame}.png", reasons=reasons[i], crops=[])
        img.save(out/row["image"])
        if raw:
            row["original"] = row["image"]
        for k in row["local"]:
            name = f"roi-{k}-{frame}.png"
            img.crop(areas[k]).save(out/name)
            row["crops"].append(dict(name=boxes[k]["name"], image=name))
    must(edit.sha(path) == digest, "video changed during extraction")
    if not raw:
        source_stills(Path(root).resolve() if root else None, rows, out, warnings)
    refs = []
    for i, filename in enumerate(cfg.get("references", [])):
        p = Path(filename)
        if not p.is_file():
            warnings.append(f"参考图缺失 {p.name}")
            continue
        name = f"reference-{i}.png"
        with Image.open(p) as ref:
            ref.convert("RGB").save(out/name)
        refs.append(dict(image=name, sha256=edit.sha(p)))
    report = dict(mode=mode, watch=watch, project=cuts["project_id"], edit=cuts["edit_id"], fps=fps, start=offset,
                  movie_sha256=digest, boxes=boxes, rows=rows, alerts=alerts,
                  refs=refs, session=session, warnings=warnings, visual_review="pending",
                  thresholds=dict(black_luma=20, black_fraction=.98, consecutive_repeats=2,
                                  freeze_db=-50, local_max_delta=.8, pause_seconds=.4))
    edit.save(out/"evidence.json", report)
    js = json.dumps(report, ensure_ascii=False).replace("<", r"\u003c")
    (out/"index.html").write_text(HTML.replace("@DATA@", js), encoding="utf8")
    return report

HTML = r"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>风险帧复核</title><style>
body{background:#0e1f29;color:#e1eff2;font:16px system-ui;margin:2vw auto;max-width:1260px;padding:0 16px}
h1{font-size:24px}aside{color:#f6c78a}a{color:#84e3cc}button,input,select{padding:9px;border-radius:5px;border:1px solid #568;margin:4px}
button{cursor:pointer;background:#9ee4cf}section{display:flex;gap:8px;overflow:auto;align-items:center}
section img{max-height:160px;max-width:300px}main{display:grid;grid-template-columns:2fr 1fr;gap:12px}
#hero{width:100%}#detail{max-height:420px;overflow:auto}#detail img{width:90%}
#strip button{color:#eef;background:#163342}#strip img{width:138px;display:block}
button[aria-current=true]{outline:3px solid #fdad69}canvas{background:#163342;width:100%;height:80px}
pre{white-space:pre-wrap}mark{background:#9ee4cf}#note{width:33vw}
@media(max-width:680px){main{display:block}}
</style><h1 id="title"></h1><aside id="warnings"></aside>
<p>画面变化曲线 · 青色为亮度差，橙色为提醒，白线为当前帧。点击曲线定位最近的可看帧。</p>
<canvas id="curve" width="1200" height="80"></canvas>
<section id="alerts"></section><p id="info"></p><main><img id="hero" alt="成片画面"><div id="detail"></div></main>
<section id="strip"></section><p>左右键切换取证帧。参照图仅供人工判断。提醒不能替代看完整个镜头。</p>
<section id="refs"></section><input id="part" placeholder="部位"><select id="level"><option>阻断</option><option>建议</option></select>
<input id="note" placeholder="问题和修改建议"><button id="save">记录本帧</button><button id="export">导出</button>
<aside id="state"></aside><pre id="list"></pre><script>
const d=@DATA@,el=id=>document.getElementById(id),rows=d.rows.filter(r=>r.image),notes=[],s=d.session;
let pos=0;
el('title').textContent=({marked:'指定事件',assisted:'带框辅助',blind:'无提示扫描'})[d.mode]+' · '+d.project+' / '+d.edit+' · 取证 '+rows.length+' 帧 · 人工复核待定';
el('warnings').textContent=d.warnings.join('　');
el('state').textContent=s?'必须导出并导入本轮回执，浏览器内记录尚未生效。':'未关联审片会话，只可导出草稿，不能代替正式回执。';
function put(parent,src,txt){let a=document.createElement('a'),img=new Image();img.src=src;img.alt=txt;
a.href=src;a.target='_blank';a.textContent=txt+' ';a.append(img);el(parent).append(a)}
d.refs.forEach((x,i)=>put('refs',x.image,'参考 '+(i+1)));
function nearest(f){show(rows.reduce((p,x,i)=>Math.abs(x.frame-f)<Math.abs(rows[p].frame-f)?i:p,0))}
d.alerts.forEach(x=>{let b=document.createElement('button');b.textContent=x.kind+' F'+x.from+'–'+(x.to-1);
b.onclick=()=>{nearest(x.from);if(!d.watch)return;
const w=[...d.watch.alerts,...d.watch.pending].find(r=>r.frame===x.from&&x.kind.includes(r.reason));
if(w&&!el('note').value.trim()){el('part').value=w.part;el('note').value=w.reason;el('level').value='建议'}};
el('alerts').append(b)});
const canvas=el('curve'),ctx=canvas.getContext('2d'),u=1200/d.rows.length;
canvas.onclick=e=>nearest(d.start+Math.floor(e.offsetX/canvas.clientWidth*d.rows.length));
function show(i){pos=Math.min(rows.length-1,Math.max(0,i));let r=rows[pos];el('hero').src=r.image;
el('info').textContent='F'+r.frame+' · '+((r.frame-d.start)/d.fps).toFixed(3)+' 秒 · '+r.shot+' / '+r.take+' 底片 F'+r.source_frame+' · '+r.reasons.join(' / ');
ctx.clearRect(0,0,1200,80);ctx.fillStyle='#bf7645';d.alerts.forEach(x=>ctx.fillRect((x.from-d.start)*u,0,(x.to-x.from)*u,8));
ctx.fillStyle='#8bddc9';d.rows.forEach((x,j)=>ctx.fillRect(j*u,80,Math.max(u,1),-Math.min(70,3*(x.delta||0))));
ctx.fillStyle='white';ctx.fillRect((r.frame-d.start)*u,0,2,80);
el('detail').replaceChildren();r.crops.forEach(c=>put('detail',c.image,c.name));if(r.original)put('detail',r.original,'原始底片');
el('strip').replaceChildren();for(let j=Math.max(0,pos-6);j<=Math.min(rows.length-1,pos+6);j++){
let b=document.createElement('button'),img=new Image();img.src=rows[j].image;b.textContent=rows[j].shot+' F'+rows[j].frame;
b.append(img);b.onclick=()=>show(j);b.setAttribute('aria-current',String(j===pos));el('strip').append(b)}
const cur=el('strip').querySelector('[aria-current=true]');el('strip').scrollLeft=cur.offsetLeft-el('strip').offsetLeft-el('strip').clientWidth/2+cur.clientWidth/2}
document.onkeydown=e=>{if(!e.target.closest('input,select,textarea')&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();show(pos+(e.key==='ArrowRight'?1:-1))}};
let dirty=false;window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=''}};
el('save').onclick=()=>{const r=rows[pos],note=el('note').value.trim(),part=el('part').value.trim();if(!note||!part)return;
notes.push({id:'frame-'+crypto.randomUUID(),evidence:[r.frame,r.shot,r.take,r.source_frame,r.sha256],part,severity:el('level').value,note,status:'pending'});
dirty=true;el('note').value='';el('part').value='';el('level').value='阻断';el('list').textContent=notes.map(n=>'F'+n.evidence[0]+' '+n.severity+' '+n.part+' '+n.note).join('\n')};
el('export').onclick=()=>{let a=document.createElement('a');const data=s?{session:s.session,project:s.project,edit:s.edit,version:s.version,count:notes.length,notes}:notes;
a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.download=s?'review-receipt.json':'draft-notes.json';a.click();dirty=false};
show(0)</script></html>"""


def compare_marks(raw, marked, labels):
    """Compare sampling without altering or replacing the original alerts."""
    from h3lock import key
    must([row['sha256'] for row in raw['rows']]==[row['sha256'] for row in marked['rows']],
         'Changed input frames')
    before=key(raw)
    result=dict(automatic=evaluate(raw,labels), assisted=evaluate(marked,labels), raw_digest=before,
                marked_digest=key(marked), default_enabled=False)
    must(key(raw)==before,'Raw evidence changed')
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--session", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--trial", action="store_true", help="experimental assisted probes")
    args = parser.parse_args()
    result = extract(args.source, args.out, edit.load(args.config) if args.config else {},
                     args.root, edit.load(args.session) if args.session else None, trial=args.trial)
    if args.labels:
        edit.save(args.out/"metrics.json", evaluate(result, edit.load(args.labels)))
    print(args.out/"index.html")
