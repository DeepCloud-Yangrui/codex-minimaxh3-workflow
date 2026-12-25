"""Synthetic timing checks only. Do not treat these as listening authorization."""
import copy
from pathlib import Path
import tempfile
import unittest
import wave

import h3edit
import h3events
import h3notes
import h3post
import h3sound as sound


def fixture(fps=24):
    frames = [dict(frame=n,source_frame=n,shot='S006',take='A',source='bars.mkv',
                   source_sha256='b'*64,source_fps=fps,crop=[0,0,64,32],
                   scale=[64,32],layers=[],order=h3edit.ORDER) for n in range(72)]
    cuts = dict(schema_version=1,edit_id='Edit01',project_id='Demo',sequence_id='Q1',start=0,
                width=64,height=32,frames=frames,fps=fps)
    records = [dict(event_id='event'+str(i),project_id='Demo',sequence_id='Q1',shot_id='S006',
                    take_id='A',attempt_id='V1',source_sha256='b'*64,start=i,end=i+1,box=[3,4,5,6],
                    actor='unit-test',evidence='mock observation',stage='verified') for i in (6,41,64)]
    projection = h3events.project_events(cuts,records)
    plan = dict(tracks=[dict(kind='foley',start=0,end=72,authorized=True,source='test',
                             license='mock',rights_scope='test only') for _ in (1,2)],
                events=[dict(event_id=e['event_id'],frame=t,name='click',track=1)
                        for e,t in zip(records,(8,44,66))])
    plan['events'].append(dict(plan['events'][1],track=2))
    report = dict(av=dict(frames=72,sha256='fake'),av_picture='silent',input={},
                  silent=dict(sha256='picture'),audio_inputs=[
                      dict(track=i,kind='foley',sha256='stem'+str(i)) for i in (1,2)])
    tech = dict(fps=fps,frames=72,integrated_lufs=-16,true_peak_dbtp=-1,loudness_warning=False)
    rows = sound.event_sheet(plan,cuts,projection)
    audio = dict(sound.binding(plan,report),picture_events=projection,decision='pass',
                 actor='test',evidence='mock only',authorization_review='mock',mix_review='mock',
                 listened_to_final_file=True,source_kind='production',
                 track_reviews=[dict(track=i,listening='mock',weight='mock') for i in (1,2)],
                 events=[dict(r,observation='mock',measured_sample=r['frame']*(48000//fps)) for r in rows])
    return plan,report,audio,tech,cuts


class Sync(unittest.TestCase):
    def test_search_frame_and_incomplete_projection(self):
        plan,report,audio,tech,cuts = fixture()
        self.assertEqual(sound.signoff(plan,report,audio,tech,cuts)[1]['frame'],41)
        guessed = copy.deepcopy(audio)
        guessed['events'][1].update(frame=44,measured_sample=88000)
        with self.assertRaisesRegex(ValueError,'Changed picture event'):
            sound.signoff(plan,report,guessed,tech,cuts)
        original = audio['picture_events']['records']
        for change in (dict(stage='planned'),dict(stage='candidate',end=45),dict(end=43),
                       dict(box=[100,40,3,4]),dict(take_id='B')):
            records = copy.deepcopy(original)
            records[1].update(change)
            other = h3events.project_events(cuts,records)
            row = sound.event_sheet(plan,cuts,other)[1]
            self.assertIsNone(row['frame'])
            with self.assertRaises(ValueError):
                sound.signoff(plan,report,dict(audio,picture_events=other),tech,cuts)
        with self.assertRaisesRegex(ValueError,'Changed event evidence'):
            sound.signoff(plan,report,audio,tech,dict(cuts,edit_id='Edit02'))

    def test_24_30_offset_and_boundary(self):
        for rate in (24,30):
            plan,report,audio,tech,cuts = fixture(rate)
            step = 48000//rate
            plan['events'][1]['creative_offset_samples'] = 300
            with self.assertRaisesRegex(ValueError,'reason'):
                sound.event_sheet(plan,cuts,audio['picture_events'])
            plan['events'][1]['offset_reason'] = 'mock justification'
            audio.update(sound.binding(plan,report))
            audio['events'][1].update(sound.event_sheet(plan,cuts,audio['picture_events'])[1])
            for sign in (-1,1):
                audio['events'][1]['measured_sample'] = 41*step+300+sign*step
                result = sound.signoff(plan,report,audio,tech,cuts)[1]
                self.assertEqual(result['drift_samples'],sign*step)
                self.assertEqual(result['picture_sample'],41*step)
                audio['events'][1]['measured_sample'] += sign
                with self.assertRaisesRegex(ValueError,'drift'):
                    sound.signoff(plan,report,audio,tech,cuts)

    def test_track_change_or_missing_observation(self):
        for update in (dict(track=2),dict(event_id='other'),dict(status='planned'),
                       dict(cut_key='changed'),dict(creative_offset_samples=2)):
            args = fixture()
            args[2]['events'][1].update(update)
            with self.assertRaises(ValueError):
                sound.signoff(*args)
        for update in (dict(sha256='replaced'),dict(source_kind='test'),dict(picture_events=None)):
            plan,report,audio,tech,cuts = fixture()
            with self.assertRaises(ValueError):
                sound.signoff(plan,report,dict(audio,**update),tech,cuts)
        plan,report,audio,tech,cuts = fixture()
        audio['events'] = audio['events'][::2]
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            sound.signoff(plan,report,audio,tech,cuts)

    def test_signal_near_reported_sample(self):
        # Isolated impulse as a technical test signal. No speech or music.
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'pulse.wav'
            with wave.open(str(path),'wb') as f:
                f.setparams((2,2,48000,0,'NONE',''))
                f.writeframes(bytes(4*6000)+b'\x00\x10\x00\x10'+bytes(4*10000))
            active = h3post.activity(path,'aresample=48000')
            movie = Path(name)/'pulse.mkv'
            h3post.ff('-f','lavfi','-i','color=black:size=64x32:rate=24:duration=0.3',
                      *h3post.source(path),'-c:a','copy',movie)
            path = movie
            inputs = [dict(active_windows=active),dict(active_windows=[])]
            cue = dict(measured_sample=6000,track=1)
            sound.verify_signal(path,inputs,[cue])
            with self.assertRaisesRegex(ValueError,'track'):
                sound.verify_signal(path,inputs,[dict(cue,track=2)])
            with self.assertRaisesRegex(ValueError,'final mix'):
                sound.verify_signal(path,inputs,[dict(cue,measured_sample=12000)])

    def test_notes_follow_the_actual_frame(self):
        plan,report,audio,tech,cuts = fixture()
        hashes = [str(n) for n in range(72)]
        note = h3notes.sound_draft(cuts,hashes,audio['picture_events'],'event41',2)
        self.assertEqual(note['evidence'][0],41)
        note.update(severity='建议',note='review test')
        h3notes._validate_note(note,cuts,hashes)
        with self.assertRaisesRegex(ValueError,'frame changed'):
            h3notes._validate_note(dict(note,evidence=h3notes.evidence(cuts,hashes,44)),cuts,hashes)

    def test_retime_crossing_and_removed(self):
        plan = dict(events=[dict(frame=i) for i in (8,21,27)],
                    tracks=[dict(start=22,end=34)],captions=[dict(start=27,end=61)])
        diff = h3post.affected(plan,24,6,24)
        self.assertEqual(diff[0]['proposed'],[33,67])
        self.assertEqual((diff[0]['shift_seconds'],diff[0]['shift_samples']),(.25,12000))
        self.assertEqual(diff[1]['action'],'resize/review')
        self.assertIsNone(diff[1]['proposed'])
        self.assertEqual(len(diff),3)
        diff = h3post.affected(plan,24,-6,30)
        self.assertEqual(diff[-2]['action'],'removed/review')
        self.assertEqual(diff[-1]['shift_samples'],-9600)
