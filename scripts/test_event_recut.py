from copy import deepcopy
import unittest

from test_h3sync import fixture
import h3events
import h3recut as recut
import h3post
import h3sound


class TestReCut(unittest.TestCase):
    def setUp(self):
        self.plan, _, audio, _, self.cut = fixture()
        self.events = audio['picture_events']['records']
        self.events[1].update(role='release')
        self.mix = dict(plan=self.plan, master_sha256='a'*64, stems=['b'*64])
        self.bind = dict(old=self.mix, new=self.mix)

    def test_contact_is_not_release(self):
        sheet=h3events.project_events(self.cut,self.events)
        plan=deepcopy(self.plan)
        plan['events'][1]['role']='contact'
        with self.assertRaisesRegex(ValueError,'role'):
            h3sound.event_sheet(plan,self.cut,sheet)
        self.events[0].update(stage='candidate',role='settled',end=12)
        item=recut.assess_change(self.cut,self.cut,self.events,self.bind)['events'][0]
        self.assertEqual(item['after']['samples'],[12000,24000])
        self.assertIsNone(item['after']['exact'])
        self.assertEqual(h3post.sample_window(671,677,24), [1342000,1354000])

    def test_shift_and_stale_decisions(self):
        cut=deepcopy(self.cut)
        cut['frames']=[dict(cut['frames'][0],source_frame=0)]*6+cut['frames']
        cut['frames']=[dict(f,frame=i) for i,f in enumerate(cut['frames'])]
        cut['edit_id']='other'
        delta=recut.assess_change(self.cut,cut,self.events,self.bind)
        self.assertEqual([e['shift_samples'] for e in delta['events']], [12000]*3)
        self.assertTrue(delta['requires_review'])
        self.assertFalse(delta['delivery']['inherit_signoff'])
        self.assertFalse(delta['delivery']['audio_ready'])

    def test_repeated_removed_ambiguous_and_hidden(self):
        for change in ('repeat','trim','crop','layer','cross'):
            cut=deepcopy(self.cut)
            events=deepcopy(self.events)
            if change=='repeat':
                cut['frames'][40]['source_frame']=41
            elif change=='trim':
                cut['frames'][41]['source_frame']=42
            elif change=='crop':
                cut['frames'][41]['crop']=[16,0,48,32]
            elif change=='layer':
                cut['frames'][41]['layers']=[dict(source='patch.png',source_sha256='1'*64)]
            else:
                events[1]['end']=44
                cut['frames'][42]['clip_id']='other'
            delta=recut.assess_change(self.cut,cut,events,self.bind)
            item=delta['events'][1]
            self.assertIsNone(item['after']['samples'])
            self.assertTrue(item['recheck'])
            self.assertIsNone(item['shift_samples'])

    def test_changed_stem_only(self):
        delta=recut.assess_change(self.cut,self.cut,self.events,
                                  dict(self.bind,new=dict(self.mix,stems=['c'*64])))
        self.assertTrue(delta['requires_review'])
        self.assertIn('stems',delta['delivery']['changed'])
        self.assertFalse(delta['delivery']['inherit_signoff'])
        self.assertEqual(delta['lost_frames'],0)

    def test_boundary_sync_and_listening_separate(self):
        for fps in [24,30]:
            _, _, audio, tech, cut=fixture(fps)
            for sign in (-1,1):
                rows=deepcopy(audio['events'])
                rows[1]['measured_sample']+=sign*(48000//fps)
                self.assertEqual(len(h3sound.measurements(rows,fps,72)),4)
                rows[1]['measured_sample']+=sign
                with self.assertRaises(ValueError):
                    h3sound.measurements(rows,fps,72)
            self.assertFalse(h3sound.listening_gaps([],[])['complete'])
