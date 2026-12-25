import json
from pathlib import Path
import tempfile
import subprocess
import sys
import unittest
from unittest.mock import patch

import h3workflow as w
import h3trial
import h3quota
import studio


class OfflineProject(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"New project"
        w.init(self.root)

    def test_walk(self):
        script=Path(__file__).parent/"studio.py"
        for operation in ["check","next","resume","report"]:
            p=subprocess.run([sys.executable,"-B",str(script),"workflow",operation,str(self.root)],
                             cwd=self.root.parent,check=True,capture_output=True,encoding="utf8")
            self.assertEqual(json.loads(p.stdout)["sent"],0)
        self.assertTrue((self.root/"report.json").exists())
        self.assertFalse((self.root/"quota.sqlite").exists())

    def test_diagnostics(self):
        for key in ["image","support","review"]:
            path=self.root/"S001"/(key+".json")
            data=path.read_bytes()
            path.unlink()
            issue=w.check(self.root)["issues"][0]
            self.assertEqual((issue["shot"],issue["field"],issue["charge"]),("S001",key,0))
            self.assertIn(key,issue["file"])
            self.assertTrue(issue["next"])
            path.write_bytes(data)
        self.assertFalse(w.check(self.root)["issues"])

    def test_resume(self):
        for pos in ["image","retrieval","edit","report"]:
            w.record(self.root,pos,"pending")
            a=w.resume(self.root)
            self.assertEqual(a,w.resume(self.root))
            self.assertEqual(a["pending"][-1]["step"],pos)
            self.assertFalse(a["sent"])
            w.record(self.root,pos,"done")

    def test_no_network(self):
        with patch.object(studio,"launch",side_effect=AssertionError):
            with self.assertRaises(ValueError):
                w.dispatch(self.root,["bad"],"frames","out")
            with self.assertRaises(FileExistsError):
                w.init(self.root)
        f=self.root/"S001"/"image.json"
        f.write_text("{}",encoding="utf8")
        self.assertEqual(w.check(self.root)["issues"][0]["field"],"image")

    def test_rebuild(self):
        a=w.report(self.root)
        (self.root/"report.json").unlink()
        self.assertEqual(w.report(self.root),a)
        self.assertIsNone(a["labor_minutes"])
        self.assertEqual(a["video"],0)
        self.assertIsNone(a["formal_rate"])


class EnrolledProject(unittest.TestCase):
    def test_failed_preflight_and_recovery(self):
        from h3action import compile_actions
        from h3study import freeze_study
        from h3runplan import binding
        from test_director_base import study
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/"plan"
            spec=freeze_study(study(),{})
            shots=spec["plan"]["shots"]
            actions={k:compile_actions(dict(shot_id=k,edit_frames=24),
                     dict(subject="box",goal="support",phases=[dict(id="hold",start=0,end=24,
                          min_frames=6,regions=["base"],result="resting")])) for k in shots}
            packets={k:dict(support=dict(plane="table",point=[0,1]),
                            review=dict(actor="demo",status="ready",reason="dry run")) for k in shots}
            w.enroll(root,spec,actions,packets)
            plan,rows=h3trial.inventory(root/"quota.sqlite")
            job=root/"job.json"
            camera=studio.read(root/"S002/camera.json")
            ids=dict(project_id="Demo",sequence_id="Seq",shot_id="S002",take_id="A",
                     attempt_id="I02",purpose="primary")
            data=dict(identity=ids,_runplan=binding(plan),video_seed=2,prefix="S002",
                      frames=camera["gen_frames"],image_prompt="demo",video_prompt="test")
            with patch.object(studio,"ssh",side_effect=AssertionError):
                w.write(job,data)
                with self.assertRaises(ValueError):
                    w.dispatch(root,[job],"frames","premature")
                self.assertTrue(w.resume(root)["pending"])
                self.assertFalse(w.recover(root,"premature","test","rejected before debit")["pending"])
                w.write(job,dict(data,video_seed=9))
                with self.assertRaisesRegex(ValueError,"seed"):
                    w.dispatch(root,[job],"frames","wrong")
            self.assertEqual(h3trial.inventory(root/"quota.sqlite")[1],[])

    def test_reuse_does_not_open_independent_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"example"
            w.init(root)
            with patch.object(studio,"launch",side_effect=AssertionError):
                with self.assertRaises(ValueError):
                    w.dispatch(root,[], "all", "demo", reuse=["another"])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"project"
            root.mkdir()
            with self.assertRaises(ValueError):
                w.reuse_in_project(root,[root.parent])
            prior=root/"first"
            prior.mkdir()
            with self.assertRaises(ValueError):
                w.reuse_in_project(root,[prior])
            w.write(prior/"receipt.json",dict(budgeted=True))
            w.write(prior/"tasks.json",dict(tasks=[]))
            self.assertEqual(w.reuse_in_project(root,[prior]),[prior])
