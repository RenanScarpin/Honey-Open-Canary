"""Offline candidate-validation and ambiguous-acknowledgement tests."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'opencanary'))
from map_jsonl import BuildError, build_candidate
from publish_snapshot import Control, PublishError, UncertainPublication, prepare_request, canonical, build_and_publish


class PublisherValidation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        source = ROOT / 'opencanary/contract/example-manifest.json'
        self.bundle = self.folder / 'candidate'; build_candidate(source, self.bundle)
        self.state = {'revision': 0, 'active_schema_sha256': 'a' * 64}

    def test_valid_bundle_rebuilds_without_modifying_any_input(self):
        before = {str(p.relative_to(self.bundle)): p.read_bytes() for p in self.bundle.rglob('*') if p.is_file()}
        payload = prepare_request(self.bundle, self.state)
        self.assertEqual(payload['expected_revision'], 0)
        self.assertEqual(len(payload['candidate_id']), 64)
        for name, data in before.items():self.assertEqual((self.bundle / name).read_bytes(), data)
        self.assertEqual(payload, prepare_request(self.bundle, self.state))

    def test_one_command_build_uses_server_baseline(self):
        from unittest.mock import Mock
        index = json.loads((self.bundle / 'integrity.json').read_text())
        state = self.state | {'revision': 1, 'integrity': index}
        control = Mock(); control.state.return_value = state
        output = self.folder / 'new-candidate'
        build_and_publish(self.bundle / 'manifest.json', output, control)
        self.assertTrue((output / 'snapshot.ttl').exists())
        self.assertEqual(control.publish.call_args.args[0]['expected_revision'], 1)
        next(iter(index['streams'].values()))['line_sha256'][0] = 'f' * 64
        with self.assertRaises(BuildError):
            build_and_publish(self.bundle / 'manifest.json', self.folder / 'conflict', control)
        self.assertFalse((self.folder / 'conflict').exists())

    def test_corrupt_snapshot_hash_is_rejected(self):
        (self.bundle / 'snapshot.ttl').write_text('corrupted')
        with self.assertRaises(PublishError):prepare_request(self.bundle, self.state)

    def test_changed_rdf_with_updated_hash_still_fails_raw_reconstruction(self):
        path = self.bundle / 'snapshot.ttl'
        path.write_bytes(path.read_bytes() + b'\n<urn:fake> <urn:p> <urn:o> .\n')
        report_path = self.bundle / 'report.json';report = json.loads(report_path.read_text())
        report['files']['snapshot.ttl'] = hashlib.sha256(path.read_bytes()).hexdigest()
        report_path.write_text(json.dumps(report))
        with self.assertRaises(PublishError):prepare_request(self.bundle, self.state)

    def test_index_and_report_tampering_are_rejected(self):
        index_path = self.bundle / 'integrity.json'; original = index_path.read_bytes()
        index = json.loads(original);next(iter(index['streams'].values()))['line_sha256'][0] = 'b' * 64
        index_path.write_text(json.dumps(index))
        with self.assertRaises(PublishError):prepare_request(self.bundle, self.state)
        index_path.write_bytes(original)
        path = self.bundle / 'report.json';report = json.loads(path.read_text());report['published_records'] += 1
        path.write_text(json.dumps(report))
        with self.assertRaises(PublishError):prepare_request(self.bundle, self.state)

    def test_input_paths_cannot_escape_bundle(self):
        path = self.bundle / 'manifest.json';manifest = json.loads(path.read_text())
        manifest['streams'][0]['path'] = '../outside.jsonl';path.write_text(json.dumps(manifest))
        with self.assertRaises(PublishError):prepare_request(self.bundle, self.state)

    def test_remote_baseline_is_authoritative_even_for_first_build_candidate(self):
        index = json.loads((self.bundle / 'integrity.json').read_text())
        next(iter(index['streams'].values()))['line_sha256'][0] = 'f' * 64
        state = self.state | {'revision': 1, 'integrity': index}
        with self.assertRaises(BuildError):prepare_request(self.bundle, state)

    def test_request_uses_staged_bytes_even_if_candidate_changes_later(self):
        original = (self.bundle / 'snapshot.ttl').read_text()
        real_build = build_candidate
        def edit_after_capture(*args):
            (self.bundle / 'snapshot.ttl').write_text('changed after validation began')
            return real_build(*args)
        with patch('publish_snapshot.build_candidate', side_effect=edit_after_capture):
            payload = prepare_request(self.bundle, self.state)
        self.assertEqual(payload['asserted_turtle'], original)

    def test_lost_ack_is_reconciled_without_a_second_publish(self):
        control = Control('http://127.0.0.1:1', 's' * 64)
        with patch.object(control, 'request', side_effect=[HTTPError('url',500,'lost',None,None), {'revision':1,'candidate_id':'abc'}]) as calls:
            result = control.publish({'candidate_id':'abc'})
        self.assertEqual(result['revision'], 1)
        self.assertEqual([call.args[0] for call in calls.call_args_list], ['/publish', '/state'])

    def test_old_state_does_not_prove_an_inflight_publish_failed(self):
        control = Control('http://127.0.0.1:1', 's' * 64)
        with patch.object(control, 'request', side_effect=[URLError('timeout'), {'revision':0}]):
            with self.assertRaises(UncertainPublication):control.publish({'candidate_id':'abc'})

    def test_explicit_conflict_is_not_retried(self):
        control = Control('http://127.0.0.1:1', 's' * 64)
        with patch.object(control, 'request', side_effect=HTTPError('url',409,'stale',None,None)) as calls:
            with self.assertRaises(PublishError):control.publish({'candidate_id':'abc'})
        self.assertEqual(calls.call_count, 1)


if __name__ == '__main__':unittest.main()
