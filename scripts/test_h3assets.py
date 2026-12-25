import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
from h3assets import audit, check, frame, local, reference, registry


class AssetsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        image = self.root/"图.png"
        Image.new("RGB", (32, 32)).save(image)
        self.asset = dict(asset_id="P", version="v1", role="prop", status="usable",
                          source="道具稿", path="图.png", allowed=["脸"], exclude=["武器"],
                          sha256=hashlib.sha256(image.read_bytes()).hexdigest())
        self.shots = [dict(shot_id=f"S0{i}", scene_id="room", axis_side="A",
                           views=dict.fromkeys(("start", "peak", "end"), "图.png")) for i in range(24, 28)]
        self.data = dict(shots=self.shots, assets=[self.asset],
                         scenes=[dict(scene_id="room", unit="normalized", axis="AB", camera="A", light="西")])

    def e(self, shot, action, f=0, **kw):
        return dict(shot_id="S0"+str(shot), frame=f, asset_id="P",
                    source="画稿", action=action, **kw)

    def errors(self, *events):
        report = audit(self.root, dict(self.data, events=list(events)))
        return [x for x in report["issues"] if x["level"] == "error"]

    def test_stuck_and_carried(self):
        errors = self.errors(self.e(24, "embed", location="树孔"),
                             self.e(24, "carry", 1, owner="甲", hand="左"))
        self.assertEqual(errors[0]["shot_id"], "S024")
        self.assertIn("树孔", errors[0]["reason"])

    def test_wrong_hand(self):
        self.shots[2]["expected"] = {"P": {"hand": "左"}}
        errors = self.errors(self.e(25, "embed", location="原孔"),
                             self.e(26, "take", owner="甲", hand="右"))
        self.assertEqual(errors[0]["review"], ["S025", "S026", "S027"])

    def test_missing_recovery(self):
        a = dict(owner="甲", hand="左")
        throw = [self.e(24, "hold", **a), self.e(24, "throw", 5), self.e(25, "land", location="砖面")]
        errors = self.errors(*throw, self.e(26, "hold", **a))
        self.assertEqual(errors[0]["before"]["location"], "砖面")
        self.assertFalse(self.errors(*throw, self.e(26, "take", **a), self.e(27, "hold", **a)))

    def test_hidden(self):
        events = [self.e(24, "hold", owner="乙", hand="左"), self.e(24, "occluded", 5),
                  self.e(25, "offscreen"), self.e(26, "reappear")]
        r = audit(self.root, dict(self.data, events=events))
        self.assertEqual(r["states"]["P"]["owner"], "乙")
        self.assertEqual(r["events"][-1]["before"]["last_visible"], ["S024", 0])
        self.assertEqual([x["level"] for x in r["issues"] if x["level"] != "pending"], ["review"])

    def test_parts_and_digest(self):
        cat = registry(self.root, [self.asset])
        r = dict(asset_id="P", version="v1")
        self.assertEqual(reference(dict(r, parts=["脸"]), cat), self.asset)
        with self.assertRaises(ValueError):
            reference(dict(r, parts=["武器"]), cat)
        (self.root/"图.png").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            registry(self.root, [self.asset])

    def test_project_and_safety(self):
        self.shots[1]["axis_side"] = "B"
        self.shots[1]["transition"] = {"kind":"cross", "reason":"桥接镜头"}
        self.shots[2]["title"] = "<script>"
        (self.root/"a.json").write_text(json.dumps(self.data), encoding="utf-8")
        out = self.root/"out"
        r = check(self.root, "a.json", out)
        self.assertEqual([x["shot_id"] for x in r["issues"] if "跨轴" in x["reason"]], ["S026"])
        self.assertIn("&lt;script&gt;", (out/"index.html").read_text(encoding="utf-8"))
        self.assertEqual(r["views"]["S025"][0]["kind"], "draft")
        with self.assertRaises(FileExistsError):
            check(self.root, "a.json", out)
        for value in ("../x", "C:/p", "//host/a", "http://host/a", "a.png:secret"):
            with self.assertRaises(ValueError):
                local(self.root, value)
        with self.assertRaises(ValueError):
            frame(self.root, {"kind":"actual", "path":"图.png"})

    def test_cup(self):
        hand = dict(owner="甲", hand="右")
        events = [self.e(24,"land",location="桌上"), self.e(24,"touch",1,**hand),
                  self.e(25,"grip",**hand), self.e(26,"take",**hand),
                  self.e(27,"put_down",location="桌上")]
        self.assertFalse(self.errors(*events))


if __name__ == "__main__":
    unittest.main()
