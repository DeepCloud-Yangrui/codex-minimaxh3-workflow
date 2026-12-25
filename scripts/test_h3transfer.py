"""Exercise both ends of the archive protocol in a private temporary folder."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import h3transfer as ht
import studio


class Transport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        tag = "run_"+"1"*32
        self.src = self.root/tag
        self.src.mkdir()
        self.new = self.root/("run_"+"2"*32)
        self.new.mkdir()
        self.out = self.root/'out'
        self.out.mkdir()
        self.ids = {"A": {"project_id":"Tea","shot_id":"S1"}}
        self.meta = dict(identities=self.ids,tag=tag,batch_id=tag,names=['A'],stage='frames')
        studio.save(self.src/'batch.json', self.meta)
        studio.save(self.src/'receipt.json', self.meta)
        self.image = b'original-pixels'
        self.h = ht.sha(self.image)
        self.manifest = {'sha256':{'first.png':self.h},'seconds':2}
        (self.src/'A').mkdir()
        studio.save(self.src/'A'/'manifest.json',self.manifest)
        with zipfile.ZipFile(self.src/'results.zip','x') as z:
            z.writestr('A/first.png',self.image)
            z.writestr('A/manifest.json',json.dumps(self.manifest))
            z.writestr('tasks.json',json.dumps(dict(tasks=[dict(self.ids['A'],batch_id=tag)])))
            z.writestr('errors.json','{}')

    def local(self,cmd,data=b'',sink=subprocess.PIPE):
        return subprocess.run([sys.executable,'-B','-c',cmd],input=data,stdout=sink,check=True).stdout

    def test_reuse(self):
        meta = dict(self.meta, tag=self.new.name,batch_id=self.new.name)
        studio.save(self.out/'receipt.json',meta)
        with zipfile.ZipFile(self.out/'request.zip','x') as z:
            z.writestr('batch.json',json.dumps(meta))
            z.writestr('A/input/first.png',self.image)
        known = ht.catalog([self.src],self.ids)
        body,used = ht.compact(self.out/'request.zip',known)
        self.assertIn('A/input/first.png',used)
        with patch.object(studio,'BASE',str(self.root)),patch.object(ht,'remote',self.local):
            ht.upload(self.out,known)
        with zipfile.ZipFile(self.new/'request.zip') as z:
            self.assertEqual(z.read('A/input/first.png'), self.image)
        with self.assertRaisesRegex(ValueError,'Wrong project'):
            ht.catalog([self.src],{'A':{'project_id':'Elsewhere'}})

    def test_recover_twice_and_prefix(self):
        (self.out/'.parts').mkdir()
        cached=self.out/'.parts'/self.h
        cached.write_bytes(self.image[:4])
        with patch.object(studio,'BASE',str(self.root)),patch.object(ht,'remote',self.local):
            for _ in range(2):
                ht.recover(self.out,self.meta)
                f=self.out/'download.part'
                with zipfile.ZipFile(f) as z:
                    self.assertEqual(z.read('A/first.png'),self.image)
                f.unlink()
        self.assertEqual(cached.read_bytes(),self.image)

    def test_identity_and_path(self):
        data={'errors.json':{},'tasks.json':dict(tasks=[dict(self.ids['A'],batch_id=self.src.name)]),
              'A/manifest.json':self.manifest}
        with self.assertRaisesRegex(ValueError,'Mismatched'):
            ht.verify_index(dict(self.meta,identities={'A':{'project_id':'Other'}}),data)
        self.manifest['sha256']['../test.png']=self.h
        with self.assertRaisesRegex(ValueError,'Invalid file'):
            ht.verify_index(self.meta,data)

    def test_broken_download(self):
        path = self.out/'a'
        def wrong(cmd,sink):
            sink.write(b'bad')
        with self.assertRaisesRegex(ValueError,'differs'):
            ht.get_file(path,self.h,'',wrong)
