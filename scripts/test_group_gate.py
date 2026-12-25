"""Exercise both CLIs and the transaction boundary with local files, never a worker."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import h3gate as gate
import h3quota as q
import h3runplan as rp
import h3attempt
import studio
from test_runplan import plan


class Gate(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=self.root/'quota.sqlite'
        q.initialize(self.db,'Demo','Seq',['S001','S002'],3,4)
        self.plan=rp.register(self.db,plan())
        self.bind=rp.binding(self.plan)
        self.network=Mock()
        for method in ('ssh','transfer'):
            handle=patch.object(studio,method,self.network)
            handle.start()
            self.addCleanup(handle.stop)

    def job(self,sid,name,take='A',purpose='primary'):
        p=self.root/(name+'.json')
        ids=dict(project_id='Demo',sequence_id='Seq',shot_id=sid,take_id=take,
                 attempt_id=name,purpose=purpose)
        studio.save(p,dict(identity=ids,prefix=sid,video_prompt='move',image_prompt='picture',
                           _runplan=self.bind,reason='Local check'))
        return p

    def run_jobs(self,paths,out,stage='all',db=None):
        args=argparse.Namespace(cmd='run',jobs=paths,out=self.root/out,ledger=db or self.db,
                                stage=stage,film=False,gpus=[],parallel=1,detach=True)
        studio.launch(args)
        return args.out

    def submit(self,sid,name,take='A',purpose='primary'):
        return self.run_jobs([self.job(sid,name,take,purpose)],name)

    def complete(self,out):
        receipt=studio.read(out/'receipt.json')
        sid=receipt['names'][0]
        row=receipt['identities'][sid]
        movie=out/sid/'take.mp4'
        movie.parent.mkdir()
        movie.write_bytes(b'video')
        digest=hashlib.sha256(movie.read_bytes()).hexdigest()
        k=h3attempt.key(row)
        cfg=h3attempt.recipes(out/'request.zip',receipt['identities'],receipt['stage'])[k]
        task=dict(row,batch_id=receipt['tag'],stage=receipt['stage'],prefix=sid,frames=73,
                  source_sha256=digest,status='success',recipe_sha256=cfg['recipe'])
        studio.save(out/'tasks.json',dict(tasks=[task]))
        h3attempt.reconcile(out,self.db)
        ev={k:dict(sha256=digest,actor='reviewer',reason='Checked',range=[0,24],revision='r1',
                   decision='pass',quality=True,continuity=True,events=dict(hold=5))}
        return ev,dict(revision='r1',frames={k:list(range(24))})

    def accept(self):
        out=self.submit('S001','V01')
        notes,cut=self.complete(out)
        gate.grant(self.db,'G1',notes,cut,'operator','first group accepted')
        return out,notes,cut

    def spent(self):
        with closing(q.connect(self.db)) as db:
            r=q.summary(db)
        return r['video'],r['images']

    def test_unknown(self):
        out=self.submit('S001','V01')
        self.network.reset_mock()
        for mode,stage in [('studio','frames'),('quota','all')]:
            job=self.job('S002',mode)
            args=['run',str(job),'--out',str(self.root/mode),'--stage',stage,'--detach']
            if mode=='quota':
                args.insert(0,str(self.db))
            else:
                args+=['--ledger',str(self.db)]
            with patch('sys.argv',['test',*args]),self.assertRaises(ValueError):
                (q if mode=='quota' else studio).main()
        self.assertEqual(self.spent(),(1,1))
        self.network.assert_not_called()
        self.network.return_value='pending'
        studio.fetch(out,False)
        self.assertEqual(self.spent(),(1,1))

    def test_revoked(self):
        out,notes,cut=self.accept()
        self.assertTrue(gate.explain_gate(self.plan,self.db,'G2')['allowed'])
        gate.revoke(self.db,'G1','reviewer','reopen')
        with self.assertRaises(ValueError):
            self.submit('S002','V02')
        gate.grant(self.db,'G1',notes,cut,'operator','confirmed')
        path=out/'S001'/'take.mp4'
        path.write_bytes(b'shift')
        with self.assertRaises(ValueError):
            self.submit('S002','V03')
        path.write_bytes(b'video')
        changed=plan()
        changed['revision']=2
        changed['targets']['S001']['frames']=25
        new=rp.register(self.db,changed)
        with self.assertRaises(ValueError):
            self.submit('S002','V04')
        self.bind=rp.binding(new)
        with self.assertRaises(ValueError):
            self.submit('S002','V05')
        self.assertEqual(self.spent(),(1,1))

    def test_forbidden_paths(self):
        other=self.root/'other.sqlite'
        q.initialize(other,'Demo','Seq',['S001','S002'],3,4)
        a=self.job('S001','a')
        with self.assertRaises(ValueError):
            self.run_jobs([a],'wrong',db=other)
        args=argparse.Namespace(jobs=[a],cmd='run',out=self.root/'noop',film=False,stage='all')
        with self.assertRaises(ValueError):
            studio.launch(args,before_dispatch=lambda *args:None)
        b=self.job('S002','b')
        src=studio.read(b)
        src.pop('_runplan')
        studio.save(b,src)
        with self.assertRaises(ValueError):
            self.run_jobs([a,b],'mixed')
        with self.assertRaises(ValueError):
            self.run_jobs([b],'stripped')
        with self.assertRaises(ValueError):
            q.reserve_batch(self.db,[(src['identity'],1,0)],self.root/'direct')
        self.network.assert_not_called()
        self.assertEqual(self.spent(),(0,0))

    def test_concurrent(self):
        with self.assertRaises(ValueError):
            self.run_jobs([self.job('S001','a'),self.job('S002','b')],'mixed')
        self.assertEqual(self.spent(),(0,0))
        self.accept()
        self.complete(self.submit('S002','V02'))
        def race(name):
            try:
                self.submit('S002',name,name,'repair')
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(race,['R1','R2'])),1)
        self.assertEqual(self.spent(),(3,3))

    def test_reserve_and_stop(self):
        self.accept()
        self.complete(self.submit('S002','V02'))
        self.assertFalse(gate.explain_gate(self.plan,self.db,'G2')['next_group'])
        self.complete(self.submit('S002','R1','B','repair'))
        with self.assertRaises(ValueError):
            self.submit('S002','R2','C','repair')
        self.assertEqual(self.spent(),(3,3))

    def test_revoke_after_pack(self):
        self.accept()
        mark=h3attempt.mark_sent
        def change(*args):
            gate.revoke(self.db,'G1','r','withdrawn')
            mark(*args)
        self.network.reset_mock()
        with patch.object(h3attempt,'mark_sent',side_effect=change),self.assertRaises(ValueError):
            self.submit('S002','V02')
        self.network.assert_not_called()
        rid=studio.read(self.root/'V02'/'reservation.json')['reservation_id']
        self.assertEqual(h3attempt.inspect(self.db,rid)[0]['state'],'reserved')
        h3attempt.void_unsent(self.db,rid,'r','never sent')
        self.assertEqual(self.spent(),(1,1))

    def test_real_reserve_floor(self):
        self.accept()
        self.complete(self.submit('S001','Fix','R','repair'))
        with self.assertRaisesRegex(ValueError,'remaining primary'):
            self.submit('S001','Fix2','R2','repair')
        self.assertEqual(self.spent(),(2,2))

    def test_review_file_and_copied_ledger(self):
        import shutil
        out=self.submit('S001','V01')
        ev,cut=self.complete(out)
        review=self.root/'proof.json'
        studio.save(review,ev)
        gate.grant(self.db,'G1',review,cut,'operator','release')
        other=self.root/'copy.sqlite'
        shutil.copyfile(self.db,other)
        with self.assertRaisesRegex(ValueError,'active ledger'):
            self.run_jobs([self.job('S002','V02')],'copy',db=other)
        studio.save(review,{})
        with self.assertRaisesRegex(ValueError,'Review input changed'):
            self.submit('S002','V03')
        self.assertEqual(self.spent(),(1,1))
