"""Public reproducer. Never treat the old failures as the correct new behavior."""
import json
from pathlib import Path
import tempfile
import unittest

import h3trial
import h3quota


def probe():
    plan = dict(shots=["A", "B"], video=3, images=3)
    clip = dict(shot="A", key="A/C/V", video=1, images=0, status="success",
                purpose="comparison", sha256="fixture", frames=90)
    review = dict(sha256="fixture", actor="demo", reason="diagnostic",
                  range=[0, 1], decision="pass")
    trial = h3trial.evaluate(plan, [clip], {clip["key"]: review}, ["A"])
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        ledger = root/"quota.sqlite"
        h3quota.initialize(ledger, "Demo", "Scene", ["A", "B"], 3, 3)

        def apply(shot, attempt):
            row = dict(shot_id=shot, project_id="Demo", sequence_id="Scene",
                       take_id="T1", attempt_id=attempt, purpose="primary")
            try:
                return h3quota.reserve_batch(ledger, [(row, 1, 0)], root/(shot+attempt))["video"]
            except ValueError:
                return None

        usage = [apply(*v) for v in [("A", "V1"), ("B", "V1"), ("A", "V2"), ("A", "V3")]]
    return dict(comparison=trial["numerator"], next_group=trial["ready_for_next_group"],
                legacy_usage=usage)


class Baseline(unittest.TestCase):
    def test_reproducible_private_ledger(self):
        self.assertEqual(probe(), probe())

    def test_original_cap_is_enforced(self):
        self.assertLessEqual(max(n or 0 for n in probe()["legacy_usage"]), 3)

    def test_legacy_template_present(self):
        template = Path(__file__).resolve().parents[1]/"assets"/"shot.json"
        self.assertIn("mode", json.loads(template.read_text(encoding="utf-8-sig")))


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True))
