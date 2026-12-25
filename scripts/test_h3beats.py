"""Check rehearsal separately from take approval and network submission."""
import tempfile
import unittest
from pathlib import Path

from PIL import Image
import h3beats as beats
import h3plan
import h3pose
import test_h3pose
import test_h3compile


class Rehearsal(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for i, color in enumerate(("red", "blue", "green", "white", "black")):
            Image.new("RGB", (64, 64), color).save(self.root/f"{i}.png")
        self.shot = dict(shot_id="S3", edit_frames=72, cause="发现水迹", purpose="抽纸",
                         reaction="靠近杯沿", gaze="朝下")

    def make(self, kind, lengths):
        poses = [dict(image=f"{i}.png", phase=p, frames=n)
                 for i, (p, n) in enumerate(zip(beats.ORDER[kind], lengths))]
        self.shot["edit_frames"] = sum(lengths)
        self.shot["performance"] = dict(kind=kind, poses=poses, understand="看清动作",
                                        intent=self.shot["purpose"])
        return poses

    def check(self):
        return beats.coverage(self.root, self.shot, 120)

    def test_static_once_legacy_repeats_and_handoff(self):
        self.shot["views"] = dict.fromkeys(("start", "peak", "end"), "0.png")
        self.assertEqual(self.check()["distinct"], 1)
        self.assertEqual(self.check()["scope"], "构图预演")
        self.make("still", [72])
        self.assertEqual(self.check()["scope"], "静止构图")
        self.assertEqual(len(beats.three_views(self.shot)["views"]), 3)
        for pose in self.make("handoff", [16, 16, 16, 16, 32]):
            pose["image"] = "0.png"
        self.assertEqual(self.check()["scope"], "构图预演")
        self.assertFalse(self.check()["performance_verified"])

    def test_pixel_identity_and_subtle_cues(self):
        poses = self.make("expression", [24, 24, 24])
        Image.new("RGB", (64,64), "red").save(self.root/"resaved.png", compress_level=0)
        Image.new("RGB", (64,64), (254,0,0)).save(self.root/"near.png")
        poses[1].update(image="resaved.png")
        poses[2].update(image="near.png")
        info = self.check()
        self.assertEqual(info["poses"][1]["repeat_of"], "start")
        self.assertEqual(info["poses"][2]["near"], "start")
        self.assertEqual(info["distinct"], 2)
        self.assertEqual(len(list(h3plan.stills(self.root, self.shot, (64,64)))), 3)

    def test_insert_and_placeholder(self):
        poses = self.make("action", [24, 24, 24])
        poses[1]["insert"] = True
        self.assertEqual(self.check()["new_cuts"], [144,168])
        self.assertEqual([x[1] for x in h3plan.stills(self.root, self.shot, (64,64))], [24]*3)
        del poses[1]["image"]
        with self.assertRaises(ValueError):
            self.check()
        poses[1]["source_kind"] = "placeholder"
        self.assertEqual(self.check()["scope"], "构图预演")
        self.assertIn("占位", list(h3plan.stills(self.root, self.shot, (64,64)))[1][0])
        poses[1]["frames"] += 1
        with self.assertRaises(ValueError):
            self.check()

    def test_handoff_order_missing_return_and_choice(self):
        poses = self.make("handoff", [12, 12, 28, 19, 25])
        self.assertEqual(self.check()["scope"], "动作预演待看")
        poses[2], poses[3] = poses[3], poses[2]
        with self.assertRaisesRegex(ValueError, "先托稳"):
            self.check()
        self.shot["purpose"] = "点头回应"
        self.make("nod", [36,36])
        self.assertEqual(self.check()["missing"], ["return"])
        self.make("smile", [24,24,24])
        with self.assertRaisesRegex(ValueError, "意图"):
            self.check()
        self.shot["purpose"] = "微笑致意"
        self.shot["performance"].update(intent="微笑致意", replaces="点头回应",
            choice=dict(status="adopt", reviewer="导演", reason="回正不清楚，调整为笑容"))
        self.assertFalse(self.check()["take_selected"])

    def test_pose_fallback(self):
        pose = self.make("still", [72])[0]
        checks = h3pose.render(test_h3pose.fixture(), self.root/"scene", fallback=True)
        pose.update(image="scene/"+checks["checks"][0]["image"], source_kind="pose",
                    camera="side", checks="scene/checks.json")
        observed = self.check()["poses"][0]
        self.assertEqual(observed["mode"], "2D")
        self.assertTrue(observed["review_only"])
        self.assertFalse(observed["angle_verified"])
        pose["camera"] = "top"
        with self.assertRaisesRegex(ValueError, "机位"):
            self.check()

    def test_review_copy_cannot_be_direct_or_bound_input(self):
        case = test_h3compile.Compilation()
        self.addCleanup(case.doCleanups)
        case.setUp()
        first = case.shots[0]
        Image.new("RGB", (320,256), "yellow").save(case.root/"labels.png", compress_level=0)
        first.update(inputs={"first":"view.png"}, performance=dict(kind="still", understand="讲解",
            poses=[dict(image="labels.png", source_kind="marked", phase="start", frames=71)]))
        self.assertIn("说明图", case.run_plan()["S1"]["reason"])
        clean = list(h3plan.stills(case.root, first, (64,64)))[0][-1]
        self.assertNotEqual(clean.getpixel((32,32)), (255,255,0))
        cover = beats.coverage(case.root, first)
        blocked = beats.unsafe_pixels(case.root, case.board, {"S1":cover})
        with self.assertRaisesRegex(ValueError, "说明图"):
            beats.guard_bindings(case.root, [dict(asset_id="a",version="1")],
                                 {("a","1"):dict(path="view.png")}, blocked)
        first["performance"]["poses"][0].update(source_kind="sketch")
        self.assertIn("未核草图", case.run_plan()["S1"]["reason"])


if __name__ == "__main__":
    unittest.main()
