import unittest
from unittest.mock import patch
import h3space as space


class Perspective(unittest.TestCase):
    def setUp(self):
        self.lens=dict(focal=600, center=[384,224], width=768, height=448, position=[0,0,-1200])
        self.scene=dict(points={"mark":[100,100,0],"back":[100,100,1200]}, unit="mm")

    def test_calibration(self):
        row=space.project_scene(self.scene,self.lens,[{}])["rows"][0]
        self.assertLessEqual(max(abs(a-b) for a,b in zip(row["image"]["mark"],[434,174])),1)
        g=dict(self.scene,bottom=[[0,0,0]],table=0,evidence="measured")
        self.assertIsNone(space.project_scene(g,{},[{}])["rows"][0]["gap_mm"])
        self.assertIsNone(space.project_scene(g,self.lens,[{}])["rows"][0]["gap_mm"])

    def test_support(self):
        g=dict(self.scene,table=0,bottom=[[-10,0,0],[10,0,0]],tolerance=1)
        rows=space.project_scene(g,self.lens,[dict(offset=[0,y,0]) for y in [10,0,-5,0,10]])["rows"]
        self.assertEqual([r["support"] for r in rows],["above","contact","penetration","contact","above"])
        self.assertEqual(rows[-1]["motion"],"lift")
        self.assertEqual(rows[1]["motion"],"touch")

    def test_move_versus_zoom(self):
        other=dict(position=[0,0,-600])
        r=space.project_scene(self.scene,self.lens,[other,dict(focal=1200)])
        a,b=[t["image"] for t in r["rows"]]
        self.assertEqual(a["mark"],b["mark"])
        self.assertNotEqual(a["back"],b["back"])
        self.assertFalse(r["turned"])

    def test_depth(self):
        g=dict(self.scene,points={"a":[-30,0,0],"b":[30,0,0]},bottom=[[0,0,0]],table=0)
        pillar=dict(rect=[350,180,387,244],depth=800)
        t=[dict(masks=[pillar]),dict(masks=[dict(pillar,rect=[350,180,430,244])]),
           dict(masks=[dict(pillar,depth=1400)]),dict(offset=[900,0,0])]
        r=space.project_scene(g,self.lens,t)
        self.assertEqual([s["visibility"] for s in r["rows"]],["partial","hidden","full","outside"])
        self.assertIn("unseen_contact",r["rows"][-1]["issues"])

    def test_fallback(self):
        with patch("shutil.which",return_value=None):
            self.assertFalse(space.optional_renderer()["available"])
            plan=space.rehearse(9)
            self.assertTrue(plan["review_only"])
            self.assertEqual(plan["rows"][48]["support"],"contact")
            self.assertTrue(plan["fallback_2d"])
