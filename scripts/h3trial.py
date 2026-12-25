"""Count a directed trial from the real ledger. No dispatch, approval, or scoring by inference."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from studio import read, require


def inventory(path):
    """Use the debit log, including uncertain dispatches, never the winning takes alone."""
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        plan = json.loads(db.execute("SELECT data FROM plan WHERE id=1").fetchone()[0])
        import h3runplan
        plan = h3runplan.current(db) or plan
        dispatch = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatches'").fetchone():
            dispatch = {r[0]:r[1:] for r in db.execute(
                "SELECT attempt,state,purpose,predecessor,details FROM dispatches")}
        rows = db.execute("SELECT attempt,shot,video,images,output FROM tasks ORDER BY rowid").fetchall()
    records = []
    for key,shot,video,images,out in rows:
        folder = Path(out)
        item = dict(key=key,shot=shot,video=video,images=images,status="unknown")
        records.append(item)
        if key in dispatch:
            state,purpose,previous,details = dispatch[key]
            item.update(purpose=purpose, dispatched=state!="reserved", retry_of=previous)
            if state=="reserved":
                continue
        if not all((folder/f).is_file() for f in ("receipt.json","tasks.json")):
            continue
        tag = read(folder/"receipt.json")["tag"]
        matching = [t for t in read(folder/"tasks.json")["tasks"] if t["batch_id"]==tag and
                    t["project_id"]==plan["project"] and t["sequence_id"]==plan["sequence"] and
                    "/".join(t[k] for k in ("shot_id","take_id","attempt_id"))==key]
        require(len(matching)==1, "Unmatched attempt "+key)
        t = matching[0]
        require(t["stage"]==("all" if video else "frames"), "Wrong stage "+key)
        if key in dispatch:
            meta = json.loads(details)
            require(meta["tag"] in (None,tag) and purpose==t["purpose"],"Dispatch mismatch")
            require(state in ("sent",t["status"]),"Changed dispatch outcome")
            packed = meta.get("packed")
            if packed and t.get("recipe_sha256"):
                require(packed["recipe"]==t["recipe_sha256"],"Changed recipe")
        item.update(status=t["status"],purpose=t["purpose"],batch=tag)
        if video and t["status"]=="success":
            prefix = t["prefix"]
            require(prefix in read(folder/"receipt.json")["names"] and
                    (folder/prefix).resolve().parent==folder.resolve(), "Bad take path")
            movie = folder/prefix/"take.mp4"
            if not movie.is_file():
                item["status"] = "missing"
                continue
            digest = hashlib.sha256(movie.read_bytes()).hexdigest()
            require(digest==t["source_sha256"], "Changed take "+key)
            item.update(sha256=digest,frames=t["frames"])
    return plan,records


def evaluate(plan, records, notes, first, cut=None):
    if plan.get("targets"):
        from h3trialrules import decide
        return decide(plan, records, notes, cut or {})
    shots = plan["shots"]
    require(shots and len(set(shots))==len(shots) and first and set(first)<=set(shots), "Bad trial groups")
    first_pass, usable, reviewed = {}, {}, {}
    images = videos = 0
    for item in records:
        sid = item["shot"]
        key = item["key"]
        require(sid in shots, "Unexpected shot")
        images += item["images"]
        videos += item["video"]
        if not item["video"]:
            continue
        note = notes.get(key)
        if item["status"]=="success" and note is not None:
            require(note.get("sha256")==item["sha256"] and note.get("actor") and note.get("reason"),
                    "Need matching review evidence "+key)
            state = note["decision"]
            require(state in ("pass","fail","pending"), "Invalid decision")
            start,end = note["range"]
            require(type(start) is int and type(end) is int and 0<=start<end<=item["frames"],"Bad range")
            reviewed[key] = note
        else:
            state = "fail" if item["status"]=="failed" else "pending"
        purpose = item.get("purpose", "primary")
        if purpose=="comparison" or item.get("dispatched") is False:
            continue
        if purpose=="primary" and not item.get("retry_of"):
            first_pass.setdefault(sid,state)
        if state=="pass" and sid in first_pass:
            usable.setdefault(sid,[]).append(key)
    require(set(notes)==set(reviewed), "Unknown, missing, or failed take in reviews")
    reserve = [s for s in shots if s not in first_pass]
    require(images<=plan["images"] and videos+len(reserve)<=plan["video"],"Over budget")
    return dict(first_pass={s:first_pass.get(s,"not_shot") for s in shots},
                numerator=list(first_pass.values()).count("pass"),denominator=len(shots),
                available=usable,reviewed=reviewed,records=records,
                ready_for_next_group=bool(reserve) and all(s in usable for s in first) and
                    all(t["status"] in ("success","failed") for t in records),
                pending_shots=reserve,spare_video=plan["video"]-videos-len(reserve),
                remaining_images=plan["images"]-images,images=images,videos=videos,
                formal_approval=False)


def cost_inventory(ledger):
    """Index debits independently from downloads. Keep missing attempts in the denominator."""
    plan, rows = inventory(Path(ledger)) if isinstance(ledger, (str, Path)) else ledger
    debits = {}
    for item in rows:
        key = item['key']
        require(key not in debits and key.split('/')[0] == item['shot'] and
                item['shot'] in plan['shots'], 'Wrong or duplicate debit '+key)
        require(type(item['video']) is int and item['video'] in (0,1) and
                type(item['images']) is int and item['images'] >= 0 and
                item['video'] + item['images'] > 0, 'Bad debit quantity '+key)
        debits[key] = item
    for field in ('video','images'):
        require(sum(x[field] for x in debits.values()) <= plan[field], 'Over budget '+field)
    return plan, debits


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("ledger",type=Path)
    p.add_argument("reviews",type=Path)
    p.add_argument("--cut",type=Path,help="selected source frames by attempt and edit revision")
    p.add_argument("--first",nargs="+",required=True)
    p.add_argument("--out",type=Path,required=True)
    a = p.parse_args()
    plan, records = inventory(a.ledger)
    result = evaluate(plan, records, read(a.reviews), a.first, read(a.cut) if a.cut else None)
    with a.out.open("x",encoding="utf8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(result["numerator"],"/",result["denominator"],"next group",result["ready_for_next_group"])


if __name__=="__main__":
    main()
