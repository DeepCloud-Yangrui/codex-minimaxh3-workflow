"""Offline managed worker queue checks. Never start a GPU process."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import worker


class WaitTests(unittest.TestCase):
    def run_batch(self, cards, *, managed=True, blocked=0, names=('A',), fail=False):
        now = [0]
        busy = [blocked]
        held, calls = [], []
        def lock(file, flags):
            self.assertEqual(Path(file.name).name, 'gpu6.lock')
            if busy[0]:
                busy[0] -= 1
                raise BlockingIOError
            held.append(file)

        def sleep(delay):
            self.assertTrue(all(f.closed for f in held))
            self.assertGreater(delay, 0)
            now[0] += delay
            self.assertLessEqual(now[0], 120)

        def render(folder, gpu, stage):
            self.assertFalse(held[-1].closed)
            self.assertEqual(gpu, 6)
            calls.append(folder.name)
            if fail:
                raise RuntimeError('render failed')

        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory()))/'test'
            root.mkdir()
            cfg = dict(gpus=[6], parallel=1, stage='frames', names=names)
            if managed:
                cfg.update(budgeted=True, batch_id=root.name,
                           identities={n:dict(shot_id=n, take_id='T1') for n in names})
            (root/'batch.json').write_text(json.dumps(cfg))
            for n in names:
                (root/n/'input').mkdir(parents=True)
                (root/n/'job.json').write_text('{"frames":90, "mode":"first_frame"}')
            fake = Mock(LOCK_EX=1, LOCK_NB=2, flock=lock)
            stack.enter_context(patch.dict('sys.modules', {'fcntl':fake}))
            stack.enter_context(patch.object(os, 'umask'))
            stack.enter_context(patch.object(worker.sp, 'Popen'))
            clock = Mock(time=lambda:100+now[0], monotonic=lambda:now[0], sleep=sleep)
            stack.enter_context(patch.multiple(worker, ROOT=root, device_list=cards,
                                               time=clock, render=render))
            with patch('builtins.print'):
                worker.main()
            self.assertTrue(all(f.closed for f in held))
            with zipfile.ZipFile(root/'results.zip') as z:
                rows = json.loads(z.read('tasks.json'))['tasks']
            return now[0], calls, rows

    def test_gpu_recovers_after_lock_conflict(self):
        elapsed, calls, rows = self.run_batch(lambda:{6:(22500,5)}, blocked=2)
        self.assertGreater(elapsed, 0)
        self.assertEqual(calls, ['A'])
        self.assertEqual(rows[0]['status'], 'success')
        self.assertEqual(rows[0]['started']-rows[0]['queued'], elapsed)

    def test_busy_after_lock_then_recovers(self):
        # Idle on inspection, busy just before launch, idle on a later pass.
        observations = iter([True, False, False])
        elapsed, calls, _ = self.run_batch(lambda:{6:(23000,0 if next(observations,True) else 99)})
        self.assertGreater(elapsed, 0)
        self.assertEqual(calls, ['A'])

    def test_timeout_preserves_whitelist_and_debits(self):
        for invalid in [(22499,0),(24000,6)]:
            elapsed, calls, rows = self.run_batch(lambda:{5:(24000,0),6:invalid}, names=('A','B','C'))
            self.assertEqual((elapsed,calls),(120,[]))
            self.assertEqual([r['shot_id'] for r in rows],['A','B','C'])
            self.assertTrue(all(r['gpu_seconds']==0 and r['queue_seconds']==120 and r['status']=='failed'
                                and '120' in r['reason'] for r in rows))

    def test_never_repeat_started_jobs(self):
        elapsed, calls, rows = self.run_batch(lambda:{6:(24000,0)}, names=('A','B'), fail=True)
        self.assertEqual((elapsed,calls),(0,['A','B']))
        self.assertEqual([r['reason'] for r in rows], ['RuntimeError']*2)

    def test_legacy_unmanaged_returns_without_queue(self):
        elapsed, calls, rows = self.run_batch(lambda:{}, managed=False)
        self.assertEqual((elapsed,calls),(0,[]))
        self.assertEqual(rows[0]['reason'], 'No eligible idle GPU')

    def test_never_repeat_after_losing_card_between_jobs(self):
        observations = iter([True, True, False])
        elapsed, calls, rows = self.run_batch(
            lambda:{6:(23000,0 if next(observations,True) else 99)}, names=('A','B'))
        self.assertGreater(elapsed, 0)
        self.assertEqual(calls, ['A','B'])
        self.assertEqual([r['gpu_seconds'] for r in rows],[0,0])
        self.assertEqual([r['started']-r['queued'] for r in rows],[0,elapsed])

    def test_lock_never_released_by_other_process(self):
        elapsed, calls, rows = self.run_batch(lambda:{6:(24000,0)}, blocked=100)
        self.assertEqual((elapsed,calls),(120,[]))
        self.assertNotIn('started', rows[0])
        self.assertEqual(rows[0]['queue_seconds'], 120)
        self.assertEqual(rows[0]['gpu_seconds'], 0)
