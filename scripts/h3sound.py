"""Offline sound review. Decode only the selected local mix, never create audio."""
import argparse
from array import array
from html import escape
import json
from pathlib import Path
import sys

from h3lock import key
import h3post as post
from h3post import integer, require


def text(value, label):
    require(isinstance(value, str) and value.strip(), 'Missing '+label)
    return value.strip()


def binding(plan, report):
    """Fields that must not be copied across different renders."""
    return dict(sha256=report['av']['sha256'], plan=key(plan),
                tracks=key(report['audio_inputs']), picture=report[report['av_picture']]['sha256'])


def track_sheet(plan, report):
    tracks = plan.get('tracks', [])
    used = report.get('audio_inputs', [])
    require(tracks and len(used) == len(tracks) and not report.get('missing_tracks'),
            'Missing audio track or source record')
    rows = []
    for i,(t,src) in enumerate(zip(tracks, used),1):
        require(t.get('authorized') is True, f'Track {i}: authorization required')
        for field in ('license','source','rights_scope'):
            text(t.get(field), f'track {i} {field}')
        require(src['track']==i and src['kind']==t['kind'] and
                src['sha256']==t.get('sha256',src['sha256']), f'Changed audio input {i}')
        a,b = post.span(t, 'track', report['av']['frames'])
        row = dict(track=i,kind=t['kind'],source=t['source'],scope=t['rights_scope'],
                   license=t['license'],sha256=src['sha256'],start=a,end=b,
                   offset_samples=t.get('offset_samples',0),gain_db=t.get('gain_db',0))
        if t['kind']=='dialogue':
            speaker = text(t.get('speaker'),f'track {i} speaker')
            words = text(t.get('text'),f'track {i} words')
            require(type(t.get('mouth_visible')) is bool, f'Track {i}: mark mouth visibility')
            row.update(speaker=speaker,text=words,mouth_visible=t['mouth_visible'])
            if plan.get('captions'):
                line = integer(t.get('caption'), 'caption line', 1, len(plan['captions']))
                cue = plan['captions'][line-1]
                require(cue['start']<b and a<cue['end'] and cue['text'].split()==words.split(),
                        f'Caption {line} differs or is outside dialogue track {i}')
                row['caption'] = line
        rows.append(row)
    return rows


def measurements(events, fps, frames):
    """A measured sample is offset from first picture, not from each clip start."""
    require(fps in (24,30),'Expected 24/30 fps')
    require(isinstance(events,list), 'Missing observations')
    by_third = set()
    checked = []
    stride = 48000//fps
    for i,event in enumerate(events,1):
        require(isinstance(event,dict), 'Invalid observation')
        f = integer(event.get('frame'), f'frame {i}', 0, frames-1)
        n = integer(event.get('measured_sample'), f'measured sample {i}', 0, frames*stride-1)
        text(event.get('name'),f'event {i}')
        text(event.get('observation'),f'event {i} listening evidence')
        by_third.add(f*3//frames)
        delta = n-f*stride
        require(abs(delta)<=stride, f"{event['name']} F{f}: drift {delta} samples")
        checked.append(dict(name=event['name'],frame=f,measured_sample=n,
                            expected_sample=f*stride,drift_samples=delta,drift_frames=delta/stride))
    require(by_third=={0,1,2},'Pending sync: measure beginning, middle and end')
    return checked


def signoff(plan, report, audio, technical):
    """Check human observations separately from machine checks."""
    require(technical['true_peak_dbtp'] is not None and technical['integrated_lufs'] is not None,
            'Silent audio cannot prove sync')
    require(technical['true_peak_dbtp'] < 0,'True peak must be below 0 dBTP')
    require(all(audio.get(k)==v for k,v in binding(plan,report).items()),
            'Changed delivery, picture, caption plan or sound inputs')
    rows = track_sheet(plan,report)
    require(audio.get('decision')=='pass' and audio.get('listened_to_final_file') is True,
            'Listen to the actual delivery before signing')
    for field in ('actor','evidence','authorization_review','mix_review'):
        text(audio.get(field),field)
    if technical['loudness_warning']:
        text(audio.get('loudness_review'),'loudness warning response')
    if plan.get('captions'):
        text(audio.get('caption_review'),'caption review')
    events = audio.get('events')
    drift = measurements(events,technical['fps'],technical['frames'])
    for planned in plan.get('events',[]):
        frame = integer(planned.get('frame'),'planned frame',0,technical['frames']-1)
        track = planned.get('track')
        if track is None:
            active = [r['track'] for r in rows if r['start']<=frame<r['end']]
            require(len(active)==1, f'Ambiguous planned track F{frame}, specify track')
            track = active[0]
        integer(track,'planned track',1,len(rows))
        require(any(x['frame']==frame and x['name']==planned['name'] and
                    x.get('track')==track for x in events),
                f"Missing event {planned['name']} F{frame} on track {track}")
    notes = audio.get('track_reviews',[])
    require(len(notes)==len(rows),'Missing human track reviews')
    for row,note in zip(rows,notes):
        i = row['track']
        require(note.get('track')==i, f'Wrong track {i}')
        text(note.get('listening'), f'track {i} observation')
        if row['kind']=='dialogue':
            text(note.get('speaker_and_clarity'),f'track {i} speaker, interruptions and clarity')
            if row['mouth_visible']:
                text(note.get('lip_sync'),f'track {i} visible lip sync')
        if row['kind'] in ('dialogue','foley'):
            require(any(x.get('track')==i and row['start']<=x['frame']<row['end'] for x in events),
                    f'Track {i}: measure the actual dialogue or action')
    for x in events:
        row = rows[integer(x.get('track'),'observed track',1,len(rows))-1]
        require(row['start']<=x['frame']<row['end'], f"{x['name']} falls outside its track")
    return drift


def verify(file, base, plan, report, audio):
    require(isinstance(audio,dict),'Audio evidence required')
    expected = 'subtitled' if plan.get('burn') else 'silent'
    require(report.get('av_picture')==expected and post.sha(base)==report[expected]['sha256'],
            'Changed base picture')
    require(post.sha(file)==report['av']['sha256'], 'Changed audio/video file')
    data = post.check(file,av=True,reference=base,expected=report['input'],
                      target=plan.get('reference_lufs',-16))
    drift = signoff(plan,report,audio,data)
    return dict(receipt_sha256=key(audio),tracks_sha256=key(report['audio_inputs']),
                actor=audio['actor'],checks=drift,integrated_lufs=data['integrated_lufs'],
                true_peak_dbtp=data['true_peak_dbtp'],loudness_warning=data['loudness_warning'])


def waveform(file, samples_per_pixel):
    """Return a visual envelope for each stereo channel, decoded from the final file."""
    raw,_ = post.ff(*post.source(file),'-map','0:a:0','-ac','2','-ar','48000','-f','s16le','-')
    pcm = array('h',raw)
    if sys.byteorder!='little':
        pcm.byteswap()
    require(len(pcm)>=2 and len(pcm)%2==0, 'No decodable stereo samples')
    stride = samples_per_pixel*2
    peaks = []
    for i in range(0,len(pcm),stride):
        peaks.append([max(map(abs,pcm[i+channel:i+stride:2])) for channel in (0,1)])
    return dict(sample_rate=48000, samples=len(pcm)//2, samples_per_pixel=samples_per_pixel, peaks=peaks)


def prepare(directory, out):
    """Generate a local listening page and an intentionally incomplete review form."""
    d, out = Path(directory).resolve(), Path(out).resolve()
    plan = post.load(d/'post.json')
    report = post.load(d/'post-report.json')
    require('av' in report and not report.get('missing_tracks'),'No complete sound candidate')
    require(out.parent == d and not out.exists(),'Choose a fresh subdirectory of this post folder')
    file = d/'av_candidate.mp4'
    expected = 'subtitled' if plan.get('burn') else 'silent'
    require(report.get('av_picture')==expected,'Unexpected picture variant')
    base = d/(expected+'.mp4')
    tech = post.check(file,av=True,reference=base,expected=report['input'],
                      target=plan.get('reference_lufs',-16))
    require(tech['sha256']==report['av']['sha256'] and post.sha(base)==report[expected]['sha256'],
            'Changed audio/video file or base picture')
    tracks = plan.get('tracks',[])
    warnings = list(report.get('warnings',[]))
    try:
        rows = track_sheet(plan,report)
    except ValueError as exc:
        warnings.append(str(exc))
        rows = tracks
    if tech['true_peak_dbtp'] is None:
        warnings.append('数字静音，仅能测试封装，不能证明实际同步。')
    if tech['loudness_warning']:
        warnings.append('响度偏离参考值超过 2 LU，需复听并记录。')
    forms = []
    for i,track in enumerate(tracks,1):
        note = dict(track=i,listening='')
        if track['kind']=='dialogue':
            note.update(speaker_and_clarity='',lip_sync='')
        forms.append(note)
    draft = dict(binding(plan,report),decision='pending',listened_to_final_file=False,
                 actor='',evidence='',authorization_review='',mix_review='',caption_review='',
                 loudness_review='',track_reviews=forms,
                 events=[dict(frame=e['frame'],name=e['name'],track=e.get('track'),
                              measured_sample=None,observation='') for e in plan.get('events',[])])
    origin = {x['codec_type']: float(x.get('start_time',0)) for x in post.streams(file)}
    offset = round(48000*(origin['audio']-origin['video']))
    env = waveform(file,max(1,round(48000*tech['frames']/tech['fps']/1800)))
    env['first_sample'] = offset
    labels = [('测量状态',warnings+['待听审']),('技术信息',tech),('分轨与台词',rows),
              ('字幕',plan.get('captions',[])),('待实测事件',draft['events'])]
    panels = ''.join('<h2>'+title+'</h2><pre>'+escape(json.dumps(data,ensure_ascii=False,indent=2))
                     +'</pre>' for title,data in labels)
    html = """<!doctype html><html lang="zh"><meta charset="utf-8">
<title>有声版复核</title><style>
body{max-width:960px;margin:auto;padding:20px;font:16px system-ui;color:#213943;background:#f5f8f8}
video,svg{width:100%;max-height:46vh}svg{background:#173640;cursor:crosshair}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:16px}
h2{font-size:18px;color:#0c635a}</style>
<h1>有声版复核</h1><video controls src="../av_candidate.mp4"></video>
<p>上下为左、右声道。点击波形跳到对应时刻。此处按像素近似定位，需在解码波形中另测准确样点。</p>
<svg viewBox="0 0 @N@ 128"></svg><p id="pos"></p>
<script>
const env=@ENV@, svg=document.querySelector('svg'),video=document.querySelector('video');
const path=env.peaks.map((row,x)=>row.map((v,c)=>{
const center=32+64*c,y=v/1024;return 'M'+x+' '+(center-y)+'V'+(center+y)}).join('')).join('');
svg.innerHTML='<path d="'+path+'" stroke="#7ddacd"/><path d="M0 32H@N@M0 96H@N@" stroke="#cfe1da"/>';
svg.onclick=e=>{const r=svg.getBoundingClientRect();
const n=env.first_sample+Math.floor(env.peaks.length*(e.clientX-r.left)/r.width)*env.samples_per_pixel;
video.currentTime=Math.max(0,n/48000);
document.getElementById('pos').textContent='约 F'+Math.floor(n*@FPS@/48000)+' · 样点区间 ['+n+','+(n+env.samples_per_pixel)+')'};
</script>""".replace('@ENV@',json.dumps(env)).replace('@N@',str(len(env['peaks']))).replace(
        '@FPS@',str(tech['fps']))
    out.mkdir()
    post.save(out/'review-draft.json',draft)
    post.save(out/'waveform.json',env)
    (out/'index.html').write_text(html+panels+'</html>',encoding='utf8')
    return dict(status='pending',warnings=warnings,review=str(out/'index.html'))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument('--out',type=Path)
    choice.add_argument('--verify',type=Path)
    a=p.parse_args()
    if a.out:
        result=prepare(a.directory,a.out)
    else:
        d=a.directory
        plan=post.load(d/'post.json')
        report=post.load(d/'post-report.json')
        base=d/('subtitled.mp4' if plan.get('burn') else 'silent.mp4')
        result=verify(d/'av_candidate.mp4',base,plan,report,post.load(a.verify))
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
