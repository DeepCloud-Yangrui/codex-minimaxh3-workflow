"""Frame-exact offline articulated blocking with separate world and camera tracks."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw, PngImagePlugin

from h3assets import need
from h3beats import visible_run
from h3pose import interpolate_pose
from h3review import preview_gaps


def validate_keys(keys, n):
    need(isinstance(keys, list) and keys and keys[0][0] == 0, "Missing origin")
    prev = -1
    for key in keys:
        need(len(key)==4 and type(key[0]) is int and prev<key[0]<n and
             all(type(x) in (int,float) and math.isfinite(x) for x in key), "Bad keyframe")
        prev = key[0]


def render_animatic(action, tracks, camera, cut):
    """All intervals are local half-open frames. Track positions are independent of framing."""
    n = action["frames"]
    need(type(n) is int and 0<n<=3600 and len(cut)==2 and all(type(k) is int for k in cut) and
         0<=cut[0]<cut[1]<=n, "Invalid cut range")
    w,h = camera.get("width",768), camera.get("height",448)
    lens = camera.get("keys", [[0,w/2,h/2,1]])
    validate_keys(lens,n)
    need(all(k[3]>0 for k in lens), "Invalid zoom")
    need(tracks and action["phases"], "Missing motion plan")
    for track in tracks.values():
        validate_keys(track["keys"],n)
        last = 0
        for j in track.get("attach",[]):
            need(last<=j["start"]<j["end"]<=n and j["parent"] in tracks, "Ambiguous grip")
            last = j["end"]
    for p in action["phases"]:
        need(0<=p["start"]<p["end"]<=n and 0<p["min_frames"]<=p["end"]-p["start"]
             and p["regions"] and set(p["regions"])<=set(tracks), "Invalid phase "+p["id"])
    rows, defects = [], []
    def flag(frame, reason, region):
        if not any(d['reason']==reason and d.get("region")==region for d in defects):
            defects.append(dict(frame=frame,reason=reason,region=region))

    prop=action.get("prop")
    for t in range(n):
        world,grips={},[]
        def point(name, path):
            need(name in tracks and name not in path, "Missing parent or cycle: "+name)
            if name in world:
                return world[name]
            track=tracks[name]
            v=interpolate_pose(track["keys"], t)
            parent=track.get("parent")
            for bind in track.get("attach",[]):
                if bind["start"]<=t<bind["end"]:
                    parent,v=bind["parent"],bind["offset"]
                    if parent==prop:
                        grips.append(name)
            if parent:
                origin=point(parent,path+[name])
                v=[round(a+b,5) for a,b in zip(v,origin)]
            world[name]=list(v)
            if rows and math.dist(rows[-1]["world"][name][:2],v[:2])>track.get("max_step",24):
                flag(t,"jump",name)
            return v
        for name in tracks:
            point(name,[])
        for name,node in tracks.items():
            if node.get("arm"):
                a,b=world[node["arm"]],world[name]
                world[name+"_elbow"]=[round(.6*a[0]+.4*b[0],4),round(.5*(a[1]+b[1])+64,4),0]
        cx,cy,scale=interpolate_pose(lens,t)
        image,visible,hidden={},{},{}
        masks=[m for m in camera.get("masks",[]) if m["start"]<=t<m["end"]]
        for name,(x,y,a) in world.items():
            u,v=round((x-cx)*scale+w/2,3),round((y-cy)*scale+h/2,3)
            image[name]=[u,v,a]
            state="visible" if 0<=u<w and 0<=v<h else "outside"
            for m in masks:
                x0,y0,x1,y1=m["rect"]
                if x0<=u<x1 and y0<=v<y1 and m["z"]>tracks.get(name,{}).get("z",0):
                    state="occluded"
            if state=="visible":
                visible[name]=True
            else:
                hidden[name]=state
        if t and prop in world:
            for k in visible:
                if k in rows[-1]["hidden"] and k in rows[-1]["grips"] and k not in grips:
                    flag(t,"changed_during_occlusion",k)
        gap=None
        if "table" in action:
            gap=round(action["table"]-world[prop][1]-action["prop_radius"],3)
            if gap<0:
                flag(t,"penetration",prop)
            if gap>0 and (not grips or rows and set(rows[-1]["grips"])-set(grips)):
                flag(t,"unsupported",prop)
        if action.get("goal")=="support" and not grips:
            flag(t,"unsupported",prop)
        stages=[p["id"] for p in action["phases"] if p["start"]<=t<p["end"]]
        rows.append(dict(frame=t,phase=stages,world=world,image=image,grips=sorted(grips),
                         zoom=scale,camera=[cx,cy,scale],hidden=hidden,visible=sorted(visible),
                         gap=gap,masks=masks,selected=cut[0]<=t<cut[1]))
    coverage=[]
    for p in action["phases"]:
        start,end=p["start"],p["end"]
        count=visible_run(rows,p["regions"],start,end,cut)
        first=next((r["frame"] for r in rows[start:end]
                   if not r["selected"] or set(p["regions"])-set(r["visible"])),None)
        coverage.append(dict(id=p["id"],start=start,end=end,minimum=p["min_frames"],
                             visible=count,first_missing=first))
    defects.extend(preview_gaps(coverage))
    goal=action["goal"]
    selected=rows[slice(*cut)]
    start,last=selected[0]["world"],selected[-1]["world"]
    if goal=="turn":
        for marker in ("head","shoulder"):
            if abs(last[marker][2]-start[marker][2])<action.get("turn_by",30):
                flag(cut[1]-1,"turn",marker)
    if goal=="nod" and not any(d["reason"]=="coverage" for d in defects):
        down=max(r["world"]["head"][1] for r in selected)-start["head"][1]
        if down<4 or abs(last["head"][1]-start["head"][1])>2:
            flag(cut[1]-1,"return","head")
    if goal=="support" and not any(len(r["grips"])>1 for r in selected):
        flag(cut[1]-1,"missing_cohold",prop)
    if goal=="place" and (selected[-1]["gap"]!=0 or selected[-1]["grips"]):
        flag(cut[1]-1,"unsettled",prop)
    if goal=="still":
        need(action.get("still_reason"),"Still hold needs a reason")
    elif len(selected)>1 and all(r["world"]==start for r in selected):
        flag(cut[0],"frozen",action["subject"])
    return dict(shot_id=action["shot_id"],width=w,height=h,fps=camera.get("fps",24),
                tracks=tracks,rows=rows,coverage=coverage,cut=cut,issues=sorted(defects,key=lambda x:x["frame"]),
                ready=not defects,review_only=True,performance_verified=False)


def draw(row, report, marked):
    from h3plan import font
    w,h=report["width"],report["height"]
    image=Image.new("RGB",(w,h),"#EDE7D9")
    d=ImageDraw.Draw(image)
    d.rectangle((0,0,w,48),fill="#CFDCD5")
    d.rectangle((0,h-83,w,h),fill="#DAD6C7")
    d.polygon([(495,45),(705,45),(590,326),(378,326)],fill="#F8F3E6")
    d.line((0,h-82,w,h-82),fill="#BAB6A7",width=2)
    pts=row["image"]
    scale=row["zoom"]
    def box(x,y,a,b):
        return (x-a*scale,y-b*scale,x+a*scale,y+b*scale)
    def line(a,b,ink,size):
        d.line((a[0],a[1],b[0],b[1]),ink,max(1,round(size*scale)))
    def ink_for(name):
        return "#274F6D" if report["tracks"][name].get("tone")=="blue" else "#21685F"
    for name,p in sorted(report["tracks"].items(),key=lambda item:item[1].get("z",0)):
        x,y,angle=pts[name]
        kind=p["shape"]
        if kind=="table":
            d.rectangle((max(0,x-128*scale),y,w,h),fill="#B09473")
            d.line((x-128*scale,y,w,y),fill="#785E46",width=5)
        if kind=="shoulder":
            rad=(float(angle)/180)*math.pi
            span=79*scale*math.cos(rad)
            d.rounded_rectangle((x-span,y-13*scale,x+span,y+270*scale),radius=20,fill=ink_for(name))
            line([x,y],[x+42*math.sin(rad)*scale,y+15*scale],"#A7D0BC",4)
            for hand,node in report["tracks"].items():
                if node.get("arm")!=name:
                    continue
                palm=pts[hand]
                elbow=pts[hand+"_elbow"]
                line([x,y+14*scale],elbow,ink_for(name),34)
                line(elbow,palm,"#D39D77",23)
                d.ellipse(box(*elbow[:2],17,17),fill=ink_for(name))
        if kind=="head":
            side=math.sin(math.radians(angle))
            d.ellipse(box(x,y,46,53),fill="#D6A47D")
            d.chord(box(x,y-11*scale,47,46),180,355,fill="#293E47")
            d.ellipse(box(x+29*side*scale,y+3*scale,5,5),fill="#20323B")
            line([x+30*side*scale,y+12*scale],[x+56*side*scale,y+14*scale],"#835644",4)
        if kind in ("parcel","cup"):
            if kind=="cup":
                d.ellipse(box(x+47*scale,y,24,25),outline="#68969A",width=8)
            d.rounded_rectangle(box(x,y,70 if kind=="parcel" else 49,40),radius=5,
                                fill="#C49254" if kind=="parcel" else "#7FA9AB",outline="#795B45",width=2)
            d.rectangle(box(x+22*scale,y-11*scale,11,29),fill="#2476BE")
        if kind=="hand":
            d.ellipse(box(x,y,21,11),fill="#E8B895",outline="#975F44",width=2)
            if marked and name in row["grips"] and name in row["visible"]:
                d.ellipse(box(x,y,5,5),fill="#DAF346")
    for m in row["masks"]:
        d.rectangle(m["rect"],fill="#807561")
    if marked:
        d.rectangle((0,0,w,39),fill="#173644")
        d.text((16,7),f'{report["shot_id"]}    F{row["frame"]:03d}     {" / ".join(row["phase"])}',font=font(17),fill="white")
        d.rectangle((0,h-35,w,h),fill="#173644")
        vis=", ".join(row["hidden"]) or "none"
        d.text((14,h-30),f'{"IN CUT" if row["selected"] else "TRIM"}    hidden {vis}    grip {", ".join(row["grips"]) or "-"}    gap {row["gap"]}',font=font(15),fill="#D9ECE6")
    return image


def save_review(im,path):
    meta=PngImagePlugin.PngInfo()
    meta.add_text("h3_review_only","1")
    im.save(path,pnginfo=meta)


def export(report, out, painter=draw):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    w,h=report["width"],report["height"]
    rows=report["rows"]
    indices=sorted({0,len(rows)-1}|{p["start"] for p in report["coverage"]})
    strip=Image.new("RGB",(3*w//2,math.ceil(len(indices)/3)*h//2),"#EDE7D9")
    for kind in ("plain","marked"):
        folder=out/kind
        folder.mkdir()
        args=["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pix_fmt","rgb24","-s",f"{w}x{h}",
              "-framerate",str(report["fps"]),"-i","-","-an","-c:v","libx264","-threads","2",
              "-pix_fmt","yuv420p","-crf","17",str(folder/"preview.mp4")]
        with subprocess.Popen(args,stdin=subprocess.PIPE) as proc:
            for row in rows:
                image=painter(row,report,kind=="marked")
                proc.stdin.write(image.tobytes())
                if row["frame"] in indices:
                    save_review(image,folder/f'F{row["frame"]:04d}.png')
                    if kind=="marked":
                        idx=indices.index(row["frame"])
                        strip.paste(image.resize((w//2,h//2)),(idx%3*w//2,idx//3*h//2))
            proc.stdin.close()
            need(proc.wait()==0, "Previsualization export failed")
    save_review(strip,out/"contact-strip.png")
    with (out/"occlusions.csv").open("w",newline="",encoding="utf-8-sig") as fp:
        writer=csv.writer(fp)
        writer.writerow(["frame","phase","hidden","selected"])
        for row in rows:
            writer.writerow([row["frame"],"/".join(row["phase"]),json.dumps(row["hidden"]),row["selected"]])
    raw=json.dumps(report,ensure_ascii=False,sort_keys=True)
    (out/"preview-map.json").write_text(raw,encoding="utf8")
    (out/"preview.sha256").write_text(hashlib.sha256(raw.encode()).hexdigest(),encoding="ascii")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("spec",help="JSON input or demo6, demo7, demo9, demo11, demo12")
    p.add_argument("out",type=Path)
    args=p.parse_args()
    if args.spec.startswith("demo") and args.spec[4:].isdigit():
        from h3blocking import exercise
        spec=exercise(int(args.spec[4:]))
    else:
        spec=json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    rehearsal=render_animatic(**spec)
    export(rehearsal,args.out)
    print(rehearsal["shot_id"],rehearsal["issues"])


def perspective_preview(number, out):
    """Render the selected high-risk rehearsal by projecting 3D points."""
    from h3space import rehearse, draw as draw_perspective
    report = rehearse(number)
    export(report, out, draw_perspective)
    return report
