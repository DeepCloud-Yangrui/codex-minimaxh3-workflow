"""Release checks over clean local fixtures. No claim about an unpublished remote tag."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

import h3pilot
import h3quota
import h3runplan
import h3trial
import h3workflow
import studio
from test_runplan import plan


def candidate():
    cases={f'T{i:02d}-{j}':'pass' for i in range(12) for j in range(1,6)}
    for k in ('T07-5','T08-5','T10-5'):
        cases[k]='unverified'
    cases.update({'T10-3':'stopped','T10-4':'not_applicable'})
    sha='b'*40
    return dict(mode='B',cases=cases,version='v2.3.0',installed=sha,peeled=sha,remote=sha,
                core_match=True,index_verified=True,reconciled=True,
                pilot=dict(state='stop',reasons=['Threshold impossible'],evidence='local simulation'))


def pairs():
    return [dict(kind='guide',project='demo',sequence='offline',shot=shot,seed=i,controlled=True,
                 winner='3D',failed=[],routes=['2D','3D'],gpu_seconds={'2D':2,'3D':1},
                 labor={'2D':2,'3D':1},hard=False,blind=True)
            for shot in ('S006','S007','S009') for i in range(3)]


class DirectorRelease(unittest.TestCase):
    def test_compat(self):
        scripts=Path(__file__).resolve().parent
        source=scripts.parent/'assets/shot.json'
        before=source.read_bytes()
        studio.normalize(source)
        self.assertEqual(before,source.read_bytes())
        for filename in ('h3gate','h3trialrules','h3sources','h3post','h3delivery','h3transfer'):
            self.assertTrue((scripts/(filename+'.py')).is_file())

    def test_closed_features(self):
        self.assertFalse(any(h3pilot.capabilities('B',{}).values()))
        pilot=candidate()
        for name in ('T07-5','T08-5','T10-3','T10-4','T10-5'):
            copy=deepcopy(pilot)
            copy['cases'][name]='pass'
            with self.assertRaises(ValueError):
                h3pilot.release_check(copy)
        proofs=dict(finished=True,pairs=pairs())
        self.assertFalse(h3pilot.capabilities('B',proofs)['recommend_3d'])
        self.assertTrue(h3pilot.capabilities('C',proofs)['recommend_3d'])
        proofs['pairs'].pop()
        self.assertFalse(h3pilot.capabilities('C',proofs)['recommend_3d'])
        audience=dict(authorized=True,unbriefed=True,evidence='fixture',answers=[[True]*3 for _ in range(5)])
        self.assertTrue(h3pilot.capabilities('B',dict(audience=audience))['audience'])
        audience['answers'].pop()
        self.assertFalse(h3pilot.capabilities('B',dict(audience=audience))['audience'])

    def test_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            old=root/'old.sqlite'
            copy=root/'copy.sqlite'
            h3quota.initialize(old,'Demo','Seq',['S001','S002'],3,4)
            who=dict(project_id='Demo',sequence_id='Seq',shot_id='S001',take_id='A',attempt_id='V01')
            h3quota.reserve_batch(old,[(who,1,0)],root/'not_back')
            before=old.read_bytes()
            data=h3runplan.migrate_copy(old,plan(),copy)
            self.assertEqual(data['remaining_video'],2)
            self.assertEqual(h3trial.inventory(copy)[1][0]['status'],'unknown')
            self.assertEqual(old.read_bytes(),before)
            with closing(h3quota.connect(copy)) as db:
                with self.assertRaises(ValueError):
                    h3runplan.writable(db)

    def test_clean_install(self):
        scripts=Path(__file__).resolve().parent
        for module in (h3workflow,h3quota,h3runplan,h3trial,h3pilot,studio):
            self.assertEqual(Path(module.__file__).resolve().parent,scripts)
        self.assertTrue((scripts.parent/'references/pilot230.md').is_file())
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'example'
            h3workflow.init(root)
            result=h3workflow.report(root)
            self.assertEqual(result['issues'],[])
            self.assertEqual((result['sent'],result['images'],result['video']),(0,0,0))
        with self.assertRaises(ValueError):
            h3pilot.release_check(dict(candidate(),core_match=False))

    def test_receipts(self):
        ok=candidate()
        self.assertEqual(h3pilot.release_check(ok)['mandatory'],55)
        for field in ('installed','peeled','version','remote','reconciled','index_verified','pilot'):
            sample=deepcopy(ok)
            sample.pop(field)
            with self.assertRaises(ValueError):
                h3pilot.release_check(sample)
        with self.assertRaises(ValueError):
            h3pilot.release_check(dict(ok,peeled='f'*40))
        ok['cases']['T01-2']='failed'
        with self.assertRaises(ValueError):
            h3pilot.release_check(ok)
