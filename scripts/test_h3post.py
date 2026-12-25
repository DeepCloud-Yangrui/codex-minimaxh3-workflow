"""Offline post-production acceptance. Video test patterns and digital silence only."""
from pathlib import Path
import shutil
import tempfile
import unittest
import wave

import h3post as post


class PostRules(unittest.TestCase):
    def setUp(self):
        self.pic = dict(width=640, height=360, fps=24, frames=72)
        self.plan = dict(font="intentionally-missing-font.ttf", face_boxes=[
            dict(start=0, end=72, xyxy=[120, 252, 460, 350])], captions=[
            dict(start=1, end=24, text="Caption 1"), dict(start=24, end=72, text="Caption 2")])

    def test_captions(self):
        warnings = []
        srt, ass = post.captions(self.plan, self.pic, warnings)
        self.assertIn("00:00:00,041 --> 00:00:01,000", srt)
        self.assertIn("0:00:00.04,0:00:01.00", ass)
        self.assertTrue(any("字体缺失" in s for s in warnings))
        self.assertTrue(any("遮挡" in s for s in warnings))

    def test_subtitle_rejections(self):
        for changes in [dict(end=73), dict(start=22), dict(text="X"*200),
                        dict(text="a\nb\nc"), dict(text=r"{\pos(0,0)}hack")]:
            with self.subTest(changes=changes):
                cue = self.plan["captions"][1]
                self.plan["captions"][1] = {**cue, **changes}
                with self.assertRaisesRegex(ValueError, "第 2 行"):
                    post.captions(self.plan, self.pic, [])
                self.plan["captions"][1] = cue

    def test_affected(self):
        self.plan.update(cuts=[24, 48], tracks=[dict(start=20, end=29)], events=[dict(frame=30)])
        changed = post.affected(self.plan, 24, 6)
        self.assertEqual([x["line"] for x in changed if x["group"] == "captions"], [2])
        self.assertEqual(next(x for x in changed if x["group"] == "tracks")["action"], "resize/review")
        self.assertEqual(len(changed), 6)

    def test_sync(self):
        events = [dict(frame=f, measured_sample=f*1600) for f in (1, 15, 29)]
        self.assertEqual(post.sync_audit(events, 30, 30)["status"], "checked")
        self.assertEqual(post.sync_audit(events[:2], 30, 30)["status"], "pending")
        events[-1]["measured_sample"] -= 1601
        with self.assertRaisesRegex(ValueError, "drift"):
            post.sync_audit(events, 30, 30)

    def test_inputs_and_filters(self):
        base = Path.cwd()
        t = dict(start=0, end=4, kind="dialogue", file="x.wav")
        ready, missing = post.tracks({"tracks": [t]}, base, self.pic)
        self.assertTrue(missing and not ready)
        t.update(file="../x.wav", authorized=True, license="test")
        with self.assertRaisesRegex(ValueError, "相对路径"):
            post.tracks({"tracks": [t]}, base, self.pic)
        bad = dict(start=0, end=1, exposure="1,scale=1:1")
        with self.assertRaises(ValueError):
            post.grade_filters({"grades": [bad]}, 24)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Needs ffmpeg/ffprobe")
class PostOffline(unittest.TestCase):
    def test_grading_protects_other_frames(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            movie = folder/"reference.mkv"
            post.ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-c:v", "ffv1", "-pix_fmt", "bgr0", movie)
            plan = folder/"post.json"
            post.save(plan, dict(picture_sha256=post.sha(movie),
                                 grades=[dict(start=5, end=8, kelvin=6000, saturation=1.1, exposure=.3)]))
            result = post.render(movie, plan, folder/"graded")
            self.assertEqual(result["ungraded_verified"], 27)
            self.assertEqual(result["silent"]["frames"], 30)

    def test_render(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            movie = folder/"clip.mp4"
            post.ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=1", "-c:v", "libx264", movie)
            # Digital silence exercises routing and strict stream rejection, never artistic sync.
            with wave.open(str(folder/"silence.wav"), "wb") as f:
                f.setparams((2, 2, 48000, 0, "NONE", ""))
                f.writeframes(bytes(48000*4))
            track = dict(kind="foley", file="silence.wav", authorized=True, license="zero PCM",
                         start=2, end=24, fade_in=1, fade_out=1)
            plan = folder/"plan.json"
            post.save(plan, dict(picture_sha256=post.sha(movie), tracks=[track]))
            out = folder/"验收"
            result = post.render(movie, plan, out)
            self.assertEqual(result["silent"]["sha256"], post.sha(movie))
            self.assertEqual(result["av"]["channels"], 2)
            self.assertEqual(result["audio_status"], "unverified_silence")
            with self.assertRaisesRegex(ValueError, "zero audio streams"):
                post.check(out/"av_candidate.mp4")
            with self.assertRaises(FileExistsError):
                post.render(movie, plan, out)
            stale = folder/"stale.json"
            post.save(stale, dict(picture_sha256="changed"))
            with self.assertRaisesRegex(ValueError, "Picture changed"):
                post.render(movie, stale, folder/"invalid")
            self.assertFalse((folder/"invalid").exists())


if __name__ == "__main__":
    unittest.main()
