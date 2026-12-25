"""Offline contact and cut regressions. No model access."""
import unittest
import h3assets as assets
import h3continuity as chain
import test_h3compile as fixture


def event(action, contacts=(), frame=0, sid="S1", visibility="visible", **extra):
    snapshot = dict(visibility=visibility, contacts=list(contacts), facing="左", **extra)
    row = dict(shot_id=sid, frame=frame, asset_id="cup", action=action, source="local test frame",
               support=snapshot)
    if action in ("offscreen", "occluded"):
        row["support"] = dict(visibility=action)
    elif action in ("handoff", "grip", "regrip"):
        main = next(c for c in contacts if c["role"]=="primary")
        row.update(owner=main["owner"], hand=main["hand"])
    return row


a = dict(owner="甲", hand="右", pad="杯把", role="primary")
b = dict(owner="乙", hand="左", pad="杯底", role="primary")
assist = dict(b, role="assist")
other = dict(owner="乙", hand="右", pad="杯壁", role="assist")


class ContactTests(unittest.TestCase):
    def setUp(self):
        self.c = c = fixture.Compilation()
        c.setUp()
        self.addCleanup(c.doCleanups)
        c.binding("cup", "view.png")
        self.start = event("grip", [a], looks={"乙":{"hair":"短发","costume":"绿衫"}})
        self.shared = event("touch", [a,assist], 13)
        self.transfer = event("handoff", [b], 19)
        self.state = assets.advance({}, self.start)

    def test_interval_and_support(self):
        c = self.c
        c.board["events"] = [self.start,self.shared,self.transfer]
        report = assets.audit(c.root,c.board)
        self.assertFalse(report["issues"])
        self.assertEqual(report["states"]["cup"]["owner"],"乙")
        self.assertEqual([p["end_exclusive"] for p in report["continuity"]["periods"]],[13,19,71])
        with self.assertRaisesRegex(ValueError,"无手"):
            assets.advance(self.state,event("release"))
        with self.assertRaisesRegex(ValueError,"共同承托"):
            assets.advance(self.state,self.transfer)
        surface = assets.advance(self.state,dict(event("put_down",surface="桌面"),location="桌面"))
        self.assertEqual(surface["support"]["surface"],"桌面")
        self.assertEqual(self.state["owner"],"甲")

    def test_regrip_requires_action(self):
        left = event("grip",[b])
        both = event("observe",[b,other],sid="S2")
        both["support"]["facing"] = "右"
        right = event("observe",[b],sid="S3")
        self.c.board["events"] = [left,both,right]
        report = assets.audit(self.c.root,self.c.board)
        self.assertIn("缺换握",report["issues"][0]["reason"])
        self.assertTrue(all("朝向" in str(edge["review"]) for edge in report["continuity"]["joins"]))
        self.assertEqual(self.c.run_plan()["S2"]["status"],"missing")
        both["support"]["basis"] = dict(kind="omit",reason="省略换手")
        with self.assertRaisesRegex(ValueError,"具名确认"):
            assets.advance(assets.advance({},left),both)
        both["support"]["basis"].update(confirmed=True,reviewer="测试")
        self.assertEqual(len(assets.advance(assets.advance({},left),both)["support"]["contacts"]),2)

    def test_facing_and_identity(self):
        turn = event("observe",[a])
        turn["support"]["facing"] = "右"
        with self.assertRaisesRegex(ValueError,"机位"):
            assets.advance(self.state,turn)
        for kind in ("camera","rotate"):
            turn["support"]["basis"] = dict(kind=kind,reason="F12 见过渡")
            self.assertEqual(assets.advance(self.state,turn)["support"]["facing"],"右")
        turn["support"]["looks"] = {"乙":{"costume":"白衫","hair":"长发"}}
        with self.assertRaisesRegex(ValueError,"发型.*服装"):
            assets.advance(self.state,turn)
        turn["support"]["contacts"] = [dict(a,hand="左")]
        with self.assertRaisesRegex(ValueError,"左右手"):
            assets.advance(self.state,turn)

    def test_hidden_and_crop(self):
        partial = assets.advance(self.state,event("observe",[a],visibility="partial"))
        self.assertEqual(partial["support_visibility"],"partial")
        bad = event("occluded")
        bad["support"]["visibility"] = "partial"
        with self.assertRaisesRegex(ValueError,"局部"):
            assets.advance(partial,bad)
        for action in ("occluded","offscreen"):
            hidden = assets.advance(partial,event(action))
            self.assertEqual(hidden["support_visibility"],"unknown")
            with self.assertRaisesRegex(ValueError,"左右手"):
                assets.advance(hidden,event("reappear",[dict(a,hand="左")]))
            with self.assertRaisesRegex(ValueError,"重新核对"):
                assets.advance(hidden,event("observe",[a]))
            self.assertEqual(assets.advance(hidden,event("reappear",[a]))["owner"],"甲")
        self.c.board["events"] = [self.start,event("offscreen",sid="S2"),event("reappear",[a],sid="S3")]
        self.c.shots[1]["verify_visible"] = ["cup"]
        self.assertIn("裁切",self.c.run_plan()["S2"]["reason"])

    def test_revision_and_withdrawal(self):
        c = self.c
        c.opts["S2"]["depends_on"] = ["S1"]
        draft = c.approve_drafts(c.run_plan())
        path = c.movie(73)
        choice = dict(approved=True,take_id="T1",fingerprint=draft["S1"]["fingerprint"],
                      movie=path.name,movie_sha256=assets.digest(path),evidence="已复看")
        c.spec["selected"] = {"S1":choice}
        ready = c.approve_drafts(c.run_plan())
        self.assertFalse(chain.changes(ready,c.confirm)["recheck"])
        choice["evidence"] = "第二次复看"
        for approved, status in ((True,"confirm"),(False,"waiting")):
            choice["approved"] = approved
            rows = c.run_plan()
            self.assertEqual(rows["S2"]["status"],status)
            diff = chain.changes(rows,c.confirm)
            self.assertEqual(diff["recheck"],["S2"])
            self.assertEqual(diff["joins"],[["S1","S2"],["S2","S3"]])
            self.assertIn("S4",diff["retained"])

    def test_observation_lock_and_note_binding(self):
        c = self.c
        c.board["events"] = [self.start,event("observe",[a],sid="S2")]
        c.approve_drafts(c.run_plan())
        self.start["support"]["looks"]["乙"]["hair"] = "新发型"
        diff = chain.changes(c.run_plan(),c.confirm)
        self.assertEqual(diff["recheck"],["S1","S2"])
        issue = dict(shot_id="S1",level="error",reason="换握缺口")
        cut = dict(start=4,frames=[dict(shot="S1",take="T1",source_frame=6)])
        item = chain.note_draft(issue,cut,["abcd"],4,"demo")
        self.assertEqual(item["evidence"],[4,"S1","T1",6,"abcd"])
        with self.assertRaisesRegex(ValueError,"所在镜头"):
            chain.note_draft(dict(issue,shot_id="S2"),cut,["abcd"],4,"demo")


if __name__ == "__main__":
    unittest.main()
