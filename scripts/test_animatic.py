import copy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import h3animatic as anim
from h3blocking import exercise


class Rehearsal(unittest.TestCase):
    def test_contact_order(self):
        plan = exercise(9)
        plan["tracks"]["box"]["shape"] = "cup"
        r = anim.render_animatic(**plan)
        self.assertEqual(r["issues"], [])
        self.assertEqual([x["id"] for x in r["coverage"]], ["above", "approach", "supported", "release", "settle"])
        plan["tracks"]["hand"]["attach"][0]["end"] = 39
        self.assertIn("unsupported", {x["reason"] for x in anim.render_animatic(**plan)["issues"]})

    def test_subject_not_camera(self):
        plan = exercise(7)
        self.assertTrue(anim.render_animatic(**plan)["ready"])
        for name in ("head", "shoulder"):
            plan["tracks"][name]["keys"] = [plan["tracks"][name]["keys"][0]]
        self.assertIn("turn", {x["reason"] for x in anim.render_animatic(**plan)["issues"]})
        p = exercise(11)
        self.assertTrue(anim.render_animatic(**p)["ready"])
        p["tracks"]["head"]["keys"].pop()
        self.assertFalse(anim.render_animatic(**p)["ready"])
        self.assertTrue(anim.render_animatic(**exercise(12))["ready"])

    def test_trim_loss(self):
        p = exercise(11)
        p["cut"] = [0, 36]
        report = anim.render_animatic(**p)
        issue = report["issues"][0]
        self.assertEqual((issue["phase"], issue["frame"]), ("return", 36))

    def test_grip_visibility(self):
        p = exercise(6)
        r = anim.render_animatic(**p)
        self.assertTrue(r["ready"], r["issues"])
        self.assertEqual(r["rows"][50]["grips"], ["giver", "hand"])
        p["camera"]["masks"] = [dict(start=50, end=65, rect=[0, 0, 768, 448], z=50)]
        p["tracks"]["hand"]["attach"][0]["end"] = 65
        r = anim.render_animatic(**p)
        self.assertNotIn("hand", r["rows"][50]["visible"])
        self.assertIn(65, [i["frame"] for i in r["issues"]])

    def test_repeat_and_review_only(self):
        p = exercise(7)
        r = anim.render_animatic(**p)
        self.assertEqual(r, anim.render_animatic(**copy.deepcopy(p)))
        p["camera"]["keys"][-1][3] += .1
        new = anim.render_animatic(**p)
        self.assertEqual(new["rows"][:72], r["rows"][:72])
        self.assertNotEqual(new["rows"][-1], r["rows"][-1])
        with TemporaryDirectory() as folder:
            f = Path(folder)/"renamed.png"
            anim.save_review(anim.draw(r["rows"][0], r, True), f)
            import h3beats
            with self.assertRaisesRegex(ValueError, "预演"):
                h3beats.reject_preview(f)
