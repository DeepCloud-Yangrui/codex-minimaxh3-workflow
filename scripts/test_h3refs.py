import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from PIL import Image
import studio
import worker


class Refs(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.src=self.root/'job.json'
        self.out=self.root/'run'
        self.refs=[dict(path='ref.png',role='identity',rule='face only'),
                   dict(path='clip.mp4',role='motion',rule='hand only',events=[8])]
        Image.new('RGB',(64,64)).save(self.root/'ref.png')

    def movie(self,n):
        subprocess.run(['ffmpeg','-loglevel','error','-f','lavfi','-i','testsrc2=size=64x64:rate=24',
                        '-frames:v',str(n),'-an',str(self.root/'clip.mp4')], check=True)

    def config(self,**kw):
        job=dict(mode='ref2va',video_prompt='turn left',refs=self.refs,frames=73)
        job.update(kw)
        studio.save(self.src,job)
        return studio.normalize(self.src)[0]

    def test_clip(self):
        self.movie(73)
        j=self.config()
        g=worker.graph(j)
        self.assertEqual(g['5']['class_type'],'MiniMaxH3ReferenceToVideo')
        self.assertEqual(g['5']['inputs']['ref_videos.ref_video_0'],['33',0])
        self.assertNotIn('first_frame',g['5']['inputs'])
        self.assertNotIn('audio',g['12']['inputs'])
        with patch.object(sys,'argv',['studio.py','run',str(self.src),'--out',str(self.out),'--detach']), \
                patch.object(studio,'ssh',return_value='ok'),patch.object(studio,'transfer'):
            studio.main()
        with zipfile.ZipFile(self.out/'request.zip') as z:
            self.assertEqual(z.read('job/input/motion0.mp4'),(self.root/'clip.mp4').read_bytes())
        self.assertNotIn(str(self.root),str(j))

    def test_tail(self):
        self.movie(72)
        self.refs[1].update(events=[69],allow_truncate=True)
        with self.assertRaisesRegex(ValueError,'56/72.*69'):
            self.config()
        self.refs[1]['events']=[55]
        self.assertEqual(self.config()['refs'][1]['effective'],56)

    def test_invalid(self):
        for opts in [dict(first_frame_image='ref.png'),dict(video_steps=8),
                     dict(refs=[self.refs[0]]*10),dict(refs=[])]:
            with self.assertRaises(ValueError):
                self.config(**opts)
        with self.assertRaisesRegex(FileNotFoundError,'ref2va'):
            studio.save(self.root/'job.json',dict(mode='ref2va'))
            with patch.object(worker,'COMFY',self.root):
                worker.render(self.root,0,'all')

    def test_disconnect_partial_corrupt(self):
        self.out.mkdir()
        studio.save(self.out/'receipt.json',dict(tag='run_'+'1'*32,names=['Good','Bad']))
        with patch.object(studio,'ssh',return_value='pending') as remote,patch.object(studio,'transfer') as tr:
            studio.fetch(self.out,False)
            tr.assert_not_called()
            self.assertNotIn('worker.py',remote.call_args.args[0])
        def make(ok):
            with zipfile.ZipFile(self.out/'download.part','w') as z:
                z.writestr('errors.json',json.dumps({'Bad':'no GPU'}))
                z.writestr('Good/manifest.json',json.dumps(dict(seconds=3,sha256={
                    'first.png':hashlib.sha256(b'complete').hexdigest()})))
                z.writestr('Good/first.png',b'complete' if ok else b'partial')
        with patch.object(studio,'ssh',return_value='READY'),patch.object(studio,'transfer'):
            make(False)
            with self.assertRaisesRegex(ValueError,'Checksum'):
                studio.fetch(self.out,False)
            for _ in range(2):
                make(True)
                with self.assertRaisesRegex(RuntimeError,'Partial'):
                    studio.fetch(self.out,False)
                self.assertEqual((self.out/'Good/first.png').read_bytes(),b'complete')
                self.assertEqual(list(studio.read(self.out/'errors.json')),['Bad'])

    def test_label_order(self):
        other=dict(path='ref.png',role='coat',rule='red')
        job=self.config(refs=[self.refs[0],other])
        self.assertIn('<Picture 2> coat',job['video_prompt'])
        reverse=self.config(refs=[other,self.refs[0]])
        self.assertIn('<Picture 1> coat',reverse['video_prompt'])

    def test_status_never_relaunches(self):
        self.out.mkdir()
        with patch.object(studio,'ssh',return_value='previous pid') as remote:
            studio.save(self.out/'receipt.json',dict(tag='run_'+'1'*32))
            studio.status(self.out)
            cmd=remote.call_args.args[0]
            self.assertIn("get('queue')",cmd)
            self.assertIn("get('history/",cmd)
            self.assertNotIn('nohup',cmd)
            studio.save(self.out/'receipt.json',dict(tag='bad'))
            with self.assertRaises(ValueError):
                studio.status(self.out)
            self.assertEqual(remote.call_count,1)
