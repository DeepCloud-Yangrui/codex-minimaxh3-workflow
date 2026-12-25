"""Extra observations on h3assets events. Never infer what an occlusion hid."""
from h3assets import need, inside


def text(value):
    return isinstance(value, str) and value.strip()


def contact_set(support):
    return {(c["owner"], c["hand"], c["pad"]) for c in support["contacts"]}


def changed(old, new, action):
    problems = []
    reason = new.get("basis", {})
    omitted = reason.get("kind") == "omit"
    if (action in ("observe", "carry", "hold", "reappear", "grip") and not omitted
            and contact_set(old) != contact_set(new)):
        problems.append("接触点改变，缺换握或交接动作")
    direction = old.get("facing")
    if direction and new.get("facing") and direction != new["facing"]:
        if reason.get("kind") not in ("camera", "rotate", "omit"):
            problems.append(f'朝向 {direction} → {new["facing"]}，缺转动或机位依据')
    for who, look in new.get("looks", {}).items():
        for field, label in (("hair", "发型"), ("costume", "服装")):
            previous = old.get("looks", {}).get(who, {}).get(field)
            if previous and look.get(field) and previous != look[field]:
                if not (reason.get("kind") == "costume" and reason.get("owner") == who):
                    problems.append(f"{who}{label}由 {previous} 变为 {look[field]}，需核对身份或版本")
    return problems


def extend(previous, event, state):
    """Validate a full contact snapshot. Hidden observations retain only the last known snapshot."""
    action = event["action"]
    old = previous.get("support")
    support = event.get("support", {})
    need(isinstance(support, dict) and text(event.get("source")), "需接触记录及画面依据")
    if action in ("occluded", "offscreen"):
        need(support.get("visibility") == action and set(support) == {"visibility"},
             "只有完全遮挡或出画可记为未知，局部仍需登记看见的接触点")
        state["support"] = old or {}
        state["support_visibility"] = "unknown"
        return state
    need(previous.get("support_visibility") != "unknown" or action == "reappear",
         "上次出画或完全遮挡，须以 reappear 重新核对")
    visibility = support.get("visibility")
    need(visibility in ("visible", "partial"), "每次可见记录须声明 visible 或 partial")
    need(not (state.get("airborne") and action != "throw"), "先松再接，中间无手或表面支撑")
    basis = support.get("basis", {})
    need(isinstance(basis, dict), "过渡依据格式错误")
    if basis:
        need(basis.get("kind") in ("camera", "rotate", "costume", "omit") and text(basis.get("reason")),
             "需明确机位、转动、换装或省略原因")
        if basis["kind"] == "omit":
            need(basis.get("confirmed") is True and text(basis.get("reviewer")), "动作省略未获具名确认")
    contacts = support.get("contacts")
    need(isinstance(contacts, list), "请逐手登记接触点")
    need("facing" not in support or text(support["facing"]), "画面朝向为空")
    looks = support.get("looks", {})
    need(isinstance(looks, dict) and all(
        text(who) and isinstance(record, dict) and record and
        all(k in ("hair", "costume") and text(v) for k, v in record.items())
        for who, record in looks.items()), "发型、衣服需按人物填写")
    primary, seen = [], set()
    for c in contacts:
        need(isinstance(c, dict) and text(c.get("owner")) and text(c.get("hand")) and text(c.get("pad"))
             and c.get("role") in ("primary", "assist", "touch"), "需写人物、自身左右手、接触部位和承托方式")
        need("point" not in c or inside(c["point"]), "接触点坐标超界")
        key = c["owner"], c["hand"]
        need(key not in seen, "同一只手重复记录")
        seen.add(key)
        if c["role"] == "primary":
            primary.append(key)
    expected = [(state["owner"], state["hand"])] if state.get("owner") else []
    need(primary == expected, "主要承托人与已知左右手不符，先核对交接、换握或重现")
    if "surface" in support:
        need(support["surface"] == state.get("location"), "所在表面与落点不符")
    if old:
        problems = changed(old, support, action)
        if action == "touch":
            before = next((c for c in old["contacts"] if c["role"] == "primary"), None)
            after = next((c for c in contacts if c["role"] == "primary"), None)
            if before and after and before["pad"] != after["pad"]:
                problems.append("触碰不能替代主手换握")
        if action in ("handoff", "regrip"):
            incoming = next(c for c in contacts if c["role"] == "primary")
            overlap = any((c["owner"], c["hand"], c["pad"]) ==
                          (incoming["owner"], incoming["hand"], incoming["pad"]) and c["role"] == "assist"
                          for c in old["contacts"])
            same_hand = previous.get("owner") == state["owner"] and previous.get("hand") == state["hand"]
            if not (overlap or (same_hand and action == "regrip") or previous.get("location")
                    or basis.get("kind") == "omit"):
                problems.append("换手前未见接收方托住，请补共同承托或经确认的省略")
        need(not problems, "，".join(problems))
    known = dict((old or {}).get("looks", {}))
    for who, record in looks.items():
        known[who] = {**known.get(who, {}), **record}
    snapshot = dict(support, looks=known, surface=state.get("location"))
    if old and "facing" not in snapshot and old.get("facing"):
        snapshot["facing"] = old["facing"]
        snapshot["facing_unseen"] = True
    state.update(support=snapshot, support_visibility=visibility)
    return state


def summarize(trace, shots):
    """Periods are half open in local frames, never extended across a cut or a rejected observation."""
    periods, joins, latest = [], [], {}
    lengths = {s["shot_id"]: s.get("edit_frames") for s in shots}
    for row in trace:
        e = row["event"]
        if "support" not in e and "support" not in row["before"]:
            continue
        obj, sid = e["asset_id"], e["shot_id"]
        old = latest.get(obj)
        if old and old["shot_id"] == sid:
            old["end_exclusive"] = e["frame"]
        if old and old["shot_id"] != sid:
            flags = []
            left, right = old["observed"], e.get("support", {})
            if isinstance(left, dict) and isinstance(right, dict):
                try:
                    flags = changed(left, right, e["action"])
                except (AttributeError, KeyError, TypeError):
                    flags.append("缺少完整的两侧画面记录")
            if not (old["accepted"] and row["accepted"]):
                flags.append("含未采纳的观察，需看原帧")
            if any(not isinstance(x, dict) or x.get("visibility") != "visible" for x in (left, right)):
                flags.append("遮挡或出画，不能证明画外动作")
            joins.append(dict(asset_id=obj, left=[old["shot_id"], old["start"]],
                              right=[sid, e["frame"]], review=flags))
        period = dict(asset_id=obj, shot_id=sid, start=e["frame"], end_exclusive=lengths[sid],
                      observed=e.get("support"), accepted=row["accepted"], source=e.get("source"))
        periods.append(period)
        latest[obj] = period
    return dict(periods=periods, joins=joins)


def scene_trace(scene,cuts,observations):
    from h3state import trace_states
    return trace_states(scene,cuts,observations)


def changes(rows, confirmed):
    """A re-review next to a changed shot does not invalidate its neighbour's own evidence."""
    keys = list(rows)
    invalid = [k for k in keys if k in confirmed and rows[k]["status"] != "ready"]
    return dict(recheck=invalid, retained=[k for k in keys if rows[k]["status"] == "ready"],
                joins=[[a,b] for a,b in zip(keys, keys[1:]) if a in invalid or b in invalid],
                final_review="required" if invalid else "not_evaluated")


def note_draft(issue, cuts, hashes, timeline_frame, uid):
    """Bind an observation to verified cut evidence before opening the existing notes workflow."""
    from h3notes import evidence
    ev = evidence(cuts, hashes, timeline_frame)
    need(ev[1] == issue["shot_id"], "复核帧不属于问题所在镜头")
    return dict(id=uid, severity="建议" if issue["level"]=="review" else "阻断", status="pending",
                part="接戏", note=issue["reason"], evidence=ev)
