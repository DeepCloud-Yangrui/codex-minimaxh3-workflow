"""Blind comparison of two takes. Human proposals are never release decisions."""
import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

from PIL import Image

from h3edit import decode, load, must, probe, save, sha


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def camera_options(report):
    """Projected video counts, kept separate from blind measured comparisons."""
    primary=report["primary"]
    return [dict(name=option["name"],requests=option["requests"],
                 extra_video=option["requests"]-primary["requests"],measured=False)
            for option in [primary,*report["alternatives"]]]


def timeline(takes, event=None):
    """Use all native frame boundaries in integer ticks. No stretched or held tails."""
    hz = math.lcm(*(t["fps"] for t in takes))
    step = [hz // t["fps"] for t in takes]
    for t in takes:
        must(t["fps"] in (24, 30) and t["frames"] > 0, "expected 24 or 30 fps")
        for name, idx in t.get("anchors", {}).items():
            must(name.strip() and type(idx) is int and 0 <= idx < t["frames"], "event bounds")
    paired = bool(event and all(event in t.get("anchors", {}) for t in takes))
    anchors = [t["anchors"][event] if paired else 0 for t in takes]
    ticks = sorted({(j-a)*s for t, a, s in zip(takes, anchors, step) for j in range(t["frames"]+1)})
    rows = []
    for tick in ticks[:-1]:
        pair = []
        for t, a, s in zip(takes, anchors, step):
            idx = tick//s+a
            pair.append(idx if 0 <= idx < t["frames"] else None)
        rows.append(dict(tick=tick, pair=pair))
    return dict(hz=hz, end=ticks[-1], event=event, aligned=paired, rows=rows)


def numeric(n):
    return type(n) in (int, float) and math.isfinite(n) and n >= 0


def advice(history, kind, routes):
    """Only compare declared single-variable pairs in the same shot class."""
    seen, valid, conflicts = {}, [], []
    for item in history:
        if item["kind"] != kind or set(item["routes"]) != set(routes) or item.get("controlled") is not True:
            continue
        k = tuple(item[f] for f in ("project", "sequence", "shot", "seed"))
        must(type(k[3]) is int and all(k[:3]), "missing historical ID")
        must(item["winner"] in [None, *routes] and set(item["failed"]) <= set(routes)
             and item["winner"] not in item["failed"], "inconsistent history")
        if k in seen:
            if seen[k] != item:
                conflicts.append(k)
            continue
        seen[k] = item
        valid.append(item)
    wins = Counter(r["winner"] for r in valid if r["winner"])
    summary = []
    for route in routes:
        costs = [r.get("gpu_seconds", {}).get(route) for r in valid]
        failures = sum(route in r["failed"] for r in valid)
        summary.append(dict(route=route, wins=wins[route], failures=failures, attempts=len(valid),
                            failure_rate=failures/len(valid) if valid else None,
                            mean_seconds=(sum(costs)/len(costs) if costs and all(map(numeric, costs))
                                          else None)))
    shots = len({k[:3] for k in seen})
    seeds = len({k[3] for k in seen})
    reason = "无稳定优势，保留两种拍法"
    candidate = None
    if conflicts:
        reason = "历史记录冲突，请先核对"
    elif shots < 3 or seeds < 3:
        reason = "同类镜头或种子不足 3 个，仅供试拍"
    elif all(r["mean_seconds"] is not None for r in summary):
        a, b = sorted(summary, key=lambda r: -r["wins"])
        if a["wins"] > len(valid)/2 and a["failures"] <= b["failures"] and a["mean_seconds"] <= b["mean_seconds"]:
            candidate = a["route"]
            reason = "该拍法多数胜出，失败次数和平均耗时未增加，可做下一次小样"
    else:
        reason = "耗时记录不全，保留人工比较"
    prompt = {"face": "表情镜头先试首帧", "endpoint": "收尾位置固定先试首尾帧",
              "contact": "接触或遮挡试关键姿势，保留无引导对照",
              "identity": "多人物身份难保持可手动试多参考，同时保留简化对照"}.get(
                  kind, "先试最少必要条件，逐项加入参考")
    return dict(shots=shots, seeds=seeds, pairs=len(valid), routes=summary, trial=candidate, pilot=prompt,
                reason=reason, conflicts=conflicts, auto_select=False)


def eligibility(takes):
    return [t["take"] for t in takes if t.get("blockers") == [] and t.get("reviewed") is True]


def observation(pair, judgment):
    """Bind one human comparison to both candidates, without accepting a take."""
    clean = dict(pair)
    pid = clean.pop("pair_id")
    must(pid == judgment.get("pair_id") == digest(clean), "历史比较已改变")
    takes = pair["takes"]
    a, b = takes
    routes = [t["route"] for t in takes]
    fields = ("model", "board", "width", "height", "fps", "frames", "seed", "prompt", "fixed_refs")
    must(all(a[key] is not None and a[key] == b[key] for key in fields) and
         all(t[k] == pair[k] for t in takes for k in ("project", "sequence", "shot")),
         "本组镜头、提示词或种子不同")
    must(not pair["difference"] and len(set(routes)) == 2 and a["sha256"] != b["sha256"],
         "拍法对照条件有差异，不能计入胜率")
    must(len(eligibility(takes))==2 and all(numeric(t.get("seconds")) for t in takes),
         "阻断未解、复核或耗时不全")
    must(len(judgment.get("blind", [])) == 2 and all(
        isinstance(s, str) and s.strip() for s in [*judgment["blind"],judgment.get("actor"),
                                                    judgment.get("reason")]), "缺少盲看或复核记录")
    winner = judgment["winner"]
    must(winner in ("A", "B", "tie", "neither"), "不可判不计比较")
    failed = judgment.get("failed", [])
    must(set(failed) <= set(routes), "失败拍法不在本组")
    return dict(project=pair["project"], sequence=pair["sequence"], shot=pair["shot"], kind=pair["kind"],
                seed=a["seed"], routes=routes, controlled=True, failed=failed,
                winner=routes["AB".index(winner)] if winner in ("A","B") else None,
                gpu_seconds={t["route"]:t["seconds"] for t in takes},
                variable=pair["variable"], input_id=digest([a[k] for k in (
                    "model","board","width","height","fps","frames","prompt","fixed_refs")]))


def experiment(observations, kind, routes, variable):
    """Use a complete 3 × 3 design before suggesting a route. No auto-selection."""
    history = []
    for item in observations:
        try:
            row = observation(item["pair"], item["judgment"])
        except (ValueError, TypeError, KeyError):
            result = advice([], kind, routes)
            result.update(reason="比较记录缺失、存在阻断或对照条件不一致，仅看样本")
            return result
        if row["kind"] == kind and set(row["routes"]) == set(routes) and row["variable"] == variable:
            history.append(row)
    result = advice(history, kind, routes)
    candidate = result["trial"]
    result["trial"] = None
    groups = {(r["project"],r["sequence"]) for r in history}
    inputs = {(r["shot"],r["input_id"]) for r in history}
    if (len(groups) != 1 or len(inputs) != 3 or len(history) != 9 or
            (result["shots"],result["seeds"],result["pairs"]) != (3,3,9)):
        result["reason"] = "待补同类三镜各三个共用种子的九对独立盲看，不能据此推荐"
    elif candidate:
        wins = Counter(r["shot"] for r in history if r["winner"] == candidate)
        if sum(n>=2 for n in wins.values()) >= 2:
            result["trial"] = candidate
        else:
            result["reason"] = "胜出集中在个别镜头，保留两种拍法"
    return result


def alignable(take):
    """Legacy numeric hints may prompt review but cannot establish action synchronization."""
    from h3events import event_anchor
    result = dict(take, anchors={})
    for name, record in take.get("actual_events", {}).items():
        if record.get("stage") != "verified" or record.get("end") != record.get("start", -2)+1:
            continue
        x, y, w, h = record["box"]
        must(x+w <= take["width"] and y+h <= take["height"], "动作区域超出底片")
        result = event_anchor(result, record, name)
    return result


def compare(config, out, *, edit_anchors=False):
    takes = config["takes"]
    must(len(takes) == 2 and len({t["take"] for t in takes}) == 2, "two distinct takes")
    must(all(t["take"].strip() and t["route"].strip() for t in takes), "missing take or route")
    for k in ("project", "sequence", "shot"):
        must(all(t[k] == config[k] and t[k] for t in takes), "different "+k)
    must(config["variable"].strip() and config["kind"].strip(), "declare a variable and shot kind")
    items = []
    event_names = set()
    for t in takes:
        p = Path(t["path"])
        w, h, fps, frames = probe(p)
        must(fps in (24, 30) and 0 < frames <= (432 if edit_anchors else 345), "candidate frame rate or length")
        actual = sha(p)
        must(t.get("sha256", actual) == actual, "candidate changed")
        must(t.get("seconds") is None or numeric(t["seconds"]), "invalid cost")
        info = dict(t, width=w, height=h, fps=fps, frames=frames, sha256=actual)
        event_names.update(t.get("anchors", {}))
        event_names.update(t.get("actual_events", {}))
        if edit_anchors:
            info["anchors"] = t["edit_anchors"]
            event_names.update(info["anchors"])
        else:
            info = alignable(info)
        if "keep" in t:
            from h3handles import required
            required(t["keep"], frames)
        items.append(info)
    a, b = items
    differences = [k for k in ("model", "board", "width", "height", "fps", "frames", "seed",
                               "prompt", "fixed_refs")
                   if k not in a or k not in b or a[k] != b[k] or a[k] is None]
    clocks = [timeline(items)]
    for event in sorted(event_names):
        clocks.append(timeline(items, event))
    history = experiment(config.get("observations", []), config["kind"],
                         [t["route"] for t in items], config["variable"])
    if config.get("history"):
        legacy = advice(config["history"], config["kind"], [t["route"] for t in items])
        history["legacy_pairs"] = legacy["pairs"]
        history["reason"] += "。旧统计仅供回看"
    if a["route"] == b["route"]:
        differences.append("same_route")
    if differences or len(eligibility(items)) < 2 or a["sha256"] == b["sha256"]:
        history["trial"] = None
        history["reason"] += "。当前有不可比条件、相同底片或未通过项，不推荐替换"
    result = dict(project=config["project"], sequence=config["sequence"], shot=config["shot"],
                  takes=items, kind=config["kind"], difference=differences, variable=config["variable"], clocks=clocks,
                  eligible=eligibility(items), history=history, selected=None)
    result["pair_id"] = digest(result)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    for letter, take in zip("AB", items):
        p = Path(take["path"])
        (out/letter).mkdir()
        size = take["width"], take["height"]
        for i, data in enumerate(decode(p, *size, take["frames"])):
            Image.frombytes("RGB", size, data).save(out/letter/f"{i}.png", compress_level=2)
        must(sha(p) == take["sha256"], "changed during export")
    save(out/"pair.json", result)
    view = dict(result, takes=[{k: v for k, v in t.items() if k not in ("path", "prompt", "fixed_refs", "actual_events")}
                               for t in items])
    js = json.dumps(view, ensure_ascii=False).replace("<", r"\u003c")
    (out/"index.html").write_text(HTML.replace("@DATA@", js), encoding="utf8")
    return result


def refresh(pair, context):
    """Prepare a replacement input for planning and stats without touching live decisions."""
    from copy import deepcopy
    import h3stats

    records = deepcopy(context["records"])
    spec = deepcopy(context["spec"])
    project, sequence, sid = pair["project"], pair["sequence"], pair["shot"]
    must(records["project_id"] == project and records["sequence_id"] == sequence and
         context["project"] == project and context["sequence"] == sequence, "wrong project or sequence")
    affected = {sid}
    jobs = context["tasks"]
    while True:
        more = {r["shot_id"] for r in jobs if affected.intersection(r["depends_on"])} - affected
        if not more:
            break
        affected.update(more)
    for k in affected:
        spec.get("selected", {}).pop(k, None)
    changed = False
    for task in records["tasks"]:
        if task["shot_id"] in affected:
            if task["shot_id"] == sid:
                changed = True
            task.pop("selected_frames", None)
    must(changed, "unknown shot in records")
    records["delivery_confirmed"] = False
    for field in ("delivery_frames", "delivery_fps"):
        records.pop(field, None)
    return dict(waiting=sorted(affected-{sid}), refreshed_spec=spec,
                refreshed_records=records, estimate=h3stats.summarize(records))


def propose(pair, choice, current, context=None):
    """Recheck live inputs before exporting a proposed trim or withdrawal."""
    data = dict(pair)
    pid = data.pop("pair_id")
    must(pid == digest(data) == choice["pair_id"], "wrong comparison")
    must(choice["actor"].strip() and choice["reason"].strip(), "reviewer and reason required")
    action = choice["action"]
    must(action in ("trim", "neither", "withdraw"), "unknown proposal")
    selected = None
    impact = []
    if action == "trim":
        t = next((x for x in pair["takes"] if x["take"] == choice["take"]), None)
        must(t and t["take"] in eligibility(pair["takes"]), "pending or blocked take")
        must(all(current[k] == pair[k] for k in ("project", "sequence", "shot")), "wrong shot")
        fresh = [x for x in current["takes"] if x["take"] == t["take"]]
        must(len(fresh) == 1 and eligibility(fresh), "new or unknown blockers")
        now = fresh[0]
        must(all(now[k] == pair[k] for k in ("project", "sequence", "shot")) and
             sha(now["path"]) == t["sha256"], "source changed")
        start, end = choice["from"], choice["to"]
        must(type(start) is int and type(end) is int and 0 <= start < end <= t["frames"], "trim bounds")
        must(now.get("keep", []) == t.get("keep", []) and
             now.get("actual_events", {}) == t.get("actual_events", {}), "动作记录已变，请重审")
        must(all(start <= a < b <= end for a,b in t.get("keep", [])), "选段会截断必须保留的动作")
        selected = dict(take=t["take"], source_sha256=t["sha256"], source_fps=t["fps"],
                        source_frames=list(range(start, end)))
    else:
        impact = ["refresh_costs", "recheck_dependent_tasks", "review_cut_and_selection"]
    return dict(pair_id=pid, project=pair["project"], sequence=pair["sequence"], shot=pair["shot"],
                action=action, actor=choice["actor"], reason=choice["reason"],
                proposal=selected, invalidate=impact, status="pending", release_approved=False,
                preview=refresh(pair, context) if context is not None else None,
                observations=choice.get("blind", []))

HTML = r"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>候选盲看</title><style>
body{background:#0f2130;color:#e7eef2;font:16px system-ui;max-width:1400px;margin:2vw auto;padding:0 14px}
main{display:grid;grid-template-columns:1fr 1fr;gap:16px}section{min-width:0}img{display:block;width:100%;height:100%;object-fit:contain}
figure{aspect-ratio:2/1;background:#071720;margin:0}button,input,select,textarea{padding:9px;border-radius:4px;border:none;margin:4px}
button{cursor:pointer;background:#81dfc8}textarea{width:89%;min-height:60px}#slider{width:96%}aside{color:#ffc887}
pre{white-space:pre-wrap}h2{font-weight:500}
@media(max-width:650px){main{grid-template-columns:1fr}}
</style><h2 id="title"></h2>
<select id="clock"></select><button id="prev">前一帧</button><button id="play">播放 / 暂停</button><button id="next">后一帧</button>
<select id="rate"><option value="1">原速</option><option value=".25">四分之一速</option></select><span id="time"></span>
<main><section><figure><img id="A" alt="该时刻无画面"></figure><p id="infoA"></p>
<textarea id="textA" placeholder="A 的身份、方向、接触、回收、情绪、可剪区间"></textarea></section>
<section><figure><img id="B" alt="该时刻无画面"></figure><p id="infoB"></p>
<textarea id="textB" placeholder="B 的身份、方向、接触、回收、情绪、可剪区间"></textarea></section></main>
<input type="range" id="slider" min="0" value="0"><aside id="align"></aside>
<p>左右键按任一底片的下一个采样时刻查看。空白代表该条尚未开始或已经结束。播放速度受本机图像解码速度影响。</p>
<button id="reveal">先写两条观察，再看拍法和成本</button><aside id="warn"></aside>
<section id="details" hidden><pre id="cost"></pre>
<select id="pick"><option value="neither">两条都不用</option><option value="withdraw">撤回选用建议</option></select>
<input type="number" id="start" min="0" value="0" placeholder="起帧"><input type="number" id="end" min="1" placeholder="结束帧，不含">
<input id="actor" placeholder="复核人"><input id="why" placeholder="原因">
<button id="download">导出试剪建议</button>
<p>只有复核过且无阻断的底片才能供试剪。导出不会修改剪辑、审批或提交重拍。</p></section>
<script>
const d=@DATA@,el=id=>document.getElementById(id),slider=el('slider'),clock=el('clock');
let timer=0,i=0,c,base,stamp,blind;
el('title').textContent=d.shot+' / 两条候选 · 先看表演';
d.clocks.forEach((x,n)=>clock.add(new Option(x.event||'按首帧时间',n)));
function stop(){cancelAnimationFrame(timer);timer=0}
function show(j){i=Math.min(c.rows.length-1,Math.max(0,j));slider.value=i;let r=c.rows[i];
el('time').textContent=(r.tick/c.hz).toFixed(3)+' 秒';
r.pair.forEach((f,k)=>{let letter='AB'[k],img=el(letter),src=letter+'/'+f+'.png';
if(f===null){img.removeAttribute('src');img.style.visibility='hidden'}
else if(img.getAttribute('src')!==src){img.style.visibility='visible';img.src=src}
el('info'+letter).textContent=letter+' · '+(f===null?'无画面':'F'+f+' / '+d.takes[k].fps+' fps')})}
function reset(){stop();c=d.clocks[+clock.value];slider.max=c.rows.length-1;
el('align').textContent=c.aligned?'按同名动作对齐，0 秒为锚点':c.event?'缺少匹配动作，退回首帧时间，不代表动作对齐':'按首帧时间，未对齐动作';
show(c.rows.findIndex(x=>x.tick===0))}
function tick(t){let q=base+(t-stamp)*c.hz/1000*(+el('rate').value),j=i;
while(j+1<c.rows.length&&c.rows[j+1].tick<=q)j++;
if(j!==i)show(j);if(q<c.end)timer=requestAnimationFrame(tick);else stop()}
clock.onchange=reset;slider.oninput=()=>{stop();show(+slider.value)};el('rate').onchange=stop;
el('play').onclick=()=>{if(timer){stop();return}if(i===c.rows.length-1)show(0);
stamp=performance.now();base=c.rows[i].tick;timer=requestAnimationFrame(tick)};
function step(s){stop();show(i+s)}
el('prev').onclick=()=>step(-1);el('next').onclick=()=>step(1);
document.onkeydown=e=>{if(!e.target.closest('input,select,textarea')&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();step(e.key==='ArrowRight'?1:-1)}};
el('reveal').onclick=()=>{blind=['A','B'].map(k=>el('text'+k).value.trim());if(!blind.every(Boolean)){el('warn').textContent='请先填写 A 和 B 的观察。';return}
el('warn').textContent='';el('details').hidden=false;el('reveal').disabled=true;['A','B'].forEach(k=>el('text'+k).readOnly=true);
let lines=d.takes.map((t,k)=>{let ok=d.eligible.includes(t.take);if(ok)el('pick').add(new Option('试剪 '+'AB'[k],k));
return 'AB'[k]+' · '+t.route+' / '+(t.seconds==null?'耗时未知':t.seconds.toFixed(2)+' 秒')+' / 重试 '+(t.retries??'未知')+' / '+(ok?'可试剪':'待核或有阻断')+' / 必留区间 '+JSON.stringify(t.keep||[])});
lines.push('对照变量 '+d.variable,'不同或缺失条件 '+(d.difference.join(', ')||'无'),'可比历史 '+d.history.shots+' 镜 / '+d.history.seeds+' 个种子',d.history.reason);
if(d.history.trial)lines.push('可试拍 '+d.history.trial);else lines.push(d.history.pilot);
el('cost').textContent=lines.join('\n')};
el('download').onclick=()=>{const k=el('pick').value,t=d.takes[k],v={pair_id:d.pair_id,action:t?'trim':k,actor:el('actor').value.trim(),reason:el('why').value.trim(),blind};
if(!v.actor||!v.reason){el('warn').textContent='请填复核人和理由。';return}
if(t){let x=el('start').valueAsNumber,y=el('end').valueAsNumber;
if(!(t.keep||[]).every(([a,b])=>x<=a&&b<=y)){el('warn').textContent='该选段未保留完整动作。';return}
if(!(Number.isInteger(x)&&Number.isInteger(y)&&x>=0&&x<y&&y<=t.frames)){el('warn').textContent='试剪区间越界或为空。';return}
Object.assign(v,{take:t.take,from:x,to:y})}
el('warn').textContent='';let a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(v,null,2)],{type:'application/json'}));
a.download='trial.json';a.click()};
reset()</script></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="current candidate manifest")
    parser.add_argument("out", type=Path)
    parser.add_argument("--pair", type=Path)
    parser.add_argument("--choice", type=Path)
    parser.add_argument("--impact", type=Path, help="optional current stats and planning inputs")
    args = parser.parse_args()
    must(bool(args.pair) == bool(args.choice), "provide --pair and --choice together")
    if args.pair:
        save(args.out, propose(load(args.pair), load(args.choice), load(args.config),
                               load(args.impact) if args.impact else None))
    else:
        compare(load(args.config), args.out)
    print(args.out)
