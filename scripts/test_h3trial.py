import hashlib
from pathlib import Path
import tempfile
import unittest
import h3quota
import studio
import h3trial as trial


class Trial(unittest.TestCase):
    def setUp(self):
        self.plan = dict(video=6,images=10,shots=list("ABCD"))
        self.records = []
        self.notes = {}

    def add(self,shot,outcome="pass"):
        key = shot+str(len(self.records))
        status = "success" if outcome in ("pass","fail") else outcome
        self.records.append(dict(shot=shot,key=key,sha256=key,video=1,images=0,status=status,frames=90))
        if status=="success":
            self.notes[key] = dict(sha256=key,range=[9,81],actor="test",reason="test",decision=outcome)

    def result(self):
        return trial.evaluate(self.plan,self.records,self.notes,list("AB"))

    def test_no_credit_for_reshoot(self):
        self.add("A","fail")
        self.add("B")
        self.assertFalse(self.result()["ready_for_next_group"])
        self.add("A")
        data = self.result()
        self.assertTrue(data["ready_for_next_group"])
        self.assertEqual((1,4,1),(data["numerator"],data["denominator"],data["spare_video"]))
        self.assertFalse(data["formal_approval"])

    def test_no_guessing(self):
        self.add("A","failed")
        self.add("A")
        self.add("B")
        self.add("C","unknown")
        self.assertFalse(self.result()["ready_for_next_group"])
        self.assertEqual("pending",self.result()["first_pass"]["C"])
        self.assertEqual("fail",self.result()["first_pass"]["A"])

    def test_no_more_groups_when_every_shot_has_been_attempted(self):
        for shot in "ABCD":
            self.add(shot)
        self.assertFalse(self.result()["ready_for_next_group"])
        self.assertEqual(4,self.result()["numerator"])

    def test_changed_media(self):
        self.add("A")
        self.notes["A0"]["sha256"]="B"
        with self.assertRaises(ValueError):
            self.result()

    def test_keep_unshot_budget(self):
        for _ in range(4):
            self.add("A","failed")
        with self.assertRaises(ValueError):
            self.result()

    def test_ledger_including_unrecovered_dispatch(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ledger = root/'plan.sqlite'
            h3quota.initialize(ledger,'Tea','Scene',['A','B'],3,3)
            who = dict(project_id='Tea',sequence_id='Scene',shot_id='A',take_id='T1',
                       attempt_id='V1',purpose='primary')
            folder = root/'output'
            h3quota.reserve_batch(ledger,[(who,1,0)],folder)
            plan,items = trial.inventory(ledger)
            self.assertEqual('unknown',items[0]['status'])
            (folder/'A').mkdir(parents=True)
            movie = folder/'A/take.mp4'
            movie.write_bytes(b'fixture')
            sha = hashlib.sha256(movie.read_bytes()).hexdigest()
            studio.save(folder/'receipt.json',dict(tag='local',names=['A']))
            studio.save(folder/'tasks.json',dict(tasks=[dict(who,batch_id='local',prefix='A',
                status='success',stage='all',frames=90,source_sha256=sha)]))
            self.assertEqual(sha,trial.inventory(ledger)[1][0]['sha256'])
            movie.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                trial.inventory(ledger)
            movie.unlink()
            self.assertEqual('missing',trial.inventory(ledger)[1][0]['status'])

    def test_over_image_limit(self):
        self.add("A")
        self.records[0]["images"]=11
        with self.assertRaises(ValueError):
            self.result()
