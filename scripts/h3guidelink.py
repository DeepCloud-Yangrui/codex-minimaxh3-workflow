"""Bind reviewed inputs to actual source positions before packaging and charging."""
import argparse
import csv
from hashlib import sha256
from html import escape
import json
from pathlib import Path

from PIL import Image

from h3assets import digest, need, look_changes
from h3beats import reject_preview, review_only
from h3pose import source_anchors


def fingerprint(data):
    return sha256(json.dumps(data,sort_keys=True,allow_nan=False,separators=(",",":")).encode()).hexdigest()


def bind_guides(shot, frame_map, assets, mode):
    """Inputs are actual approved files. local is a retained frame, not a generated index."""
    need(mode in {"first_frame","first_last_frame","existing_first_frame",
                  "existing_first_last_frame","existing_first_generate_last_frame","ref2va"}, "未知输入模式")
    need(isinstance(assets,list) and assets, "请登记实际使用的输入")
    length=shot["gen_frames"]
    need(type(length) is int and 39<=length<=345 and (length-5)%17==0, "底片长度不合法")
    index=frame_map["source_frames"] if isinstance(frame_map,dict) else frame_map
    need(isinstance(index,list) and index and all(type(i) is int and 0<=i<length for i in index),
         "原帧表缺失或越界")
    rows,issues=[],[]
    guides=[a for a in assets if a["slot"]=="guide"]
    need(len(guides)<=16,"最多 16 个内部引导")
    source_anchors(index,[a["local"] for a in guides],length)
    count={}
    for entry in assets:
        slot=entry["slot"]
        need(slot in {"first","last","guide","reference","ref"} and
             (mode=="ref2va")== (slot=="ref"), "引导模式混用")
        need(entry.get("role") and entry.get("phase") and entry.get("approved") is True,"未核准的角色或动作图")
        need(not review_only(entry) and not any(entry.get(k) for k in ("text","arrows","collage","watermark")),
             "标注、文字或拼图不可送入模型")
        if "derived_from" in entry:
            need(entry.get("derived_approved") is True and entry.get("reviewer") and
                 entry.get("derived_from") and Path(entry["derived_from"]).resolve()!=Path(entry["path"]).resolve()
                 and digest(Path(entry["derived_from"]))==entry.get("parent_sha256"),
                 "派生物须独立导出、记录来源并复核")
        if slot=="reference":
            need(mode in ("first_frame","first_last_frame"),"首图参考与既有首图冲突")
        source=None
        local=entry.get("local")
        if slot in {"guide","first","last"}:
            if local is not None:
                need(type(local) is int and 0<=local<len(index),"局部帧号越界")
                source=index[local]
            elif slot!="guide":
                source=0 if slot=="first" else length-1
            need(slot!="first" or mode.startswith("existing") and source==0,"首图必须是原片开头")
            need(slot!="last" or mode=="existing_first_last_frame" and source==length-1,
                 "尾图必须是原片结尾")
        else:
            need(local is None,"参考图不得声称绑定精确帧")
        path=Path(entry["path"]).resolve()
        need(path.is_file() and entry["sha256"]==digest(path),"输入摘要已变化")
        if path.suffix.lower()==".mp4":
            need(slot=="ref","只有 ref2va 可以使用参考视频")
            kind="video"
        else:
            kind="image"
            reject_preview(path)
            with Image.open(path) as im:
                need(im.size==(shot["width"],shot["height"]) or slot in ("reference","ref"),
                     "输入尺寸与底片不一致")
                im.verify()
        key=kind if slot=="ref" else slot
        num=count.get(key,0)
        count[key]=num+1
        if key in {"first","last","reference"}:
            need(num==0,"重复绑定同一输入槽")
        elif slot=="ref":
            need(num<(9 if kind=="image" else 3),"参考数量超限")
        wire={"first":"first.png","last":"last.png","reference":"reference.png",
              "guide":f"pose{num}.png","image":f"ref{num}.png","video":f"motion{num}.mp4"}[key]
        issues.extend(look_changes(entry))
        rows.append(dict(entry,path=str(path),wire=wire,source=source,local=local))
    data=dict(shot=shot,mode=mode,frame_map=index,items=rows,ready=not issues,issues=issues)
    data["digest"]=fingerprint(data)
    return data


def read(path):
    source=Path(path).resolve()
    data=json.loads(source.read_text(encoding="utf-8-sig"))
    for entry in data["assets"]:
        for key in ("path","derived_from"):
            if key in entry:
                entry[key]=str((source.parent/entry[key]).resolve())
    if isinstance(data["frame_map"],str):
        data["frame_map"]=json.loads((source.parent/data["frame_map"]).read_text(encoding="utf-8-sig"))
    return bind_guides(**data)


def pin(path):
    report=read(path)
    need(report["ready"],"外观或方位未复核")
    return dict(spec=str(Path(path).resolve()),digest=report["digest"])


def check_job(job, root=None):
    """Reopen every input after packing. Never put the local approval file on the worker."""
    if "_guide_link" not in job:
        return
    binding=job["_guide_link"]
    need(isinstance(binding,dict) and binding.get("spec") and binding.get("digest"),"缺少引导绑定")
    report=read(binding["spec"])
    shot=report["shot"]
    need(report["ready"] and binding["digest"]==report["digest"],"引导版本已失效")
    need(shot["shot_id"]==job.get("identity",{}).get("shot_id",shot["shot_id"]) and
         shot["gen_frames"]==job["frames"] and report["mode"]==job["mode"] and
         (shot["width"],shot["height"])==(job["width"],job["height"]),"镜号、模式或画幅已改变")
    files={}
    for slot in ("first_frame_image","last_frame_image","reference_image"):
        if job.get(slot):
            files[slot.split("_")[0]+".png"]=job[slot]
    for i,g in enumerate(job.get("guides",[])):
        files[f"pose{i}.png"]=g["image"]
    count={"ref":0,"motion":0}
    for entry in job.get("refs",[]):
        isvideo=Path(entry["path"]).suffix.lower()==".mp4"
        slot,suffix=("motion",".mp4") if isvideo else ("ref",".png")
        files[f"{slot}{count[slot]}{suffix}"]=entry["path"]
        count[slot]+=1
    need(sorted(files)==sorted(row["wire"] for row in report["items"]),"输入槽已改变")
    need([g["frame_idx"] for g in job.get("guides",[])]==
         [r["source"] for r in report["items"] if r["slot"]=="guide"],"实际取帧已改变")
    for row in report["items"]:
        path=Path(files[row["wire"]])
        if root is not None or path.is_absolute():
            need((Path(root or ".")/path).resolve()==Path(row["path"]),"输入已更换")
    return report


def check_packed(job,assets):
    if "_guide_link" not in job:
        return
    report=check_job(job)
    expect={r["wire"]:(Path(r["path"]),r["sha256"]) for r in report["items"]}
    need(expect=={k:(Path(v).resolve(),digest(v)) for k,v in assets.items()},"封包前后输入不一致")


def export(report,out):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    (out/"bindings.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
    with (out/"anchors.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f)
        w.writerow(["role","phase","slot","local","source","sha256"])
        for row in report["items"]:
            w.writerow([row[k] for k in ("role","phase","slot","local","source","sha256")])
    lines=['<meta charset="utf-8"><h1>外观、方位和来源复核</h1>']
    for row in report["items"]:
        lines.append("<h2>"+escape(row["role"]+" / "+row["phase"])+"</h2>")
        if not row["path"].lower().endswith(".mp4"):
            lines.append('<img width="320" src="'+escape(Path(row["path"]).as_uri())+'">')
        lines.append("<pre>"+escape(json.dumps(row,ensure_ascii=False,indent=2))+"</pre>")
    lines.append("<pre>"+escape(json.dumps(report["issues"],ensure_ascii=False,indent=2))+"</pre>")
    (out/"look-board.html").write_text("\n".join(lines),encoding="utf8")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec",type=Path)
    p.add_argument("out",type=Path)
    args=p.parse_args()
    result=read(args.spec)
    export(result,args.out)
    print(result["ready"],result["digest"])
