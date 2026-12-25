"""Exact delivery, post inputs, file races and revocation with disposable media."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import h3delivery as ship
import h3post as post
import h3review as review
import h3project as project
import h3edit as edit


class Delivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        r = Path(cls.tmp.name)
        subprocess.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',
                        'testsrc2=size=320x192:rate=24','-frames:v','39','-an',str(r/'bars.mp4')],check=True)
        m = {'A':[dict(shot='1',localFrame=i) for i in range(39)]}
        project.publish(r/'project',project.prepare(m,{'A':{'1':'bars.mp4'}},r,'Bars',24,320,192))
        edit.render(edit.from_project(r/'project',r,'edit','A'),r,r/'cut')
        with wave.open(str(r/'quiet.wav'),'wb') as f:
            f.setparams((2,2,48000,0,'NONE',''))
            f.writeframes(bytes(48000*4*2))
        plan = dict(picture_sha256=post.sha(r/'cut/preview.mp4'),burn=True,
                    captions=[dict(start=2,end=28,text='test caption')],
                    tracks=[dict(kind='foley',file='quiet.wav',authorized=True,
                                 license='test silence',start=0,end=39)])
        post.save(r/'plan.json',plan)
        post.render(r/'cut/preview.mp4',r/'plan.json',r/'post')
        cls.root = r

    def setUp(self):
        r = self.root
        case = r/self._testMethodName
        self.out = case/'final'
        self.d = case/'post'
        shutil.copytree(r/'post',self.d)
        self.args = r/'cut',case/'ledger',r,self.d
        for kind in ('technical','visual','selection'):
            review.decision(*self.args[:2],['all'],kind,'pass','test bars','tester')
        review.confirm(*self.args[:2],'synthetic','tester')

    def test_binding(self):
        ship.decision(*self.args,['silent','srt'],'tester','observed')
        (self.d/'captions.srt').write_text('replaced')
        with self.assertRaisesRegex(ValueError,'captions.srt'):
            ship.publish(*self.args,['silent','srt'],self.out)
        self.assertFalse(self.out.exists())
        ship.publish(*self.args,['silent'],self.out)
        self.assertEqual(post.sha(self.out/'silent.mp4'),post.sha(self.d/'silent.mp4'))
        (self.d/'post.json').write_text('{"grades":[1]}')
        with self.assertRaisesRegex(ValueError,'post.json'):
            ship.inspect(*self.args,['silent'])

    def test_burned_sound_and_missing(self):
        d = self.d
        self.assertEqual(post.video_hash(d/'subtitled.mp4'),post.video_hash(d/'av_candidate.mp4'))
        self.assertNotEqual(post.video_hash(d/'silent.mp4'),post.video_hash(d/'av_candidate.mp4'))
        with self.assertRaisesRegex(ValueError,'review missing'):
            ship.inspect(*self.args,['av'])
        shutil.copyfile(d/'silent.mp4',d/'subtitled.mp4')
        with self.assertRaisesRegex(ValueError,'Wrong picture'):
            ship.inspect(*self.args,['av'])
        (d/'av_candidate.mp4').unlink()
        with self.assertRaisesRegex(ValueError,'Missing'):
            ship.inspect(*self.args,['av'])

    def test_silent_transport_never_proves_sound(self):
        import h3sound
        listening = self.d/'listening'
        response = h3sound.prepare(self.d,listening)
        self.assertEqual(response['status'],'pending')
        self.assertTrue((listening/'index.html').exists())
        waveform = post.load(listening/'waveform.json')
        self.assertTrue(waveform['samples']>0)
        self.assertEqual(max(max(row) for row in waveform['peaks']),0)
        audio = post.load(listening/'review-draft.json')
        self.assertFalse(audio['listened_to_final_file'])
        audio.update(decision='pass',listened_to_final_file=True)
        with self.assertRaisesRegex(ValueError,'Silent'):
            ship.inspect(*self.args,['av'],audio)
        self.assertFalse(self.out.exists())

    def test_new_review_session_blocks_post(self):
        import h3notes
        ship.decision(*self.args,['silent'],'tester','observed')
        h3notes.open_session(*self.args[:2],'another reviewer')
        with self.assertRaisesRegex(ValueError,'Pending'):
            ship.publish(*self.args,['silent'],self.out)
        self.assertFalse(self.out.exists())

    def test_copy_interrupted(self):
        ship.decision(*self.args,['silent'],'tester','observed')
        with patch.object(shutil,'copyfile',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                ship.publish(*self.args,['silent'],self.out)
        self.assertFalse(self.out.exists())
        ship.publish(*self.args,['silent'],self.out)
        self.assertTrue((self.out/'release.json').is_file())

    def test_revoked_or_swapped(self):
        original = shutil.copyfile
        for mode in ('withdraw','swap'):
            ship.decision(*self.args,['silent'],'tester','seen')
            def interrupt(src,dst):
                original(src,dst)
                if mode=='withdraw':
                    ship.decision(*self.args,['silent'],'tester','changed',withdraw=True)
                else:
                    Path(src).write_bytes(b'changed')
            with patch.object(shutil,'copyfile',side_effect=interrupt):
                with self.assertRaises(ValueError):
                    ship.publish(*self.args,['silent'],self.out)
            self.assertFalse(self.out.exists())
