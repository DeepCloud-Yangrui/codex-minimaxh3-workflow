"""One local project. Retrieval and reporting never have a dispatch side effect."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile

from h3project import ident
from h3runplan import digest, binding
from studio import require, read


def write(path,data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,delete=False) as f:
        json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
    os.replace(f.name,path)


def record(root,step,state,detail=""):
    require(state in ("pending","done","blocked"),"Unknown state")
    with (Path(root)/"events.jsonl").open("a",encoding="utf8") as f:
        f.write(json.dumps(dict(step=step,state=state,detail=detail),ensure_ascii=False)+"\n")


def init(root):
    """Produce an offline rehearsal with a real local asset, not an approval."""
    from PIL import Image, ImageDraw
    from h3action import compile_actions
    from h3camera import propose_shots
    root=Path(root)
    root.mkdir(parents=True)
    shot=root/"S001"
    shot.mkdir()
    im=Image.new("RGB",(192,128),"#e0f0ef")
    d=ImageDraw.Draw(im)
    d.rectangle((0,91,191,127),fill="#604533")
    d.rectangle((63,51,129,90),fill="#cc9038")
    im.save(shot/"sample.png")
    action=compile_actions(dict(shot_id="S001",edit_frames=48),
        dict(subject="box",goal="desk support",phases=[
            dict(id="hold",start=0,end=48,min_frames=8,regions=["base"],result="resting")]))
    from h3edit import sha
    parts=dict(action=action,camera=propose_shots(action,{},24),
               image=dict(path="sample.png",sha256=sha(shot/"sample.png")),
               support=dict(plane="table",point=[96,91]),review=dict(status="demo",actor=None))
    for field,data in parts.items():
        write(shot/(field+".json"),data)
    spec=dict(mode="A",revision="1",shots={"S001":{k:digest(v) for k,v in parts.items()}})
    write(root/"project.json",dict(spec,fingerprint=digest(spec)))
    record(root,"init","done")
    return check(root)


def project(root):
    spec=read(Path(root)/"project.json")
    require(spec.pop("fingerprint",None)==digest(spec),"Changed project. Restore the reviewed revision")
    require(spec["mode"] in ("A","B","C") and spec["shots"],"Empty project")
    for sid in spec["shots"]:
        ident(sid)
    return spec


def check(root):
    from h3edit import sha
    root=Path(root)
    spec=project(root)
    issues=[]
    for sid,parts in spec["shots"].items():
        for k,expected in parts.items():
            ident(k)
            p=root/sid/(k+".json")
            try:
                data=read(p)
                require(digest(data)==expected,"changed "+k)
                if k=="image":
                    source=(p.parent/data["path"]).resolve()
                    require(source.is_relative_to(root.resolve()) and sha(source)==data["sha256"],"image changed")
                if k=="action":
                    require(data["shot_id"]==sid,"action mismatch")
                if k=="support":
                    require(data.get("plane") and len(data["point"])>=2,"missing support")
                if k=="review":
                    require(spec["mode"]=="A" or (data.get("actor") and data.get("status")=="ready"),"review")
            except (OSError,ValueError,KeyError,TypeError) as exc:
                issues.append(dict(shot=sid,field=k,file=p.relative_to(root).as_posix(),reason=str(exc),
                                   next="补齐并重核 "+sid+"/"+k+".json 后运行 workflow check",charge=0))
    return dict(issues=issues,mode=spec["mode"],sent=0,revision=spec["revision"])


def resume(root):
    out=check(root)
    root=Path(root)
    states={}
    for line in (root/"events.jsonl").read_text("utf8").splitlines():
        row=json.loads(line)
        states[row["step"]]=row
    out["pending"]=[r for r in states.values() if r["state"]!="done"]
    out["unknown"]=[]
    if (root/"quota.sqlite").exists():
        from h3trial import inventory
        plan,rows=inventory(root/"quota.sqlite")
        require(plan.get("digest")==project(root).get("plan_digest"),"Wrong project ledger")
        out["unknown"]=[r["key"] for r in rows if r["status"] not in ("failed","success")]
    out["next"]=("先查原回执，按原目录取回" if out["unknown"] else
                 out["issues"][0]["next"] if out["issues"] else
                 "核查未结束步骤 "+out["pending"][0]["step"] if out["pending"] else
                 "workflow report 可生成离线报告" if out["mode"]=="A" else "按已批准分组运行预检")
    return out


def pilot_status(study,trial):
    """Recompute the pilot limit from observed debits. Never accept a saved report as a grant."""
    from h3pilot import decide_progress
    if not isinstance(study["criteria"],dict) or study["criteria"].get("denominator")!=12:
        return None
    active={v["shot"] for v in trial["attempts"]}
    groups=study["plan"]["groups"]
    phase=next((g["id"] for g in reversed(groups) if active.intersection(g["shots"])),groups[0]["id"])
    return decide_progress(study,trial,phase)


def current_trial(root,plan,rows):
    from h3trialrules import decide
    notes=read(root/"reviews.json") if (root/"reviews.json").is_file() else {}
    cut=read(root/"cut.json") if (root/"cut.json").is_file() else {}
    return decide(plan,rows,notes,cut)


def report(root):
    import h3trial
    root=Path(root)
    out=resume(root)
    out.update(images=0,video=0,labor_minutes=None,formal_rate=None)
    ledger=root/"quota.sqlite"
    if ledger.exists():
        plan,rows=h3trial.inventory(ledger)
        out["images"]=sum(r["images"] for r in rows)
        out["video"]=sum(r["video"] for r in rows)
        out["attempts"]=rows
        out["trial"]=current_trial(root,plan,rows)
        pilot=pilot_status(read(root/"study.json"),dict(out["trial"],attempts=rows))
        if pilot:
            out["pilot"]=pilot
            if pilot["state"]=="stop":
                out["next"]="已经触发停拍。保留原始回执，停止新增请求"
        out["repair_count"]=sum(r["video"] and r.get("purpose")=="repair" for r in rows)
        out["remaining"]=[plan["video"]-out["video"],plan["images"]-out["images"]]
        out["approved_duration"]=None
    write(root/"report.json",out)
    return out

def recover(root,step,actor,reason):
    """Only clear a local stop after checking debit history. Never dispatch or refund here."""
    import sqlite3
    from h3trial import inventory
    root=Path(root)
    ident(step)
    require(actor.strip() and reason.strip(),"Operator and recovery reason required")
    require(any(r["step"]==step for r in resume(root)["pending"]),"No matching interrupted step")
    ledger=root/"quota.sqlite"
    plan,rows=inventory(ledger)
    require(project(root)["plan_digest"]==plan["digest"],"Wrong ledger")
    with closing(sqlite3.connect(ledger.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        paid={k for k,output in db.execute("SELECT attempt,output FROM tasks")
              if Path(output).resolve()==(root/step).resolve()}
    require(all(r["status"] in ("success","failed") for r in rows if r["key"] in paid),
            "Unknown dispatch, retrieve its receipt first")
    require(bool(paid) or not (root/step/"tasks.json").exists(),"Unmatched receipt, review the ledger")
    record(root,step,"done",dict(actor=actor,reason=reason,paid=sorted(paid)))
    return resume(root)


def validate_input(task, path, sid, spec, plan, study):
    from h3edit import sha
    from h3runplan import binding
    require(task.get("_runplan")==binding(plan) and sid in spec["shots"],"Wrong binding")
    if task["identity"]["purpose"]=="primary":
        require(task.get("video_seed")==study["seeds"][sid],"Primary seed changed")
    for field in ("width","height","fps"):
        if field in study["criteria"]:
            expected=study["criteria"][field]
            require(task.get(field)==expected,"Study mismatch "+field)
    if task.get("guides") or task.get("refs"):
        receipt=read(path.with_suffix(".guides.json"))
        require(receipt.get("job")==digest(task) and receipt.get("actor") and receipt.get("ready") is True,
                "Binding review required")
        for item in task.get("guides",[]):
            require(receipt["inputs"][item["image"]]==sha(path.parent/item["image"]),"Changed guide")

def enroll(root,study,actions,packets):
    """Build an isolated production project. No registration of an offline study."""
    from h3study import verify
    from h3quota import initialize
    from h3runplan import register
    from h3camera import propose_shots
    from copy import deepcopy
    import h3action
    study=verify(study)
    require(study["mode"] in ("B","C"),"A is offline")
    p=deepcopy(study["plan"])
    require(set(p["shots"])==set(actions)==set(packets),"Shot mismatch")
    parts={}
    for sid,t in p["targets"].items():
        a=actions[sid]
        require(a["shot_id"]==sid and a["frames"]==t["frames"] and
                [v["id"] for v in a["phases"]]==t["events"] and
                digest({k:v for k,v in a.items() if k!="digest"})==a["digest"],"Unbound action "+sid)
        t["action"]=a
        camera=propose_shots(a,packets[sid].get("space",{}),24)
        require(not camera.get("issues"),"Camera review "+sid)
        require(set(packets[sid])>={"support","review"},"Missing blocking review "+sid)
        parts[sid]=dict(action=a,camera=camera,support=packets[sid]["support"],review=packets[sid]["review"])
        if packets[sid].get("preview"):
            parts[sid]["preview"]=packets[sid]["preview"]
    require([p["video"],p["images"]]==study["primary"],"Unapproved budget")
    p.pop("digest")
    root=Path(root)
    root.mkdir(parents=True)
    ledger=root/"quota.sqlite"
    initialize(ledger,p["project"],p["sequence"],p["shots"],p["video"],p["images"])
    p=register(ledger,p)
    for sid,group in parts.items():
        for key,data in group.items():
            write(root/sid/(key+".json"),data)
    spec=dict(mode=study["mode"],revision=str(p["revision"]),study=study["fingerprint"],
              plan_digest=p["digest"],shots={sid:{k:digest(v) for k,v in row.items()} for sid,row in parts.items()})
    write(root/"study.json",study)
    write(root/"project.json",dict(spec,fingerprint=digest(spec)))
    record(root,"init","done")
    return check(root)


def reuse_in_project(root,parents):
    """Accept explicit completed local batches. The transfer catalog rechecks identity and hashes."""
    result=[]
    for candidate in parents:
        folder=Path(candidate).resolve()
        require(folder.parent==Path(root).resolve() and (folder/"receipt.json").is_file()
                and (folder/"tasks.json").is_file() and read(folder/"receipt.json").get("budgeted") is True,
                "Select a completed managed batch from this project")
        result.append(folder)
    return result


def dispatch(root,jobs,stage,out,gpus=(),parallel=1,reuse=()):
    import studio
    from h3trial import inventory
    from h3study import verify
    from h3edit import sha
    root=Path(root).resolve()
    spec=project(root)
    require(spec["mode"] in ("B","C") and stage in ("frames","all"),"Offline or wrong stage")
    study=verify(read(root/"study.json"))
    require(study["fingerprint"]==spec["study"],"Changed study")
    pre=resume(root)
    require(not (pre["unknown"] or pre["issues"] or pre["pending"]),"Resolve workflow checks first")
    ledger=root/"quota.sqlite"
    plan,rows=inventory(ledger)
    require(plan["digest"]==spec["plan_digest"],"Wrong ledger")
    status=pilot_status(study,dict(current_trial(root,plan,rows),attempts=rows))
    if status:
        require(status["state"]!="stop","Pilot stopped: "+", ".join(status["reasons"]))
        require(not status["unknown"],"Resolve original dispatch first")
    ident(out)
    require(jobs and 1<=parallel<=8,"Batch size")
    for path in map(Path,jobs):
        task=read(path)
        sid=task["identity"]["shot_id"]
        validate_input(task,path,sid,spec,plan,study)
        require(task["frames"]==read(root/sid/"camera.json")["gen_frames"],"Check shot handles")
        if stage=="all":
            require(task["mode"] in ("existing_first_frame","existing_first_last_frame"),
                    "Check actual start and end images before video")
            review=read(Path(path).with_suffix(".review.json"))
            require(review.get("actor") and review.get("reason") and review.get("ready") is True and
                    review["job"]==digest(task),"Stale video review")
            for k in ("first_frame_image","last_frame_image"):
                if task.get(k):
                    require(review["images"][k]==sha(Path(path).parent/task[k]),"Changed approved input")
    args=argparse.Namespace(cmd="run",jobs=list(map(Path,jobs)),ledger=ledger,stage=stage,out=root/out,
                            parallel=parallel,detach=True,film=False,gpus=list(gpus),reuse=reuse_in_project(root,reuse))
    record(root,out,"pending","check original dispatch before retry")
    try:
        studio.launch(args)
    except Exception:
        record(root,out,"blocked","核对预留和任务回执，无自动补发")
        raise
    record(root,out,"done","sent, use fetch")
    return str(root/out)


def main(argv):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=["init","check","next","resume","report","enroll","send","recover"])
    parser.add_argument("root",type=Path)
    parser.add_argument("--package",type=Path)
    parser.add_argument("--jobs",nargs="+",type=Path)
    parser.add_argument("--stage",choices=["frames","all"])
    parser.add_argument("--out")
    parser.add_argument("--parallel",type=int,default=1)
    parser.add_argument("--reuse",type=Path,action="append",default=[])
    parser.add_argument("--gpus",type=int,nargs="+",choices=range(8))
    parser.add_argument("--actor",default="")
    parser.add_argument("--reason",default="")
    a=parser.parse_args(argv)
    if a.operation=="enroll":
        require(a.package,"Reviewed study package required")
        data=read(a.package)
        value=enroll(a.root,data["study"],data["actions"],data["packets"])
    elif a.operation=="recover":
        value=recover(a.root,a.out,a.actor,a.reason)
    elif a.operation=="send":
        value=dispatch(a.root,a.jobs,a.stage,a.out,a.gpus or [],a.parallel,a.reuse)
    else:
        value={"init":init,"check":check,"next":resume,"resume":resume,"report":report}[a.operation](a.root)
    print(json.dumps(value,ensure_ascii=False,indent=2))
