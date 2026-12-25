from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import h3quota as quota
import h3runplan as rp


def plan():
    return dict(project='Demo',sequence='Seq',shots=['S001','S002'],images=4,video=3,
                ledger_id='Prod',revision=1,authorization='offline fixture',
                targets={s:dict(take='A',frames=24,images=1,events=['hold']) for s in ['S001','S002']},
                groups=[dict(id='G1',shots=['S001'],after=[],min_pass=0),
                        dict(id='G2',shots=['S002'],after=['G1'],min_pass=1)])


class TestPlan(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.db=self.base/'old.db'
        self.out=self.base/'copy.db'
        quota.initialize(self.db,'Demo','Seq',['S001','S002'],3,4)

    def test_registered_plan(self):
        a=plan()
        b=deepcopy(a)
        b['groups'].reverse()
        saved=rp.register(self.db,b)
        self.assertEqual(saved,rp.validate_plan(a))
        with closing(quota.connect(self.db)) as db:
            self.assertEqual(rp.current(db),saved)
        self.assertEqual(rp.register(self.db,a),saved)
        with self.assertRaises(ValueError):
            rp.register(self.db,dict(a,authorization='changed'))
        updated=rp.register(self.db,dict(a,revision=2,authorization='changed'))
        self.assertNotEqual(updated['digest'],saved['digest'])

    def test_invalid(self):
        for change,field in [(lambda a:a['groups'][0].update(after=['G2']),'cycle'),
                             (lambda a:a['groups'][0].update(shots=['S001','S001']),'shots'),
                             (lambda a:a['groups'][1].update(shots=['S003']),'shots'),
                             (lambda a:a['targets']['S001'].update(images=4),'images'),
                             (lambda a:a['targets']['S002'].update(take=''),'take'),
                             (lambda a:a.update(video=1),'video')]:
            a=plan()
            change(a)
            with self.assertRaisesRegex(ValueError,field):
                rp.register(self.db,a)
        with closing(quota.connect(self.db)) as db:
            self.assertIsNone(rp.current(db))

    def add_four(self):
        with closing(quota.connect(self.db)) as db, db:
            for s in plan()['shots']:
                for k,v in [('I',0),('V',1)]:
                    db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?)",
                               (s+'/A/'+k,s,v,1-v,str(self.base/k),'stamp'))

    def test_repeat_snapshot(self):
        self.add_four()
        original=self.db.read_bytes()
        first=rp.migrate_copy(self.db,plan(),self.out)
        self.assertEqual(rp.migrate_copy(self.db,plan(),self.out),first)
        self.assertEqual(self.db.read_bytes(),original)
        self.assertEqual((first['before'],first['after']),(4,4))
        with self.assertRaises(ValueError):
            rp.migrate_copy(self.db,dict(plan(),revision=2),self.out)

    def test_hold_uncertain(self):
        self.add_four()
        result=rp.migrate_copy(self.db,plan(),self.out)
        self.assertEqual((result['remaining_video'],result['remaining_images']),(1,2))
        self.assertEqual(len(result['conflicts']),4)
        with closing(quota.connect(self.out)) as db:
            with self.assertRaisesRegex(ValueError,'unresolved'):
                rp.writable(db)

    def test_failed_copy(self):
        self.add_four()
        original=self.db.read_bytes()
        with patch.object(rp,'_install',side_effect=OSError('offline')):
            with self.assertRaises(OSError):
                rp.migrate_copy(self.db,plan(),self.out)
        self.assertFalse(self.out.exists())
        self.assertEqual(original,self.db.read_bytes())
        with closing(quota.connect(self.db)) as db:
            self.assertEqual(quota.summary(db)['video'],2)
            self.assertIsNone(rp.current(db))
