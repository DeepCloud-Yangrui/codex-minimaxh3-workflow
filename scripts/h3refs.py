"""Experimental, explicitly selected H3 Ref2VA. Silent local images and motion only."""
from fractions import Fraction
import json
import re
import subprocess as sp
from PIL import Image


def insist(ok, why):
    if not ok:
        raise ValueError(why)


def clip_info(path, output_frames, events):
    meta = json.loads(sp.check_output(['ffprobe','-v','error','-count_frames','-show_streams',
                                       '-of','json',str(path)]))['streams']
    insist(len(meta)==1 and meta[0]['codec_type']=='video','Use a silent MP4 without extra tracks')
    v = meta[0]
    insist(Fraction(v['avg_frame_rate'])==Fraction(v['r_frame_rate'])==24, '24 fps reference required')
    n = int(v['nb_read_frames'])
    insist(48 <= n <= 360, 'Reference video must be 2 to 15 seconds')
    used = min(n,output_frames)
    used -= (used-5)%17
    lost = [i for i in events if type(i) is not int or i<0 or i>=used]
    insist(not lost, f'Only first {used}/{n} frames used; events outside valid span: {lost}')
    sp.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),'-f','null','-'],check=True)
    return n,used


def compile_refs(j, parent):
    refs = j.get('refs')
    insist(isinstance(refs,list) and 1 <= len(refs) <= 12, 'Provide 1 to 12 references')
    insist(j['video_steps']==20 and j['backend']=='qwen21' and not j.get('guides')
           and not any(k in j for k in ('image_prompt','last_image_prompt','first_frame_image',
                                         'last_frame_image','reference_image')), 'Mixed modes or Turbo')
    prompt = j['video_prompt'].strip()
    insist(not re.search(r'<(?:Picture|Video|Audio)\s|integrated_multimodal_description:',prompt,re.I),
           'Use plain action text. Reference labels are generated from role and rule.')
    assets = {}
    items = []
    lines = []
    counts = dict(image=0,video=0)
    for ref in refs:
        path = (parent/ref['path']).resolve()
        role,rule = ref['role'].strip(),ref['rule'].strip()
        insist(path.is_file() and role and rule and '\n' not in role+rule, 'Missing reference, role or rule')
        kind = 'video' if path.suffix.lower()=='.mp4' else 'image'
        idx = counts[kind]
        counts[kind]+=1
        insist(counts[kind] <= (9 if kind=='image' else 3), 'Reference limit')
        if kind=='image':
            from h3beats import reject_preview
            reject_preview(path)
            insist(path.suffix.lower() in ('.png','.jpg','.jpeg','.webp'),'Unsupported image')
            with Image.open(path) as im:
                im.verify()
            dst=f'ref{idx}.png'
            label=f'<Picture {idx+1}>'
            item=dict(file=dst,kind=kind,index=idx)
        else:
            n,used = clip_info(path,j['frames'],ref.get('events',[]))
            if used<n:
                insist(ref.get('allow_truncate') is True,
                       f'{path.name}: only first {used}/{n} frames used, lost [{used},{n})')
            dst=f'motion{idx}.mp4'
            label=f'<Video {idx+1}>'
            item=dict(file=dst,kind=kind,index=idx,frames=n,effective=used)
        assets[dst] = path
        items.append(item)
        lines.append((kind,idx,f'{label} {role}，{rule}'))
    insist(sum(i.get('frames',0) for i in items) <= 360, 'Total video duration exceeds 15 s')
    result = {k:j[k] for k in ('mode','prefix','video_steps','video_seed','width','height','frames')}
    text = '\n'.join(t[2] for t in sorted(lines))
    result.update(guides=[],refs=items,backend='ref2va',
        video_prompt=text+'\nintegrated_multimodal_description: [Shot 1] '+prompt+
        '\noverall_soundscape: N/A\nnon_diegetic_music: N/A')
    return result,assets
