"""No login required. Resume a matching partial file, reject mismatches and bad endings."""
import hashlib
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

import studio


class Resume(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.path=self.root/'download.part'
        self.tag='run_'+'a'*32

    def simulate(self,body,extra=None):
        def meta(command):
            offset=self.path.stat().st_size if self.path.exists() else 0
            self.assertIn('head -c '+str(offset)+' ',command)
            return '\n'.join([str(len(body)),hashlib.sha256(body[:offset]).hexdigest(),
                              hashlib.sha256(body).hexdigest()])
        def get(args,**kwargs):
            self.assertEqual(kwargs['cwd'],self.root)
            self.assertTrue(kwargs['input'].endswith(b' download.part\n'))
            self.assertTrue(kwargs['input'].startswith(b'reget ' if self.path.exists() else b'get '))
            offset=self.path.stat().st_size if self.path.exists() else 0
            with self.path.open('ab') as f:
                f.write(body[offset:] if extra is None else extra)
        with patch.object(studio,'ssh',side_effect=meta),patch.object(studio,'connection',return_value=(
                'user@example.invalid','22','/home/user')),patch.object(studio.sp,'run',side_effect=get) as m:
            studio.resume_zip(self.root,self.tag)
            return m.call_count

    def test_interrupted_or_complete(self):
        self.path.write_bytes(b'first')
        self.assertEqual(self.simulate(b'first-second'),1)
        self.assertEqual(self.path.read_bytes(),b'first-second')
        self.assertEqual(self.simulate(b'first-second'),0)

    def test_wrong_partial(self):
        self.path.write_bytes(b'old')
        with self.assertRaisesRegex(ValueError,'differs'):
            self.simulate(b'new-output')
        self.assertEqual(self.path.read_bytes(),b'old')

    def test_check_after_copy(self):
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            self.simulate(b'expected',b'wrongzip')
        with self.assertRaisesRegex(ValueError,'receipt'):
            studio.resume_zip(self.root,'not-a-run')
