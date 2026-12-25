"""No real project or approval records. Validate offline feedback round trips."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import h3review as r
import h3notes as n
from test_h3edit import sample


class Notes(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ledger=Path(tmp.name)/'ledger'
        self.cut=sample()
        self.hashes=['a'*64]*6
        fake=patch.object(r,'checked',return_value=(self.cut,self.hashes))
        fake.start()
        self.addCleanup(fake.stop)
        self.folder=Path(tmp.name)/'test'
        with patch.object(r.subprocess,'run') as ff:
            ff.return_value.stderr=b''
            for kind in ('technical','visual','selection'):
                r.decision(self.folder,self.ledger,['all'],kind,'pass','test only','mock')
        self.confirm()
        self.s=n.open_session(self.folder,self.ledger,'fixture')
        self.note=dict(id='N17',part='hand',severity='阻断',note='test',status='pending',
                       evidence=n.evidence(self.cut,self.hashes,2))

    def confirm(self):
        r.confirm(self.folder,self.ledger,'mock, not real','fixture')

    def ingest(self, notes):
        return n.ingest(self.folder,self.ledger,n.receipt(self.s,notes))

    def action(self, value, reason=''):
        n.update(self.folder,self.ledger,'N17',value,'fixture','evidence',reason)

    def pending(self):
        return r.inspect(self.folder,self.ledger)[2]

    def test_required_and_zero_receipt(self):
        self.assertIn('session/'+self.s['session'],self.pending())
        with self.assertRaisesRegex(ValueError,'Pending'):
            r.release(self.folder,self.ledger,self.folder,self.folder)
        self.ingest([])
        self.assertEqual(set(self.pending()),{'film'})
        self.confirm()
        self.assertFalse(self.pending())

    def test_receipt_invalid_duplicate_and_conflict(self):
        receipt=n.receipt(self.s,[self.note])
        for wrong in (dict(receipt,version='wrong'),dict(receipt,count=0),
                      n.receipt(self.s,[dict(self.note,evidence=[0]*5)])):
            with self.assertRaises(ValueError):
                n.ingest(self.folder,self.ledger,wrong)
        self.assertIn('session/'+self.s['session'],self.pending())
        self.assertEqual(self.ingest([self.note])['imported'],1)
        self.assertEqual(self.ingest([self.note])['imported'],0)
        with self.assertRaisesRegex(ValueError,'Conflicting receipt'):
            self.ingest([dict(self.note,note='different')])
        self.s=n.open_session(self.folder,self.ledger,'another')
        with self.assertRaisesRegex(ValueError,'Conflicting issue'):
            self.ingest([dict(self.note,note='different')])
        self.assertEqual(len(list((self.ledger/'quarantine').glob('*.json'))),5)
        self.assertEqual(len(n.status(self.folder,self.ledger)['issues']),1)

    def test_repair_reopen_and_withdraw(self):
        self.ingest([self.note])
        self.assertIn('issue/N17', self.pending())
        with self.assertRaises(ValueError):
            self.action('verify')
        self.action('fixed')
        self.assertIn('issue/N17', self.pending())
        with self.assertRaises(ValueError):
            self.confirm()
        self.action('verify')
        self.confirm()
        self.assertFalse(self.pending())
        self.action('reopen')
        self.assertIn('issue/N17', self.pending())
        with self.assertRaises(ValueError):
            self.action('accept-exception')
        self.action('accept-exception','explicit user exception only in this mock')
        self.assertEqual(set(self.pending()),{'film'})
        self.action('reopen')
        self.cut['edit_id']='different'
        summary=n.status(self.folder,self.ledger)
        self.assertEqual(summary['issues']['N17']['suggested_frames'],[1,2])
        self.assertIn('issue/N17',summary['pending'])
        self.assertEqual(len(summary['issues']['N17']['history']),5)

    def test_restore_requires_verification_for_current_edit(self):
        self.ingest([self.note])
        # Same samples and source mapping in two different edits.
        self.cut['edit_id']='E02'
        self.action('fixed')
        self.action('verify')
        r.confirm(self.folder,self.ledger,'mock','fixture','revision')
        self.assertFalse(self.pending())
        for edit in ('E01','E02'):
            self.cut['edit_id']=edit
            self.assertEqual(self.pending()['issue/N17'][0],'recheck')
            self.assertEqual(n.status(self.folder,self.ledger)['issues']['N17']['status'],'recheck')
            with self.assertRaisesRegex(ValueError,'local reviews'):
                r.confirm(self.folder,self.ledger,'mock','fixture','revision')
            self.action('verify')
            self.assertEqual(set(self.pending()),{'film'})
            r.confirm(self.folder,self.ledger,'mock','fixture','revision')
            self.assertFalse(self.pending())
        self.hashes[2]='b'*64
        self.assertIn('issue/N17',self.pending())

    def test_exception_and_pending_repair_do_not_follow_another_edit(self):
        self.ingest([self.note])
        self.action('accept-exception','explicit fixture exception')
        self.cut['edit_id']='E02'
        self.assertEqual(self.pending()['issue/N17'][0],'recheck')
        with self.assertRaises(ValueError):
            self.action('verify')
        self.action('fixed')
        self.cut['edit_id']='E01'
        with self.assertRaises(ValueError):
            self.action('verify')
        self.action('fixed')
        self.action('verify')
        self.assertNotIn('issue/N17',self.pending())

    def test_legacy_preview_never_closes_session(self):
        valid=dict(self.note,project='demo',edit='E01')
        old=n.preview_legacy(self.folder,[valid,dict(valid,edit='wrong'),{}])
        self.assertEqual([i['preview'] for i in old],['matched-needs-confirmation',
                         'missing-or-stale-evidence','missing-or-stale-evidence'])
        self.assertIn('session/'+self.s['session'],self.pending())
        self.ingest([dict(self.note,severity='建议')])
        self.confirm()
        self.assertFalse(self.pending())
