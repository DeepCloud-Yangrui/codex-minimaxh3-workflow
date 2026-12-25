import json
from pathlib import Path
import shutil
import tempfile
import unittest

from PIL import Image
from h3assets import digest, read_project, write
from h3plan import analyze, batches, diagram, preview, route, stills


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        p = self.root/"a.png"
        Image.new("RGB", (90,60), "gray").save(p)
        self.pic = {"path":"a.png","sha256":digest(p)}
        self.scene = dict(scene_id="房间", unit="normalized", axis=[[0.2,0.4],[0.7,0.4]],
                          light=[0.2,0.1], camera=[0.3,0.85], entry={"门":[0.3,0.1]})
        self.data = dict(director=dict.fromkeys(("goal","obstacle","turn","result","emotion","focus","color","rhythm"),"暂定"),
                         width=160,height=96,fps=30,scenes=[self.scene],shots=[])
        for i in range(3):
            self.data["shots"].append(dict(shot_id=f"S{i}", scene_id="房间", no_props=True,
                  edit_frames=5+i, gen_frames=73, inputs={"first":self.pic}, locked=["first"],
                  views={k:self.pic for k in ("start","peak","end")}, purpose="看清方向",
                  scale="中景",camera="正面",gaze="左",motion="向左",cause="看见",reaction="回头",
                  margin="左侧", action_beats=dict.fromkeys(("prepare","drive","contact","recover"),"转身")))

    def test_routes(self):
        file = self.pic
        for req, mode in [
            ({"image_prompt":"start"},"first_frame"),
            ({"image_prompt":"start","inputs":{"reference":file},"last_image_prompt":"end"},"first_last_frame"),
            ({"inputs":{"first":file}},"existing_first_frame"),
            ({"inputs":{"first":file},"last_image_prompt":"end"},"existing_first_generate_last_frame"),
            ({"inputs":{"first":file,"last":file}},"existing_first_last_frame")
        ]:
            self.assertEqual(route(self.root,req,{})["mode"], mode)
        with self.assertRaises(ValueError):
            route(self.root, {"inputs":{"first":"a.png"},"locked":["first"]}, {})

    def test_continuation(self):
        req = {"continue_from":"S1"}
        prev = {"S1":{"views":{"end":self.pic}}}
        with self.assertRaises(ValueError):
            route(self.root,req,prev)
        self.pic.update(kind="actual", selected=True, source="E002", index=6)
        r = route(self.root,req,prev)
        self.assertEqual(r["depends_on"], ["S1"])
        self.assertEqual(r["locked"], ["first"])
        (self.root/"a.png").write_bytes(b"bad")
        with self.assertRaises(ValueError):
            route(self.root,req,prev)

    def test_dependencies(self):
        self.assertEqual(batches({"A":{"depends_on":["B"]},"B":{"depends_on":["A"]}}), ([], ["A","B"]))
        self.data["shots"][2].update(depends_on=["S0"])
        self.data["shots"][0].update(done_at_start=True)
        r = analyze(self.root,self.data)
        self.assertEqual(r["blocked"], ["S0","S2"])
        self.assertEqual(r["batches"], [["S1"]])

    def test_warnings_and_timing(self):
        self.data["shots"][1].update(must_show_points={"杯":[0.1,0.2]},crop=[0.4,0,1,1],
            checks=[dict(name="进门",observed="屋内",expected="屋外")],requires=["已到家"])
        r = analyze(self.root,self.data)
        self.assertEqual(r["frames"],18)
        self.assertEqual(r["timeline"][1]["end"],11)
        self.assertEqual(len([x for x in r["issues"] if x["level"]=="error"]),3)
        self.assertIn("三镜", r["issues"][-1]["reason"])
        self.assertEqual(sum(n for _,n,_ in stills(self.root,self.data["shots"][0],(128,128))),5)

    def test_scene(self):
        self.scene["fixed"]={"<test>":[0.2,0.7]}
        self.assertIn("&lt;test&gt;", diagram(self.scene))
        with self.assertRaises(ValueError):
            diagram(dict(self.scene,camera=[8,0]))

    def test_existing_project_subset(self):
        write(self.root/"project.json", {"fps":30,"width":160,"height":96})
        row = self.data["shots"][0]
        del row["edit_frames"]
        write(self.root/"shot.json",dict(row, start=100,end=120))
        write(self.root/"board.json",dict(self.data,shots=[{"path":"shot.json","shot_id":"S0"}]))
        report=analyze(self.root,read_project(self.root,"board.json"))
        self.assertEqual(report["frames"],20)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg / FFprobe missing")
    def test_render(self):
        write(self.root/"input.json",self.data)
        out=self.root/"render"
        r=preview(self.root,"input.json",out)
        self.assertEqual(r["videos"]["clean"]["frames"],18)
        self.assertAlmostEqual(r["videos"]["notes"]["duration"],0.6)
        self.assertNotEqual(r["videos"]["notes"]["sha256"],r["videos"]["clean"]["sha256"])
        self.assertTrue((out/"scene-000.svg").exists())
        self.assertEqual(json.loads((out/"schedule.json").read_text(encoding="utf-8"))["blocked"],[])
        with self.assertRaises(FileExistsError):
            preview(self.root,"input.json",out)


if __name__ == "__main__":
    unittest.main()
