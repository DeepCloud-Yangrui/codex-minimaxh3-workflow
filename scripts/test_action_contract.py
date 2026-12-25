import unittest

import h3action as a
import h3beats
import h3trialrules


def phase(k,start,end,**kw):
    return dict(dict(id=k,start=start,end=end,regions=['head'],min_frames=4,result=k),**kw)


def plan(*stages,**kw):
    return a.compile_actions(dict(shot_id='S007',edit_frames=72),
                             dict(dict(subject='person',goal='turn',phases=list(stages)),**kw))


def seen(p,**kw):
    return dict(dict(start=p['start'],end=p['end'],regions=p['regions'],
                     result=p['result'],actor='reviewer'),**kw)


class Contract(unittest.TestCase):
    def test_turn(self):
        p=phase('turn',10,24,regions=['head','shoulder'])
        act=plan(p)
        result=a.assess(act,{'turn':seen(p,regions=['head'])},seam=True,quality=True,length=True)
        self.assertTrue(result['seam'])
        self.assertEqual(result['action'],'pending')
        self.assertFalse(result['usable'])

    def test_handoff(self):
        support=phase('support',0,20,regions=['hand'])
        together=phase('together',8,24,regions=['hand'])
        release=phase('release',24,32,regions=['hand'],after=['support','together'])
        act=plan(support,together,release)
        ev={p['id']:seen(p) for p in act['phases']}
        self.assertEqual(a.assess(act,ev)['action'],'pass')
        ev['release']=seen(release,start=0,end=6)
        self.assertEqual(a.assess(act,ev)['action'],'fail')
        ev.pop('support')
        ev['release']=seen(release,unsupported=True)
        self.assertEqual(a.assess(act,ev)['action'],'fail')

    def test_nod(self):
        dip=phase('dip',8,20)
        up=phase('return',24,42,after=['dip'])
        act=plan(dip,up)
        eye=a.assess(act,{'dip':seen(dip,regions=['eye'])})
        self.assertEqual(eye['details'][0]['status'],'pending')
        self.assertEqual(a.assess(act,{'dip':seen(dip)})['missing'],['return'])
        self.assertEqual(a.assess(act,{'dip':seen(dip),'return':seen(up)})['action'],'pass')
        self.assertFalse(a.assess(act,{'dip':seen(dip),'return':seen(up)},layer='preview',
                                  seam=True,length=True,quality=True)['usable'])

    def test_invalid(self):
        with self.assertRaisesRegex(ValueError,'cycle'):
            plan(phase('a',0,12,after=['b']),phase('b',14,20,after=['a']))
        for prop,value in [('end',80),('regions',[]),('min_frames',21),('latest',-1)]:
            with self.assertRaisesRegex(ValueError,prop):
                plan(phase('a',0,20,**{prop:value}) if prop!='end' else phase('a',0,80))
        self.assertEqual(len(plan(phase('a',0,12),phase('b',4,20))['phases']),2)
        self.assertEqual(h3beats.action_windows(plan(phase('a',0,12)))[0]['end'],12)

    def test_rewrite(self):
        p=phase('turn',8,18)
        old=plan(p)
        with self.assertRaisesRegex(ValueError,'change'):
            plan(p,mode='reaction')
        new=plan(p,mode='reaction',goal='react',
                 change=dict(original='turn',reason='face only',new='react'))
        self.assertIn('preview',a.impact(old,new))
        item=dict(status='success',key='S007/A/V',sha256='sha',frames=72)
        note=dict(actor='person',reason='seen',decision='pass',sha256='sha',quality=True,
                  continuity=True,revision='R',range=[0,72],observations={'turn':seen(p)},
                  action_digest=old['digest'])
        cut=dict(revision='R',frames={item['key']:list(range(72))})
        target=dict(frames=72,events=[],action=old)
        self.assertEqual(h3trialrules.check(target,item,note,cut)[0],'pass')
        self.assertEqual(h3trialrules.check(dict(target,action=new),item,note,cut)[0],'pending')
        self.assertTrue(a.draft(dict(shot_id='old'))['pending'])
