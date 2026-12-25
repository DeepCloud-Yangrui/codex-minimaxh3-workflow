"""Offline smoke tests. Do not contact SSH or load AI models."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

from studio import normalize, main, write_once
from worker import graph, idle


class Contract(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)/'Shot.json'
        (self.path.parent/'a.png').touch()

    def make(self, **args):
        self.path.write_text(json.dumps({'video_prompt':'Track left', **args}))
        return normalize(self.path)[0]

    def test_modes(self):
        for mode,options in [
            ('first_frame',dict(image_prompt='a')),
            ('first_last_frame',dict(image_prompt='a',last_image_prompt='b')),
            ('existing_first_frame',dict(first_frame_image='a.png')),
            ('existing_first_last_frame',dict(first_frame_image='a.png',last_frame_image='a.png')),
            ('existing_first_generate_last_frame',dict(first_frame_image='a.png',last_image_prompt='b'))
        ]:
            g = graph(self.make(mode=mode,**options))
            self.assertEqual('last_frame' in g['5']['inputs'],mode.endswith('last_frame'))
            self.assertEqual(g['7']['inputs']['steps'],20)
            self.assertNotIn('audio',g['12']['inputs'])

    def test_guides(self):
        g = graph(self.make(image_prompt='a',frames=39,guides=[
            dict(frame_idx=9,image='a.png'),dict(frame_idx=27,image='a.png')]))
        self.assertEqual(g['6']['inputs']['conditioning'],['18',0])
        self.assertEqual(g['18']['inputs']['positive'],['16',0])
        self.assertEqual(g['18']['inputs']['latent'],['5',1])

    def test_reject(self):
        for changes in [dict(prefix='../x'),dict(frames=40),dict(width=887),dict(video_steps=10),
                        dict(backend='wrong'),dict(last_image_prompt='unused'),
                        dict(guides=[dict(frame_idx=72,image='a.png')]),
                        dict(guides=[dict(frame_idx=12,image='a.png')]*2)]:
            with self.assertRaises(ValueError):
                self.make(image_prompt='a',**changes)

    def test_capacity(self):
        self.assertEqual(idle({1:[2400,0],3:[24000,80],4:[24067,0]}),[4])
        self.assertEqual(self.make(duration=3,image_prompt='x')['frames'],73)

    def test_protection(self):
        self.make(image_prompt='x')
        with self.assertRaises(ValueError):
            write_once(self.path,b'change')
        with patch.object(sys,'argv',['studio.py','run',str(self.path),'--out',str(self.path.parent)]):
            with self.assertRaises(FileExistsError):
                main()


if __name__=='__main__':
    unittest.main()
