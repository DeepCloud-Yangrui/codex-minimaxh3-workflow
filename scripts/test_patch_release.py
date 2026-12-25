"""Installation invariants, including support for a standalone legacy shot."""
import json
from pathlib import Path
import unittest
import h3cost
import h3trialrules
import h3stats
import h3sources
import h3gate
import h3runplan
import studio
from test_runplan import plan


class InstalledPatch(unittest.TestCase):
    def test_local_imports_and_guide(self):
        scripts = Path(__file__).resolve().parent
        for name in (h3cost,h3trialrules,h3sources,h3gate,h3stats,h3runplan,studio):
            self.assertEqual(Path(name.__file__).resolve().parent,scripts)
        for name in ("runplan","production","trial","group-gate","attempts","recovery221","stats"):
            self.assertTrue((scripts.parent/"references"/(name+".md")).is_file())

    def test_plan_roundtrip_and_revisions(self):
        value=h3runplan.validate_plan(plan())
        self.assertEqual(value,h3runplan.validate_plan(json.loads(json.dumps(value))))
        value["targets"]["S002"]["frames"]=1
        with self.assertRaises(ValueError):
            h3runplan.validate_plan(value)

    def test_empty_inventory_denies_release(self):
        p=h3runplan.validate_plan(plan())
        result=h3stats.trial_summary(p,[],{},dict(revision="r1",frames={}))
        self.assertEqual(result["numerator"],0)
        self.assertEqual(result["available"],{})
        self.assertFalse(result["formal_approval"])
        self.assertFalse(result["ready_for_next_group"])
