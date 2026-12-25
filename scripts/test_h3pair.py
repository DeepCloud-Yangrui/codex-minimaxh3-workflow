import subprocess
import tempfile
import unittest
from pathlib import Path

import h3pair as pair


class Pair(unittest.TestCase):
    def test_native_pts_and_anchor(self):
        takes = [dict(fps=24, frames=24, anchors={"touch": 6, "end": 23}),
                 dict(fps=30, frames=15, anchors={"touch": 5})]
        clock = pair.timeline(takes, "touch")
        self.assertTrue(clock["aligned"])
        self.assertEqual(clock["hz"], 120)
        self.assertEqual(next(x["pair"] for x in clock["rows"] if x["tick"] == 0), [6, 5])
        self.assertIsNone(clock["rows"][0]["pair"][1])
        self.assertIsNone(clock["rows"][-1]["pair"][1])
        for i in range(2):
            self.assertEqual({r["pair"][i] for r in clock["rows"]}-{None}, set(range(takes[i]["frames"])))
        missing = pair.timeline(takes, "end")
        self.assertFalse(missing["aligned"])
        self.assertEqual(missing["rows"][0]["pair"], [0, 0])
        takes[0]["anchors"]["end"] = 24
        with self.assertRaisesRegex(ValueError, "event bounds"):
            pair.timeline(takes, "end")

    def test_explicit_choice_and_withdrawal(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            base = dict(project="Film", sequence="Q01", shot="S01")
            rows = []
            for name, color in zip("AB", ("blue", "tan")):
                p = d/(name+".mkv")
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                                f"color=c={color}:r=24:s=64x64", "-frames:v", "12",
                                "-c:v", "ffv1", str(p)], check=True)
                rows.append(dict(base, path=str(p), take=name, route=name, reviewed=True,
                                 blockers=["I01"] if name == "A" else [], seconds=3 if name == "A" else 5))
            config = dict(base, takes=rows, variable="guides", kind="hands")
            output = pair.compare(config, d/"page")
            self.assertIsNone(output["selected"])
            self.assertEqual(output["eligible"], ["B"])
            choice = {"actor": "test", "reason": "grip", "pair_id": output["pair_id"],
                      "action": "trim", "take": "A", "from": 3, "to": 8}
            with self.assertRaisesRegex(ValueError, "blocked"):
                pair.propose(output, choice, config)
            choice["take"] = "B"
            proposal = pair.propose(output, choice, config)
            self.assertEqual(proposal["proposal"]["source_frames"], [3, 4, 5, 6, 7])
            self.assertFalse(proposal["release_approved"])
            rows[1]["blockers"] = ["I02"]
            self.assertEqual(pair.eligibility(rows), [])
            with self.assertRaisesRegex(ValueError, "blockers"):
                pair.propose(output, choice, config)
            self.assertIsNone(pair.propose(output, dict(choice, action="neither"), config)["proposal"])
            data = dict(project_id="Film", sequence_id="Q01", delivery_frames=5, delivery_fps=24,
                        delivery_confirmed=True, tasks=[dict(shot_id="S01", take_id="B", status="success",
                                                           frames=12, fps=24, selected_frames=[3, 4, 5, 6, 7])])
            ctx = dict(base, records=data, spec={"selected": dict(S01="B", S02="D", S04="E")},
                       tasks=[dict(shot_id="S02", depends_on=["S01"]), dict(shot_id="S03", depends_on=["S02"]),
                              dict(shot_id="S04", depends_on=[])])
            withdrawn = pair.propose(output, dict(choice, action="withdraw"), config, ctx)
            preview = withdrawn["preview"]
            self.assertEqual(preview["waiting"], ["S02", "S03"])
            self.assertEqual(preview["refreshed_spec"]["selected"], {"S04": "E"})
            self.assertIsNone(preview["estimate"]["usage"]["rate"])
            self.assertTrue(data["delivery_confirmed"])
            self.assertEqual(len(data["tasks"][0]["selected_frames"]), 5)
            rows[1]["shot"] = "S02"
            with self.assertRaisesRegex(ValueError, "different shot"):
                pair.compare(config, d/"other")

    def test_sparse_or_conflicting_history(self):
        history = [dict(project="P", sequence="Q", shot=f"S{i}", kind="face", routes=["A", "B"],
                        winner="A", failed=[], seed=i, controlled=True, gpu_seconds={"A": 5, "B": 10})
                   for i in range(3)]

        def trial(h):
            return pair.advice(h, "face", ["A", "B"])

        self.assertIsNone(trial(history[:2])["trial"])
        self.assertIsNone(trial([dict(r, seed=0) for r in history])["trial"])
        self.assertIsNone(trial([dict(r, controlled=False) for r in history])["trial"])
        self.assertIsNone(trial(history+[dict(history[-1], winner="B")])["trial"])
        result = trial(history+[history[-1]])
        self.assertEqual(result["pairs"], 3)
        self.assertEqual(result["trial"], "A")
        self.assertFalse(result["auto_select"])


if __name__ == "__main__":
    unittest.main()
