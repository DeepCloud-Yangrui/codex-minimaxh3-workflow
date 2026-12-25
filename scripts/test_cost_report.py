from pathlib import Path
import tempfile
import unittest

import h3cost
import h3labor
from h3stats import stamp


class TestCostReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = dict(project_id='P', sequence_id='Q', shot_id='A', take_id='T1', attempt_id='V1',
                      batch_id='B1', status='failed', stage='all', started=1, ended=9, gpu_seconds=8)
        self.b = dict(self.a, attempt_id='V2', status='success', batch_id='B2', retry_of='V1',
                      started=10, ended=20, gpu_seconds=10, frames=20, fps=24, source_sha256='a'*64)
        self.pic = dict(self.a, attempt_id='I1', stage='frames', status='success', started=0, ended=5,
                        gpu_seconds=5, download_seconds=1)
        self.plan = dict(project='P', sequence='Q', shots=['A'], images=2, video=3)
        self.jobs = [dict(shot='A', key='A/T1/'+t['attempt_id'], batch=t['batch_id'],
                          status=t['status'], video=int(t!=self.pic), images=2 if t==self.pic else 0)
                     for t in (self.pic, self.a, self.b)]
        self.records = dict(tasks=[self.a, self.b, self.b, self.pic])

    def costs(self, **kw):
        return h3cost.reconcile_costs(self.records, (self.plan, self.jobs), **kw)

    def test_expired_before_start(self):
        for k in ("started","ended"):
            self.a.pop(k,None)
        self.a.update(gpu_seconds=0,queue_seconds=120.5)
        report=self.costs()
        self.assertEqual(report["timing"]["queue_seconds"]["known_sum"],120.5)
        self.a.update(queue_seconds=-1)
        with self.assertRaises(ValueError):
            self.costs()

    def test_concurrent_duplicate_retry_image_counts(self):
        r = self.costs()
        self.assertEqual((r['attempts'], r['images'], r['video'], r['image_jobs']), (3, 2, 2, 1))
        self.assertEqual((r['failures'], r['retries'], r['duplicate_downloads']), (1, 1, 1))
        self.assertEqual(r['timing']['gpu_seconds']['known_sum'], 23)
        self.assertEqual(r['elapsed_seconds'], 20)
        self.assertEqual(r['timing']['download_seconds']['known'], 1)
        self.assertIsNone(r['timing']['manual_minutes']['known_sum'])
        self.assertIsNone(r['timing']['queue_seconds']['known_sum'])
        self.assertEqual(r['by_batch']['B1']['failures'], 1)
        h3cost.write_report(r, self.root/'report')
        self.assertTrue((self.root/'report'/'costs.csv').is_file())

    def test_unknown_receipt_and_conflicting_batch(self):
        self.jobs.append(dict(key='A/T2/V3', shot='A', status='unknown', video=1, images=0))
        r = self.costs()
        self.assertEqual(r['attempts'], 4)
        self.assertIsNone(r['elapsed_seconds'])
        self.assertIsNone(r['gpu_seconds'])
        self.assertEqual(r['missing']['gpu_seconds'], ['A/T2/V3'])
        self.jobs[0]['batch']='Wrong'
        with self.assertRaisesRegex(ValueError, 'batch'):
            self.costs()

    def test_mismatched_or_orphan_receipt(self):
        self.records['tasks'].append(dict(self.b, gpu_seconds=8))
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            self.costs()
        self.records['tasks'].pop()
        self.jobs.pop()
        with self.assertRaisesRegex(ValueError, 'Uncharged'):
            self.costs()

    def test_scope_comparison(self):
        prev = self.costs()
        prev['by_shot']['B'] = dict(prev['by_shot']['A'], gpu_seconds=1000)
        self.pic['gpu_seconds']=3
        self.assertEqual(self.costs(prior=prev)['comparison']['delta_gpu_seconds'], -2)
        prev['by_shot'].pop('A')
        self.assertIsNone(self.costs(prior=prev)['comparison']['delta_gpu_seconds'])

    def test_pending_usage_no_formal_acceptance(self):
        sources = dict(project_id='P',sequence_id='Q', complete=True, media_checked=True,
                       frames=[dict(frame=j, shot='A', take='T1', origin='current', source_sha256='a'*64,
                                    source_frame=i, source_fps=24, execution='P/Q/A/T1/V2/B2')
                               for j,i in enumerate([0,1,1,2])], usage=dict(generated=20, entered=20, selected=3))
        r = self.costs(sources=sources)
        self.assertEqual(r['usage']['pending_frames'],4)
        self.assertAlmostEqual(r['usage']['trial_all'],3/20)
        self.assertIsNone(r['usage']['formal_rate'])
        self.records['delivery_confirmed']=True
        r = self.costs(sources=sources)
        self.assertIsNone(r['usage']['formal_rate'])
        sources['frames'][1]['source_sha256']='b'*64
        with self.assertRaisesRegex(ValueError,'[Ss]ource'):
            self.costs(sources=sources)

    def test_pause_midnight_resume_correct_cancel_and_overlap(self):
        p=self.root/'hours.sqlite'
        now=stamp('2026-12-24T23:59:00+08:00')
        def op(action,t,**kw):
            return h3labor.record(p,'editor',action,clock=lambda:now+t,**kw)[0]
        n=op('start',0,task=self.b,phase='试拍')
        op('pause',30,session=n)
        op('resume',90,session=n)
        op('stop',120,session=n)
        self.assertEqual(self.costs(labor=p)['timing']['manual_minutes']['known_sum'],1)
        with self.assertRaises(ValueError):
            op('start',60,task=self.pic,phase='修订')
        op('correct',130,session=n,minutes=.5,reason='exclude break')
        k=op('start',180,task=self.pic,phase='修订')
        self.assertEqual(self.costs(labor=p)['labor']['running'], [k])
        op('cancel',240,session=k,reason='mistaken click')
        r=self.costs(labor=p)
        self.assertEqual(r['timing']['manual_minutes']['known_sum'],.5)
        self.assertEqual(r['labor']['cancelled'],[k])
        self.assertFalse(r['timing']['manual_minutes']['complete'])
