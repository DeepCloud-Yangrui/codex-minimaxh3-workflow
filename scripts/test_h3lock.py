"""Film confirmation and protected frame regression, synthetic inputs only."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import h3edit as e
import h3review as r
from test_h3edit import sample


class FilmLock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = self.root/'mock'
        self.folder = self.root/'clip'

    def select(self):
        for kind in ('technical','visual','selection'):
            r.decision(self.folder,self.ledger,['all'],kind,'pass','test only','fixture','fixture')

    def approve(self, reason=''):
        return r.confirm(self.folder,self.ledger,'test only','fixture',reason)

    def pending(self):
        return r.inspect(self.folder,self.ledger)[2]

    def test_real_missing_tail_and_intentional_revision(self):
        clip = self.root/'src.mp4'
        subprocess.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',
                        'testsrc2=size=192x128:rate=24','-frames:v','60',str(clip)],check=True)
        digest = e.sha(clip)
        cuts = dict(sample(), width=192, height=128, fps=24,
                    frames=[dict(sample()['frames'][0], frame=i, shot='ABC'[i//20],
                                 source=clip.name, source_sha256=digest, source_frame=i,
                                 crop=[0,0,192,128], scale=[192,128]) for i in range(60)])
        e.render(cuts,self.root,self.folder)
        self.select()
        self.assertEqual(set(self.pending()), {'film'})
        self.approve()
        r.release(self.folder,self.ledger,self.root,self.root/'complete')
        self.assertTrue((self.root/'complete/release.json').exists())
        self.folder = self.root/'trimmed'
        e.render(dict(cuts, edit_id='trim', frames=cuts['frames'][:40]),self.root,self.folder)
        self.assertEqual(set(self.pending()), {'film'})
        diff = r.film_status(self.folder,self.ledger)['diff']
        self.assertEqual((diff['deleted'][0]['shot'],diff['delta']),('C',-20))
        with self.assertRaisesRegex(ValueError,'deleted'):
            r.release(self.folder,self.ledger,self.root,self.root/'blocked')
        self.assertFalse((self.root/'blocked').exists())
        with self.assertRaisesRegex(ValueError,'revision'):
            self.approve()
        self.approve('explicit shorter revision')
        r.release(self.folder,self.ledger,self.root,self.root/'revised')
        self.assertTrue((self.root/'revised/release.json').exists())

    def fixture(self):
        self.cuts = sample()
        self.hashes = ['a'*64]*6
        self.cuts['events'] = {'wave':['S002']}
        for mock in (patch.object(r,'checked',side_effect=lambda _: (self.cuts,self.hashes)),
                     patch.object(r.subprocess,'run')):
            mock.start().return_value.stderr = b''
            self.addCleanup(mock.stop)
        self.select()
        self.approve()

    def test_schedule_deleted_event_and_order(self):
        self.fixture()
        self.cuts.pop('events')
        self.assertEqual(r.film_status(self.folder,self.ledger)['diff']['events']['wave'],[['S002'],None])
        self.assertIn('film', self.pending())
        rows = self.cuts['frames']
        self.cuts['frames'] = [dict(f,frame=i) for i,f in enumerate(rows[3:]+rows[:3])]
        self.assertTrue(r.film_status(self.folder,self.ledger)['diff']['reordered'])
        self.cuts['frames'].append(dict(rows[3],frame=6))
        self.hashes.append('a'*64)
        self.assertEqual(r.film_status(self.folder,self.ledger)['diff']['added'][0]['occurrence'],2)

    def test_withdraw_requires_reconfirmation(self):
        self.fixture()
        for decision in ('withdraw','pass'):
            r.decision(self.folder,self.ledger,['shot/S002'],'selection',decision,'test','fixture')
            self.assertIn('film',self.pending())
        self.approve()
        self.assertFalse(self.pending())
        r.confirm(self.folder,self.ledger,'test','fixture',value='withdraw')
        self.assertIn('film approval withdrawn',self.pending()['film'])

    def test_longer_shorter_and_pixel_violation(self):
        self.fixture()
        base = self.cuts
        for length in (9,2):
            chunk = [dict(base['frames'][0],frame=i) for i in range(length)]
            self.cuts = e.replace(base,dict(base,frames=chunk),0,3,'E2',True)
            self.hashes = ['a'*64]*(length+3)
            result = e.compare_shifted(base,self.cuts,[0,3],['a'*64]*6,self.hashes)
            self.assertTrue(result['passed'])
            self.assertEqual(result['frame_map'][0],[3,length])
            self.assertNotIn('shot/S002',self.pending())
            self.hashes[-1] = 'b'*64
            self.cuts['frames'][length]['source_frame'] += 1
            report = r.film_status(self.folder,self.ledger)['protection']
            self.assertEqual(report['violations'],[length,length+2])
            self.select()
            with self.assertRaisesRegex(ValueError,'protected'):
                self.approve('bad edit')
