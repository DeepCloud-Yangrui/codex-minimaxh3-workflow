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


def review_sheet(plan,cuts,projection):
    """Useful even for an entirely silent edit with old, unlinked search marks."""
    from h3events import project_events
    require(isinstance(projection,dict) and key(project_events(cuts,projection.get('records')))==key(projection),
            'Changed event evidence or picture edit')
    picture = []
    for row in projection['events']:
        picture.append(dict(event_id=row['event_id'],shot=row['shot_id'],take=row['take_id'],
                            status=row['status'],stage=row['stage'],source_range=[row['start'],row['end']],
                            visible_positions=[n-cuts['start'] for n in row['positions']],
                            evidence=row['evidence']))
    searches = []
    for event in plan.get('events',[]):
        if event.get('track') is not None and event.get('event_id'):
            searches.extend(event_sheet(dict(plan,events=[event]),cuts,projection))
        else:
            searches.append(dict(search_frame=event.get('frame'),event_id=event.get('event_id'),
                                 track=event.get('track'),name=event.get('name'),frame=None,status='unlinked'))
    return dict(listening_status='unverified',cut_key=key(cuts),fps=cuts['fps'],picture=picture,
                captions=plan.get('captions',[]),tracks=len(plan.get('tracks',[])),events=searches)


def event_sheet(plan, cuts, projection):
    """Keep search coordinates, projected coordinates and mix choices distinct."""
    from h3events import project_events, verified_frame
    require(isinstance(projection,dict) and key(project_events(cuts,projection.get('records')))==key(projection),
            'Changed event evidence or picture edit')
    mapped = {e['event_id']:e for e in projection['events']}
    seen, sheet = set(), []
    total = len(cuts['frames'])
    for i,entry in enumerate(plan.get('events',[]),1):
        uid = text(entry.get('event_id'),f'event {i} ID')
        track = integer(entry.get('track'),'planned track',1,len(plan.get('tracks',[])))
        require((track,uid) not in seen,'Repeated event on this track')
        seen.add((track,uid))
        ref = mapped.get(uid)
        require(ref is not None,'Missing picture event '+uid)
        actual = None
        if 'role' in ref or 'role' in entry:
            require(isinstance(ref.get('role'),str) and ref['role'].strip()
                    and ref['role']==entry.get('role'), 'Incorrect action role '+uid)
        if ref['status']=='verified':
            actual = verified_frame(cuts,projection,uid)-cuts['start']
        offset = entry.get('creative_offset_samples',0)
        reason = entry.get('offset_reason','')
        require(type(offset) is int,'Creative offset must be an integer')
        if offset:
            text(reason,'creative offset reason')
        sheet.append(dict(event_id=uid,track=track,name=text(entry.get('name'),'event name'),
                          search_frame=integer(entry.get('frame'),'search frame',0,total-1),
                          cut_key=projection['cut_key'],status=ref['status'],frame=actual,
                          source_range=[ref['start'],ref['end']],
                          positions=[n-cuts['start'] for n in ref['positions']],
                          creative_offset_samples=offset,offset_reason=reason))
    return sheet


def link_measurements(plan,cuts,audio,technical):
    require(cuts and technical['fps']==cuts['fps'] and technical['frames']==len(cuts['frames']),
            'Use the actual cut and matching delivery rate')
    require(audio.get('source_kind')=='production','Use authorized production audio, not simulated evidence')
    sheet = event_sheet(plan,cuts,audio.get('picture_events'))
    events = audio.get('events')
    require(sheet and isinstance(events,list) and len(events)==len(sheet),'Incomplete event measurements')
    expected = {(item['event_id'],item['track']):item for item in sheet}
    for event in events:
        row = expected.pop((event.get('event_id'),event.get('track')),None)
        require(row and row['frame'] is not None,'Need a unique verified picture event on this track')
        require(all(event.get(k)==v for k,v in row.items()),'Changed picture event, track, frame or offset')
    return sheet


def verify_signal(file,inputs,checks):
    """Reject silence near a reported point. Audibility and interpretation need human review."""
    starts = {s['codec_type']:float(s.get('start_time',0)) for s in post.streams(file)}
    first = round(48000*(starts['audio']-starts['video']))
    raw,_ = post.ff(*post.source(file),'-map','0:a:0','-ac','2','-ar','48000','-f','s16le','-')
    for row in checks:
        n = row['measured_sample']
        i = n-first
        require(0<=i<len(raw)//4 and any(raw[4*max(0,i-240):4*(i+241)]),
                'Silent or absent measured region in final mix')
        ranges = inputs[row['track']-1].get('active_windows',[])
        require(any(a<=n+240 and b>n-240 for a,b in ranges),
                'Silent or unverified source track at measured position')


def checked_edit(folder,report):
    from h3review import checked
    cuts,hashes = checked(folder)
    require(report['input']['sha256'] in [post.sha(folder/f) for f in ('reference.mkv','preview.mp4')],
            'Post belongs to another edit')
    return cuts,hashes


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
        offset = event.get('creative_offset_samples',0)
        require(type(offset) is int, 'Creative offset must be an integer')
        if offset:
            text(event.get('offset_reason'),'creative offset reason')
        expected = integer(f*stride+offset,'expected sample',0,frames*stride-1)
        delta = n-expected
        require(abs(delta)<=stride, f"{event['name']} F{f}: drift {delta} samples")
        checked.append(dict(name=event['name'],frame=f,measured_sample=n,
                            track=event.get('track'),event_id=event.get('event_id'),
                            picture_sample=f*stride,creative_offset_samples=offset,
                            offset_reason=event.get('offset_reason',''),expected_sample=expected,
                            drift_samples=delta,drift_frames=delta/stride))
    require(by_third=={0,1,2},'Pending sync: measure beginning, middle and end')
    return checked


def signoff(plan, report, audio, technical, cuts=None):
    """Check listening metadata. Actual delivery verification also reopens the files and passes cuts."""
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
    linked = cuts is not None or 'picture_events' in audio or 'input' in report or any(
        'event_id' in e for e in plan.get('events',[]))
    planned_events = link_measurements(plan,cuts,audio,technical) if linked else plan.get('events',[])
    drift = measurements(events,technical['fps'],technical['frames'])
    for planned in planned_events:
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
        if linked and row['kind']=='ambience':
            text(note.get('transition'),f'track {i} ambient continuity')
        if linked and row['kind']=='foley':
            text(note.get('weight'),f'track {i} impact and level')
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
    if linked:
        stride = 48000//technical['fps']
        for check in drift:
            row = rows[check['track']-1]
            require(all(row['start']*stride<=check[k]<row['end']*stride
                        for k in ('measured_sample','expected_sample')),'Sample outside assigned track')
    return drift


def verify(file, base, plan, report, audio, cuts=None):
    require(isinstance(audio,dict),'Audio evidence required')
    expected = 'subtitled' if plan.get('burn') else 'silent'
    require(report.get('av_picture')==expected and post.sha(base)==report[expected]['sha256'],
            'Changed base picture')
    require(post.sha(file)==report['av']['sha256'], 'Changed audio/video file')
    data = post.check(file,av=True,reference=base,expected=report['input'],
                      target=plan.get('reference_lufs',-16))
    drift = signoff(plan,report,audio,data,cuts)
    require(cuts is not None,'Supply the reviewed edit')
    verify_signal(file,report['audio_inputs'],drift)
    return dict(receipt_sha256=key(audio),tracks_sha256=key(report['audio_inputs']),
                cut_key=key(cuts),picture_events_sha256=key(audio['picture_events']),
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


def prepare(directory, out, edit=None, projection=None):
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
    require((edit is None)==(projection is None),'Provide both --edit and --events')
    notes = []
    if edit is not None:
        from h3notes import sound_draft
        cuts,hashes = checked_edit(Path(edit),report)
        cues = event_sheet(plan,cuts,projection)
        for cue in cues:
            if cue['frame'] is None:
                warnings.append(cue['event_id']+' 尚无唯一可见的已核实触点，不能签收。')
            else:
                notes.append(sound_draft(cuts,hashes,projection,cue['event_id'],cue['track']))
    else:
        warnings.append('缺少剪辑或动作证据，仅显示计划搜索帧。')
        cues = [dict(search_frame=e.get('frame'),name=e.get('name'),track=e.get('track'),
                     event_id=e.get('event_id'),status='planned',frame=None) for e in plan.get('events',[])]
    forms = []
    for i,track in enumerate(tracks,1):
        note = dict(track=i,listening='')
        if track['kind']=='dialogue':
            note.update(speaker_and_clarity='',lip_sync='')
        if track['kind']=='ambience':
            note.update(transition='')
        if track['kind']=='foley':
            note.update(weight='')
        forms.append(note)
    draft = dict(binding(plan,report),decision='pending',listened_to_final_file=False,
                 actor='',evidence='',authorization_review='',mix_review='',caption_review='',
                 loudness_review='',track_reviews=forms,
                 source_kind='pending',picture_events=projection,
                 events=[dict(cue,measured_sample=None,observation='') for cue in cues])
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
    post.save(out/'notes-draft.json',notes)
    (out/'index.html').write_text(html+panels+'</html>',encoding='utf8')
    return dict(status='pending',warnings=warnings,review=str(out/'index.html'))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory',type=Path)
    p.add_argument('--edit',type=Path)
    p.add_argument('--events',type=Path)
    choice=p.add_mutually_exclusive_group(required=True)
    choice.add_argument('--out',type=Path)
    choice.add_argument('--verify',type=Path)
    choice.add_argument('--sheet',type=Path,help='Export search points even before obtaining audio')
    a=p.parse_args()
    if a.sheet:
        require(a.edit is not None and a.events is not None,'Provide the edit and event evidence')
        cuts,_=checked_edit(a.edit,post.load(a.directory/'post-report.json'))
        sheet=review_sheet(post.load(a.directory/'post.json'),cuts,post.load(a.events))
        post.save(a.sheet,sheet)
        result=dict(sheet=str(a.sheet),listening_status=sheet['listening_status'])
    elif a.out:
        result=prepare(a.directory,a.out,a.edit,post.load(a.events) if a.events else None)
    else:
        d=a.directory
        plan=post.load(d/'post.json')
        report=post.load(d/'post-report.json')
        base=d/('subtitled.mp4' if plan.get('burn') else 'silent.mp4')
        require(a.edit is not None and not a.events,'Specify --edit. The review already contains event evidence')
        result=verify(d/'av_candidate.mp4',base,plan,report,post.load(a.verify),checked_edit(a.edit,report)[0])
    print(json.dumps(result,ensure_ascii=False,indent=2))


def listening_gaps(dialogue, observations):
    """Checklist only. File verification, rights and actual human signoff are still required."""
    missing=[]
    if len(dialogue)!=2:
        missing.append('two dialogue lines')
    for i,line in enumerate(dialogue,1):
        if line.get('authorized') is not True or not all(
                isinstance(line.get(k),str) and line[k].strip() for k in
                ('source','license','rights_scope','text','actor','lip_review','clarity','level_change',
                 'stem_sha256','master_sha256','final_listening')):
            missing.append('line '+str(i))
    if len({d.get('master_sha256') for d in dialogue})!=1:
        missing.append('single reviewed master')
    if len({d.get('text') for d in dialogue})!=2:
        missing.append('distinct lines')
    for part in ('begin','middle','end'):
        if not any(row.get('part')==part and row.get('heard') is True and row.get('actor')
                   and row.get('note') and row.get('master_sha256') and dialogue
                   and row.get('master_sha256')==dialogue[0].get('master_sha256') for row in observations):
            missing.append(part)
    return dict(complete=not missing, missing=missing, automatic_approval=False)


if __name__=='__main__':
    main()
