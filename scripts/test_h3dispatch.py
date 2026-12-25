"""No connection. Exercise both CLI entry points and real SQLite concurrency."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

import h3labor as labor
import h3quota as quota
import h3stats
import studio


def attempt(attempt_id='I01',**changes):
    return dict(dict(project_id='Demo',sequence_id='Seq',shot_id='S001',take_id='A',
                     attempt_id=attempt_id),**changes)


def simultaneous(db,root):
    sync=Barrier(2)
    def place(code):
        sync.wait(timeout=6)
        try:
            quota.reserve_batch(db,[(attempt(code),1,0)],root/code)
            return code,'accepted'
        except ValueError as error:
            return code,str(error)
    with ThreadPoolExecutor(2) as pool:
        return dict(pool.map(place,['V01','V02']))


class Dispatch(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.db=self.root/'limit.sqlite'
        quota.initialize(self.db,'Demo','Seq',['S001','S002'],2,4)
        self.job=self.root/'S001.json'
        self.data=dict(image_prompt='cup',video_prompt='slow',identity=attempt())
        studio.save(self.job,self.data)

    def state(self):
        with closing(quota.connect(self.db)) as db:
            return quota.summary(db)

    def dispatch(self,out='run',mode='studio',disconnect=False,stage='frames'):
        target=self.root/out
        argv=['run',str(self.job),'--stage',stage,'--out',str(target),'--detach']
        if mode=='studio':
            argv+=['--ledger',str(self.db)]
        if mode=='quota':
            argv.insert(0,str(self.db))
        stream=io.StringIO()
        with patch.object(studio,'ssh',side_effect=OSError('offline') if disconnect else None), \
             patch.object(studio,'transfer'),patch.object(sys,'argv',['entry',*argv]),redirect_stdout(stream):
            try:
                (quota if mode=='quota' else studio).main()
            finally:
                self.output=stream.getvalue()
        return studio.read(target/'receipt.json')

    def test_cli_duplicate_and_standalone(self):
        self.assertTrue(self.dispatch()['budgeted'])
        with self.assertRaisesRegex(ValueError,'Already reserved'):
            self.dispatch('again','quota')
        self.assertFalse((self.root/'again').exists())
        studio.save(self.job,dict(image_prompt='solo',video_prompt='alone'))
        self.assertFalse(self.dispatch('solo','solo')['budgeted'])
        self.assertIn('未计入项目',self.output)
        self.assertEqual(self.state()['images'],1)

    def test_managed_cannot_skip_review_or_budget(self):
        studio.save(self.job,dict(self.data,_managed=dict(video=False),_compiled={}))
        with patch('h3compile.recheck'):
            with self.assertRaisesRegex(ValueError,'h3quota'):
                self.dispatch(mode='solo')
            with self.assertRaisesRegex(ValueError,'frames'):
                self.dispatch(stage='all')
            self.assertEqual(self.state()['images'],0)
            self.assertTrue(self.dispatch(mode='quota')['budgeted'])

    def test_competing_and_atomic(self):
        with self.assertRaisesRegex(ValueError,'remaining'):
            quota.reserve_batch(self.db,[(attempt(k),1,1) for k in ['V01','V02']],self.root/'new')
        self.assertEqual(self.state()['images'],0)
        result=simultaneous(self.db,self.root)
        self.assertEqual(list(result.values()).count('accepted'),1)
        self.assertEqual(self.state()['pending'],['S002'])

    def test_preflight_vs_disconnect_and_retry(self):
        p=self.root/'not-an-image.png'
        p.write_bytes(b'invalid')
        studio.save(self.job,dict(self.data,reference_image=p.name))
        with patch.object(studio.sp,'check_output',side_effect=subprocess.CalledProcessError(1,'ffmpeg')):
            with self.assertRaises(subprocess.CalledProcessError):
                self.dispatch()
        self.assertEqual(self.state()['images'],0)
        studio.save(self.job,self.data)
        with self.assertRaises(OSError):
            self.dispatch(disconnect=True)
        self.assertIn('状态不明',self.output)
        self.assertEqual(self.state()['images'],1)
        studio.save(self.job,dict(self.data,identity=attempt('I02',retry_of='I01')))
        with self.assertRaisesRegex(ValueError,'status'):
            self.dispatch('retry')
        first=self.root/'run'
        task=dict(attempt(),batch_id=studio.read(first/'receipt.json')['tag'])
        for status in ['pending','success','failed']:
            studio.save(first/'tasks.json',dict(tasks=[dict(task,status=status)]))
            if status!='failed':
                with self.assertRaisesRegex(ValueError,'recorded failure'):
                    self.dispatch('retry')
        self.dispatch('retry')
        self.assertEqual(self.state()['images'],2)
        studio.save(self.job,dict(self.data,identity=attempt('I03',retry_of='I01')))
        with self.assertRaisesRegex(ValueError,'already retried'):
            self.dispatch('other')

    def test_labor_coverage_and_reason(self):
        db=self.root/'time.sqlite'
        a=attempt(stage='frames',batch_id='run_1')
        b=attempt('V01',stage='all',batch_id='run_2')
        rows=dict(tasks=[a,b,b])
        def write(action,stamp,**kwargs):
            return labor.record(db,'editor',action,clock=lambda:stamp,**kwargs)[0]
        sid=write('start',20,task=a,phase='筛图')
        with self.assertRaisesRegex(ValueError,'running'):
            write('start',30,task=b,phase='审片')
        write('stop',200,session=sid)
        with self.assertRaisesRegex(ValueError,'reason'):
            write('correct',210,session=sid,minutes=1.5,reason=' ')
        write('correct',210,session=sid,minutes=1.5,reason='扣除休息')
        write('start',220,task=b,phase='审片')
        result=h3stats.summarize(rows,labor=db)
        self.assertEqual(result['manual_minutes'],dict(known=1,total=2,known_sum=1.5,complete=False))
        self.assertEqual(result['labor']['by_shot']['S001'],{'筛图':1.5})
        self.assertEqual(result['labor']['sessions'][sid]['corrections'][0]['before'],3)
        self.assertEqual(len(result['labor']['running']),1)
        self.assertIsNone(result['gpu_seconds_per_delivery_second'])
        self.assertIn('暂无数据',h3stats.page(result))
        with self.assertRaisesRegex(ValueError,'another'):
            h3stats.summarize(dict(tasks=[dict(a,batch_id='other')]),labor=db)
        with self.assertRaisesRegex(ValueError,'already'):
            h3stats.summarize(dict(tasks=[dict(a,manual_minutes=5),b]),labor=db)
