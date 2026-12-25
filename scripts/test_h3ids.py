"""Numbered task lifecycle. No machine, network, or real approval required."""
import argparse
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import h3ids
import h3stats
import studio
import worker


def task(**extra):
    row = dict(project_id="film", sequence_id="Q1", shot_id="S024", take_id="A",
               attempt_id="V1", batch_id="run_one", purpose="primary", gpu_seconds=3,
               status="success", review="pending", started=0, ended=3,
               frames=39, fps=24, source_sha256="demo")
    return dict(row, **extra)


class Jobs(unittest.TestCase):
    def test_retries_are_not_alternatives(self):
        failed = task(take_id="B", purpose="comparison", status="failed")
        retry = dict(failed, attempt_id="V2", batch_id="run_two", retry_of="V1", status="success")
        records = h3stats.merge([dict(tasks=[task(review="approved"), failed]), dict(tasks=[retry]*2)])
        result = h3stats.summarize(records)
        self.assertEqual((result["videos"], result["candidates"], result["retries"]), (3, 2, 1))
        self.assertEqual(result["duplicate_downloads"], 1)
        self.assertEqual(result["first"]["rate"], 1)
        self.assertEqual(result["timing"]["gpu_seconds"]["known_sum"], 9)
        self.assertIsNone(result["usage"]["rate"])
        self.assertEqual(result["shot_costs"]["S024"]["gpu_seconds"]["known_sum"], 9)
        self.assertIn("视频候选 2 条", h3stats.page(result))
        for wrong in (dict(retry, project_id="other"), dict(retry, sequence_id="Q2"),
                      dict(retry, retry_of="missing"), dict(retry, purpose="primary")):
            with self.assertRaises(ValueError):
                h3stats.summarize(dict(tasks=[failed, wrong]))
        with self.assertRaisesRegex(ValueError, "recipe"):
            h3stats.summarize(dict(tasks=[dict(failed, recipe_sha256="a"), dict(retry, recipe_sha256="b")]))
        with self.assertRaisesRegex(ValueError, "Conflicting execution"):
            h3stats.merge([dict(tasks=[retry, dict(retry, batch_id="run_other")])])

    def test_selection_and_time(self):
        rows = [task(manual_minutes=2), task(take_id="B", purpose="comparison", ended=4, gpu_seconds=4)]
        records = dict(tasks=rows, delivery_confirmed=True)
        cuts = dict(project_id="film", fps=30, frames=[
            dict(frame=i, shot="S024", take="A", source_fps=24,
                 source_sha256="demo", source_frame=min(i,12)) for i in range(15)])
        r = h3stats.summarize(records, cuts)
        self.assertEqual((r["delivery_seconds"],r["elapsed_seconds"]), (.5,4))
        self.assertEqual(r["gpu_seconds_per_delivery_second"], 14)
        self.assertAlmostEqual(r["usage"]["rate"], 13/78)
        self.assertEqual(r["manual_minutes"]["known"], 1)
        self.assertIsNone(r["first"]["rate"])
        rows[1].pop("gpu_seconds")
        r = h3stats.summarize(records, cuts)
        self.assertIsNone(r["gpu_seconds_per_delivery_second"])
        self.assertEqual(r["timing"]["gpu_seconds"]["known"],1)
        self.assertIsNone(h3stats.summarize(dict(records, delivery_confirmed=False), cuts)["usage"]["rate"])
        with self.assertRaisesRegex(ValueError, "sequence"):
            h3stats.summarize(records, dict(cuts, sequence_id="Q2"))

    def test_migrate(self):
        records = [dict(tasks=[dict(shot_id="Motion", take_id="run_one", status="success"),
                               dict(shot_id="Images", take_id="run_one", status="success")])]
        mapping = [dict(task(), prefix="Motion", evidence="pair first"),
                   dict(task(take_id="B", purpose="comparison"), prefix="Images", evidence="pair second")]
        self.assertTrue(h3ids.mapped(records, mapping[:1])["conflicts"])
        self.assertTrue(h3ids.mapped(records, mapping*2)["conflicts"])
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            a = h3ids.migrate(records, mapping, p/"preview")
            self.assertFalse((p/"preview/tasks.json").exists())
            with self.assertRaises(ValueError):
                h3ids.migrate(records, mapping[:1], p/"import", a["preview_id"])
            h3ids.migrate(records, mapping, p/"import", a["preview_id"])
            result = studio.read(p/"import/report.json")
            self.assertEqual((result["target_shots"], result["candidates"]), (["S024"],2))
            self.assertEqual(studio.read(p/"import/reverse.json")[1]["prefix"],"Images")
            self.assertEqual(records[0]["tasks"][0]["shot_id"],"Motion")
            self.assertIsNone(result["gpu_seconds_per_delivery_second"])

    def test_real_request_and_worker_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            job = p/"shot.json"
            studio.save(job, dict(prefix="demo", image_prompt="cup", video_prompt="turn", identity=task()))
            args = argparse.Namespace(cmd="run", jobs=[job], gpus=[], parallel=1, film=False,
                                      out=p/"out", stage="all", detach=True)
            with patch.object(studio,"ssh",return_value="offline"), patch.object(studio,"transfer"):
                studio.launch(args)
            receipt = studio.read(args.out/"receipt.json")
            with zipfile.ZipFile(args.out/"request.zip") as z:
                cfg = json.loads(z.read("batch.json"))
                self.assertNotIn("identity", json.loads(z.read("demo/job.json")))
            ids = worker.task_ids(cfg,"demo",receipt["tag"])
            self.assertEqual(ids["shot_id"],"S024")
            self.assertEqual(ids["batch_id"],receipt["tag"])
            self.assertNotIn("gpu_seconds",ids)
            def package(ids):
                with zipfile.ZipFile(args.out/"download.part","w") as z:
                    z.writestr("tasks.json",json.dumps(dict(tasks=[dict(ids,status="failed")])))
                    z.writestr("errors.json",json.dumps({"demo":"no GPU"}))
            with patch.object(studio,"ssh",return_value="READY"), patch.object(studio,"transfer"):
                package(dict(ids, shot_id="Bad"))
                with self.assertRaisesRegex(ValueError, "Wrong task identity"):
                    studio.fetch(args.out,False)
                for i in range(2):
                    package(ids)
                    with self.assertRaisesRegex(RuntimeError, "Partial failure"):
                        studio.fetch(args.out,False)
                self.assertEqual(studio.read(args.out/"tasks.json")["tasks"][0]["attempt_id"], "V1")


if __name__ == "__main__":
    unittest.main()
