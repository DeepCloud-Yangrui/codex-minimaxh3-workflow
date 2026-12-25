import unittest

import h3actionreview as ar
import h3action
import h3holdout as hold
import h3watch as watch
from test_h3sync import fixture


def examples(counts=(4, 4, 4, 4), fp=2, unknown=False):
    labels, clips, runs = [], [], {}
    for k, kind in enumerate(watch.KINDS):
        for j in range(10):
            name = kind+str(j)
            labels.append(dict(sample=name, kind=kind, part='hand', problem=j<5, start=0, end=10))
            clips.append(dict(sample=name, origin='family-'+name, sha=watch.digest(name)))
            alerted = j < counts[k] or (k == 0 and 5 <= j < 5+fp)
            runs[name] = dict(length=10, alerts=[dict(kind=kind, part='hand', frame=2)] if alerted else [],
                              unknown=[[1, 5, 'hand']] if (k==3 and j==9 and unknown) else [])
    return labels, clips, runs


def simulate(*args, **kwargs):
    labels, clips, runs = examples(*args, **kwargs)
    predictions = hold.freeze_predictions(clips, runs, ['old'], watch.digest(labels))
    return hold.score_holdout(labels, predictions)


def action_test():
    cut = fixture()[-1]
    action = dict(shot_id='S006', frames=72, goal='turn', subject='actor',
                  phases=[dict(id='turn', start=0, end=72, regions=['head','shoulder'],
                               result='at table', min_frames=3, after=[])])
    note = dict(start=10, end=13, regions=['head','shoulder'], result='at table',
                actor='director', reason='body in view', box=[1,1,10,10])
    checks = dict(seam='pass', quality='pass', space='pass', story='pass', actor='editor', reason='checked')
    compiled=h3action.compile_actions(dict(shot_id="S006",edit_frames=72),action)
    return cut, compiled, dict(turn=note, _checks=checks)


class TestActionReview(unittest.TestCase):
    def test_seam_does_not_override_unseen_action(self):
        cut, action, notes = action_test()
        self.assertTrue(ar.inspect_cut(cut, action, notes)['ready'])
        notes['turn']['regions']=['head']
        report=ar.inspect_cut(cut, action, notes)
        self.assertEqual(report['tracks']['seam'],'pass')
        self.assertEqual(report['action'],'pending')
        self.assertFalse(report['ready'])
        notes['turn'].update(regions=['head','shoulder'], result='front', conflict=True)
        self.assertEqual(ar.inspect_cut(cut, action, notes)['action'],'fail')

    def test_actual_source_window_and_uncertainty(self):
        cut, action, notes=action_test()
        cut['frames'][11]['source_frame']=10
        self.assertFalse(ar.inspect_cut(cut, action, notes)['ready'])
        cut['frames'][11]['source_frame']=11
        cut['frames'][11]['crop']=[18,0,46,32]
        self.assertFalse(ar.inspect_cut(cut, action, notes)['ready'])
        cut, action, notes=action_test()
        notes['_checks']['space']='pending'
        self.assertFalse(ar.inspect_cut(cut, action, notes)['ready'])
        notes['turn']['result']='fingers left'
        self.assertEqual(ar.inspect_cut(cut, action, notes)['action'],'pending')

    def test_reject_leaks_and_post_freeze_change(self):
        labels, clips, runs=examples()
        answer=watch.digest(labels)
        def freeze():
            return hold.freeze_predictions(clips,runs,['old'],answer)
        original=freeze()
        original['runs'][clips[0]['sample']]['alerts']=[]
        with self.assertRaises(ValueError):
            hold.score_holdout(labels,original)
        clips[0]['origin']='old'
        with self.assertRaises(ValueError):
            freeze()
        clips[0]['origin']=clips[1]['origin']
        with self.assertRaises(ValueError):
            freeze()
        clips[0]['origin']='new'
        clips[0]['sha']=clips[1]['sha']
        with self.assertRaises(ValueError):
            freeze()
        clips[0]['sha']=watch.digest('another')
        clips[0]['problem']=True
        with self.assertRaises(ValueError):
            freeze()

    def test_thresholds_and_never_enable_on_fixtures(self):
        ok=simulate()
        self.assertTrue(ok['thresholds_met'])
        self.assertFalse(ok['eligible_for_review'])
        self.assertFalse(ok['default_enabled'])
        self.assertEqual(ok['totals']['hit'],16)
        self.assertEqual(ok['totals']['false_alarm'],2)
        for result in (simulate((3,4,4,4)),simulate((2,5,5,5)),simulate(fp=3),simulate(unknown=True)):
            self.assertFalse(result['thresholds_met'])
        self.assertEqual(len(simulate(unknown=True)['unjudged']),1)

    def test_unjudged_problem_is_missed_and_repeat_not_counted(self):
        labels, clips, runs=examples()
        name=clips[0]['sample']
        runs[name]['alerts']*=2
        runs[name]['unknown']=[[2,4,'hand']]
        result=hold.score_holdout(labels,hold.freeze_predictions(clips,runs,['old'],watch.digest(labels)))
        self.assertEqual(result['totals']['hit'],15)
        self.assertIn(name, result['misses'])
        self.assertFalse(result['thresholds_met'])

    def test_strict_trial_rebuilds_the_frozen_cut(self):
        from h3trialrules import check
        cut, action, observations=action_test()
        item=dict(key='S006/A/V1',shot='S006',status='success',sha256='b'*64,frames=72)
        target=dict(frames=72,events=['turn'],action=action,requires_action_review=True)
        context=dict(revision='v01',frames={item['key']: list(range(72))})
        note=dict(actor='editor',reason='matched',revision='v01',decision='pass',range=[0,72],
                  quality=True,continuity=True,events={'turn':10},observations=observations,
                  action_digest=action['digest'],sha256=item['sha256'],action_cut=cut)
        self.assertEqual(check(target,item,note,context)[0],'pending')
        note['action_evidence']=ar.inspect_cut(cut, action, observations)['evidence_digest']
        self.assertEqual(check(target,item,note,context)[0],'pass')
        observations['_checks']['space']='fail'
        self.assertNotEqual(check(target,item,note,context)[0],'pass')
        note['action_evidence']=ar.inspect_cut(cut, action, observations)['evidence_digest']
        self.assertEqual(check(target,item,note,context)[0],'fail')
        cut['frames'][2]['source_frame']=9
        self.assertNotEqual(check(target,item,note,context)[0],'pass')
