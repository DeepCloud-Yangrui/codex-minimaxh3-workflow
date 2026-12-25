"""All cases use synthetic rows and local decisions. Never import real jobs or customer media."""
import unittest

from h3study import freeze_study
from h3trialrules import decide
import h3pilot


def fixture(mode='B'):
    shots=[f'S{i:03d}' for i in range(1,13)]
    group_order=[[6,7,8],[3,4,5,9],[1,2,10,11,12]]
    groups=[dict(id=f'G{i}',shots=[shots[n-1] for n in group],after=[] if i==1 else [f'G{i-1}'],
                 min_pass=threshold) for i,(group,threshold) in enumerate(zip(group_order,[2,5,9]),1)]
    targets={s:dict(take='Primary',frames=24,images=2 if i in (4,6,7,9) else 1,events=['hold'])
             for i,s in enumerate(shots,1)}
    plan=dict(project='Sample',sequence='Offline',ledger_id='Demo',revision=1,shots=shots,
              authorization='Local test only',targets=targets,groups=groups,
              max_video_per_shot=2,video=16,images=24)
    spec=dict(mode=mode,version='v2.2.1',source='a'*40,tests=213,authorization='Local test only',
              plan=plan,seeds={k:i for i,k in enumerate(shots)},families=dict(regression=['history'],
              pilot=['independent']),criteria=dict(first=9,denominator=12,video_repairs=4,extra_images=8))
    return freeze_study(spec,{})


def simulation(wins,fix=True,pending=()):
    study=fixture()
    p=study['plan']
    rows=[]
    evidence={}
    cut=dict(revision='r1',frames={})
    for count,g in zip(wins,p['groups']):
        for j,s in enumerate(g['shots']):
            rows.append(dict(key=f'{s}/Primary/I',shot=s,video=0,images=p['targets'][s]['images'],
                             status='success',purpose='primary'))
            for take in (['Primary','Repair'] if j>=count and fix and s not in pending else ['Primary']):
                key=f'{s}/{take}/V'
                good=j<count or take=='Repair'
                rows.append(dict(key=key,shot=s,video=1,images=0,purpose=take.lower(),
                                 status='success',sha256=key,frames=24))
                if s not in pending:
                    evidence[key]=dict(sha256=key,decision='pass' if good else 'fail',quality=True,
                                       continuity=True,actor='judge',reason='demo',range=[0,24],
                                       events=dict(hold=4),revision='r1')
                    cut['frames'][key]=list(range(24))
    return dict(decide(p,rows,evidence,cut),attempts=rows)


class PilotRelease(unittest.TestCase):
    def test_gate_boundaries(self):
        for n in range(1,4):
            with self.subTest(n=n):
                wins=[2,3,4][:n]
                phase=f'G{n}'
                result=h3pilot.decide_progress(fixture(),simulation(wins),phase)
                self.assertEqual(result['first_pass'],[2,5,9][n-1])
                self.assertEqual(result['state'],'finished' if n==3 else 'go')
                self.assertEqual(result['next_group'],None if n==3 else f'G{n+1}')
                self.assertFalse(result['formal_approval'])
                wins[-1]-=1
                self.assertEqual(h3pilot.decide_progress(fixture(),simulation(wins),phase)['state'],'stop')

    def test_no_borrow(self):
        trial=simulation([2])
        for count,field in [(12,'images'),(5,'video')]:
            t=dict(trial,attempts=list(trial['attempts']))
            for i in range(count):
                t['attempts'].append(dict(key='S006/Extra/E'+str(i),purpose='repair',shot='S006',
                    images=int(field=='images'),video=int(field=='video'),status='failed'))
            t['images' if field=='images' else 'videos']+=count
            t['remaining_'+field]-=count
            self.assertEqual(h3pilot.decide_progress(fixture('C'),t,'G1')['state'],'stop')
        dup=dict(trial,attempts=trial['attempts']+trial['attempts'][:1])
        with self.assertRaises(ValueError):
            h3pilot.decide_progress(fixture(),dup,'G1')

    def test_pending_unknown_and_conflict(self):
        stage=simulation([2],pending=['S008'])
        r=h3pilot.decide_progress(fixture(),stage,'G1')
        self.assertEqual(r['pending'],['S008'])
        self.assertEqual(len(r['not_shot']),9)
        self.assertEqual(r['failed'],[])
        self.assertEqual(r['state'],'hold')
        known=simulation([3])
        self.assertEqual(h3pilot.decide_progress(fixture(),known,'G1',unknown=['missing'])['state'],'hold')
        self.assertEqual(h3pilot.decide_progress(fixture(),known,'G1',hard=['unsupported'])['state'],'stop')
        self.assertEqual(h3pilot.decide_progress(fixture('A'),known,'G1')['state'],'stop')

    def test_no_promotion_by_repair(self):
        trial=simulation([1])
        self.assertEqual(len(trial['available']),3)
        r=h3pilot.decide_progress(fixture(),trial,'G1')
        self.assertEqual((r['first_pass'],r['state']),(1,'stop'))
        self.assertEqual(h3pilot.decide_progress(fixture(),simulation([2],False),'G1')['state'],'hold')
        bad=fixture()
        bad['plan']['images']=40
        with self.assertRaises(ValueError):
            h3pilot.decide_progress(bad,trial,'G1')

    def test_partial_and_early_stop(self):
        trial=simulation([])
        for sid in ('S006','S007'):
            trial['first_pass'][sid]='fail'
            trial['attempts'].append(dict(shot=sid,key=sid+'/Primary/V',status='failed',
                                          purpose='primary',video=1,images=0))
        trial.update(videos=2,remaining_video=14)
        r=h3pilot.decide_progress(fixture(),trial,'G1')
        self.assertEqual(r['state'],'stop')
        self.assertIn('S008',r['not_shot'])
        self.assertEqual(r['reserved'][0],10)


class DispatchProtection(unittest.TestCase):
    def test_worker_can_identify_managed_jobs(self):
        import tempfile, zipfile, json, studio
        from pathlib import Path
        from types import SimpleNamespace
        for managed in (True, False):
            with tempfile.TemporaryDirectory() as d:
                root=Path(d)
                args=SimpleNamespace(stage="all",parallel=1,gpus=[4],film=False)
                studio.package(root,["S006"],{},[{}],[({"prefix":"S006"},{})],args,managed)
                with zipfile.ZipFile(root/"request.zip") as z:
                    self.assertIs(json.loads(z.read("batch.json"))["budgeted"],managed)

    def test_failed_launch_is_not_an_invitation_to_retry(self):
        import h3workflow as wf
        trial=simulation([0],fix=False)
        for row in trial["attempts"]:
            if row["video"]:
                row.update(status="failed",gpu_seconds=0,reason="No eligible idle GPU")
        study=fixture()
        trial.update(decide(study["plan"],trial["attempts"],{},{}))
        result=wf.pilot_status(study,trial)
        self.assertEqual((result["phase"],result["state"],result["first_pass"]),("G1","stop",0))
        self.assertFalse(result["unknown"])
        self.assertEqual(result["remaining"],[13,19])
        self.assertEqual(len(result["not_shot"]),9)

    def test_partial_and_finished_groups(self):
        import h3workflow as wf
        study=fixture()
        for wins,phase,state in [([],"G1","hold"),([2],"G1","go"),([2,2],"G2","stop"),
                                 ([2,3],"G2","go"),([2,3,4],"G3","finished")]:
            self.assertEqual((phase,state),tuple(wf.pilot_status(study,simulation(wins))[k]
                                                  for k in ("phase","state")))
        self.assertEqual(wf.pilot_status(study,simulation([2],fix=False))["state"],"hold")
        self.assertIsNone(wf.pilot_status({"criteria":{"single":"test"}},{}))

    def test_known_stop_precedes_network_and_booking(self):
        import tempfile, h3workflow as wf, studio, h3trial
        from pathlib import Path
        from unittest.mock import patch
        from h3action import compile_actions
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"plan"
            spec=fixture()
            shots=spec["plan"]["shots"]
            actions={k:compile_actions(dict(shot_id=k,edit_frames=24),
                     dict(subject="box",goal="support",phases=[dict(id="hold",start=0,end=24,
                          min_frames=6,regions=["base"],result="resting")])) for k in shots}
            packets={k:dict(support=dict(plane="table",point=[0,1]),
                            review=dict(actor="demo",status="ready",reason="dry run")) for k in shots}
            wf.enroll(root,spec,actions,packets)
            plan,_=h3trial.inventory(root/"quota.sqlite")
            rows=simulation([0],fix=False)["attempts"]
            for row in rows:
                if row["video"]:
                    row["status"]="failed"
            log=(root/"events.jsonl").read_bytes()
            with patch.object(studio,"ssh",side_effect=AssertionError),patch.object(h3trial,"inventory",return_value=(plan,rows)):
                with self.assertRaisesRegex(ValueError,"Pilot stopped"):
                    wf.dispatch(root,[root/"new.json"],"frames","more")
                self.assertEqual(wf.report(root)["pilot"]["state"],"stop")
            self.assertEqual(log,(root/"events.jsonl").read_bytes())
            self.assertFalse((root/"more").exists())
