"""Perspective design checks. Only declared geometry is measured, never inferred from pixels."""
import argparse
import math
from pathlib import Path
import shutil


def optional_renderer():
    path=shutil.which('blender')
    return dict(available=bool(path), renderer='Blender' if path else 'pinhole',
                install=False, independent_2d=True)


def rotate(p, degrees):
    x,y,z=p
    c,s=math.cos(math.radians(degrees)),math.sin(math.radians(degrees))
    return [c*x+s*z,y,-s*x+c*z]


def project(point,lens):
    """World +Y up and +Z forward. Pitch in degrees, positive looking up."""
    x,y,z=rotate([a-b for a,b in zip(point,lens.get("position",[0,0,0]))],-lens.get("yaw",0))
    a=math.radians(lens.get("pitch",0))
    z,y=z*math.cos(a)+y*math.sin(a),y*math.cos(a)-z*math.sin(a)
    f=lens.get("focal",600)
    if not math.isfinite(f) or f<=0:
        raise ValueError("Focal length must be positive pixels")
    cx,cy=lens.get("center",[lens.get("width",768)/2,lens.get("height",448)/2])
    if z<=1e-6:
        return None,z
    return [round(cx+f*x/z,4),round(cy-f*y/z,4)],z


def visibility(point,depth,lens,masks):
    if not point:
        return "outside"
    u,v=point
    if not (0<=u<lens.get("width",768) and 0<=v<lens.get("height",448)):
        return "outside"
    for m in masks:
        left,top,right,bottom=m["rect"]
        if left<=u<right and top<=v<bottom and 0<m["depth"]<depth:
            return "hidden"
    return "visible"


def project_scene(geometry, lens, transforms):
    """Compute landmark visibility and bottom-plane distance in the supplied coordinate system."""
    if not geometry.get("points") or not transforms:
        raise ValueError("No landmarks or transforms")
    evidence=geometry.get("evidence","design")
    calibrated=all(k in lens for k in ("center","focal","position"))
    trusted=calibrated and geometry.get("unit")=="mm" and (
        evidence=="design" or evidence=="measured" and geometry.get("calibration_id") and
        geometry.get("depth_source") and geometry.get("depth_verified") is True)
    rows=[]
    tolerance=geometry.get("tolerance",1)
    if not math.isfinite(tolerance) or tolerance<0:
        raise ValueError("Invalid contact tolerance")
    for t,frame in enumerate(transforms):
        camera={**lens,**frame}
        marks,vis,depth={},{},{}
        def body(v):
            return [a+b for a,b in zip(rotate(v,frame.get("turn",0)),frame.get("offset",[0,0,0]))]
        masks=frame.get("masks",[])
        for name,point in geometry["points"].items():
            uv,z=project(body(point),camera)
            marks[name]=uv
            depth[name]=round(z,5)
            vis[name]=visibility(uv,z,camera,masks)
        seen=sum(s=="visible" for s in vis.values())
        state=("full" if seen==len(vis) else "partial" if seen else
               "outside" if set(vis.values())=={"outside"} else "hidden")
        motion="unknown"
        support="unknown"
        gap=None
        issues=[]
        bottom=[body(p) for p in geometry.get("bottom",[])]
        if trusted and bottom and geometry.get("table") is not None:
            gap=round(min(point[1]-geometry["table"] for point in bottom),5)
            support="above" if gap>tolerance else "penetration" if gap < -tolerance else "contact"
            if support=="penetration":
                issues.append("penetration")
            if support=="contact":
                visible=any(visibility(*project(p,camera),camera,masks)=="visible" for p in bottom)
                if not visible:
                    issues.append("unseen_contact")
            motion=support
            if rows:
                old=rows[-1]
                if support=="contact":
                    motion="settled" if old["support"]=="contact" else "touch"
                if support=="above" and old["support"]=="contact":
                    motion="lift"
                elif support=="above" and gap<old["gap_mm"]:
                    motion="approach"
            if frame.get("release"):
                if support!="contact":
                    issues.append("release_before_support")
                else:
                    motion="release"
        elif bottom:
            issues.append("unverified_depth")
        rows.append(dict(frame=t,image=marks,depth=depth,front_to_back=sorted(depth,key=depth.get),
                         visibility=state,landmarks=vis,gap_mm=gap,support=support,motion=motion,issues=issues))
    return dict(rows=rows,calibrated=calibrated,evidence=evidence if trusted else "unknown",
                turned=abs(transforms[-1].get("turn",0)-transforms[0].get("turn",0))>=30,
                review_only=True)


def rehearse(number):
    from h3blocking import exercise
    from h3animatic import render_animatic
    board=render_animatic(**exercise(number))
    # The box is 280 x 160 x 200 mm. The support plane is Y=0.
    corners={f"b{i}":[x,y,z] for i,(x,y,z) in enumerate(
        [(x,y,z) for y in (-80,80) for z in (-100,100) for x in (-140,140)])}
    geometry=dict(unit="mm",points=corners,bottom=list(corners.values())[:4],table=0,tolerance=1)
    lens=dict(position=[0,458,-1390],pitch=-8,center=[384,220],focal=655,width=768,height=448)
    transforms=[]
    for row in board["rows"]:
        x,y,_=row["world"]["box"]
        # Recompose against the subject in world space, not a 2D warp.
        turn=(row["world"]["shoulder"][2]+36)*.51-17 if number==7 else -13
        u=(x-384)*2
        height=(338-y)*2
        offset=[u,height,40 if number!=7 else 80-120*math.sin(math.radians(turn))]
        transforms.append(dict(offset=offset,turn=turn,position=[0,458,-1390+700*(row["zoom"]-1)],
                               release=number==9 and row["frame"]==64))
    space=project_scene(geometry,lens,transforms)
    for row,transform,projected in zip(board["rows"],transforms,space["rows"]):
        cam={**lens,**transform}
        u,v,z=transform["offset"]
        theta=transform["turn"]
        def local(x,y,depth):
            return [a+b for a,b in zip([u,v,z],rotate([x,y,depth],theta))]
        def px(p):
            return project(p,cam)[0]
        pts=row["world"]
        points={}
        for k,(x,y,yaw) in pts.items():
            if k.endswith("_elbow") or k in ("surface","box"):
                continue
            points[k]=[(x-384)*2,(338-y)*2,195 if k in ("head","shoulder","left","seller") else -90]
        for k in ("hand","giver","other"):
            if k not in points:
                continue
            offset=row["world"][k][0]-row["world"]["box"][0]
            # Hands stay on their own vertical face, or the near underside, during contact.
            if k in row["grips"]:
                points[k]=local(max(-126,min(126,offset*2)),-50 if number==9 else -77,-111)
            elif number==9:
                progress=min(1,max(0,(row["frame"]-64)/19))
                x0=-114 if k=="hand" else 124
                points[k]=local(x0-progress*175,-50+progress*145,-111-progress*85)
            base=points[board["tracks"][k]["arm"]]
            wrist=points[k]
            # 2-link IK. The elbow plane points down except for a vertical reach.
            vec=[a-b for a,b in zip(wrist,base)]
            distance=max(.01,math.dist(base,wrist))
            axis=[x/distance for x in vec]
            down=[axis[1]*axis[i]-(i==1) for i in range(3)]
            length=math.hypot(*down) or 1
            sag=math.sqrt(max(0,344**2-(distance/2)**2))
            points[k+"_elbow"]=[(a+b)/2+sag*e/length for a,b,e in zip(wrist,base,down)]
        projected.update(joints_world=points, joints={k:px(p) for k,p in points.items()},
                         seal=[px(local(x,80,z)) for x,z in ((26,-100),(68,-100),(68,100),(26,100))],
                         table=[px([x,0,z]) for x,z in ((-180,-260),(860,-260),(860,430),(-180,430))],
                         heading=theta, camera_origin=cam["position"])
        row.update(projected)
    board.update(mode="perspective",model=lens,units="design mm",fallback_2d=True,source="geometric rehearsal")
    return board


def draw(row,report,marked):
    from PIL import Image,ImageDraw
    from h3plan import font
    im=Image.new("RGB",(768,448),"#EDE9DE")
    d=ImageDraw.Draw(im)
    pts=row["joints"]
    def line(a,b,ink,size):
        d.line([tuple(a),tuple(b)],ink,size)
    def oval(point,r,color):
        x,y=point
        d.ellipse([x-r,y-r,x+r,y+r],fill=color)
    def poly(points,color,edge=None):
        d.polygon([tuple(p) for p in points],fill=color,outline=edge)
    d.rectangle((0,290,768,448),fill="#CFDCD5")
    for i in range(-4,7):
        line([384+i*89,290],[384+i*152,448],"#B8C9C0",1)
    if report["shot_id"]=="S009":
        poly(row["table"],"#BC9C75","#937456")
    for name,head,color in [("left","seller","#315676"),("shoulder","head","#29695C")]:
        if name not in pts:
            continue
        x,y=pts[name]
        a=math.radians(row["world"][name][2])
        shoulder=math.cos(a)*62
        d.rounded_rectangle((x-shoulder,y-12,x+shoulder,y+232),radius=18,fill=color)
        oval(pts[head],42,"#D6A47D")
        x,y=pts[head]
        d.chord((x-45,y-47,x+45,y+29),180,360,fill="#293E47")
        yaw=math.sin(math.radians(row["world"][head][2]))
        oval([x+27*yaw,y],5,"#20323B")
        line([x+26*yaw,y+9],[x+56*yaw,y+13],"#986B4D",4)
    for k in ("hand","giver","other"):
        if k not in pts:
            continue
        arm=report["tracks"][k]["arm"]
        line(pts[arm],pts[k+"_elbow"],"#315676" if k=="giver" else "#29695C",30)
        line(pts[k+"_elbow"],pts[k],"#D6A47D",20)
        oval(pts[k+"_elbow"],14,"#AE805F")
    box=row["image"]
    def face(ids,color):
        poly([box["b"+str(i)] for i in ids],color,"#886248")
    face([0,1,5,4],"#CD9D61")
    face([1,3,7,5] if row["heading"]<0 else [0,2,6,4],"#966C46")
    face([4,5,7,6],"#ECC892")
    poly(row["seal"],"#2476BE")
    for k in ("hand","giver","other"):
        if k in pts:
            oval(pts[k],13,"#E9B996")
            if marked and k in row["grips"]:
                oval(pts[k],4,"#E8F698")
    if marked:
        d.rectangle((0,0,768,36),fill="#173644")
        d.text((12,6),f'{report["shot_id"]}    F{row["frame"]:03d}   PERSPECTIVE   {"/".join(row["phase"])}',font=font(17),fill="white")
        d.rectangle((0,414,768,448),fill="#173644")
        d.text((12,420),f'Design gap {row["gap_mm"]:.1f} mm     {row["motion"]}     {row["visibility"]}     {", ".join(row["grips"]) or "free"}',font=font(15),fill="#D9ECE6")
    return im


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("number",type=int,choices=(6,7,9))
    p.add_argument("out",type=Path)
    args=p.parse_args()
    from h3animatic import export
    export(rehearse(args.number),args.out,draw)
