"""Frame-accurate silent rush checks and editable HyperFrames assembly."""
import argparse
import os
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil
import subprocess as sp

from studio import read, save, require

TOOLS = Path(os.environ.get('H3_TOOLS','E:/AI-Video-Tools'))
HF = Path(os.environ.get('H3_HYPERFRAMES',TOOLS/'bin/hyperframes.cmd'))
GSAP = Path(os.environ.get('H3_GSAP',TOOLS/'hyperframes/node_modules/hyperframes/dist/vendor/npm/gsap@3.15.0/dist/gsap.min.js'))


def check_tools():
    for tool in (HF, GSAP):
        require(tool.is_file(), f'Missing {tool.name}. Set H3_HYPERFRAMES / H3_GSAP')
    for tool in ('ffmpeg','ffprobe'):
        require(shutil.which(tool), f'Missing {tool}')


def probe(movie):
    streams = json.loads(sp.check_output(['ffprobe','-v','error','-show_streams','-count_frames',
                                         '-of','json',str(movie)]))['streams']
    require(len(streams)==1 and streams[0]['codec_type']=='video','Expected one silent video stream')
    v = streams[0]
    require(Fraction(v['avg_frame_rate'])==24 and Fraction(v['r_frame_rate'])==24,'Expected constant 24 fps')
    return v['width'],v['height'],int(v['nb_read_frames'])


def review(movie,out,expected=None):
    w,h,n = probe(movie)
    if expected is not None:
        require((w,h,n)==expected,f'Expected {expected}, got {(w,h,n)}')
    out.mkdir(parents=True,exist_ok=False)
    ff = ['ffmpeg','-nostdin','-hide_banner','-xerror','-i',str(movie),'-an']
    log = sp.run(ff+['-vf','blackdetect=d=0.08:pix_th=0.08,freezedetect=n=-50dB:d=0.4',
                     '-f','null','-'],stderr=sp.PIPE,check=True).stderr.decode(errors='replace')
    alerts = [s for s in log.splitlines() if 'black_start:' in s or 'lavfi.freezedetect.' in s]
    for label,idx in [('start',0),('end',n-1)]:
        sp.run(ff+['-v','error','-vf',f"select='eq(n,{idx})'",'-frames:v','1',str(out/(label+'.png'))],check=True)
    from PIL import Image, ImageDraw
    thumb_w = 320 if w>=h else 144
    thumb_h = round(thumb_w*h/w)
    raw = sp.check_output(ff+['-v','error','-vf',f'scale={thumb_w}:{thumb_h}', '-pix_fmt','rgb24','-f','rawvideo','-'])
    size = thumb_w*thumb_h*3
    require(len(raw)==size*n,'Decode count mismatch')
    for i in range(n):
        row,col = divmod(i%20,4)
        if i%20==0:
            page = Image.new('RGB',(4*thumb_w,((min(n-i,20)+3)//4)*(thumb_h+19)),'#161a20')
            draw = ImageDraw.Draw(page)
        x,y = col*thumb_w,row*(thumb_h+19)
        page.paste(Image.frombytes('RGB',(thumb_w,thumb_h),raw[i*size:(i+1)*size]),(x,y))
        draw.text((x+6,y+thumb_h+2),f'F{i:04d}     {i/24:.3f} s',fill='#e1e6ec')
        if i%20==19 or i==n-1:
            page.save(out/f'sheet_{i//20:03d}.jpg',quality=92)
    report = dict(file=movie.name,width=w,height=h,frames=n,fps=24,seconds=n/24,
                  sha256=hashlib.sha256(movie.read_bytes()).hexdigest(),alerts=alerts,visual_review='pending')
    save(out/'qa.json',report)
    print(report)


def assemble(movies,out):
    check_tools()
    dims = [probe(f) for f in movies]
    w,h,_ = dims[0]
    require(all((a,b)==(w,h) for a,b,_ in dims),'Match clip sizes first')
    out.mkdir(parents=True,exist_ok=False)
    assets = out/'assets'
    assets.mkdir()
    shutil.copyfile(GSAP,assets/'gsap.min.js')
    offset = 0
    clips, cuts = [],[]
    for i,(movie,(_,_,n)) in enumerate(zip(movies,dims)):
        key = f'shot{i+1:03d}'
        shutil.copyfile(movie,assets/(key+'.mp4'))
        cuts.append(dict(id=key,source=movie.name,sha256=hashlib.sha256(movie.read_bytes()).hexdigest(),
                         start=offset,frames=n))
        clips.append(f'<video id="{key}" class="clip" src="assets/{key}.mp4" data-start="{offset/24:.12f}" '
                     f'data-duration="{n/24:.12f}" data-track-index="0" muted playsinline preload="auto"></video>')
        offset += n
    save(out/'cuts.json',cuts)
    html = f'''<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width={w},height={h}"><title>镜头剪辑</title>
<script src="assets/gsap.min.js"></script>
<style>*{{margin:0}}body,#stage,video{{width:{w}px;height:{h}px;overflow:hidden}}
#stage{{position:relative}}video{{position:absolute;inset:0;object-fit:contain}}</style></head>
<body><main id="stage" data-composition-id="main" data-start="0" data-duration="{offset/24:.12f}" data-width="{w}" data-height="{h}">
''' + '\n'.join(clips) + f'''
</main><script>
window.__timelines = window.__timelines || {{}};
const timeline=gsap.timeline({{paused:true}});
timeline.to({{}},{{duration:{offset}/24,ease:"none"}});
window.__timelines.main=timeline;
</script></body></html>'''
    (out/'index.html').write_text(html,encoding='utf8')


def render(out):
    target = out/'film.mp4'
    require(not target.exists(),'Preserve previous render')
    for cmd in [['lint'],['check','--json'],['render','--output','film.mp4','--fps','24',
                 '--quality','high','--strict','--workers','1']]:
        with (out/(cmd[0]+'.log')).open('w',encoding='utf8') as log:
            sp.run([str(HF),*cmd],cwd=out,check=True,stdout=log,stderr=sp.STDOUT)
    cuts = read(out/'cuts.json')
    w,h,_ = probe(out/'assets/shot001.mp4')
    review(target,out/'review',(w,h,sum(c['frames'] for c in cuts)))


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest='cmd',required=True)
    q = s.add_parser('qa')
    q.add_argument('movie',type=Path)
    q.add_argument('--out',type=Path,required=True)
    e = s.add_parser('edit')
    e.add_argument('movies',type=Path,nargs='+')
    e.add_argument('--out',type=Path,required=True)
    e.add_argument('--render',action='store_true')
    r = s.add_parser('render')
    r.add_argument('out',type=Path)
    a = p.parse_args()
    if a.cmd=='qa':
        job = a.movie.parent/'job.json'
        expected = None
        if a.movie.name=='take.mp4' and job.exists():
            j = read(job)
            expected = j['width'],j['height'],j['frames']
        review(a.movie,a.out,expected)
    else:
        if a.cmd=='edit':
            assemble(a.movies,a.out)
            if not a.render:
                return
        render(a.out.resolve())


if __name__=='__main__':
    main()
