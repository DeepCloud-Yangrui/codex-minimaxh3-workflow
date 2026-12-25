import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import h3review as r


class Review(unittest.TestCase):
    def setUp(self):
        self.cuts = dict(project_id='P',edit_id='new',width=64,height=64,fps=24,
            frames=[dict(shot=s,frame=i,crop=[0,0,64,64]) for i,s in enumerate('ABCD')])
        self.hashes = ['test']*4
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger = Path(tmp.name)
        mock = patch.object(r,'checked',return_value=(self.cuts,self.hashes))
        mock.start()
        self.addCleanup(mock.stop)

    def record(self, kind, value='pass'):
        return r.decision(self.ledger,self.ledger,['all'],kind,value,'local test','fixture')

    def test_gate(self):
        with self.assertRaises(ValueError):
            self.record('selection')
        with self.assertRaisesRegex(ValueError,'Pending'):
            r.release(self.ledger,self.ledger,self.ledger,self.ledger)
        with patch('subprocess.run') as cmd:
            cmd.return_value.stderr=b'black_start: 1'
            with self.assertRaisesRegex(ValueError,'intentional'):
                self.record('technical')
            cmd.return_value.stderr=b''
            self.record('technical')
        self.record('visual')
        self.record('selection')
        self.assertEqual(set(r.inspect(None,self.ledger)[2]),{'film'})
        r.confirm(self.ledger,self.ledger,'mock film','fixture')
        self.assertFalse(r.inspect(None,self.ledger)[2])
        self.cuts['frames'][1]['crop'][0]=1
        self.assertEqual(set(r.inspect(None,self.ledger)[2]),{'shot/B','cut/1/A-B','cut/2/B-C','film'})
        self.cuts['frames'][1]['crop'][0]=0
        self.assertFalse(r.inspect(None,self.ledger)[2])
        self.record('selection','withdraw')
        self.assertTrue(r.inspect(None,self.ledger)[2])
        self.assertEqual(len([f for f in self.ledger.glob('*.json') if not f.name.endswith('cut-lock.json')]),4)

    def test_event(self):
        self.cuts.update(events={'grip':['A','C']})
        a = r.fingerprints(self.cuts,self.hashes)
        self.hashes[2]='changed'
        b = r.fingerprints(self.cuts,self.hashes)
        self.assertNotEqual(a['event/grip'], b['event/grip'])
        self.assertEqual(a['shot/B'], b['shot/B'])
