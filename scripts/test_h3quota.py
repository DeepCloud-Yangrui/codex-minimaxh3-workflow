"""The offline quota ledger rejects duplicate or oversized batches atomically."""
from pathlib import Path
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch
from argparse import Namespace
import studio
import json
import sqlite3

import h3quota as q


class Quota(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.r=Path(tmp.name)
        self.path=self.r/'budget.sqlite'
        q.initialize(self.path,'Tea','Main',['S001','S002'],3,3)

    def job(self,shot,attempt,mode='first_frame'):
        row=dict(prefix=shot,image_prompt='first',video_prompt='move',
                 identity=dict(project_id='Tea',sequence_id='Main',shot_id=shot,
                               take_id='T01',attempt_id=attempt),mode=mode)
        if mode=='first_last_frame':
            row['last_image_prompt']='last'
        p=self.r/(shot+attempt+'.json')
        p.write_text(json.dumps(row),encoding='utf8')
        return p

    def test_remote_dispatch_accounting(self):
        ids=dict(project_id='Tea',sequence_id='Main',shot_id='S001',take_id='T01',attempt_id='V01')
        for invalid in [(ids,-1,0),(ids,0,-1),(ids,True,1),(dict(ids,project_id='Other'),1,0)]:
            with self.assertRaises(ValueError):
                q.reserve_batch(self.path,[invalid],self.r/'pending')
        state=q.reserve_batch(self.path,[(ids,1,0)],self.r/'pending')
        self.assertEqual(state['pending'],['S002'])
        with self.assertRaisesRegex(ValueError,'Already reserved'):
            q.reserve_batch(self.path,[(ids,1,0)],self.r/'another-out')

    def test_no_charge_on_invalid_batch(self):
        a,b=[self.job('S001',str(i)) for i in (1,2)]
        data=json.loads(b.read_text())
        for prefix,msg in [('s001','duplicate prefix'),('alt','distinct takes')]:
            data['prefix']=prefix
            b.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError,msg):
                q.reserve(self.path,[a,b],'all',self.r/'out')
            with closing(q.connect(self.path)) as db:
                self.assertEqual(q.summary(db)['images'],0)

    def test_dispatch_snapshot_and_failed_attempt(self):
        a=self.job('S001','1')
        args=Namespace(jobs=[a],cmd='run',stage='all',film=False,parallel=1,gpus=[],out=self.r/'one')
        def charge(jobs,ids,stage,out):
            # Even an edit during reservation must not change the submitted job.
            self.job('S001','1','first_last_frame')
            q.reserve_prepared(self.path,jobs,ids,stage,out)
        with patch.object(studio,'ssh',side_effect=OSError('offline')), self.assertRaises(OSError):
            studio.launch(args,before_dispatch=charge)
        self.assertEqual(json.loads((args.out/'local-inputs.json').read_text())['S001']['job']['mode'],'first_frame')
        with closing(q.connect(self.path)) as db:
            self.assertEqual((q.summary(db)['images'],q.summary(db)['video']),(1,1))
        with self.assertRaisesRegex(ValueError,'Already reserved'):
            q.reserve(self.path,[a],'all',self.r/'two')

    def test_keep_remaining_shots(self):
        # Distinct takes isolate budget protection from duplicate-attempt checks.
        def take(num):
            path=self.job('S001',str(num))
            data=studio.read(path)
            data['identity']['take_id']='T0'+str(num)
            studio.save(path,data)
            return path
        for num in (1,2):
            q.reserve(self.path,[take(num)],'all',self.r/'out')
        with self.assertRaisesRegex(ValueError,'remaining'):
            q.reserve(self.path,[take(3)],'all',self.r/'out')
        state=q.reserve(self.path,[self.job('S002','1')],'all',self.r/'out')
        self.assertEqual((state['video'],state['images'],state['pending']),(3,3,[]))

    def test_count_end_frame_and_rollback(self):
        a,b=[self.job(k,'1','first_last_frame') for k in ['S001','S002']]
        with self.assertRaisesRegex(ValueError,'Image'):
            q.reserve(self.path,[a,b],'frames',self.r/'out')
        self.assertEqual(q.reserve(self.path,[a],'frames',self.r/'out')['images'],2)
        with self.assertRaisesRegex(ValueError,'Already reserved'):
            q.reserve(self.path,[a],'frames',self.r/'out')
        with closing(q.connect(self.path)) as db:
            self.assertEqual(q.summary(db)['video'],0)
        with self.assertRaises(sqlite3.IntegrityError):
            q.initialize(self.path,'Tea','Main',['S001'],999,999)
