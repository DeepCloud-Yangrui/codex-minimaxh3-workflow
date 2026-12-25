"""Exercise mappings, sources, uncertainty and retimes with small synthetic fixtures."""
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import h3edit as edit
import h3events as ev
import h3pair


def cuts():
    rows = [dict(frame=n, shot="S1", take="A", source="shot.mkv",
                 source_sha256="a"*64, source_fps=24, source_frame=f, crop=[0,0,64,32],
                 scale=[64,32], layers=[], order=list(edit.ORDER))
            for n,f in enumerate([2,2,3,0,5])]
    return dict(schema_version=1, start=0, project_id="demo", sequence_id="Q1",
                edit_id="E1", fps=30, width=64, height=32, frames=rows)


def event(i=3, **values):
    row=dict(event_id="touch", project_id="demo", sequence_id="Q1", shot_id="S1", take_id="A",
             attempt_id="T1", source_sha256="a"*64, stage="verified",
             start=i,end=i+1,box=[10,6,12,6],actor="tester",evidence="check")
    return dict(row,**values)


class Events(unittest.TestCase):
    def test_source_join_skip_duplicate_reverse_and_interval(self):
        e=cuts()
        records=[event(i,event_id=str(i)) for i in range(6)] + [event(0,end=6)]
        report=ev.project_events(e,records)
        self.assertEqual([r["positions"] for r in report["events"]],
                         [[3],[],[0,1],[2],[],[4],[0,1,2,3,4]])
        self.assertEqual(ev.verified_frame(e,report,"5"),4)
        for name in ["2","1","4","touch","absent"]:
            with self.assertRaises(ValueError):
                ev.verified_frame(e,report,name)

    def test_crop_partial_layers_and_identity(self):
        e=cuts()
        for swap,label in [({"crop":[23,0,32,32]},"outside"),
                           ({"crop":[17,0,32,32]},"partial"),
                           ({"layers":[{"source":"layer.png","source_sha256":"f"*64}]},"review_layers"),
                           ({"attempt_id":"other"},"not_selected")]:
            x=deepcopy(e)
            x["frames"][2].update(swap)
            result=ev.project_events(x,[event()])
            self.assertEqual(result["events"][0]["visibility"],label)
            with self.assertRaises(ValueError):
                ev.verified_frame(x,result,"touch")
        for field in ("sequence_id","take_id","shot_id","source_sha256"):
            miss=event(**{field:"b"*64})
            self.assertEqual(ev.project_events(e,[miss])["events"][0]["positions"],[])
        with self.assertRaises(ValueError):
            ev.project_events(e,[event(),event(event_id="other",attempt_id="T2")])

    def test_plans_never_promoted(self):
        e=cuts()
        spec=ev.plan_record(event(),{"source_frame":3},"touch","a"*64,[1,2,3,4])
        for record in (spec,event(3,stage="candidate"),event(3,end=5)):
            r=ev.project_events(e,[record])
            self.assertEqual(r["events"][0]["positions"],[2])
            with self.assertRaises(ValueError):
                ev.verified_frame(e,r,"touch")
        for bad in (event(actor=""),event(evidence=" "),event(stage="ok"),event(i=-1),
                    event(0,end=0),event(box=[0,0,0,1]),event(project_id="other")):
            with self.assertRaises(ValueError):
                ev.project_events(e,[bad])
        report=ev.project_events(e,[event()])
        report["events"][0]["positions"]=[3]
        with self.assertRaises(ValueError):
            ev.verified_frame(e,report,"touch")

    def test_anchor_for_native_pair(self):
        t=dict(take="A",sha256="a"*64,project="demo",sequence="Q1",shot="S1",frames=6,fps=24)
        a=ev.event_anchor(t,event(),"hold")
        b=ev.event_anchor(t,event(2),"hold")
        aligned=h3pair.timeline([a,b],"hold")
        self.assertTrue(aligned["aligned"])
        self.assertEqual(next(i["pair"] for i in aligned["rows"] if i["tick"]==0),[3,2])
        self.assertFalse(h3pair.timeline([a,t],"hold")["aligned"])
        with self.assertRaises(ValueError):
            ev.event_anchor(t,event(stage="planned"),"hold")

    def test_retained_post_and_restore(self):
        a=cuts()
        patch=deepcopy(a)
        patch["frames"]=[dict(a["frames"][0],frame=i) for i in range(7)]
        b=edit.replace(a,patch,0,1,"E2",True)
        r=ev.project_events(a,[event()])
        imp=ev.impacted(a,b,[event()],{"events":[{"frame":2}],"captions":[{"start":0,"end":4}]})
        self.assertEqual(imp["changed_events"],["touch"])
        self.assertEqual(imp["post_shift"][0]["action"],"resize/review")
        self.assertEqual(ev.verified_frame(b,ev.project_events(b,[event()]),"touch"),8)
        restored=edit.restore(a,"E3")
        with self.assertRaises(ValueError):
            ev.verified_frame(restored,r,"touch")
        self.assertEqual(ev.verified_frame(restored,ev.project_events(restored,[event()]),"touch"),2)

    def test_source_verification_and_candidate_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            path=root/"shot.mkv"
            subprocess.run(edit.FF+["-f","rawvideo","-s","64x32","-pix_fmt","rgb24","-r","24",
                                    "-i","-","-c:v","ffv1",str(path)],
                           input=b"".join(bytes([f*32])*64*32*3 for f in range(6)),check=True)
            src=event(source_sha256=edit.sha(path))
            e=cuts()
            for row in e["frames"]:
                row["source_sha256"]=src["source_sha256"]
            obs=ev.inspect_source(path,src,root/"evidence",3)
            self.assertEqual(len(obs["observations"]),6)
            self.assertTrue(obs["candidates"])
            self.assertTrue(all(c["stage"]=="candidate" for c in obs["candidates"]))
            report=ev.project_events(e,[src],root)
            self.assertEqual(ev.verified_frame(e,report,"touch"),2)
            with self.assertRaises(ValueError):
                ev.project_events(e,[dict(src,end=7)],root)
            path.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                ev.project_events(e,[src],root)
