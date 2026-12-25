"""Exercise actual local draft compilation. Model dispatch is forbidden here."""
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from h3assets import digest
import h3compile as compiler
import studio


class Compilation(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        for method in ("launch","ssh","transfer"):
            block = patch.object(studio, method, side_effect=AssertionError("remote call"))
            block.start()
            self.addCleanup(block.stop)
        self.board = dict(width=320, height=256, fps=30,
            director=dict.fromkeys(("goal","obstacle","turn","result","emotion","focus","color","rhythm"),"quiet"),
            scenes=[dict(scene_id="room", unit="normalized", axis=[[0,0],[1,1]],
                         light=[0,1],camera=[1,0])],shots=[],assets=[])
        self.spec = dict(project_id="demo", sequence_id="Q1", shots={})
        Image.new("RGB",(320,256),"yellow").save(self.root/"view.png")
        for sid in ("S1","S2","S3","S4"):
            self.board["shots"].append(dict(shot_id=sid, scene_id="room", no_props=True,
                views=dict.fromkeys(("start","peak","end"),"view.png"),
                action_beats=dict(prepare="watch", drive="reach", contact="grasp", recover="leave"),
                image_prompt="start", purpose="pass", scale="mid", motion="right", camera="fixed",
                margin="edge", gaze="left", cause="return", reaction="nod", edit_frames=71, gen_frames=73))
            self.spec["shots"][sid]=dict(take_id="T1", attempt_id="V1")
        self.shots = self.board["shots"]
        self.opts = self.spec["shots"]
        self.confirm = {}

    def run_plan(self):
        studio.save(self.root/"board.json",self.board)
        studio.save(self.root/"spec.json",self.spec)
        studio.save(self.root/"decisions.json",self.confirm)
        return compiler.prepare(self.root,"board.json","spec.json","decisions.json")

    def approve_drafts(self, report):
        self.confirm.update({k:r["fingerprint"] for k,r in report.items() if "fingerprint" in r})
        return self.run_plan()

    def binding(self, name, media, parts="face"):
        self.board["assets"].append(dict(asset_id=name, version="v1", role=name, source="fixture",
            allowed=[parts],exclude=[],status="usable",path=media,sha256=digest(self.root/media)))
        return dict(slot="ref2va",asset_id=name,version="v1",rule="use reference",parts=[parts])

    def movie(self, n):
        movie = self.root/"sample.mp4"
        sp.run(["ffmpeg","-nostdin","-v","error","-f","lavfi","-i","testsrc2=s=320x256:r=24",
                "-frames:v",str(n),"-c:v","libx264","-pix_fmt","yuv420p",str(movie)],check=True)
        return movie

    def test_mapping_and_approved_launch(self):
        self.shots[0].update(establishes=["door"])
        self.shots[1].update(requires=["door"])
        draft=self.run_plan()
        self.assertTrue(all(row["status"]=="confirm" for row in draft.values()))
        self.assertEqual(len(draft["S1"]["timing"]["source_frames"]),71)
        self.assertEqual(draft["S1"]["timing"]["gen_frames"],73)
        self.assertIn("grasp",draft["S1"]["draft"])
        self.approve_drafts(draft)
        out = self.root/"batch"
        result=compiler.build(self.root,"board.json","spec.json",out,"decisions.json")
        self.assertTrue(all(row["status"]=="ready" for row in result.values()))
        self.assertEqual(studio.normalize(out/"S1.json")[0]["frames"],73)
        self.opts["S1"]["video_prompt"]="other"
        self.shots[1]["gen_frames"]=72
        self.opts["S3"]["source_in"]=60
        self.shots[3]["requires"]=["unknown"]
        changed=self.run_plan()
        self.assertEqual(changed["S1"]["status"],"confirm")
        for sid in ("S2","S3","S4"):
            self.assertEqual(changed[sid]["status"],"missing")
        with self.assertRaisesRegex(ValueError,"重新编译"):
            studio.normalize(out/"S1.json")

    def test_order_parts_and_integrity(self):
        self.shots[0].pop("image_prompt")
        for name in ("red","blue"):
            Image.new("RGB",(320,256),name).save(self.root/(name+".png"))
        refs=[self.binding(name,name+".png") for name in ("red","blue")]
        self.opts["S1"]["bindings"]=refs
        self.shots[0]["refs"]=[dict(asset_id="red",version="v1",parts=["face"])]
        first = self.run_plan()["S1"]
        self.assertIn("<Picture 1> red",first["compiled_prompt"])
        refs.reverse()
        other = self.run_plan()["S1"]
        self.assertIn("<Picture 1> blue",other["compiled_prompt"])
        self.assertNotEqual(first["fingerprint"],other["fingerprint"])
        self.opts["S1"]["bindings"]=refs[:1]
        self.assertIn("audit_only",self.run_plan()["S1"]["reason"])
        self.opts["S1"]["bindings"]=refs
        refs[0]["parts"]=["coat"]
        self.assertIn("blue",self.run_plan()["S1"]["reason"])
        refs[0]["parts"]=["face"]
        (self.root/"blue.png").write_bytes(b"wrong")
        self.assertIn("摘要变化", self.run_plan()["S1"]["reason"])
        (self.root/"blue.png").unlink()
        broken=self.run_plan()
        self.assertIn("blue", broken["S1"]["reason"])
        self.assertIn("fingerprint",broken["S2"])

    def test_ref_video_truncation(self):
        movie = self.movie(72)
        self.shots[0].pop("image_prompt")
        ref = self.binding("move",movie.name,"motion")
        self.opts["S1"]["bindings"] = [ref]
        ref["events"] = [69]
        self.assertIn("56/72", self.run_plan()["S1"]["reason"])
        ref["events"] = [55]
        self.assertIn("only first", self.run_plan()["S1"]["reason"])
        ref["allow_truncate"] = True
        self.assertIn("fingerprint",self.run_plan()["S1"])

    def test_dependency_and_recheck(self):
        self.shots[1].pop("image_prompt")
        self.shots[1]["continue_from"]="S1"
        self.shots[3]["depends_on"]=["S2"]
        draft = self.approve_drafts(self.run_plan())
        self.assertEqual([k for k,v in draft.items() if v["status"]=="ready"],["S1","S3"])
        self.assertEqual(draft["S2"]["status"],"waiting")
        movie = self.movie(73)
        end = self.root/"end.png"
        Image.new("RGB",(320,256),"black").save(end)
        item = dict(approved=True, take_id="T1", fingerprint=draft["S1"]["fingerprint"],
            evidence="test",movie=movie.name,movie_sha256=digest(movie),path=end.name,sha256=digest(end))
        self.spec["selected"]={"S1":item}
        self.assertIn("实际最后一帧",self.run_plan()["S2"]["reason"])
        sp.run(["ffmpeg","-nostdin","-v","error","-y","-i",str(movie),"-vf",
                "select=eq(n\\,72)","-frames:v","1",str(end)],check=True)
        item["sha256"]=digest(end)
        ready=self.approve_drafts(self.run_plan())
        self.assertEqual(ready["S2"]["status"],"ready")
        self.assertEqual(ready["S2"]["job"]["first_frame_image"],str(end))
        item["evidence"]="new decision"
        expired=self.run_plan()
        self.assertEqual([v["status"] for v in expired.values()],["ready","confirm","ready","waiting"])
        self.shots[0].update(depends_on=["S2"])
        self.shots[2].update(depends_on=["S9"])
        bad=self.run_plan()
        self.assertIn("S1 → S2 → S1",bad["S1"]["reason"])
        self.assertIn("S9",bad["S3"]["reason"])


if __name__=="__main__":
    unittest.main()
