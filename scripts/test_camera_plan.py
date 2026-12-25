import unittest

import h3action
import h3camera as camera
import h3intent
import h3pair


def action(n=72):
    return h3action.compile_actions(dict(shot_id='S007',edit_frames=n),
               dict(subject='person',goal='turn',phases=[
                   dict(id='turn',start=2,end=n-8,min_frames=6,regions=['shoulder'],result='face table'),
                   dict(id='hold',start=n-8,end=n,min_frames=4,regions=['head'],result='steady',after=['turn'])]))


def move(start):
    return dict(motion=[dict(start=start,end=72,kind='push',hide=['shoulder'])],gaze='table')


class Camera(unittest.TestCase):
    def test_turn_push(self):
        early=camera.propose_shots(action(),move(30))
        self.assertIn('shoulder',str(early['issues']))
        self.assertIn('延后',camera.page(early))
        self.assertTrue(early['alternatives'])
        self.assertFalse(early['approved'])
        late=camera.propose_shots(action(),move(64))
        self.assertFalse(late['issues'])
        self.assertEqual(h3pair.camera_options(late)[-1]['extra_video'],1)
        self.assertTrue(h3intent.camera_notes(early))

    def test_axis(self):
        space=dict(previous_position=[0,2],position=[1,2],axis=[[0,0],[1,0]])
        self.assertEqual(camera.propose_shots(action(),space)['axis_status'],'same')
        reverse=dict(space,position=[0,-1])
        self.assertTrue(camera.propose_shots(action(),reverse)['issues'])
        neutral=dict(reverse,neutral=dict(position=[0,0],reason='establish angle'))
        result=camera.propose_shots(action(),neutral)
        self.assertFalse(result['issues'])
        self.assertEqual(result['axis_status'],'reestablished')

    def test_handles(self):
        first=camera.propose_shots(action(),{})
        self.assertEqual(first['gen_frames'],90)
        self.assertEqual(first['starts'],list(range(6,13)))
        self.assertEqual(camera.propose_shots(action(96),{})['gen_frames'],124)
        with self.assertRaisesRegex(ValueError,'345'):
            camera.propose_shots(action(344),{})

    def test_insert(self):
        self.assertEqual(camera.propose_shots(action(32),{})['gen_frames'],56)
        with self.assertRaisesRegex(ValueError,'reason'):
            camera.propose_shots(action(32),dict(gen_frames=90))
        self.assertEqual(camera.propose_shots(action(32),dict(gen_frames=90,
                         length_reason='leave room for refocus'))['gen_frames'],90)

    def test_retime(self):
        a=action()
        thirty=camera.propose_shots(a,{},30)
        self.assertEqual(len(thirty['source_frames']),72)
        self.assertLess(len(set(thirty['source_frames'])),72)
        hold=[9]*72
        bad=camera.propose_shots(a,dict(source_frames=hold))
        self.assertIn('turn',str(bad['issues']))
        repeat=list(range(9,81))
        repeat[64]=repeat[63]
        self.assertIn('hold',str(camera.propose_shots(a,dict(source_frames=repeat))['issues']))
