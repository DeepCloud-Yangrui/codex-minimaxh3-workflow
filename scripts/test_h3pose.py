import tempfile
import unittest
from pathlib import Path

from PIL import Image

from h3pose import load, remap, render, save, trials


def fixture():
    views = [dict(id=k, angle=a, center=[0, 0, 0], scale=40)
             for k, a in (("side", [0, 0]), ("corner", [-28, 28]), ("top", [0, 90]))]
    poses = []
    for f, x in zip([0, 7, 20, 38, 58, 72], [-5, -2, 1, -1, -5, -5]):
        post = dict(id="post", radius=.32, color="#965432", points=[[0, 0, -2], [0, 0, 2]])
        bar = dict(id="bar", radius=.08, color="#469bbb", points=[[-3, 0, .7], [2, 0, .7]])
        moving = dict(id="moving", radius=.1, color="#fa7334", points=[[x-2, -.75, -.6], [x, -.75, -.6]])
        grip = dict(id="hand", radius=.19, color="#fff0d1", points=[[x-1.55, -.75, -.6]])
        poses.append(dict(frame=f, objects=[post, bar, moving, grip],
                          probes=dict(upper=[0, 0, .7], lower=[0, 0, -.6])))
    return dict(size=[256, 256], views=views, frames=73, poses=poses)


class Poses(unittest.TestCase):
    def test_occlusion(self):
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)/"projections"
            result = render(fixture(), d)
            self.assertEqual(len(result["checks"]), 18)
            for row in result["checks"]:
                self.assertEqual(row["probes"]["upper"]["front"], "post")
                self.assertTrue(row["pixels"]["bar"])
                if row["frame"] == 20 and row["camera"] == "side":
                    self.assertEqual(row["probes"]["lower"]["front"], "moving")
                if row["frame"] >= 58:
                    self.assertEqual(row["pixels"]["moving"]+row["pixels"]["hand"], 0)
            self.assertFalse(result["approved"])

    def test_compiled_input_stays_locked(self):
        import h3compile
        import studio
        import test_h3compile
        case = test_h3compile.Compilation()
        self.addCleanup(case.doCleanups)
        case.setUp()
        root = case.root
        scene = fixture()
        scene["size"] = [320, 256]
        report = render(scene, root/"poses")
        row = next(r for r in report["checks"] if r["camera"] == "side" and r["frame"] == 20)
        case.binding("pose", "poses/"+row["image"], "hands")
        case.shots[0].pop("image_prompt")
        case.shots[0]["inputs"] = {"first": "view.png"}
        case.approve_drafts(case.run_plan())
        h3compile.build(root, "board.json", "spec.json", root/"jobs", "decisions.json")
        job = root/"jobs/S1.json"
        original = job.read_bytes()
        choice = dict(actor="reviewer", confirmed=True, purpose="test", take_id="T2", attempt_id="A1",
                      size=scene["size"], camera="side", timing="stretch",
                      selected=[dict(row, asset_id="pose", version="v1", parts=["hands"])])
        out = root/"comparison"
        trials(root/"poses", job, choice, out)
        result = load(out/"trial.json")
        self.assertEqual(result["status"], "confirm")
        self.assertEqual(job.read_bytes(), original)
        self.assertNotIn("guides", case.opts["S1"])
        self.assertFalse((out/"Guided.json").exists())
        save(root/"checked.json", dict(case.confirm, S1=result["fingerprint"]))
        h3compile.build(root, "board.json", result["spec"], root/"approved", "checked.json")
        guided = root/"approved/S1.json"
        self.assertEqual(studio.normalize(guided)[0]["guides"][0]["frame_idx"], 20)
        self.assertEqual(load(guided)["identity"]["take_id"], "T2")
        (root/"poses"/row["image"]).write_bytes(b"changed")
        with self.assertRaises(ValueError):
            studio.normalize(guided)

    def test_retiming(self):
        self.assertEqual(remap([0, 20, 72], 73, 39), [0, 11, 38])
        self.assertEqual(remap([7, 20], 73, 39, [[7, 1], [20, 32]]), [1, 32])
        for points, mapping in [([1, 2], None), ([7, 20], [[7, 2]]),
                                ([7, 20], [[7, 9], [20, 39]]), ([72, 73], None)]:
            with self.assertRaises(ValueError):
                remap(points, 73, 39, mapping)

    def test_fallback_and_clean_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            flat = render(fixture(), root/"flat", fallback=True)
            self.assertEqual(flat["mode"], "2D")
            self.assertIsNone(flat["checks"][0]["pixels"])
            with self.assertRaisesRegex(ValueError, "review only"):
                trials(root/"flat", root/"job.json", {}, root/"blocked")
            folder = root/"review"
            result = render(fixture(), folder)
            p = next(x for x in result["checks"] if x["camera"] == "side" and x["frame"] == 20)
            choice = dict(selected=[p], camera="side", timing="stretch", size=[256, 256],
                          purpose="blocking", actor="QA", confirmed=True)
            Image.new("RGB", (256, 256), "#face22").save(root/"first.png")
            job = root/"job.json"
            save(job, dict(mode="existing_first_frame", first_frame_image="first.png",
                           width=256, height=256, frames=39, video_prompt="move the bar",
                           video_seed=103, identity=dict(project_id="P", sequence_id="Q01", shot_id="S01",
                                                        take_id="should-not-inherit", attempt_id="A1")))
            for invalid in [dict(choice, confirmed=False), dict(choice, camera="top"),
                            dict(choice, selected=[dict(p, image="review.png")]),
                            dict(choice, selected=[result["checks"][0]])]:
                with self.assertRaises(ValueError):
                    trials(folder, job, invalid, root/"bad")
            dest = root/"good"
            guides = trials(folder, job, choice, dest)
            self.assertEqual(guides[0]["frame_idx"], 11)
            self.assertFalse(load(dest/"trial.json")["submitted"])
            plain, guided = load(dest/"Plain.json"), load(dest/"Guided.json")
            self.assertNotIn("identity", guided)
            self.assertEqual(dict(plain, guides=guides, prefix="Guided"), guided)
            (folder/p["image"]).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed pose"):
                trials(folder, job, choice, root/"stale")


if __name__ == "__main__":
    unittest.main()
