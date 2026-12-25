"""Debit only what the worker would execute, even when callers bypass the CLI."""
import argparse
from pathlib import Path
import unittest

import h3attempt
import h3quota
import studio
import test_group_gate


class PackedCharges(unittest.TestCase):
    def setUp(self):
        self.g=test_group_gate.Gate()
        self.g.setUp()
        self.addCleanup(self.g.doCleanups)
        self.stage=self.g.root/'packed'
        self.stage.mkdir()
        self.out=self.g.root/'published'

    def pack(self,stage='all',dual=False):
        path=self.g.job('S001','V99')
        if dual:
            studio.save(path,dict(studio.read(path),mode='first_last_frame',last_image_prompt='stop'))
        jobs,names,ids,sources=studio.prepare_jobs([path])
        args=argparse.Namespace(stage=stage,parallel=1,film=False,gpus=[])
        self.tag=studio.package(self.stage,names,ids,sources,jobs,args,True)
        self.who=ids[names[0]]
        self.packed=h3attempt.recipes(self.stage/'request.zip',ids,stage)

    def debit(self,v,n,who=None):
        return h3quota.reserve_batch(self.g.db,[(who or self.who,v,n)],self.out,
                                     self.packed,self.tag,self.stage)

    def test_all_may_not_be_declared_image_only(self):
        self.pack()
        for wrong in [(0,1),(1,0),(1,2)]:
            with self.assertRaisesRegex(ValueError,'packed charge'):
                self.debit(*wrong)
            self.assertEqual(self.g.spent(),(0,0))
        result=self.debit(1,1)
        self.stage.rename(self.out)
        h3attempt.mark_sent(self.g.db,result['reservation_id'])
        self.assertEqual(self.g.spent(),(1,1))

    def test_two_images_cannot_be_counted_once(self):
        self.pack('frames',True)
        for wrong in [(1,2),(0,1)]:
            with self.assertRaisesRegex(ValueError,'packed charge'):
                self.debit(*wrong)
        self.debit(0,2)
        self.assertEqual(self.g.spent(),(0,2))

    def test_receipt_does_not_override_batch(self):
        self.pack()
        f=self.stage/'receipt.json'
        original=studio.read(f)
        for receipt in [dict(original,stage='frames'),dict(original,tag='wrong'),
                        dict(original,names=['other']),dict(original,identities={})]:
            studio.save(f,receipt)
            with self.assertRaises(ValueError):
                self.debit(1,1)
        studio.save(f,original)
        with self.assertRaisesRegex(ValueError,'packed charge'):
            self.debit(1,1,dict(self.who,attempt_id='V100'))
        self.g.network.assert_not_called()
        self.assertEqual(self.g.spent(),(0,0))
