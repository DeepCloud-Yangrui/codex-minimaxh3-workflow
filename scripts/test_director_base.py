from pathlib import Path
import tempfile
import unittest
from h3study import freeze_study, publish, verify
from test_runplan import plan


def study():
    return dict(version="v2.2.1",source="a"*40,tests=213,mode="B",authorization="local integration",
                plan=plan(),families={"regression":["cup"],"pilot":["box"]},
                criteria={"A":"check hands"},seeds={"S001":1,"S002":2})


class Study(unittest.TestCase):
    def test_release(self):
        obj=study()
        for version in ["v2.2.1-rc.1","v2.2.0"]:
            with self.assertRaises(ValueError):
                freeze_study(dict(obj,version=version),{})
        self.assertEqual(freeze_study(obj,{})["tests"],213)

    def test_isolation(self):
        for variant in ("reencode","fragment","another_name"):
            data=study()
            data["families"]["blind"]=[variant]
            with self.assertRaises(ValueError):
                freeze_study(data,{variant:"master","master":"cup"})

    def test_quota(self):
        for mode,limits in [("A",[0,0]),("B",[16,24]),("C",[34,24])]:
            data=freeze_study(dict(study(),mode=mode),{})
            self.assertEqual(data["limit"],limits)
        for bad in ("","Z"):
            with self.assertRaises(ValueError):
                freeze_study(dict(study(),mode=bad),{})
        for x in ("",None):
            with self.assertRaises(ValueError):
                freeze_study(dict(study(),authorization=x),{})
        bad=study()
        bad["plan"]["video"]=17
        with self.assertRaises(ValueError):
            freeze_study(bad,{})

    def test_change(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"study.json"
            original=freeze_study(study(),{})
            publish(p,original)
            with self.assertRaises(FileExistsError):
                publish(p,original)
            original["plan"]["shots"].reverse()
            with self.assertRaises(ValueError):
                verify(original)

    def test_bad_groups_and_missing_seeds(self):
        for field,value in [("tests",2),("source","temporary"),("seeds",{}),("criteria",{})]:
            with self.assertRaises(ValueError):
                freeze_study(dict(study(),**{field:value}),{})
