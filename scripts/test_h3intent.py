"""A directed shot cannot start with the action already complete."""
import unittest
from unittest.mock import patch
import test_h3compile as fixture
import h3intent
import h3compile


def card():
    return dict(goal="认出同事",audience="被叫住后才抬眼",props=[],allowed=[],
                states=[dict(subject="乙",key="视线",start="低头",end="抬头",first="低头")],
                cues=[dict(slot="first",any=["低头","尚未抬头"],avoid=["抬头"],why="先低头"),
                      dict(slot="video",any=["抬头"],why="听到后反应")])


class Intent(unittest.TestCase):
    def setUp(self):
        c=self.c=fixture.Compilation()
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.s=c.shots[0]
        self.s.update(intent=card(),image_prompt="乙低头")
        self.c.opts["S1"]["video_prompt"]="乙抬头"

    def test_block_before_job(self):
        self.s["image_prompt"]="乙在桌边抬头看甲"
        row=self.c.run_plan()["S1"]
        self.assertIn("乙在桌边抬头看甲",row["reason"])
        self.assertIn("prepare",row["reason"])
        self.assertNotIn("job",row)
        self.s["image_prompt"]="乙低头"
        self.assertEqual(self.c.approve_drafts(self.c.run_plan())["S1"]["status"],"ready")

    def test_missing_motive_and_position(self):
        self.s["intent"]["cues"].append(dict(slot="first",any=["水珠"],why="擦拭动机"))
        self.s["image_prompt"]="低头，没有水珠"
        self.s["intent"]["states"].append(dict(subject="杯",key="位置",start="悬空",end="触桌",first="触桌"))
        why=self.c.run_plan()["S1"]["reason"]
        self.assertIn("水珠",why)
        self.assertIn("悬空",why)
        self.assertIn("触桌",why)

    def test_negation_and_revision(self):
        self.s["image_prompt"]="尚未抬头"
        old=self.c.approve_drafts(self.c.run_plan())
        self.assertEqual(old["S1"]["status"],"ready")
        self.s["intent"]["revision"]=dict(before="点头",reason="改为微笑",actor="测试")
        self.s["action_beats"]["recover"]="微笑"
        later=self.c.run_plan()
        self.assertNotEqual(old["S1"]["fingerprint"],later["S1"]["fingerprint"])
        self.assertEqual(later["S1"]["status"],"confirm")
        self.assertEqual(later["S2"]["status"],"ready")

    def test_legacy_preview(self):
        before=self.c.run_plan()
        self.assertNotIn("intent",before["S2"])
        self.assertIn("suggest",h3intent.audit(self.c.shots[1],{}))
        self.c.board["managed"]=True
        self.s["intent"]["audience"]="   "
        broken=self.c.run_plan()
        self.assertIn("audience",broken["S1"]["reason"])
        self.assertIn("补录",broken["S2"]["reason"])

    def test_no_prompt_leak(self):
        row=self.c.run_plan()["S1"]
        self.assertNotIn("intent",row["job"])
        self.s["intent"]["states"][0]["last"]="低头"
        self.assertIn("last",self.c.run_plan()["S1"]["reason"])
