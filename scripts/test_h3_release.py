"""End-to-end local exercise with a synthetic test pattern only. No user material."""
import json
from pathlib import Path
import shutil
import subprocess as sp
import tempfile
import unittest
import h3project as project
import h3edit as edit
import h3review as review
import h3stats as stats
from finish import GSAP


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe') and GSAP.is_file(),
                     'Requires FFmpeg, ffprobe and a local H3_GSAP file')
class Release(unittest.TestCase):
    def test_synthetic_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip = root/'bars.mp4'
            sp.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',
                    'testsrc2=size=192x128:rate=24','-frames:v','39','-an',str(clip)],check=True)
            # Two cuts, intentional repeated source frames, 30 fps delivery.
            m = {'A':[dict(shot=str(1+i//15),localFrame=i*4//5) for i in range(30)]}
            sources = {'A':{'1':clip.name,'2':clip.name}}
            project.publish(root/'project', project.prepare(m,sources,root,'TestBars',30,192,128))
            cut = edit.from_project(root/'project',root,'test-only','A')
            folder = root/'E01'
            edit.render(cut,root,folder)
            ledger = root/'mock-approvals'
            self.assertRaises(ValueError,review.release,folder,ledger,root,root/'blocked')
            for kind in ('technical','visual','selection'):
                review.decision(folder,ledger,['all'],kind,'pass','synthetic test pattern only','fixture')
            self.assertRaises(ValueError,review.release,folder,ledger,root,root/'unconfirmed')
            review.confirm(folder,ledger,'complete test pattern','fixture')
            review.release(folder,ledger,root,root/'published')
            self.assertEqual(edit.sha(folder/'preview.mp4'),edit.sha(root/'published/preview.mp4'))
            review.restore(folder,ledger,root,root/'copy')
            self.assertEqual(review.checked(folder),review.checked(root/'copy'))
            stats.summarize(stats.history(cut),cut)
            (folder/'preview.mp4').write_bytes(b'changed')
            self.assertRaisesRegex(ValueError,'Changed preview',review.checked,folder)
