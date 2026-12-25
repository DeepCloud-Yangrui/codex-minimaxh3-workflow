"""Hand-calculated metrics for retries, overlap and duplicated source frames."""
import unittest

import h3stats as stats


def fixture():
    def task(shot, take, group, start, end, status, review, frames, chosen):
        return dict(shot_id=shot, take_id=take, category=group, status=status, review=review,
                    gpu_seconds=end-start, started=start, ended=end, queued=0,
                    fps=24, frames=frames, selected_frames=chosen)
    return dict(delivery_frames=48, delivery_fps=24, tasks=[
        task("S001", "A", "combat", 0, 6, "failed", "pending", 48, None),
        task("S002", "A", "object", 1, 5, "success", "approved", 24, list(range(12))+[11]*11),
        task("S001", "B", "combat", 6, 9, "success", "approved", 48, list(range(24))+[23]),
        task("S003", "A", "expression", 8, 10, "success", "pending", 24, []),
    ])


def cut(i, shot="S001", take="T001"):
    return dict(frame=i, source_frame=i//2, shot=shot, take=take, source_sha256="demo", source_fps=24)


class Statistics(unittest.TestCase):
    def test_hand_calculation(self):
        r = stats.summarize(fixture())
        self.assertEqual((r["failed"], r["retries"], r["videos"]), (1, 1, 4))
        self.assertEqual((r["first"]["rate"], r["first"]["pending"]), (.5, 1))
        self.assertEqual(r["usage"]["known_selected_seconds"], 1.5)
        self.assertEqual(r["usage"]["rate"], .375)
        self.assertEqual(r["gpu_seconds_per_delivery_second"], 7.5)
        self.assertEqual(r["elapsed_seconds"], 10)
        self.assertEqual(r["timing"]["seconds"]["known_sum"], 15)
        self.assertEqual(r["timing"]["queue_seconds"]["known_sum"], 15)
        self.assertEqual(r["categories"]["combat"]["takes"], 2)
        self.assertEqual(r["categories"]["object"]["approved"], 1)
        self.assertEqual(r["categories"]["expression"]["approved"], 0)

    def test_missing_and_partial(self):
        r = stats.summarize({"tasks": [], "delivery_frames": 0, "delivery_fps": 24})
        for item in (r["usage"]["rate"], r["first"]["rate"], r["gpu_seconds_per_delivery_second"]):
            self.assertIsNone(item)
        self.assertIn("暂无数据", stats.page(r))
        rec = fixture()
        rec["tasks"][0].pop("gpu_seconds")
        rec["tasks"][1].pop("selected_frames")
        rec["tasks"][1].pop("ended")
        r = stats.summarize(rec)
        self.assertIsNone(r["usage"]["rate"])
        self.assertIsNone(r["gpu_seconds_per_delivery_second"])
        self.assertIsNone(r["elapsed_seconds"])
        self.assertEqual(r["usage"]["known_selections"], 2)
        self.assertEqual(r["timing"]["gpu_seconds"]["known"], 3)

    def test_historical_edit(self):
        cuts = dict(frames=[cut(i) for i in range(30)], fps=30)
        r = stats.summarize(stats.history(cuts), cuts)
        self.assertEqual(r["reused"], 1)
        self.assertEqual(r["videos"], 0)
        self.assertIsNone(r["first"]["rate"])
        self.assertIsNone(r["usage"]["rate"])
        self.assertEqual(r["delivery_seconds"], 1)
        self.assertEqual(r["usage"]["known_reused_seconds"], 15/24)
        self.assertEqual(r["tasks"][0]["output_occurrences"], 30)

    def test_actual_cuts_prefer_source_hash(self):
        cuts = dict(frames=[cut(0), cut(1, "S002")], fps=30)
        rec = {"tasks": [dict(shot_id=f"S00{i}", take_id="T001", frames=24,
                              status="success", selected_frames=[0, 1, 2]) for i in (1, 2)]}
        r = stats.summarize(rec, cuts)
        self.assertAlmostEqual(r["usage"]["rate"], 1/48)
        rec["tasks"].pop()
        self.assertIsNone(stats.summarize(rec, cuts)["usage"]["rate"])
        rec["tasks"][0]["source_sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "conflicts"):
            stats.summarize(rec, cuts)

    def test_integrity(self):
        for invalid in [dict(attempt=1), dict(selected_frames=[48]), dict(queued=7),
                        dict(ended=5), dict(gpu_seconds=-1), dict(take_id="A")]:
            rec = fixture()
            rec["tasks"][2].update(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                stats.summarize(rec)
        with self.assertRaisesRegex(ValueError, "UTC offset"):
            stats.stamp("2026-01-01T00:00:00")

    def test_fresh_frames_only_and_privacy(self):
        rec = fixture()
        rec["tasks"].append(dict(shot_id="S004", take_id="C", stage="frames", status="success",
                                 started=5, ended=10, gpu_seconds=5))
        rec["tasks"][2].update(note="private", reason="private", gpu="private")
        r = stats.summarize(rec)
        self.assertEqual(r["gpu_seconds_per_delivery_second"], 10)
        self.assertEqual(r["successes"], 3)
        self.assertEqual(r["usage"]["rate"], .375)
        self.assertNotIn("private", stats.portable(r))
        self.assertNotIn("S001", stats.portable(r))

    def test_real_worker_fields(self):
        a = dict(tasks=[dict(shot_id="S1", take_id="run_a", started=100, ended=115, seconds=15,
                             frames=39, fps=24, stage="all", status="success", review="pending")])
        b = dict(tasks=[dict(shot_id="S1", take_id="run_b", status="failed", reason="No eligible idle GPU")])
        r = stats.summarize(stats.merge([a,b]))
        self.assertEqual(r["first"]["pending"], 1)
        self.assertEqual(r["retries"], 1)
        self.assertEqual(r["timing"]["seconds"]["known_sum"], 15)
        self.assertEqual(r["reasons"]["machine"], 1)
        self.assertIsNone(r["elapsed_seconds"])


if __name__ == "__main__":
    unittest.main()
