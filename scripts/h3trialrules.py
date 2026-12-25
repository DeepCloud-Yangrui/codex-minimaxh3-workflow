"""Trial facts shared by cost reporting and the dispatch gate. No content approval."""
from pathlib import Path
import re
from subprocess import CalledProcessError

from studio import require


def archive_verified(archive):
    from h3edit import probe, sha
    index = archive.get("indices")
    source = archive.get("source")
    digest = archive.get("sha256")
    if not (isinstance(source,str) and Path(source).is_absolute()
            and isinstance(digest,str) and re.fullmatch("[0-9a-f]{64}",digest)
            and isinstance(index,list) and len(index)==archive["frames"]
            and all(type(i) is int and i>=0 for i in index)
            and index==sorted(set(index))):
        return False
    try:
        path = Path(source)
        return path.is_file() and sha(path)==digest and index[-1]<probe(path)[3]
    except (OSError,ValueError,CalledProcessError,KeyError):
        return False


def check(t, item, note, cut):
    if item["status"] == "failed":
        return "fail", "execution failed"
    if item["status"] != "success" or not note or note.get("revoked"):
        return "pending", "missing result or active review"
    if (not all(isinstance(note.get(k), str) and note[k].strip() for k in ("actor", "reason"))
            or not item.get("sha256") or note.get("sha256") != item["sha256"]
            or not cut.get("revision") or note.get("revision") != cut["revision"]):
        return "pending", "changed material or review"
    if note.get("decision") == "fail":
        return "fail", note["reason"]
    if note.get("decision") != "pass" or any(note.get(k) is not True for k in ("quality", "continuity")):
        return "pending", "quality or continuity not checked"
    bounds = note.get("range")
    selected = cut.get("frames", {}).get(item["key"])
    if not (isinstance(bounds, list) and len(bounds) == 2 and all(type(n) is int for n in bounds)
            and 0 <= bounds[0] < bounds[1] <= item["frames"] and isinstance(selected, list)
            and selected and all(type(n) is int and bounds[0] <= n < bounds[1] for n in selected)):
        return "pending", "missing frame map or out of range"
    archive = t.get("archive")
    old = 0
    if archive is not None:
        if not (isinstance(archive, dict) and type(archive.get("frames")) is int
                and 0 < archive["frames"] < t["frames"] and archive_verified(archive)
                and archive == note.get("archive")):
            return "pending", "unverified old segment"
        old = archive["frames"]
    if len(selected)+old != t["frames"]:
        return "pending", "target length not met"
    if selected != list(range(selected[0],selected[0]+len(selected))):
        if (selected != t.get("retime") or sorted(selected) != selected
                or (len(set(selected)) == 1 and (t["events"] or not t.get("static")))):
            return "pending", "unapproved retime"
    points = note.get("events", {})
    if not isinstance(points,dict) or any(type(points.get(e)) is not int or points[e] not in selected
                                           for e in t["events"]):
        return "pending", "required action not visible in cut"
    if "action" in t:
        from h3action import trial
        status,message=trial(t["action"], note, t["frames"])
        if status!="pass":
            return status,message
    if t.get("requires_action_review"):
        from h3actionreview import verify_trial
        return verify_trial(t,item,note,selected)
    return "pass", note["reason"]


def decide(plan, attempts, evidence, cut):
    """Consume ledger order, never file order or time of review."""
    shots = plan["shots"]
    require(len(set(shots)) == len(shots) and set(shots) == set(plan["targets"]), "Invalid plan")
    first = dict.fromkeys(shots, "not_shot")
    available, reasons, seen, pending = {}, {}, set(), []
    images = videos = 0
    for item in attempts:
        sid, key = item["shot"], item["key"]
        require(key not in seen and sid in first and key.split("/")[0]==sid, "Unexpected attempt")
        seen.add(key)
        images += item["images"]
        videos += item["video"]
        if not item["video"] or not item.get("dispatched", True):
            continue
        parts = key.split("/")
        require(len(parts)==3, "Expected shot/take/attempt")
        target = plan["targets"][sid]
        purpose = item.get("purpose")
        main = purpose=="primary" and parts[1]==target["take"] and not item.get("retry_of")
        if purpose=="comparison" or (not main and first[sid]=="not_shot"):
            reasons[key] = "comparison or no primary yet"
            continue
        if not main and not (purpose=="repair" or (item.get("retry_of") and purpose=="primary"
                                                   and parts[1]==target["take"])):
            reasons[key] = "not a registered primary or repair"
            continue
        if main and first[sid]!="not_shot":
            raise ValueError("Second primary "+sid)
        state, reasons[key] = check(target, item, evidence.get(key), cut)
        if main:
            first[sid] = state
        if state=="pass":
            available.setdefault(sid,[]).append(key)
        elif state=="pending":
            pending.append(key)
    require(set(evidence)<=seen, "Unknown review")
    require(images<=plan["images"] and videos<=plan["video"], "Over budget")
    return dict(first_pass=first, numerator=list(first.values()).count("pass"), denominator=len(first),
                available=available, pending=pending, reasons=reasons,
                pending_shots=[k for k in shots if first[k]=="not_shot"],
                images=images, videos=videos, remaining_images=plan["images"]-images,
                remaining_video=plan["video"]-videos, ready_for_next_group=False,
                formal_approval=False, content=dict.fromkeys(shots,"pending"))
