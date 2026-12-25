from argparse import Namespace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

from PIL import Image
import h3guidelink as link
import studio


class Binding(TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.img=self.root/"image.png"
        Image.new("RGB",(256,256),"orange").save(self.img)
        self.shot=dict(shot_id="S007",gen_frames=90,width=256,height=256)
        self.fmap=list(range(9,81))
        self.asset=dict(role="courier",phase="turn",slot="guide",path=str(self.img),
                        sha256=hashlib.sha256(self.img.read_bytes()).hexdigest(),approved=True)
        self.rows=[dict(self.asset,local=i) for i in [0,36,71]]
        self.mode="first_frame"

    def test_map(self):
        result=link.bind_guides(self.shot,self.fmap,self.rows,self.mode)
        self.assertEqual([r["source"] for r in result["items"]],[9,45,80])
        for idx,slot in ((0,"first"),(-1,"last")):
            with self.assertRaises(ValueError):
                link.bind_guides(self.shot,self.fmap,[dict(self.rows[idx],slot=slot)],"existing_first_last_frame")

    def test_modes(self):
        anchors=[dict(self.asset,local=i) for i in range(17)]
        self.assertTrue(link.bind_guides(self.shot,self.fmap,anchors[:16],self.mode)["ready"])
        for items in [anchors,anchors[:1]*2,anchors[:2][::-1]]:
            with self.assertRaises(ValueError):
                link.bind_guides(self.shot,self.fmap,items,self.mode)
        for frame in [0,89]:
            with self.assertRaises(ValueError):
                link.bind_guides(self.shot,[frame],anchors[:1],self.mode)
        with self.assertRaises(ValueError):
            link.bind_guides(self.shot,self.fmap,self.rows,"ref2va")

    def test_collisions(self):
        with self.assertRaisesRegex(ValueError,"撞帧"):
            link.bind_guides(self.shot,[0,1,1,2],[dict(self.asset,local=i) for i in [1,2]],self.mode)

    def test_dispatch(self):
        spec=self.root/"spec.json"
        def save():
            spec.write_text(json.dumps(dict(shot=self.shot,frame_map=self.fmap,assets=self.rows,mode=self.mode)),encoding="utf8")
        save()
        job=self.root/"clip.json"
        bound=link.pin(spec)
        body=dict(mode=self.mode,frames=90,width=256,height=256,image_prompt="day",video_prompt="turn",
                  guides=[dict(image=str(self.img),frame_idx=i) for i in (9,45,80)],_guide_link=bound)
        studio.save(job,body)
        self.assertEqual(studio.normalize(job)[0]["guides"][0]["frame_idx"],9)
        for flag in [dict(annotated=True),dict(derived_from="review.png"),dict(approved=False)]:
            with self.assertRaises(ValueError):
                link.bind_guides(self.shot,self.fmap,[dict(self.rows[0],**flag)],self.mode)
        self.fmap[0]=8
        save()
        with self.assertRaises(ValueError):
            studio.normalize(job)
        self.fmap[0]=9
        save()
        Image.new("RGB",(256,256),"blue").save(self.img)
        charge=Mock()
        with self.assertRaises(ValueError):
            studio.launch(Namespace(jobs=[job]),charge)
        charge.assert_not_called()

    def test_look(self):
        a=dict(glasses=True,shirt="cream",seal="left",screen="left")
        b=dict(glasses=False,shirt="blue",seal="right",screen="right")
        row=dict(self.rows[0],expected=a,observed=b,reverse_angle="neutral shot then reverse")
        check=link.bind_guides(self.shot,self.fmap,[row],self.mode)
        self.assertFalse(check["ready"])
        self.assertEqual({i["field"] for i in check["issues"]},{"glasses","shirt","seal"})
