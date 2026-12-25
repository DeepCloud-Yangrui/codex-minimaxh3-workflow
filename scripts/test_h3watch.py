from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image, ImageDraw

import h3edit as edit
import h3evidence as ev
import h3watch as watch
from test_h3evidence import cards


def toy(parts):
    frame = Image.new("RGB", (96,64), "black")
    pen = ImageDraw.Draw(frame)
    for (x,y,w,h), color in parts:
        pen.rectangle((x,y,x+w-1,y+h-1), fill=color)
    return frame


def probe(kind, boxes, end=2, **options):
    return dict(kind=kind, part="杯", start=0, end=end, targets={
        k:dict(xywh=b) for k,b in boxes.items()}, **options)


def run(frames, config, cut=None):
    rows = [dict(frame=f, source_frame=f, take="A", shot="S2" if cut == f else "S1")
            for f in range(len(frames))]
    return watch.observe(frames, rows, [config])


class Probes(unittest.TestCase):
    def setUp(self):
        self.prop = [42,16,12,12]
        self.hand = [34,16,8,12]
        self.table = [38,30,20,5]
        self.recv = [42,33,12,7]
        self.first = toy([(self.prop,"blue"),(self.hand,"red")])

    def test_grip_tracks_releases_and_still(self):
        cfg = probe("grip", dict(prop=self.prop,hand=self.hand), end=3, side="left")
        shifted = toy([([45,16,12,12],"blue"), ([37,16,8,12],"red")])
        loose = toy([([46,16,12,12],"blue"), ([30,16,8,12],"red")])
        observed = run([self.first,shifted,loose],cfg)
        self.assertEqual(observed["alerts"][0]["frame"],2)
        self.assertEqual(observed["traces"][0]["frames"][1]["xyxy"]["prop"][0],45)
        self.assertFalse(run([self.first]*3,cfg)["alerts"])
        self.assertFalse(observed["automatic_approval"])

    def test_new_anchor_and_camera_change(self):
        target = dict(prop=self.prop,hand=self.hand)
        shots = [self.first]*2
        self.assertEqual(run(shots,probe("reappear",target,side="right"))["alerts"][0]["kind"],
                         "reappear")
        self.assertFalse(run(shots,probe("reappear",target,side="left"))["alerts"])
        cut = run(shots,probe("grip",target),cut=1)
        self.assertEqual(cut["traces"][0]["status"],"cut")
        self.assertFalse(cut["alerts"])

    def test_stops_on_loss_and_zoom(self):
        for changed in (toy([(self.prop,"blue")]),
                        toy([([42,16,19,19],"blue"),(self.hand,"red")])):
            cfg=probe("grip",dict(prop=self.prop,hand=self.hand),end=3)
            result=run([self.first,changed,self.first],cfg)
            self.assertEqual(result["pending"][0]["frame"],1)
            self.assertFalse(result["alerts"])
            self.assertEqual(len(result["traces"][0]["frames"]),1)

    def test_space_and_order(self):
        near = toy([(self.prop,"blue"),(self.table,"yellow")])
        self.assertEqual(run([near]*2,probe("space",dict(prop=self.prop,table=self.table)))
                         ["alerts"][0]["frame"],0)
        start = toy([(self.prop,"blue"),(self.hand,"red"),(self.recv,"green")])
        early = toy([(self.prop,"blue"),([28,16,8,12],"red"),(self.recv,"green")])
        catch = toy([(self.prop,"blue"),(self.hand,"red"),([42,28,12,7],"green")])
        cfg = probe("order",dict(prop=self.prop,giver=self.hand,receiver=self.recv))
        self.assertTrue(run([start,early],cfg)["alerts"])
        self.assertFalse(run([start,catch,early],dict(cfg,end=3))["alerts"])


class Grading(unittest.TestCase):
    def test_duplicate_wrong_class_and_eligibility(self):
        cases=[]
        events=[]
        for i,kind in enumerate(watch.KINDS):
            for n in range(10):
                f=i*10+n
                cases.append(dict(sample="X",kind=kind,part="杯",start=f,end=f+1,problem=n<5))
                if n<5:
                    events.append(dict(kind=kind,part="杯",frame=f))
        def grade():
            return watch.score(cases,dict(X=dict(alerts=events,length=40,unknown=[])))
        events.append(events[1])
        self.assertEqual(grade()["totals"]["hit"],20)
        self.assertEqual(grade()["cases"][1]["extra"],1)
        events[0]["kind"]="space"
        self.assertEqual(grade()["totals"]["miss"],1)
        self.assertTrue(grade()["thresholds_met"])
        events[2]["part"]="another"
        events[3]["frame"]=5
        self.assertFalse(grade()["thresholds_met"])  # one class below 3/5
        self.assertEqual(grade()["totals"]["false_alarm"],1)
        cases.append(cases[0])
        with self.assertRaises(ValueError):
            grade()

    def test_locked_scan_has_no_labels(self):
        with TemporaryDirectory() as temp:
            d=Path(temp)
            video=d/"test.mkv"
            cards(video)
            cfg=dict(project="Demo",shot="S01",take="T01",watch=[probe("space",
                dict(prop=[34,6,14,15],table=[33,23,12,12]),end=17,minimum=20)])
            cfg["watch"][0]["start"]=12
            edit.save(d/"cfg.json",cfg)
            sample=dict(sample="X",origin="Scene1",movie=str(video),config=str(d/"cfg.json"))
            answers=[dict(sample="X",part="杯",kind="space",start=12,end=17,problem=True)]
            with self.assertRaises(ValueError):
                watch.seal([sample],answers,["Scene1"],"tester")
            lock=watch.seal([sample],answers,["Training"],"tester")
            edit.save(d/"answer.json",answers)
            watch.scan(lock,[sample],d/"a")
            (d/"answer.json").unlink()
            watch.scan(lock,[sample],d/"b")
            self.assertEqual(edit.load(d/"a/raw-scan.json"),edit.load(d/"b/raw-scan.json"))
            observed=watch.grade(lock,d/"a",answers)
            self.assertFalse(observed["eligible_for_review"])
            folder=d/"a/0"
            for decision in ("dismiss", "reopen", "accept"):
                watch.review(folder,0,decision,"tester","checked frames")
            with self.assertRaisesRegex(ValueError,"reopen"):
                watch.review(folder,0,"dismiss","tester","second")
            self.assertEqual(len(list((folder/"triage").glob("*.json"))),3)
            self.assertEqual(observed,watch.grade(lock,d/"a",answers))
            self.assertEqual(observed["totals"]["hit"],1)
            with self.assertRaises(ValueError):
                watch.grade(lock,d/"a",[])
            original=ev.extract(video,d/"ordinary",cfg)
            self.assertIsNone(original["watch"])
            self.assertEqual(original["mode"],"blind")
            with self.assertRaises(ValueError):
                ev.extract(video,d/"marked",dict(cfg,events=[dict(frame=1,label="E")]),trial=True)
