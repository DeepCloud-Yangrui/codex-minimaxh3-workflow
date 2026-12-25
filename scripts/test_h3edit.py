"""Small offline checks with synthetic silent video. No network or GPU."""
import hashlib
import shutil
import subprocess as sp
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

import h3edit as edit


def sample():
    # Repeat, reverse, skip and reuse a source on both sides of a cut.
    rows = [dict(frame=i, shot="S001" if i < 3 else "S002", take="A", source="a.mkv",
                 source_sha256="a"*64, source_fps=24, source_frame=n, crop=[0, 0, 64, 32],
                 scale=[64, 32], layers=[], order=list(edit.ORDER))
            for i, n in enumerate([0, 2, 2, 3, 1, 0])]
    return dict(project_id="demo", edit_id="E01", schema_version=1, start=0, fps=30,
                width=64, height=32, frames=rows)


class Selection(unittest.TestCase):
    def test_keep_exact_order_and_undo(self):
        old, patch = sample(), sample()
        for row in patch["frames"]:
            row["take"] = "B"
        new = edit.replace(old, patch, 0, 3, "E02")
        self.assertEqual([r["take"] for r in new["frames"]], list("BBBAAA"))
        self.assertTrue(edit.compare(old, new, [0, 3])["passed"])
        self.assertEqual(edit.compare(old, new)["violations"], [0, 1, 2])
        self.assertEqual(edit.restore(old, "E03")["frames"], sample()["frames"])

    def test_protected_pixels_and_window(self):
        old, new = sample(), sample()
        new["frames"][3]["crop"] = [1, 0, 63, 32]
        hashes = ["f"*64]*6
        result = edit.compare(old, new, [0, 3], hashes, hashes[:-1] + ["0"*64])
        self.assertEqual(result["violations"], [3, 5])
        self.assertEqual(result["changes"][0]["shot"], "S002")
        with self.assertRaises(ValueError):
            edit.compare(old, new, [0, 3], hashes, [])

    def test_reject_gap_duplicate_escape_and_mixed_project(self):
        for field, bad in (("frame", 4), ("frame", 2), ("source", "../a"),
                           ("source_frame", -1), ("crop", [0, 0, 0, 1])):
            c = sample()
            c["frames"][3][field] = bad
            with self.assertRaisesRegex(ValueError, "S002 F3"):
                edit.validate(c)
        with self.assertRaises(ValueError):
            edit.replace(sample(), dict(sample(), project_id="other"), 1, 2, "E2")

    def test_retime_separate(self):
        old, patch = sample(), sample()
        patch["frames"] = patch["frames"][:4]
        with self.assertRaisesRegex(ValueError, "S001 F0"):
            edit.replace(old, patch, 0, 3, "E2")
        c = edit.replace(old, patch, 0, 3, "E2", True)
        self.assertEqual(edit.bounds(c), (0, 7))
        self.assertEqual(c["change"]["shifted_cuts"][0]["new"], 4)
        self.assertEqual(c["change"]["subtitle_shift"]["by_frames"], 1)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs FFmpeg")
    def test_real_render_and_bad_media(self):
        from PIL import Image
        import h3project
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root/"a.mkv"
            data = [bytes([n, 2, 3])*(64*32) for n in (1, 100, 200, 250)]
            sp.run(edit.FF + ["-f", "rawvideo", "-s", "64x32", "-pix_fmt", "rgb24",
                              "-r", "24", "-i", "-", "-c:v", "ffv1", "-pix_fmt", "bgr0",
                              str(path)], input=b"".join(data), check=True)
            c = sample()
            for row in c["frames"]:
                row["source_sha256"] = edit.sha(path)
            picks = [{"shot": r["shot"], "localFrame": r["source_frame"]} for r in c["frames"]]
            project = h3project.prepare({"A": picks}, {"A": {"1": path.name, "2": path.name}},
                                        root, "demo", 30, 64, 32)
            h3project.publish(root/"db", project)
            self.assertEqual(edit.from_project(root/"db", root, "E01", "A"), c)
            for field, bad in (("source_frame", 4), ("crop", [1, 0, 64, 32])):
                broken = deepcopy(c)
                broken["frames"][3][field] = bad
                with self.assertRaisesRegex(ValueError, "S002 F3"):
                    edit.check_sources(broken, root)
            expected = [hashlib.sha256(data[r["source_frame"]]).hexdigest() for r in c["frames"]]
            overlay = root/"layer.png"
            Image.new("RGBA", (64, 32), (1, 2, 3, 255)).save(overlay)
            c["frames"][2]["layers"] = [dict(source=overlay.name, source_sha256=edit.sha(overlay))]
            expected[2] = expected[0]
            out = root/"candidate"
            stub = root/"placeholder.js"
            stub.touch()
            report = edit.render(c, root, out, gsap=stub)
            self.assertEqual(report["editor"], "generated_unverified")
            self.assertEqual(edit.verified_hashes(out), expected)
            self.assertEqual(edit.probe(out/"preview.mp4"), (64, 32, 30, 6))
            with self.assertRaises(FileExistsError):
                edit.render(c, root, out, gsap=stub)
            with (out/"frames.json").open("a") as f:
                f.write(" ")
            with self.assertRaisesRegex(ValueError, "changed frames.json"):
                edit.verified_hashes(out)


if __name__ == "__main__":
    unittest.main()
