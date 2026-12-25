"""Check original picture geometry and recorded human review before any managed video."""
import argparse
import base64
import hashlib
import html
import json
import math
import mimetypes
from pathlib import Path

from PIL import Image

from h3assets import digest, need
from h3intent import words


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def rect(values, width, height):
    need(isinstance(values, list) and len(values)==4 and all(number(x) for x in values)
         and 0<=values[0]<values[2]<=width and 0<=values[1]<values[3]<=height, "像素框缺失、过小或越界")
    return values


def measure(test, slot):
    """Boxes use source pixels, (left, top, right, bottom); no physical dimensions inferred."""
    w,h = slot["size"]
    l,t,r,b = slot["crop_px"]
    boxes = {}
    obj = boxes["object"] = rect(test.get("object"),w,h)
    kind = test["kind"]
    if kind=="gap":
        surface = boxes["surface"] = rect(test.get("surface"),w,h)
        px = test.get("min_px")
        need(number(px) and px>0, "请设合理的下落余量 min_px")
        need(max(obj[0],surface[0])<min(obj[2],surface[2]), "桌面与物件无水平交集，需复核落点")
        value = surface[1]-obj[3]
        note = "" if value>=px else f"可见间隙 {value} px，小于所需 {px} px"
    elif kind=="occlusion":
        cover = boxes["cover"] = rect(test.get("cover"),w,h)
        need(test.get("mode") in ("full","partial"), "请区分完整遮挡和部分遮挡")
        value = (cover[2]-cover[0])/(obj[2]-obj[0])
        need(max(obj[1],cover[1])<min(obj[3],cover[3]), "遮挡物与主体纵向无交集")
        note = ""
        if test["mode"]=="full" and (value<1 or cover[1]>obj[1] or cover[3]<obj[3]):
            note = "当前尺度横移不足以完全遮挡"
    else:
        need(kind=="detail","未知的局部检查类型")
        value = (obj[2]-obj[0])*360/(r-l)
        px = test.get("min_phone_px")
        need(number(px) and px>0,"请写明手机预览所需宽度 min_phone_px")
        note = "" if value>=px else f"手机预览约 {value:.1f} px，需改变景别或另补证据"
    if any(x[0]<l or x[1]<t or x[2]>r or x[3]>b for x in boxes.values()):
        note = "需要核对的局部超出裁切范围"
    return dict(name=test["name"],kind=kind,slot=test.get("slot","first"),value=value,boxes=boxes,note=note)


def inspect(shot, row):
    job = row["job"]
    # Drawing may proceed only as a stills job. A separate compiled take must bind the results.
    if job["mode"] in ("first_frame","first_last_frame","existing_first_generate_last_frame"):
        return dict(video=False,status="frames_only")
    need(job["mode"] in ("existing_first_frame","existing_first_last_frame"),
         "受管首图流程需绑定实际首图。全参考对照请分开演练")
    crop = rect(shot.get("crop",[0,0,1,1]),1,1)
    slots = {}
    issues = []
    required = []
    for slot in ("first","last"):
        key = slot+"_frame_image"
        if key not in job:
            continue
        path = Path(job[key])
        with Image.open(path) as im:
            w,h = im.size
            if im.getexif().get(274,1)!=1:
                issues.append(f"{slot} 请先统一旋转方向，再标原图坐标")
            if getattr(im, "n_frames", 1)!=1:
                issues.append(f"{slot} 请绑定单张原图")
        slots[slot] = dict(path=str(path),sha256=digest(path),size=[w,h],
                           crop_px=[round(n*s) for n,s in zip(crop,(w,h,w,h))])
        required.append(slot)
        if (w,h)!=(job["width"],job["height"]):
            issues.append(f"{slot} 尺寸与任务不符，请按实际生成尺寸核对")
        rect(slots[slot]["crop_px"],w,h)
    need("first" in slots,"未找到首图")
    measurements = []
    tests = shot["intent"].get("visual",[])
    need(isinstance(tests,list),"intent.visual 应为数组")
    for item in tests:
        need(isinstance(item,dict) and words(item.get("name")) and item["name"] not in required,
             "局部检查项缺少唯一名称")
        slot = item.get("slot","first")
        need(isinstance(slot,str) and slot in slots,"检查项缺少对应图片")
        required.append(item["name"])
        try:
            m = measure(item,slots[slot])
            measurements.append(m)
            if m["note"]:
                issues.append(item["name"]+" "+m["note"])
        except (KeyError,ValueError,TypeError) as exc:
            issues.append(item["name"]+" "+str(exc))
    # A different seed or an added comparison guide does not alter this still.
    # Full dispatch still checks the entire compiled job and its own confirmation.
    ids=job["identity"]
    inputs = dict(shot=shot["shot_id"],intent=row["intent"],timing=row["timing"],slots=slots,
                  project=ids["project_id"],sequence=ids["sequence_id"],size=[job["width"],job["height"]],
                  references=[r for r in row["references"] if r["binding"]["slot"] in slots])
    fp = hashlib.sha256(json.dumps(inputs,sort_keys=True,allow_nan=False).encode()).hexdigest()
    review = shot.get("first_review")
    current = (isinstance(review,dict) and review.get("fingerprint")==fp and
               review.get("decision")=="pass" and all(words(review.get(k)) for k in ("actor","reason"))
               and review.get("checks")==dict.fromkeys(required,"pass"))
    status = "blocked" if issues else "verified" if current else "pending"
    return dict(video=True,status=status,fingerprint=fp,slots=slots,required=required,
                measurements=measurements,issues=issues)


def dispatch(source, stage, has_quota):
    """Called after recheck and before reservation. Never sends a local review card."""
    if "_guide_link" in source:
        from h3guidelink import check_job
        check_job(source)
    if "_runplan" in source:
        binding=source["_runplan"]
        need(has_quota and isinstance(binding,dict) and "identity" in source and
             set(binding)=={"ledger_id","revision","digest"},"分组项目须使用登记的 h3quota 账本")
    if "_managed" not in source:
        return
    flag = source["_managed"]
    need("_compiled" in source and isinstance(flag,dict) and type(flag.get("video")) is bool,
         "受管任务需要保留编译凭据")
    need(has_quota,"受管任务请通过 h3quota 发起")
    need(stage==("all" if flag["video"] else "frames"),"出图任务只能用 frames，拍视频须重新绑定已验首图")


def page(rows, out):
    """Render the file, the exact crop and a 360 CSS pixel preview without resampling evidence."""
    esc = lambda x: html.escape(str(x))
    parts = ['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>核对首图</title>',
             '<style>body{font:16px/1.7 sans-serif;margin:auto;max-width:1080px;color:#183934;padding:20px}'
             'svg{display:block;max-width:100%;margin:10px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere}'
             'h2{border-top:2px solid #468;padding-top:15px}p{background:#e4f3ef;padding:10px}</style>',
             '<h1>开拍前看图</h1>原件标框、裁后构图、360 像素预览依次排列。需人工核对身份、可见性和动作余量。']
    for sid,row in rows.items():
        gate = row.get("gate",{})
        parts.append(f'<h2>{esc(sid)}　{esc(gate.get("status",row["status"]))}</h2>')
        parts.append('<p>'+esc(row.get("reason",""))+'</p>')
        if not gate.get("slots"):
            continue
        parts.append('<pre>'+esc(json.dumps(row["intent"]["intent"],ensure_ascii=False,indent=2))+'</pre>')
        for name,slot in gate["slots"].items():
            p=Path(slot["path"])
            need(digest(p)==slot["sha256"],"原图已变化")
            data=base64.b64encode(p.read_bytes()).decode()
            w,h=slot["size"]
            l,t,r,b=slot["crop_px"]
            ref="img"+str(len(parts))
            mime=mimetypes.guess_type(p.name)[0]
            need(mime in ("image/jpeg","image/png","image/webp"),"请提供普通首尾图")
            parts.append(f'<h3>{name}　{w} × {h}</h3><svg width="{w}" viewBox="0 0 {w} {h}">'
                         f'<image id="{ref}" width="{w}" height="{h}" href="data:{mime};base64,{data}"/>')
            boxes=[slot["crop_px"]]
            for test in gate["measurements"]:
                if test["slot"]==name:
                    boxes.extend(test["boxes"].values())
            for i,(x,y,u,v) in enumerate(boxes):
                color = "#f0b42c" if not i else "#ed4366"
                parts.append(f'<rect x="{x}" y="{y}" width="{u-x}" height="{v-y}" '
                             f'fill="none" stroke-width="2" stroke="{color}"/>')
            parts.append("</svg>")
            for width in (r-l,360):
                parts.append(f'<svg width="{width}" viewBox="{l} {t} {r-l} {b-t}"><use href="#{ref}"/></svg>')
        record = dict(fingerprint=gate["fingerprint"],decision="pending",actor="",reason="",
                      checks=dict.fromkeys(gate["required"],"pending"))
        parts.append('<pre>'+esc(json.dumps(record,ensure_ascii=False,indent=2))+'</pre>')
    with out.open("x",encoding="utf8") as f:
        f.write("".join(parts)+"</html>")


if __name__=="__main__":
    from h3compile import prepare
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root",type=Path)
    ap.add_argument("board")
    ap.add_argument("--spec",required=True)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--confirm")
    arg=ap.parse_args()
    page(prepare(arg.root,arg.board,arg.spec,arg.confirm),arg.out)
