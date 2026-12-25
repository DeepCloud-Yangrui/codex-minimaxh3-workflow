"""Fault boundaries exercised through the public run interface with an offline worker."""
from unittest import TestCase
from unittest.mock import patch

import test_group_gate
import h3trial
import h3gate
import h3attempt
import studio


class Recovery(TestCase):
    def setUp(self):
        self.demo = test_group_gate.Gate()
        self.demo.setUp()
        self.addCleanup(self.demo.doCleanups)

    def test_two_interruptions_same_debit(self):
        g = self.demo
        with patch.object(h3attempt,"mark_sent",side_effect=InterruptedError), self.assertRaises(InterruptedError):
            g.submit("S001","V01")
        rid = studio.read(g.root/"V01"/"reservation.json")["reservation_id"]
        for _ in range(2):
            self.assertEqual(h3attempt.inspect(g.db,rid)[0]["state"],"reserved")
            with self.assertRaises(ValueError):
                g.submit("S001","V02")
            self.assertEqual(g.spent(),(1,1))
        g.network.assert_not_called()
        h3attempt.void_unsent(g.db,rid,"tester","transport not started")
        self.assertEqual(g.spent(),(0,0))
        self.assertEqual(h3attempt.inspect(g.db,rid)[0]["state"],"void")
        with self.assertRaises(ValueError):
            h3attempt.mark_sent(g.db,rid)

    def test_unknown_never_released(self):
        g = self.demo
        out = g.submit("S001","V01")
        rid = studio.read(out/"reservation.json")["reservation_id"]
        g.network.reset_mock()
        for _ in range(2):
            self.assertFalse(h3gate.explain_gate(g.plan,g.db,"G2")["allowed"])
            with self.assertRaises(ValueError):
                h3attempt.void_unsent(g.db,rid,"tester","connection lost")
            with self.assertRaises(ValueError):
                g.submit("S002","V02")
        self.assertEqual(g.spent(),(1,1))
        g.network.assert_not_called()

    def test_reopen_after_second_group(self):
        g = self.demo
        out,notes,cut = g.accept()
        second = g.submit("S002","V02")
        more,timeline = g.complete(second)
        notes.update(more)
        cut["frames"].update(timeline["frames"])
        before = g.spent()
        h3attempt.reconcile(out,g.db)
        h3attempt.reconcile(second,g.db)
        self.assertEqual(before,g.spent())
        plan,rows = h3trial.inventory(g.db)
        self.assertEqual(h3trial.evaluate(plan,rows,notes,["S001"],cut)["numerator"],2)
        h3gate.grant(g.db,"G2",notes,cut,"editor","local two-shot check")
        h3gate.revoke(g.db,"G1","editor","source issue")
        self.assertFalse(h3gate.explain_gate(g.plan,g.db,"G2")["allowed"])

    def test_trimmed_action_never_unlocks(self):
        g = self.demo
        ev,cut = g.complete(g.submit("S001","V01"))
        k = next(iter(ev))
        cut["frames"][k]=[5]*24
        with self.assertRaises(ValueError):
            h3gate.grant(g.db,"G1",ev,cut,"editor","single repeated frame")
        self.assertFalse(h3gate.explain_gate(g.plan,g.db,"G2")["allowed"])
