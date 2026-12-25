"""Verify frame planning, preservation, real event anchors and cautious recommendations."""
from copy import deepcopy
import unittest

import h3handles as h
import h3pair as pair
import test_h3compile
from test_h3events import cuts, event


class Handles(unittest.TestCase):
    def test_lengths_and_protected_sources(self):
        a = h.handles(72)
        self.assertEqual([a[k] for k in ("required","gen_frames","source_in","actual_lead","actual_trail")],
                         [84,90,9,9,9])
        self.assertEqual(a["starts"], list(range(6,13)))
        b = h.handles(96)
        self.assertEqual([b["required"], b["gen_frames"]], [108,124])
        self.assertEqual(h.handles(72, keep=[[6,9]])["starts"], [6])
        self.assertEqual(h.handles(72, lead=0, trail=0)["starts"], [0,1])
        self.assertEqual(h.handles(333)["gen_frames"], 345)
        self.assertEqual(h.handles(90, fps=30)["source_length"], 72)
        for option in [dict(frames=334), dict(frames=True), dict(frames=72, keep=[[0,1]]),
                       dict(frames=72, lead=-1), dict(frames=72, available=73)]:
            with self.assertRaises(ValueError):
                h.handles(**option)

    def test_new_draft_reaches_local_compiler(self):
        case = test_h3compile.Compilation()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.board["fps"] = 24
        case.shots[0].update(edit_frames=72)
        case.shots[1].update(depends_on=["S1"])
        case.spec["selected"] = dict(S1="a",S2="b",S3="c")
        request = dict(S1=dict(kind="face"), S4=dict(kind="still"))
        board, spec, report = h.plan(case.board,case.spec,request)
        self.assertEqual(case.shots[0]["gen_frames"], 73)
        self.assertEqual(report["shots"]["S4"]["extra_frames"],0)
        self.assertEqual(report["one_run"], dict(h3=2,images=2))
        self.assertEqual(report["submitted"],0)
        self.assertEqual(spec["selected"], dict(S3="c"))
        case.board, case.spec = board, spec
        result = case.run_plan()["S1"]
        self.assertEqual(result["timing"]["source_frames"], list(range(9,81)))
        self.assertEqual(result["job"]["frames"],90)
        self.assertNotEqual(result["status"], "ready")
        spec["shots"]["S1"]["map"] = [0]*72
        with self.assertRaisesRegex(ValueError, "逐帧"):
            h.plan(board,spec,request)

    def test_recut_retime_and_relock(self):
        base = cuts()
        base["fps"] = 24
        for i,row in enumerate(base["frames"]):
            row.update(source_frame=i)
        original = deepcopy(base)
        recipe = dict(shot="S1", edit_id="E2", source_sha256="a"*64, reason="收尾",
                      source_in=1, keep=[[2,4]], keep_events=["touch"])
        new, same = h.recut(base,recipe,records=[event()])
        self.assertEqual(same["delta"],0)
        self.assertEqual(same["source_frames"],[1,2,3,4,5])
        self.assertEqual(same["changed_events"],["touch"])
        self.assertEqual(base,original)
        short = dict(recipe,edit_frames=3,retime=True)
        new, review = h.recut(base,short,records=[event()],post=dict(cuts=[5]))
        self.assertEqual(review["delta"],-2)
        self.assertEqual(review["review_edges"],[0,3])
        self.assertEqual(review["post_shift"][0]["delta"],-2)
        self.assertTrue(review["requires_relock"])
        self.assertFalse(review["release_approved"])
        for change in [dict(retime=False),dict(keep=[[0,2]]),dict(keep_events=["other"]),
                       dict(edit_id="E1"),dict(source_sha256="b"*64),dict(keep=[],source_in=4)]:
            with self.assertRaises(ValueError):
                h.recut(base,dict(short,**change),records=[event()])
        base["frames"][1]["crop"]=[2,2,12,12]
        with self.assertRaisesRegex(ValueError,"固定裁框"):
            h.recut(base,short,records=[event()])

    def test_missing_anchor_does_not_claim_sync(self):
        first = dict(project="demo",sequence="Q1",shot="S1",take="A",sha256="a"*64,
                     anchors={"hold":3},fps=24,width=64,height=32,frames=5)
        take = pair.alignable(first)
        self.assertEqual(take["anchors"],{})
        known = pair.alignable(dict(first, actual_events={"hold":event()}))
        for stage in ("planned","candidate"):
            second = pair.alignable(dict(first,actual_events={"hold":event(stage=stage)}))
            self.assertFalse(pair.timeline([known,second],"hold")["aligned"])
        self.assertTrue(pair.timeline([known,known],"hold")["aligned"])
        with self.assertRaises(ValueError):
            pair.alignable(dict(first,actual_events={"hold":event(take_id="other")}))

    def test_proposed_trim_cannot_override_protected_frames(self):
        case = test_h3compile.Compilation()
        self.addCleanup(case.doCleanups)
        case.setUp()
        movie = case.movie(12)
        info = dict(project="demo",sequence="Q1",shot="S1")
        config = dict(info,variable="pose",kind="contact",takes=[
            dict(info,take=k,route=k,path=str(movie),reviewed=True,blockers=[],keep=[[3,6]])
            for k in ("A","B")])
        data = pair.compare(config,case.root/"compare")
        choice = dict(action="trim",actor="local",reason="steady",take="A",to=9,pair_id=data["pair_id"])
        with self.assertRaisesRegex(ValueError,"截断"):
            pair.propose(data,dict(choice,**{"from":4}),config)
        prop = pair.propose(data,dict(choice,**{"from":3}),config)
        self.assertEqual(prop["proposal"]["source_frames"], list(range(3,9)))
        self.assertFalse(prop["release_approved"])
        neither = pair.propose(data,dict(choice,action="neither"),config)
        self.assertIsNone(neither["proposal"])

    def test_experiment_requires_three_shared_seeds_and_blind_pairs(self):
        def item(shot,seed,*,bad=False):
            ids = dict(project="Demo",sequence="Q1",shot=shot)
            takes = [dict(ids,route=k,take=k,seed=seed,model="h3",board=shot,width=64,height=32,
                          fps=24,frames=73,prompt=shot,fixed_refs=[],sha256=pair.digest([k,shot,seed]),
                          reviewed=True,blockers=["issue"] if bad else [],seconds=10) for k in "AB"]
            group = dict(ids,kind="contact",variable="guide",takes=takes,difference=[])
            group["pair_id"] = pair.digest(group)
            return dict(pair=group,judgment=dict(pair_id=group["pair_id"],actor="local",
                         blind=["steady","shaky"],reason="hand",winner="A"))
        def trial(rows):
            return pair.experiment(rows,"contact",["A","B"],"guide")["trial"]
        data = [item(s,k) for s in ("S1","S2","S3") for k in range(3)]
        self.assertEqual(trial(data),"A")
        self.assertIsNone(trial(data[:1]))
        self.assertIsNone(trial(data[:8]+[item("S3",4)]))
        self.assertIsNone(trial(data[:8]+[item("S3",2,bad=True)]))
        self.assertIsNone(trial(data[:8]+[data[-2]]))
        for i in (4,5,7,8):
            data[i]["judgment"]["winner"]="tie"
        self.assertIsNone(trial(data))
        data[0]["pair"]["takes"][0]["prompt"]="different"
        self.assertIsNone(trial(data))


if __name__ == "__main__":
    unittest.main()
