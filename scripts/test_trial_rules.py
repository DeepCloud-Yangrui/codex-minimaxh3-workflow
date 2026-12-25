import subprocess
import tempfile
from pathlib import Path
from h3edit import sha
import unittest

import h3stats
import h3trial
from h3trialrules import decide


def row(take="P", purpose="primary", status="success", attempt="V"):
    return dict(shot="A", key=f"A/{take}/{attempt}", purpose=purpose, status=status,
                sha256="demo", frames=90, images=0, video=1)


class TrialRules(unittest.TestCase):
    def setUp(self):
        self.plan = dict(shots=["A", "B"], video=5, images=3, targets={
            k:dict(take="P", events=["touch"], frames=72) for k in "AB"})
        self.note = dict(sha256="demo", revision="r1", quality=True, continuity=True,
                         events={"touch":25}, actor="editor", reason="verified", decision="pass",
                         range=[9,81])

    def check(self, rows, frames=None, evidence=None):
        cut = dict(revision="r1",frames={r["key"]:list(range(9,81)) if frames is None else frames
                                         for r in rows if r["status"]=="success"})
        rr = evidence if evidence is not None else {k:self.note for k in cut["frames"]}
        out = decide(self.plan,rows,rr,cut)
        self.assertEqual(out,h3stats.trial_summary(self.plan,rows,rr,cut))
        self.assertEqual(out,h3trial.evaluate(self.plan,rows,rr,["A"],cut))
        return out

    def test_primary_only(self):
        alt=row("C","comparison")
        self.assertEqual(self.check([alt])["first_pass"]["A"],"not_shot")
        d=self.check([alt,row()])
        self.assertEqual((d["numerator"], d["available"]),(1,{"A":["A/P/V"]}))
        self.assertFalse(d["formal_approval"])
        self.assertFalse(h3trial.evaluate(dict(self.plan,targets=None),[alt],
                                          {alt["key"]:self.note},["A"])["ready_for_next_group"])

    def test_short_repeat_and_missing(self):
        for frames in [[25],[25]*72,list(range(9,80)),list(range(9,80))+[79]]:
            self.assertEqual(self.check([row()],frames)["numerator"],0)
        for field,value in [("quality",False),("continuity",False),("events",{}),
                            ("revision","old"),("sha256","changed"),("range",[0,1])]:
            evidence={"A/P/V":dict(self.note,**{field:value})}
            self.assertFalse(self.check([row()],evidence=evidence)["available"])

    def test_insert_and_retime(self):
        pick=list(range(9,41))
        self.assertEqual(self.check([row()],pick)["numerator"],0)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"old.mp4"
            subprocess.run(["ffmpeg","-v","error","-nostdin","-f","lavfi","-i",
                            "testsrc2=size=96x64:rate=24","-frames:v","45","-an",str(path)],check=True)
            src = dict(sha256=sha(path),frames=40,source=str(path),indices=list(range(40)))
            self.plan["targets"]["A"]["archive"]=dict(src)
            self.note["archive"]=dict(src)
            self.assertEqual(self.check([row()],pick)["numerator"],1)
            self.note["archive"]["sha256"]="b"*64
            self.assertFalse(self.check([row()],pick)["available"])
            for invalid in (dict(src,sha256="z"*64), dict(src,source=str(path)+".missing"),
                            dict(src,indices=[0]*40), dict(src,indices=list(range(9,49)))):
                self.plan["targets"]["A"]["archive"]=invalid
                self.note["archive"]=invalid
                self.assertFalse(self.check([row()],pick)["available"])
            self.plan["targets"]["A"]["archive"]=src
            self.note["archive"]=src
            path.write_bytes(b"changed")
            self.assertFalse(self.check([row()],pick)["available"])
        del self.plan["targets"]["A"]["archive"]
        self.plan["targets"]["A"]["retime"]=[j for j in range(9,45) for _ in range(2)]
        self.assertEqual(self.check([row()],self.plan["targets"]["A"]["retime"])["numerator"],1)

    def test_repair_does_not_rewrite_first(self):
        items=[row(status="failed"), row("R","repair")]
        d=self.check(items)
        self.assertEqual(d["first_pass"]["A"],"fail")
        self.assertEqual(d["available"],{"A":["A/R/V"]})
        self.note["revoked"]=True
        self.assertEqual(self.check(items)["available"],{})
        self.assertFalse(self.check(items)["ready_for_next_group"])

    def test_pending_dispatch_and_images(self):
        self.assertEqual(self.check([dict(row(status="unknown"),dispatched=False)])["first_pass"]["A"],"not_shot")
        self.assertEqual(self.check([row(status="unknown")])["first_pass"]["A"],"pending")
        self.assertEqual(self.check([dict(row(status="success"),video=0,images=1,key="A/P/I")],
                                    evidence={})["first_pass"]["A"],"not_shot")

    def test_late_repair_requires_primary(self):
        repair=row("R","repair")
        self.assertFalse(self.check([repair])["available"])
        self.assertFalse(self.check([dict(row(),retry_of="old")])["available"])
        self.assertEqual(self.check([row()])["content"]["A"],"pending")
