"""Review what must be visible before making pictures. No media or approvals are written."""
import argparse
from pathlib import Path
import re

from h3assets import read_project, load, write, need


def words(x):
    return isinstance(x, str) and bool(x.strip())


def names(x):
    return isinstance(x, list) and all(words(v) for v in x)


def mentions(text, term):
    """Return the actual clause for a positive literal mention. Handle local negation only."""
    for part in re.split(r"[。；，、,.!?\n]", text):
        for m in re.finditer(re.escape(term), part, flags=re.I):
            before = part[:m.start()].rstrip()
            if not re.search(r"(?:不|未|无|别|尚未|没有|不要|禁止|不可|不能|并非|不再|避免|去掉|"
                             r"\bno|\bnot|\bnever|\bwithout)(?:出现|显示|画出|画|看到|有|任何|再|先)*$",
                             before, flags=re.I):
                return part.strip()
    return ""


def camera_notes(camera):
    return [dict(level="pending",field="camera_plan",reason=reason)
            for reason in camera["issues"]]


def audit(shot, option):
    """Review intended states separately from the observed pixels and camera blocking."""
    sid = shot["shot_id"]
    issues = []
    card = shot.get("intent")
    beats = shot.get("action_beats", {})
    if not isinstance(beats, dict):
        beats = {}
    preview = dict(shot_id=sid, action_beats=beats, issues=issues,
                   suggest=dict(goal=shot.get("purpose", ""), audience=shot.get("cause", ""),
                                props=[], allowed=[], states=[], cues=[]))

    def issue(level, where, why, observed=""):
        issues.append(dict(level=level, field=where, reason=why, observed=observed))

    if "action" in shot:
        from h3action import compile_actions
        try:
            preview["action"]=compile_actions(shot,shot["action"])
        except ValueError as err:
            issue("error","action",str(err))
    if not isinstance(card, dict):
        issue("pending", "intent", "缺意图表，请补录，不能自动签收")
        return preview
    for phase in ("prepare", "drive", "contact", "recover"):
        if not words(beats.get(phase)):
            issue("pending", "action_beats."+phase, "补齐动作阶段")
    for field in ("goal", "audience"):
        if not words(card.get(field)):
            issue("pending", "intent."+field, "缺少人物目标或观众需看懂的变化")
    for field in ("props", "allowed"):
        if not names(card.get(field)):
            issue("pending", "intent."+field, "请列明关键道具和允许变化，没有时填空数组")
    if "revision" in card:
        rev = card["revision"]
        if not isinstance(rev, dict) or not all(words(rev.get(k)) for k in ("actor", "before", "reason")):
            issue("pending", "intent.revision", "改戏要写修改人、原要求和原因")
        else:
            issue("choice", "intent.revision", "改戏，重新确认意图及涉及的接缝", rev)
    prompts = dict(first=shot.get("image_prompt", card.get("first_text", "")),
                   video=option.get("video_prompt", "。".join(str(v) for v in beats.values())),
                   last=shot.get("last_image_prompt", card.get("last_text", "")))
    preview.update(prompts=prompts, intent=card)
    states = card.get("states")
    if not isinstance(states, list) or not states:
        issue("pending", "intent.states", "至少一条主动作的起止状态")
        states = []
    seen = set()
    for i, state in enumerate(states):
        label = f"intent.states[{i}]"
        if not isinstance(state, dict) or not all(words(state.get(k)) for k in ("subject","key","start","end","first")):
            issue("pending", label, "缺少主体、属性、起点、落点或首图声明")
            continue
        key = state["subject"]+"."+state["key"]
        if key in seen:
            issue("error", label, f"{key} 重复定义")
        seen.add(key)
        for slot, goal in (("first","start"),("last","end")):
            if slot=="last" and not prompts["last"] and slot not in state:
                continue
            if state.get(slot)!=state[goal]:
                issue("error", label+"."+slot, f"{key} 应为「{state[goal]}」，核对 {goal}", state.get(slot))
        # Compare explicit state declarations to related free-text clauses as well.
        if state["start"]!=state["end"] and words(prompts["first"]):
            clause = mentions(prompts["first"], state["end"])
            if clause and not mentions(prompts["first"], state["start"]):
                issue("pending", "action_beats.prepare / first",
                      f"{key} 起始须为「{state['start']}」，首图疑似已到「{state['end']}」", clause)
    cues = card.get("cues")
    if not isinstance(cues, list) or not cues:
        issue("pending", "intent.cues", "请列出必要的提示依据")
        cues = []
    for i, cue in enumerate(cues):
        label = f"intent.cues[{i}]"
        if (not isinstance(cue,dict) or cue.get("slot") not in tuple(prompts)
                or not words(cue.get("why")) or not names(cue.get("any",[]))
                or not names(cue.get("avoid",[])) or not (cue.get("any") or cue.get("avoid"))):
            issue("pending", label, "缺检查位置、原因、必要词或排除词")
            continue
        slot = cue["slot"]
        text = prompts[slot]
        if not words(text):
            issue("pending", label+"."+slot, "没有可复核的提示词，"+cue["why"])
            continue
        for term in cue.get("avoid", []):
            found=mentions(text,term)
            if found:
                issue("error", label+"."+slot, cue["why"]+f"，发现「{term}」", found)
        if cue.get("any") and not any(mentions(text,v) for v in cue["any"]):
            issue("pending", label+"."+slot, cue["why"]+"，缺少 "+"/".join(cue["any"]), text)
    return preview


def check(shot, option):
    row=audit(shot,option)
    failed=[f"{x['field']} {x['reason']} {x['observed']}" for x in row["issues"] if x["level"]!="choice"]
    need(not failed, shot["shot_id"]+" "+" | ".join(failed))
    return row


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("board")
    ap.add_argument("--spec",required=True)
    ap.add_argument("--out",type=Path,required=True)
    a=ap.parse_args()
    b=read_project(a.root,a.board)
    opts=load(a.root,a.spec)["shots"]
    rows=[audit(s,opts.get(s["shot_id"],{})) for s in b["shots"]]
    write(a.out,dict(shots=rows,submitted=0))
    return 2 if any(x["level"]!="choice" for row in rows for x in row["issues"]) else 0


if __name__=="__main__":
    raise SystemExit(main())
