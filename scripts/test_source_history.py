import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import h3edit as edit
import h3stats as stats
from h3sources import resolve_sources, export_report, bind_registry


class TestSourceHistory(unittest.TestCase):
    def setUp(self):
        self.root_object = tempfile.TemporaryDirectory()
        self.addCleanup(self.root_object.cleanup)
        self.root = Path(self.root_object.name)
        self.tasks, self.rows = [], []
        for i in range(2):
            name = f'v{i}.mp4'
            (self.root/name).write_bytes(bytes([i]))
            digest = edit.sha(self.root/name)
            self.tasks.append(dict(project_id='P', sequence_id=f'Q{i}', shot_id='S1', take_id='T1',
                                   attempt_id='V1', batch_id=f'B{i}', stage='all', status='success',
                                   frames=5, fps=24, source_sha256=digest, gpu_seconds=3))
            for frame in [0, 1, 1]:
                self.rows.append(dict(frame=len(self.rows), shot='S1', take='T1', source=name,
                                      source_sha256=digest, source_frame=frame, source_fps=24,
                                      crop=[0, 0, 16, 16], scale=[16, 16], layers=[], order=edit.ORDER))
        self.cuts = dict(schema_version=1, project_id='P', sequence_id='Q1', fps=24, width=16, height=16,
                         start=0, edit_id='edit', frames=self.rows)
        self.current = dict(tasks=[self.tasks[1]])
        self.archive = dict(catalogs=[dict(project_id='P', sequence_id='Q0', tasks=[self.tasks[0]])])

    def resolve(self):
        return resolve_sources(self.cuts, self.current, self.archive, self.root)

    def test_repeated_frames_and_same_named_take_across_rounds(self):
        result = self.resolve()
        self.assertEqual((result['archive'], result['current'], result['unknown']), (3, 3, 0))
        self.assertEqual(result['cuts'], [3])
        self.assertEqual(result['usage']['selected'], 2)
        self.assertEqual(result['archive_new_charges'], 0)
        self.assertEqual(result['usage']['generated'], 5)
        self.assertEqual(len(stats.history(self.cuts, self.archive, self.current)['tasks']), 2)
        output = self.root/'test'
        export_report(result, output)
        self.assertTrue((output/'lineage.csv').is_file())
        r = stats.summarize(self.current, self.cuts, archive=self.archive, root=self.root)
        self.assertEqual(r['usage']['unmapped'], [])
        self.assertEqual(r['usage']['known_reused_seconds'], 2/24)
        self.assertEqual(r['timing']['gpu_seconds']['known_sum'], 3)
        self.assertEqual(r['tasks'][0]['selected_frames'], [0, 1])
        self.assertIsNone(r['usage']['rate'])
        self.assertIn('3 帧', stats.page(r))

    def test_ambiguous_and_explicit(self):
        self.archive['catalogs'][0]['tasks'].append(dict(self.tasks[0], attempt_id='V2', batch_id='B9'))
        self.assertEqual(self.resolve()['unknown'], 3)
        self.archive['bindings'] = {'v0.mp4': 'P/Q0/S1/T1/V1/B0'}
        self.assertEqual(self.resolve()['unknown'], 0)
        self.archive['revoked'] = ['P/Q0/S1/T1/V1/B0']
        self.assertEqual(self.resolve()['affected'], [{'start': 0, 'stop': 3, 'seams': [3]}])

    def test_cross_project(self):
        self.archive['catalogs'][0]['project_id'] = self.tasks[0]['project_id'] = 'X'
        with self.assertRaisesRegex(ValueError, 'permission'):
            self.resolve()
        self.archive['catalogs'][0]['permit'] = dict(target='P', actor='reviewer', evidence='grant-01')
        self.assertTrue(self.resolve()['complete'])

    def test_missing_changed_media_and_bad_bounds(self):
        p = self.root/'v0.mp4'
        p.rename(self.root/'moved')
        self.assertEqual(self.resolve()['unknown'], 3)
        (self.root/'moved').rename(p)
        self.assertEqual(self.resolve()['unknown'], 0)
        p.write_bytes(b'changed')
        self.assertIn('digest', self.resolve()['issues'][0]['reason'])
        self.rows[4]['source_frame'] = 5
        self.assertEqual(self.resolve()['unknown'], 4)
        self.rows[3]['source_fps'] = 30
        self.assertEqual(self.resolve()['unknown'], 5)
        self.rows[3]['source_sha256'] = ''
        with self.assertRaises(ValueError):
            self.resolve()

    @patch('h3edit.probe', return_value=(16, 16, 24, 5))
    def test_formal_export_rechecks_registry_and_layers(self, _):
        overlay = self.root/'layer.png'
        overlay.write_bytes(b'overlay')
        self.rows[0]['layers'] = [dict(source=overlay.name, source_sha256=edit.sha(overlay))]
        reg = self.root/'registry.json'
        edit.save(reg, dict(current=self.current, archive=self.archive))
        linked = bind_registry(self.cuts, self.root, 'registry.json')
        edit.check_sources(linked, self.root)
        linked['frames'][4]['take'] = 'Unrelated'
        with self.assertRaisesRegex(ValueError, 'lineage'):
            edit.check_sources(linked, self.root)
        with self.assertRaisesRegex(ValueError, 'selections|lineage'):
            stats.summarize(dict(self.current, delivery_confirmed=True), linked, archive=self.archive)
        reg.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'registry'):
            edit.check_sources(linked, self.root)
        overlay.write_bytes(b'changed')
        self.assertEqual(self.resolve()['unknown'], 1)
        self.assertNotIn('source_registry', self.cuts)

    def test_digest_and_catalog_must_be_explicit(self):
        self.tasks[0].pop('source_sha256')
        with self.assertRaises(ValueError):
            self.resolve()
        with self.assertRaises(ValueError):
            resolve_sources(self.cuts, self.current, dict(catalogs=[self.current]))
