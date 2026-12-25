"""Offline checks, including concurrent clients, crash recovery and exact packed inputs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import h3attempt as attempt
import h3quota as q
import studio


def who(name,**kw):
    return dict(project_id='Demo',sequence_id='Seq',shot_id='S001',take_id='A',
                attempt_id=name,purpose='primary',**kw)


class Chain(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.db=self.base/'limit.db'
        q.initialize(self.db,'Demo','Seq',['S001'],4,4)

    def reserve(self,name,video=1,recipe=None,**kw):
        return q.reserve_batch(self.db,[(who(name,**kw),video,1-video)],self.base/name,packed=recipe)

    def failed(self,packed=None):
        row=self.reserve('V01',recipe=packed)
        if packed:
            attempt.mark_sent(self.db,row['reservation_id'])
        out=self.base/'V01'
        out.mkdir()
        studio.save(out/'receipt.json',dict(tag='batch'))
        studio.save(out/'tasks.json',dict(tasks=[dict(who('V01'),batch_id='batch',stage='all',
                                                      status='failed')]))
        return out

    def test_required_predecessor(self):
        self.reserve('I01',0)
        self.reserve('V01')
        with self.assertRaisesRegex(ValueError,'retry_of'):
            self.reserve('V02')
        with closing(q.connect(self.db)) as db:
            self.assertEqual(q.summary(db)['video'],1)

    def test_one_retry(self):
        self.failed()
        def compete(name):
            try:
                self.reserve(name,retry_of='V01')
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(compete,['V02','V03'])),1)
        with closing(q.connect(self.db)) as db:
            self.assertEqual(q.summary(db)['video'],2)
            self.assertEqual(db.execute("SELECT count(*) FROM retries").fetchone()[0],1)

    def test_fingerprint(self):
        def packed(prefix='A',seed=1,pixel=b'1',mode='first_frame'):
            path=self.base/'request.zip'
            with zipfile.ZipFile(path,'w') as z:
                import json
                z.writestr(prefix+'/job.json',json.dumps(dict(prefix=prefix,video_seed=seed,mode=mode)))
                z.writestr(prefix+'/input/p.png',pixel)
                z.writestr('worker.py',b'worker')
                z.writestr('stills.py',b'stills')
            return attempt.recipes(path,{prefix:who('V01')},'all')['S001/A/V01']
        original=packed()
        self.assertEqual(original,packed('B'))
        self.failed({'S001/A/V01':original})
        for changed in (packed(seed=2),packed(pixel=b'2'),packed(mode='ref2va')):
            self.assertNotEqual(original,changed)
            with self.assertRaisesRegex(ValueError,'recipe'):
                self.reserve('V02',recipe={'S001/A/V02':changed},retry_of='V01')
        self.reserve('V02',recipe={'S001/A/V02':original},retry_of='V01')

    def test_interrupted(self):
        with patch('h3attempt.insert',side_effect=OSError):
            with self.assertRaises(OSError):
                self.reserve('V01')
        with closing(q.connect(self.db)) as db:
            self.assertEqual(q.summary(db)['video'],0)
        row=self.reserve('V01',recipe={'S001/A/V01':dict(recipe='a')})
        rid=row['reservation_id']
        self.assertEqual(attempt.inspect(self.db,rid)[0]['state'],'reserved')
        attempt.void_unsent(self.db,rid,'operator','No published request')
        self.assertEqual(attempt.inspect(self.db,rid)[0]['state'],'void')
        row=self.reserve('V01',recipe={'S001/A/V01':dict(recipe='a')})
        rid=row['reservation_id']
        attempt.mark_sent(self.db,rid)
        with self.assertRaises(ValueError):
            attempt.void_unsent(self.db,rid,'operator','lost connection')
        self.assertEqual(attempt.inspect(self.db,rid)[0]['state'],'sent')
        with closing(q.connect(self.db)) as db:
            self.assertEqual(q.summary(db)['video'],1)

    def test_two_resumes(self):
        out=self.failed()
        attempt.reconcile(out,self.db)
        attempt.reconcile(out,self.db)
        tag='run_'+'1'*32
        data=b'v'*4096+b'ok'
        sha=lambda b:hashlib.sha256(b).hexdigest()
        partial=out/'download.part'
        answer=f'{len(data)}\n{sha(data[:4096])}\n{sha(data)}'
        with patch.object(studio,'ssh',return_value=answer), patch.object(studio,'connection',return_value=('local','1',[])), \
                patch.object(studio.sp,'run',side_effect=lambda *a,**k:partial.write_bytes(data)) as transfer:
            for i in range(2):
                partial.write_bytes(data[:4096])
                studio.resume_zip(out,tag)
                self.assertEqual(partial.read_bytes(),data)
            partial.write_bytes(b'x'*4096)
            with self.assertRaises(ValueError):
                studio.resume_zip(out,tag)
            self.assertEqual(transfer.call_count,2)
        with closing(q.connect(self.db)) as db:
            self.assertEqual(q.summary(db)['video'],1)
