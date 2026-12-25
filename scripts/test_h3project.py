import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import h3project as h
import studio


class Projects(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.out = self.root/'project'
        Image.new('RGB',(64,64)).save(self.root/'a.png')
        self.data = h.prepare({'O':[{'shot':'1','localFrame':0}]},
                              {'O':{'1':'a.png'}},self.root,'demo',30,64,64)

    def test_idempotent(self):
        self.assertEqual(h.publish(self.out,self.data),'created')
        self.assertEqual(h.publish(self.out,self.data),'unchanged')
        self.assertEqual(h.verify(self.out,self.root)['sources'],1)
        p = self.root/'a.png'
        p.rename(self.root/'b.png')
        with self.assertRaisesRegex(ValueError,'missing'):
            h.verify(self.out,self.root)
        p.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'changed'):
            h.verify(self.out,self.root)

    def test_boundary(self):
        for name in ('../p','x:/tmp','//host/file','sub/../../file'):
            with self.assertRaises(ValueError):
                h.child(self.root,name)
        self.assertEqual(h.freeze(self.root,'a.png',self.out),h.freeze(self.root,'a.png',self.out))

    def test_envelope(self):
        path=self.root/'demo.json'
        studio.save(path,dict(mode='existing_first_frame',first_frame_image='a.png',
                video_prompt='turn',review='PRIVATE',guides=[dict(image='a.png',frame_idx=4,source='PRIVATE')]))
        argv=['studio.py','run',str(path),'--out',str(self.out),'--detach']
        with patch.object(sys,'argv',argv),patch.object(studio,'ssh',return_value='ok'),patch.object(studio,'transfer') as t:
            studio.main()
            with self.assertRaises(FileExistsError):
                studio.main()
            self.assertEqual(t.call_count,1)
        with zipfile.ZipFile(self.out/'request.zip') as z:
            self.assertNotIn(b'PRIVATE',z.read('demo/job.json'))
        self.assertIn('PRIVATE',(self.out/'local-inputs.json').read_text())
