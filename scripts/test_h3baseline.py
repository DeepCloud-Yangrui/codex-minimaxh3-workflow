from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import h3baseline as b


class Inventory(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        src = self.root/'clip.mp4'
        src.write_bytes(b'local mock')
        self.row = dict(file=src.name,sha256=b.digest(src),kind='video',purpose='primary',
                        fps=24,frames=39,project_id='P',sequence_id='Q',batch_id='B',
                        shot_id='S01',take_id='T01',attempt_id='V01')
        self.cuts = dict(schema_version=1,project_id='P',sequence_id='Q',fps=24,width=100,height=100,
                         start=0,edit_id='E',frames=[dict(frame=i,shot='S01',take='T01',source=src.name,
                         source_sha256=b.digest(src),source_fps=24,source_frame=3,
                         crop=[0,0,100,100],scale=[100,100],layers=[],order=['crop','scale','layers'])
                         for i in range(2)])

    def check(self):
        with patch.object(b,'probe',return_value=(100,100,24,39)):
            return b.inventory(self.root,dict(sources=[self.row]*2),self.cuts)

    def test_deduplication(self):
        self.assertEqual(self.check()['counts'],dict(video=1,generated=39,primary=39,
                                                   selected_unique=1,edit=2,cuts=0))

    def test_changed_or_absent(self):
        self.row['sha256'] = 'a'*64
        with self.assertRaisesRegex(ValueError,'Changed file'):
            self.check()
        self.row['file'] = '../absent.mp4'
        with self.assertRaisesRegex(ValueError,'Missing or external'):
            self.check()

    def test_past_end(self):
        self.cuts['frames'][0]['source_frame'] = 39
        with self.assertRaisesRegex(ValueError,'Invalid frame'):
            self.check()
