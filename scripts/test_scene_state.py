import unittest
import h3state as state
import h3notes


def cuts(*shots):
    return [dict(shot_id=s,start=i*24,end=i*24+24,source='take'+s) for i,s in enumerate(shots)]


def row(shot_id,f,field,value,**kw):
    return dict(dict(entity='cup',frame=f,shot_id=shot_id,field=field,value=value,
                     visibility='visible',actor='reviewer'),**kw)


def trace(obs,**kw):
    return state.trace_states(dict(dict(revision='r1'),**kw),cuts('08','09','10','11'),obs)


class State(unittest.TestCase):
    def test_grip_gap(self):
        a=row('08',20,'grip','bottom')
        b=row('10',50,'grip','side')
        report=trace([a,b])
        self.assertEqual(report['issues'][0]['from_shot'],'08')
        self.assertEqual(report['issues'][0]['shot_id'],'10')
        approved=dict(b,omission=dict(actor='director',reason='off screen'))
        self.assertEqual(trace([a,approved],rules=dict(grip='may_omit'))['timeline'][-1]['status'],'omitted')
        self.assertEqual(trace([a,approved],rules=dict(grip='must_show'))['issues'][0]['level'],'error')
        self.assertIsNone(trace([a,approved],rules=dict(grip='may_omit'))['timeline'][-1].get('contact'))

    def test_water(self):
        scene=dict(revision='r1',rules=dict(drop='same_point'))
        first=row('03',8,'drop','wet',point='rim')
        paper=row('04',29,'drop','dry',visibility='hidden')
        end=row('05',51,'drop','dry',point='base')
        shots=cuts('03','04','05')
        self.assertTrue(state.trace_states(scene,shots,[first,paper])['issues'])
        bad=state.trace_states(scene,shots,[first,paper,end])
        self.assertIn('point',bad['issues'][-1]['reason'])
        ok=state.trace_states(scene,shots,[first,paper,dict(end,point='rim')])
        self.assertEqual(ok['timeline'][1]['value'],None)
        self.assertFalse(ok['issues'])

    def test_appearance(self):
        checks=[]
        for field in ('glasses','color','light','shape'):
            checks+=[row('08',12,field,'before'),row('10',51,field,'after')]
        checks.extend([row('08',12,'screen','left'),row('10',51,'screen','right',camera_change='reverse')])
        report=trace(checks)
        self.assertEqual(len(report['issues']),4)
        self.assertEqual(set(r['level'] for r in report['issues']),{'pending'})
        self.assertIn('screen',state.page(report))

    def test_visibility(self):
        a=row('08',12,'holder','buyer')
        b=row('09',25,'holder','seller',visibility='partial',expected='hidden')
        c=row('10',48,'holder','seller')
        report=trace([a,b,c])
        self.assertIn('partial',report['issues'][0]['reason'])
        self.assertEqual(report['timeline'][1]['value'],None)
        self.assertEqual(report['issues'][-1]['level'],'error')
        self.assertEqual(report['issues'][-1]['from_shot'],'08')
        with self.assertRaises(ValueError):
            trace([row('08',33,'holder','other')])

    def test_reopen(self):
        rows=[row('08',12,'holder','buyer'),row('09',27,'holder',None,visibility='offscreen'),
              row('10',52,'holder','buyer'),row('11',78,'holder','buyer',independent=True)]
        report=trace(rows)
        change=state.impact(report,['08'])
        self.assertIn('10',change['shots'])
        self.assertNotIn('11',change['shots'])
        self.assertIn(['09','10'],change['seams'])
        self.assertNotIn(['10','11'],change['seams'])
        self.assertEqual(h3notes.reopen_states(report,['08'])['shots'],change['shots'])
