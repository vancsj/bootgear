import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from artefact_review_test_support import ArtefactProgressionTestCase
from gear_commands import HOST
from gear_commands import TASK as TASK_COMMAND


class ArtefactReviewTest(unittest.TestCase):
    def command(self, *args, cwd=None, mode="--json"):
        env = {k:v for k,v in os.environ.items() if k not in {'PI_SESSION_ID', 'BOOTGEAR_SESSION_ID', 'CLAUDE_CODE_SESSION_ID', 'CODEX_SESSION_ID', 'GEAR_CALLER_CWD', 'VIRTUAL_ENV'}}
        return subprocess.run([*TASK_COMMAND, 'artefact', *args, mode], text=True, capture_output=True, cwd=cwd, env=env, check=False)

    def test_settings_has_complete_public_schemas(self):
        result = self.command('settings')
        self.assertEqual(result.returncode, 0, result.stderr)
        value = json.loads(result.stdout)
        self.assertEqual(set(value['schemas']), {'inspect','criteria','assess','challenge','verify-facts','judge','coverage','report'})
        self.assertEqual(len(value['states']), 4)
        prose = self.command('settings', mode='--prose')
        self.assertEqual(prose.returncode, 0, prose.stderr)
        for name, row in value['effective']['rubric']['criteria'].items():
            self.assertIn(name, prose.stdout)
            self.assertIn(row['label'], prose.stdout)
        for row in value['angles']:
            self.assertIn(row['id'], prose.stdout)
        self.assertIn('sources', prose.stdout)

    def test_missing_prepare_blocks_record_and_does_not_write(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            source = folder/'record.json'
            source.write_text('{}')
            result = self.command('record', '--task-folder', temp, '--stage','inspect','--record-file',str(source))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('prepare', result.stderr)
            self.assertFalse((folder/'artefact-review').exists())


class ArtefactProgressionTest(ArtefactProgressionTestCase):
    def test_prerequisites_and_invalid_records_are_atomic(self):
        self.inspection['limits'] = {'unread': 'source'}
        result = self.record('inspect', self.inspection)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('limits', result.stderr)
        self.inspection['limits'] = []
        result=self.record('assess',self.assessment)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('inspect',result.stderr)
        self.accepted('inspect',self.inspection)
        before = sorted((self.folder/'artefact-review').rglob('*'))
        result=self.record('criteria',{'criteria':{},'unexpected':'bad'})
        self.assertNotEqual(result.returncode,0)
        self.assertIn('unexpected',result.stderr)
        self.assertEqual(before, sorted((self.folder/'artefact-review').rglob('*')))
        self.prepare_assessment()
        self.challenge['limits'] = 'No extra limit'
        result = self.record('challenge', self.challenge)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('limits', result.stderr)

    def test_missing_challenge_differs_from_explicit_empty_sweep(self):
        self.prepare_assessment()
        result = self.task('artefact', 'gate', '--task-folder', str(self.folder), '--stage', 'challenge')
        self.assertNotEqual(result.returncode, 0)
        missing = dict(self.challenge)
        del missing['missed_candidates']
        absent = json.loads(json.dumps(self.challenge))
        absent['positive_control'].update(item='An absent marker', result='An absent marker')
        for case, record, message in (
            ('missing-sweep', missing, 'missed_candidates'),
            ('absent-control', absent, 'actual input'),
        ):
            with self.subTest(case=case):
                result = self.record('challenge', record)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
        self.accepted('challenge', self.challenge)

    def test_applicability_and_memory_only_certainty_are_refused(self):
        self.accepted('inspect', self.inspection)
        self.accepted('criteria', self.applicability)
        key = next(iter(self.criteria))
        records = []
        for case, state, evidence, message in (
            ('inapplicable', 'Not applicable', None, 'applicability'),
            ('missing-evidence', None, [], 'typed evidence'),
            ('null-evidence', 'Cannot judge', None, 'evidence'),
            ('memory-only', None, 'memory', 'memory-only'),
        ):
            bad = json.loads(json.dumps(self.assessment))
            if state is not None:
                bad['criteria'][key]['state'] = state
            if case == 'memory-only':
                for row in bad['criteria'].values():
                    row['evidence'][0]['kind'] = evidence
            elif case != 'inapplicable':
                bad['criteria'][key]['evidence'] = evidence
            records.append((case, bad, message))
        critical = self.defect()
        critical.update(severity='Critical', reader_outcome='action', impact_evidence=[dict(self.evidence)])
        for case, candidate, message in (
            ('critical-outcome', critical, 'inspected reader outcome'),
            ('unsupported-external-fact', self.defect('external-fact'), 'declared claim type'),
        ):
            bad = json.loads(json.dumps(self.assessment))
            bad['candidates'] = [candidate]
            records.append((case, bad, message))
        for case, bad, message in records:
            with self.subTest(case=case):
                result = self.record('assess', bad)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
        critical['reader_outcome_ref'] = 'inspect.reader_task'
        self.assessment['candidates'] = [critical]
        self.accepted('assess', self.assessment)
        self.assessment['candidates'] = []
        self.assessment['criteria'][key] = {
            'state': 'Cannot judge', 'reason': 'The source cannot be inspected.', 'evidence': []}
        self.accepted('assess', self.assessment)
        self.assessment['criteria'][key]['evidence'] = [
            {'kind': 'memory', 'claim_type': 'quality-judgement',
             'locator': 'Unverified general knowledge', 'observation': 'The source remains unverified.'}]
        self.accepted('assess', self.assessment)

    def test_changed_input_requires_explicit_refresh_and_preserves_history(self):
        self.prepare_assessment()
        self.input.write_text('Changed input with Present control.\n')
        result=self.task('artefact','gate','--task-folder',str(self.folder),'--stage','assess')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('inputs changed',result.stderr)
        result=self.task('artefact','prepare','review','--dir',str(self.sessions))
        self.assertNotEqual(result.returncode,0)
        result=self.task('artefact','prepare','review','--dir',str(self.sessions),'--refresh','--reason','Updated supplied input.')
        self.assertEqual(result.returncode,0,result.stderr)
        root=self.folder/'artefact-review'
        self.assertTrue((root/'revision-0001/assess.0001.json').exists())
        self.assertFalse((root/'revision-0002/assess.json').exists())

    def test_current_prerequisite_digests_invalidate_old_challenge(self):
        self.prepare_assessment()
        self.accepted('challenge',self.challenge)
        self.assessment['context'].append('Another supplied note.')
        self.accepted('assess',self.assessment)
        result=self.task('artefact','gate','--task-folder',str(self.folder),'--stage','challenge')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('stale prerequisites',result.stderr)

    def test_snapshot_freezes_configuration_and_requires_explicit_refresh(self):
        project=self.root/'.bootgear/config'
        project.mkdir(parents=True)
        (project/'artefact-review.yaml').write_text('rubric:\n  criteria:\n    purpose-audience:\n      label: Updated audience anchor\n')
        result=self.task('artefact','prepare','review','--dir',str(self.sessions))
        self.assertNotEqual(result.returncode,0)
        self.assertIn('binding changed',result.stderr)
        result=self.task('artefact','settings','--task-folder',str(self.folder))
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout)['effective_digest'],self.binding['configuration']['effective_digest'])
        self.assertEqual(json.loads(result.stdout)['revision'],'revision-0001')
        self.accepted('inspect',self.inspection)
        result=self.task('artefact','gate','--task-folder',str(self.folder),'--stage','inspect')
        self.assertEqual(result.returncode,0,result.stderr)
        result=self.task('artefact','prepare','review','--dir',str(self.sessions),'--refresh','--reason','Use the updated audience anchor.')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertNotEqual(json.loads(result.stdout)['binding']['configuration']['effective_digest'],self.binding['configuration']['effective_digest'])
        self.assertEqual(json.loads(result.stdout)['revision'],'revision-0002')

    def test_prepare_reads_the_run_id_from_the_environment_chain(self):
        names = ('PI_SESSION_ID',) if HOST == 'pi' else ('CLAUDE_CODE_SESSION_ID', 'CODEX_SESSION_ID')
        for name in names:
            for case, positional in (('omitted', ()), ('blank', ('',))):
                with self.subTest(variable=name, case=case):
                    env = {**self.env, name: 'review'}
                    result = subprocess.run([*TASK_COMMAND, 'artefact', 'prepare', *positional,
                                             '--dir', str(self.sessions), '--json'], text=True,
                                            capture_output=True, cwd=self.root, env=env, check=False)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)['revision'], 'revision-0001')

    def test_override_and_disabled_reasons(self):
        project=self.root/'.bootgear/config'
        project.mkdir(parents=True)
        path=project/'artefact-review.yaml'
        path.write_text('rubric:\n  criteria:\n    purpose-audience:\n      enabled: false\n')
        result=self.task('artefact','settings')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('reason',result.stderr)
        path.write_text('rubric:\n  criteria:\n    purpose-audience:\n      enabled: false\n      reason: Explicitly excluded by task.\nfind_angles:\n  custom-angle:\n    tell: Find a source contradiction.\n    asks: Check the supplied source.\n')
        result=self.task('artefact','settings')
        self.assertEqual(result.returncode,0,result.stderr)
        value=json.loads(result.stdout)
        self.assertFalse(value['effective']['rubric']['criteria']['purpose-audience']['enabled'])
        self.assertTrue(any(x['id']=='custom-angle' and x['lens']=='artefact' and x['tag']=='find' for x in value['angles']))
