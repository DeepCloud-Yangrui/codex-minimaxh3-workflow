"""Exercise real input checks before reservation and without starting a worker."""
import argparse
import unittest
from unittest.mock import patch, Mock

from PIL import Image
import h3compile
import h3first
import studio
import test_h3compile as fixture
from test_h3intent import card


class First(unittest.TestCase):
    def setUp(self):
        c=self.c=fixture.Compilation()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.shot=c.shots[0]
        self.shot.pop("image_prompt")
        self.intent=card()
        self.intent["first_text"]="乙低头"
        self.shot.update(intent=self.intent,inputs=dict(first="view.png"))
        c.opts["S1"]["video_prompt"]="抬头"

    def accept(self):
        gate=self.c.run_plan()["S1"]["gate"]
        self.shot["first_review"]=dict(fingerprint=gate["fingerprint"],decision="pass",
            checks=dict.fromkeys(gate["required"],"pass"),actor="fixture",reason="test only")
        return self.c.run_plan()["S1"]

    def test_gap(self):
        g=dict(kind="gap",object=[40,20,135,198],surface=[30,200,220,210],name="底",min_px=20)
        self.intent["visual"]=[g]
        self.assertIn("间隙 2",self.accept()["reason"])
        g["object"][3]=170
        self.assertEqual(self.accept()["status"],"confirm")
        self.assertEqual(self.c.approve_drafts(self.c.run_plan())["S1"]["status"],"ready")
        g.pop("surface")
        self.assertIn("像素框",self.c.run_plan()["S1"]["reason"])

    def test_change_crop_or_picture_or_revoke(self):
        self.accept()
        r=self.c.approve_drafts(self.c.run_plan())
        self.assertTrue(r["S1"]["job"]["_managed"]["video"])
        out=self.c.root/"ready"
        h3compile.build(self.c.root,"board.json","spec.json",out,"decisions.json")
        self.assertNotIn("_managed",studio.normalize(out/"S1.json")[0])
        self.shot["crop"]=[0,.1,1,1]
        self.assertNotIn("fingerprint",self.c.run_plan()["S1"])
        self.shot.pop("crop")
        self.shot["first_review"]["decision"]="withdrawn"
        self.assertNotIn("fingerprint",self.c.run_plan()["S1"])
        self.shot["first_review"]["decision"]="pass"
        Image.new("RGB",(320,256),"green").save(self.c.root/"view.png")
        self.assertNotIn("fingerprint",self.c.run_plan()["S1"])
        with self.assertRaises(ValueError):
            studio.normalize(out/"S1.json")

    def test_detail_and_web(self):
        self.intent["visual"]=[dict(kind="detail",name="动机",object=[40,20,44,23],min_phone_px=8)]
        summary=self.c.run_plan()
        self.assertIn("手机",summary["S1"]["reason"])
        out=self.c.root/"view.html"
        h3first.page(summary,out)
        self.assertIn('width="360"',out.read_text(encoding="utf8"))
        self.intent["visual"][0]["object"]=[20,20,70,90]
        self.shot["crop"]=[.3,0,1,1]
        self.assertIn("超出裁切",self.c.run_plan()["S1"]["reason"])

    def test_optional_occlusion(self):
        g=dict(kind="occlusion",name="门框",object=[0,60,120,190],cover=[125,0,205,254],mode="full")
        self.intent["visual"]=[g]
        self.assertIn("完全遮挡",self.accept()["reason"])
        g["mode"]="partial"
        self.assertEqual(self.accept()["gate"]["status"],"verified")

    def test_stage_before_reservation(self):
        self.shot.pop("inputs")
        self.shot.update(image_prompt="乙低头")
        self.c.approve_drafts(self.c.run_plan())
        out=self.c.root/"jobs"
        h3compile.build(self.c.root,"board.json","spec.json",out,"decisions.json")
        job=out/"S1.json"
        src=studio.read(job)
        self.assertFalse(src["_managed"]["video"])
        h3first.dispatch(src,"frames",True)
        with self.assertRaises(ValueError):
            h3first.dispatch(src,"frames",False)
        args=argparse.Namespace(jobs=[job],cmd="run",film=False,stage="all",out=self.c.root/"unused")
        reserve=Mock()
        # The old fixture patches launch to prevent network calls. Exercise the saved local function.
        with self.assertRaisesRegex(ValueError,"frames"):
            real_launch(args,before_dispatch=reserve)
        reserve.assert_not_called()
        self.assertFalse(args.out.exists())

    def test_review_both_inputs(self):
        self.shot["inputs"]["last"]="view.png"
        self.intent.update(last_text="抬头")
        self.intent["states"][0]["last"]="抬头"
        self.accept()
        self.shot["first_review"]["checks"].pop("last")
        self.assertEqual(self.c.run_plan()["S1"]["gate"]["status"],"pending")


real_launch=studio.launch
