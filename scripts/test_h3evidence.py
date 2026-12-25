import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

import h3evidence as ev


def cards(path):
    """Twelve half-second intervals. Visible semantic changes are not motion alarms."""
    names = ["black", "frozen", "wrong-hand", "lost", "grip-gap", "two-cups",
             "intended-hold", "left", "right", "walk", "return", "nod"]
    frames = []
    labels = []
    for i, name in enumerate(names):
        labels.append({"name": name, "from": 12*i, "to": 12*(i+1), "problem": i < 6})
        for j in range(12):
            img = Image.new("RGB", (96, 64), "black" if i == 0 else "#45576b")
            if i != 0:
                pen = ImageDraw.Draw(img)
                x = 41 if name in ("frozen", "intended-hold") else 32+j*2
                pen.rectangle((x-14, 23, x+14, 63), fill="#eee8d9")
                pen.ellipse((x-8, 5, x+8, 21), fill="#ce9778")
                pen.line((x-23, 35, x+23, 35), fill="#ce9778", width=4)
                for dx in ([-23, 23] if name == "two-cups" else
                           [-23] if name == "wrong-hand" else [] if name == "lost" else [23]):
                    y = 48 if name == "grip-gap" else 35
                    pen.rectangle((x+dx-4, y-6, x+dx+4, y+6), fill="#3a9aff")
            frames.append(img.tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "rawvideo", "-pixel_format", "rgb24",
                    "-video_size", "96x64", "-framerate", "24", "-i", "-", "-c:v", "ffv1",
                    "-pix_fmt", "bgr0", str(path)], input=b"".join(frames), check=True)
    return labels, frames


class Evidence(unittest.TestCase):
    def test_clipped_windows(self):
        rows = [dict(shot=s) for s in "A"*10+"B"*10+"A"*8]
        marks = ev.windows(rows, [(9, "握住"), (10, "遮挡")])
        self.assertIn("握住 +0", marks[9])
        self.assertIn("遮挡 +0", marks[10])
        self.assertFalse(any("握住" in r for i, t in marks.items() if i >= 10 for r in t))
        self.assertFalse(any("遮挡" in r for i, t in marks.items() if i < 10 or i > 16 for r in t))
        self.assertEqual(list(ev.spans([True]*28, rows, 1)), [(0, 10), (10, 20), (20, 28)])

    def test_blind_versus_marked(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            p = d/"cards.mkv"
            labels, frames = cards(p)
            cfg = dict(shot="hold", take="A", project="fixture", boxes=[dict(name="手", xywh=[0, 25, 96, 30])])
            blind = ev.extract(p, d/"blind", cfg)
            score = ev.evaluate(blind, labels)
            self.assertEqual(score["hit"]+score["miss"], 6)
            self.assertEqual(score["false_alarm"]+score["quiet"], 6)
            self.assertGreaterEqual(score["hit"], 2)
            self.assertGreaterEqual(score["false_alarm"], 1)
            self.assertGreaterEqual(score["miss"], 1)
            cfg["events"] = [{"frame": l["from"]+6, "label": l["name"]} for l in labels]
            result = ev.extract(p, d/"seen", cfg)
            self.assertEqual(result["alerts"], blind["alerts"])
            self.assertEqual(ev.evaluate(result, labels)["sampled"], 12)
            row = result["rows"][30]
            with Image.open(d/"seen"/row["image"]) as still:
                self.assertEqual(still.tobytes(), frames[30])
            self.assertEqual(row["source_frame"], 30)
            self.assertTrue(row["crops"])
            self.assertEqual(result["visual_review"], "pending")
            with self.assertRaisesRegex(ValueError, "digest changed"):
                ev.extract(p, d/"stale", dict(cfg, sha256="0"*64))
            with self.assertRaisesRegex(ValueError, "bad event"):
                ev.extract(p, d/"stale", dict(cfg, events=[dict(frame=144, label="end")]))

    def test_missing_source_and_invalid_crop(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            _, frames = cards(d/"reference.mkv")
            h = [hashlib.sha256(rgb).hexdigest() for rgb in frames]
            cuts = dict(width=96, height=64, start=45, project_id="P", edit_id="E", fps=24,
                        frames=[dict(frame=45+i, shot="A", take="v1", source_frame=20+i,
                                     source="missing.mp4", source_sha256="0"*64, source_fps=24)
                                for i in range(len(h))])
            cfg = dict(events=[dict(frame=75, label="重现")], boxes=[dict(name="杯", xywh=[0, 0, 99, 99])])
            with patch.object(ev, "checked", return_value=(cuts, h)):
                result = ev.extract(d, d/"page", cfg, d)
                self.assertGreaterEqual(len(result["warnings"]), 2)
                row = result["rows"][30]
                self.assertTrue(row["image"])
                self.assertEqual(row["source_frame"], 50)
                self.assertFalse(row["crops"])
                self.assertNotIn("original", row)
                self.assertEqual(result["visual_review"], "pending")
                with self.assertRaisesRegex(ValueError, "session"):
                    ev.extract(d, d/"other", cfg, d, dict(project="P", edit="old"))
                h[30] = "0"*64
                with self.assertRaisesRegex(ValueError, "changed"):
                    ev.extract(d, d/"other", cfg, d)


if __name__ == "__main__":
    unittest.main()
