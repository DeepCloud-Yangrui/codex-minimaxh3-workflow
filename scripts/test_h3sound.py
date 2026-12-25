"""Numeric sync boundaries and review-state contracts. No dialogue or music fixtures."""
import unittest

import h3sound as sound


class Sound(unittest.TestCase):
    def setUp(self):
        self.events = [dict(frame=i, name=f'cue{i}', track=1, measured_sample=i*2000,
                            observation='synthetic metadata') for i in (8, 36, 60)]
        self.plan = dict(captions=[dict(start=0,end=72,text='Example')],
                         events=[dict(frame=36,name='cue36')],
                         tracks=[dict(kind='dialogue',start=0,end=72,authorized=True,
                                      license='mock',rights_scope='test only',source='mock',
                                      speaker='A',text='Example',mouth_visible=True,caption=1)])
        self.report = dict(av=dict(frames=72,sha256='av'),av_picture='silent',
                           silent=dict(sha256='picture'),
                           audio_inputs=[dict(track=1,kind='dialogue',sha256='input')])
        self.receipt = dict(sound.binding(self.plan,self.report),actor='test-only',decision='pass',
                            listened_to_final_file=True,evidence='unit test',
                            authorization_review='mock',mix_review='mock',caption_review='mock',
                            track_reviews=[dict(track=1,listening='mock',speaker_and_clarity='mock',
                                                lip_sync='mock')],events=self.events)
        self.tech = dict(fps=24,frames=72,integrated_lufs=-16,true_peak_dbtp=-1,loudness_warning=False)

    def test_limits_at_24_and_30(self):
        for fps in (24,30):
            stride = 48000//fps
            for sign in (-1,1):
                for item in self.events:
                    item['measured_sample'] = item['frame']*stride+sign*stride
                self.assertEqual(sound.measurements(self.events,fps,72)[1]['drift_frames'],sign)
                self.events[1]['measured_sample'] += sign
                with self.assertRaisesRegex(ValueError,'drift'):
                    sound.measurements(self.events,fps,72)

    def test_no_planned_or_pending_measurements(self):
        with self.assertRaisesRegex(ValueError,'beginning, middle and end'):
            sound.measurements(self.events[::2],24,72)
        with self.assertRaisesRegex(ValueError,'listening evidence'):
            sound.measurements([dict(x,observation='') for x in self.events],24,72)
        self.events[-1]['frame'] += 6
        with self.assertRaisesRegex(ValueError,'-12000 samples'):
            sound.measurements(self.events,24,72)
        self.events[-1]['measured_sample'] += 12000
        self.assertEqual(sound.measurements(self.events,24,72)[2]['drift_samples'],0)

    def sign(self, receipt=None):
        return sound.signoff(self.plan,self.report,receipt or self.receipt,self.tech)

    def test_matching_event_on_wrong_track_is_not_a_measurement(self):
        self.plan['tracks'].append(dict(self.plan['tracks'][0],kind='foley'))
        self.report['audio_inputs'].append(dict(track=2,kind='foley',sha256='input2'))
        self.receipt['track_reviews'].append(dict(track=2,listening='mock'))
        self.plan['events'][0]['track']=1
        self.events[1]['track']=2
        self.receipt.update(sound.binding(self.plan,self.report))
        with self.assertRaisesRegex(ValueError,'track 1'):
            self.sign()
        self.events.append(dict(self.events[1],track=1))
        self.assertEqual(len(self.sign()),4)
        self.plan['events'][0].pop('track')
        self.receipt.update(sound.binding(self.plan,self.report))
        with self.assertRaisesRegex(ValueError,'Ambiguous'):
            self.sign()

    def test_no_machine_only_pass(self):
        self.assertEqual(len(self.sign()),3)
        for invalid in (dict(actor=''),dict(listened_to_final_file=False),dict(decision='pending'),
                        dict(caption_review=''),dict(authorization_review=''),dict(evidence=''),
                        dict(track_reviews=[]),dict(sha256='changed')):
            with self.assertRaises(ValueError):
                self.sign(dict(self.receipt,**invalid))
        self.receipt['track_reviews'][0]['lip_sync']=''
        with self.assertRaisesRegex(ValueError,'visible lip sync'):
            self.sign()

    def test_invalid_authorization_and_caption(self):
        for invalid in (dict(authorized=False),dict(license=''),dict(source=''),
                        dict(rights_scope=''),dict(text='different'),dict(caption=2)):
            plan = dict(self.plan,tracks=[dict(self.plan['tracks'][0],**invalid)])
            with self.assertRaises(ValueError):
                sound.track_sheet(plan,self.report)
        self.report['audio_inputs'][0]['sha256']='replaced'
        with self.assertRaisesRegex(ValueError,'Changed delivery'):
            self.sign()

    def test_peak_loudness_and_silence(self):
        self.tech['true_peak_dbtp']=0
        with self.assertRaisesRegex(ValueError,'True peak'):
            self.sign()
        self.tech.update(true_peak_dbtp=-8,integrated_lufs=-25,loudness_warning=True)
        with self.assertRaisesRegex(ValueError,'loudness warning'):
            self.sign()
        self.sign(dict(self.receipt,loudness_review='fixture'))
        self.tech.update(true_peak_dbtp=None)
        with self.assertRaisesRegex(ValueError,'Silent'):
            self.sign()
