"""Offline acceptance tests for native JSONL projection and candidate integrity."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from rdflib import BNode, Graph, Literal, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import XSD

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'opencanary'))
from map_jsonl import BuildError, build_candidate, E, C, O, uuid_v8

CONTRACT = ROOT / 'opencanary/contract'


class Mapper(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.manifest = json.loads((CONTRACT / 'example-manifest.json').read_text())
        self.events = [json.loads(line) for line in (CONTRACT / 'example-events.jsonl').read_text().splitlines()]
        self.path = self.folder / 'manifest.json'
        self.raw = self.folder / 'events.jsonl'
        self.manifest['streams'][0]['path'] = self.raw.name
        self.write_manifest()
        self.write_events(self.events)

    def write_manifest(self):
        self.path.write_text(json.dumps(self.manifest))

    def write_events(self, events):
        self.raw.write_bytes(b''.join(json.dumps(event, ensure_ascii=True).encode() + b'\n' for event in events))

    def build(self, name='candidate', previous=None):
        report = build_candidate(self.path, self.folder / name, previous)
        return report, Graph().parse(self.folder / name / 'snapshot.ttl', format='turtle')

    def index(self, name='candidate'):
        return self.folder / name / 'integrity.json'

    def assert_fails(self, previous=None):
        with self.assertRaises(BuildError):
            self.build('failed', previous)
        self.assertFalse((self.folder / 'failed').exists())
        self.assertFalse(list(self.folder.glob('.failed-*')))

    def test_golden_graph_and_all_identity_vectors(self):
        report, graph = self.build()
        for node in graph.all_nodes():
            if isinstance(node, URIRef):
                self.assertFalse(str(node).startswith("https://example.org/honeypot"), node)
        self.assertTrue(isomorphic(graph, Graph().parse(CONTRACT / 'example-expected.ttl')))
        vectors = json.loads((CONTRACT / 'identity-vectors.json').read_text())
        local = {node for s, _, o in graph for node in (s, o) if isinstance(node, URIRef)
                 and str(node).startswith(vectors['deployment'])}
        self.assertEqual(local, {URIRef(x['iri']) for x in vectors['vectors']} | {URIRef(vectors['deployment'])})
        self.assertEqual(report['triples'], 68)
        self.assertEqual(report['published_records'], 3)
        self.assertEqual(report['diagnostics'], [])
        self.assertFalse(report['published'])

    def test_replay_and_relocated_source_preserve_identity(self):
        _, before = self.build()
        renamed = self.folder / 'renamed.jsonl'
        self.raw.rename(renamed)
        self.manifest['streams'][0]['path'] = renamed.name
        self.write_manifest()
        _, after = self.build('replay', self.index())
        self.assertTrue(isomorphic(before, after))
        # The bundled manifest can rebuild the exact archived input independently.
        build_candidate(self.folder / 'candidate/manifest.json', self.folder / 'archived-replay', self.index())
        self.assertTrue(isomorphic(before, Graph().parse(self.folder / 'archived-replay/snapshot.ttl')))

    def test_equal_records_at_different_lines_are_distinct(self):
        self.write_events([self.events[2], self.events[2]])
        _, graph = self.build()
        self.assertEqual(len(set(graph.subjects(RDF.type, E.AuthenticationObservation))), 2)
        self.assertEqual(len(set(graph.subjects(RDF.type, E.SourceRecord))), 2)
        self.assertEqual(len(set(graph.objects(None, E.networkConnection))), 2)

    def test_unpublished_records_keep_physical_coordinates(self):
        event = deepcopy(self.events[2])
        self.write_events([{'node_id': 'contract-ssh', 'logtype': 1000, 'logdata': 'boot'}, [], event])
        report, graph = self.build()
        self.assertEqual(report['complete_lines'], 3)
        self.assertEqual(report['unpublished_records'], 2)
        locator = next(graph.objects(None, E.recordLocator))
        self.assertTrue(str(locator).endswith(':line:2'))
        stream = self.manifest['streams'][0]['stream_uuid']
        name = f'record:opencanary-jsonl-v1:stream:{stream}:line:2'
        self.assertIn('/records/' + uuid_v8(self.manifest['source_namespace_uuid'], name),
                      str(next(graph.subjects(RDF.type, E.SourceRecord))))

    def test_append_preserves_previously_minted_instances(self):
        _, before = self.build()
        old_index = self.index().read_bytes()
        with self.raw.open('ab') as stream:
            stream.write(json.dumps(self.events[2]).encode() + b'\n')
        report, after = self.build('appended', self.index())
        self.assertEqual(report['published_records'], 4)
        old_named = {x for x in before.subjects() if isinstance(x, URIRef)}
        self.assertTrue(old_named <= set(after.subjects()))
        self.assertEqual(self.index().read_bytes(), old_index)

    def test_conflicting_accepted_bytes_fail_without_changing_prior_bundle(self):
        self.build()
        saved = {p.name: p.read_bytes() for p in (self.folder / 'candidate').iterdir() if p.is_file()}
        original = self.raw.read_bytes()
        cases = [original[:-1], original.split(b'\n', 1)[1], original.replace(b'root', b'ROOT'),
                 b'\n'.join(reversed(original.splitlines())) + b'\n', original.replace(b'\n', b'\r\n')]
        for raw in cases:
            with self.subTest(raw_hash=hashlib.sha256(raw).hexdigest()):
                self.raw.write_bytes(raw)
                self.assert_fails(self.index())
        for name, data in saved.items():
            self.assertEqual((self.folder / 'candidate' / name).read_bytes(), data)

    def test_missing_stream_and_changed_binding_fail(self):
        self.build()
        original = deepcopy(self.manifest)
        for key in ['deployment_uuid', 'source_namespace_uuid', 'publication_authority']:
            self.manifest = deepcopy(original)
            self.manifest[key] = 'other.test' if key == 'publication_authority' else '00000000-0000-4000-8000-000000000001'
            self.write_manifest()
            self.assert_fails(self.index())
        self.manifest = deepcopy(original)
        self.manifest['streams'][0]['stream_uuid'] = '00000000-0000-4000-8000-000000000001'
        self.write_manifest()
        self.assert_fails(self.index())

    def test_partial_tail_is_archived_but_not_accepted_as_a_record(self):
        first = json.dumps(self.events[0]).encode() + b'\n'
        self.raw.write_bytes(first + b'{"pending":')
        report, _ = self.build()
        self.assertEqual(report['published_records'], 1)
        self.assertEqual(report['incomplete_streams'], 1)
        self.assertEqual(report['incomplete_bytes'], len(b'{"pending":'))
        index = json.loads(self.index().read_text())
        self.assertEqual(len(next(iter(index['streams'].values()))['line_sha256']), 1)
        self.raw.write_bytes(first + json.dumps(self.events[2]).encode() + b'\n')
        report, _ = self.build('completed', self.index())
        self.assertEqual(report['published_records'], 2)
        self.assertEqual(report['incomplete_streams'], 0)
        archive = next((self.folder / 'candidate/inputs').iterdir())
        self.assertEqual(archive.read_bytes(), first + b'{"pending":')

    def test_crlf_bytes_are_preserved_and_replayable(self):
        self.raw.write_bytes(self.raw.read_bytes().replace(b'\n', b'\r\n'))
        original = self.raw.read_bytes()
        self.build()
        self.build('replay', self.index())
        self.assertEqual(next((self.folder / 'candidate/inputs').iterdir()).read_bytes(), original)

    def test_empty_stream_and_incomplete_first_record_are_valid_candidates(self):
        self.raw.write_bytes(b'')
        report, graph = self.build()
        self.assertEqual(report['complete_lines'], 0)
        self.assertEqual(len(graph), 4)
        self.raw.write_bytes(b'{"node_id":')
        report, graph = self.build('partial', self.index())
        self.assertEqual(report['incomplete_streams'], 1)
        self.assertEqual(report['published_records'], 0)
        self.assertEqual(len(graph), 4)

    def test_malformed_baseline_and_changed_node_binding_are_rejected(self):
        self.build()
        original = self.index().read_bytes()
        for mutation in ['bad-version', 'bad-hash']:
            index = json.loads(original)
            if mutation == 'bad-version':
                index['index_version'] = True
            else:
                next(iter(index['streams'].values()))['line_sha256'][0] = 'invalid'
            bad = self.folder / 'bad-index.json'; bad.write_text(json.dumps(index))
            self.assert_fails(bad)
        self.manifest['streams'][0]['expected_node_id'] = 'changed-node'
        self.write_manifest()
        self.assert_fails(self.index())
        self.assertEqual(self.index().read_bytes(), original)

    def test_missing_null_empty_and_wrong_type_credentials(self):
        events = []
        for payload in [{}, {'USERNAME': None, 'PASSWORD': None}, {'USERNAME': '', 'PASSWORD': ''},
                        {'USERNAME': 17, 'PASSWORD': False}]:
            event = deepcopy(self.events[2]); event['logdata'] = payload; events.append(event)
        self.write_events(events)
        report, graph = self.build()
        self.assertEqual(report['published_records'], 4)
        self.assertEqual(list(graph.objects(None, E.presentedUsername)), [Literal('', datatype=XSD.string)])
        self.assertEqual(list(graph.objects(None, E.presentedPassword)), [Literal('', datatype=XSD.string)])
        self.assertEqual(sum(d['code'] == 'wrong_field_type' for d in report['diagnostics']), 2)

    def test_banner_is_only_published_for_client_event(self):
        self.events[1]['logdata']['REMOTEVERSION'] = ''
        self.write_events(self.events)
        _, graph = self.build()
        self.assertEqual(list(graph.objects(None, E.clientBanner)), [Literal('', datatype=XSD.string)])
        auth = next(graph.subjects(RDF.type, E.AuthenticationObservation))
        self.assertFalse(list(graph.objects(auth, E.clientBanner)))
        self.assertFalse(list(graph.objects(auth, E.authenticationOutcome)))
        self.assertFalse(list(graph.objects(None, E.inSession)))

    def test_invalid_timestamps_never_fall_back_to_local_time(self):
        events = []
        for value in [None, '', 7, '2026-02-30 00:00:00.000000', '2026-01-01 00:00:00.1', '2026-01-01T00:00:00Z']:
            event = deepcopy(self.events[2]); event['utc_time'] = value; events.append(event)
        self.write_events(events)
        report, graph = self.build()
        self.assertFalse(list(graph.objects(None, E.observedAtTime)))
        self.assertEqual(sum(d['code'] == 'unavailable_utc_time' for d in report['diagnostics']), 6)

    def test_network_components_are_independent_and_booleans_are_not_ports(self):
        event = deepcopy(self.events[2])
        event.update(src_host='not-an-ip', dst_host='', src_port=True, dst_port=2222)
        self.write_events([event])
        _, graph = self.build()
        connection = next(graph.objects(None, E.networkConnection))
        facet = graph.value(connection, C.hasFacet)
        self.assertEqual(graph.value(facet, O.destinationPort), Literal(2222, datatype=XSD.integer))
        self.assertFalse(list(graph.objects(facet, O.sourcePort)))
        self.assertFalse(list(graph.objects(facet, O.src)))
        self.assertFalse(list(graph.objects(facet, O.dst)))
        event['dst_port'] = -1
        self.write_events([event])
        _, graph = self.build('no-context')
        self.assertFalse(list(graph.objects(None, E.networkConnection)))

    def test_invalid_network_forms_are_omitted(self):
        events = []
        for host, port in [('192.0.2.1/24', 0), ('fe80::1%eth0', -1), (' 192.0.2.1', '22'),
                           ('192.0.2.1 ', 65536), (False, 22.0), (None, None)]:
            event = deepcopy(self.events[2]); event.update(src_host=host, dst_host=host, src_port=port, dst_port=port); events.append(event)
        self.write_events(events)
        _, graph = self.build()
        self.assertFalse(list(graph.objects(None, E.networkConnection)))

    def test_ipv6_lexical_forms_remain_distinct_and_shared_literals_share_facets(self):
        event = deepcopy(self.events[2]); event['src_host'] = '2001:DB8::20'
        self.write_events([self.events[2], event, event])
        _, graph = self.build()
        values = set(graph.objects(None, O.addressValue))
        self.assertIn(Literal('2001:DB8::20', datatype=XSD.string), values)
        self.assertIn(Literal('2001:db8::20', datatype=XSD.string), values)
        self.assertEqual(len(list(graph.subjects(O.addressValue, Literal('2001:DB8::20', datatype=XSD.string)))), 1)

    def test_strict_json_failures_do_not_emit_a_candidate_or_leak_raw_text(self):
        cases = [b'\xff\n', b'\n', b'{"node_id":"contract-ssh", "logtype":4002, "logtype":4001}\n',
                 b'{"node_id":"contract-ssh", "logdata":{"PASSWORD":1,"PASSWORD":2}}\n',
                 b'{"node_id":"contract-ssh", "value":NaN}\n', b'{"node_id":"contract-ssh", "value":1e999}\n',
                 b'{"node_id":"contract-ssh", "value":"\\ud800"}\n',
                 b'{"node_id":"other", "logtype":4002,"logdata":{}}\n']
        for raw in cases:
            with self.subTest(raw_hash=hashlib.sha256(raw).hexdigest()):
                self.raw.write_bytes(raw)
                self.assert_fails()
                self.assertEqual(self.raw.read_bytes(), raw)

    def test_noninteger_event_types_and_wrong_payload_shapes_are_unpublished(self):
        events = []
        for value in ['4002', 4002.0, True, None, 9999]:
            event = deepcopy(self.events[2]); event['logtype'] = value; events.append(event)
        event = deepcopy(self.events[2]); event['logdata'] = None; events.append(event)
        self.write_events(events)
        report, graph = self.build()
        self.assertEqual(report['unpublished_records'], 6)
        self.assertEqual(report['published_records'], 0)
        self.assertEqual(len(graph), 4)

    def test_escaped_text_round_trips_without_normalizing_values(self):
        value = '  päss"\\\t\n\r  '
        event = deepcopy(self.events[2]); event['logdata']['PASSWORD'] = value
        self.write_events([event])
        _, graph = self.build()
        self.assertEqual(next(graph.objects(None, E.presentedPassword)), Literal(value, datatype=XSD.string))
        event['logdata']['PASSWORD'] = 'secret\x00never-strip'
        self.write_events([event])
        self.assert_fails()

    def test_manifest_validation_and_conflicting_stream_registration(self):
        original = deepcopy(self.manifest)
        for key, value in [('contract_version', True), ('deployment_uuid', 'bad'),
                           ('publication_authority', 'https://wrong.test'), ('publication_authority', 'good.test:0'),
                           ('synthetic', 'false')]:
            self.manifest = deepcopy(original); self.manifest[key] = value; self.write_manifest(); self.assert_fails()
        self.manifest = deepcopy(original)
        self.manifest['streams'].append(deepcopy(self.manifest['streams'][0]))
        self.write_manifest(); self.assert_fails()
        self.manifest['streams'][1]['stream_uuid'] = '00000000-0000-4000-8000-000000000001'
        self.write_manifest(); self.assert_fails()

    def test_multiple_streams_have_separate_record_identities(self):
        second = self.folder / 'other.jsonl'; second.write_bytes(self.raw.read_bytes())
        self.manifest['streams'].append({'stream_uuid': '00000000-0000-4000-8000-000000000001',
                                         'expected_node_id': 'contract-ssh', 'path': second.name})
        self.write_manifest()
        report, graph = self.build()
        self.assertEqual(report['published_records'], 6)
        self.assertEqual(len(set(graph.subjects(RDF.type, E.SourceRecord))), 6)

    def test_serialization_failure_and_existing_outputs_are_safe(self):
        self.build()
        saved = (self.folder / 'candidate/snapshot.ttl').read_bytes()
        with self.assertRaises(BuildError):
            self.build()
        self.assertEqual((self.folder / 'candidate/snapshot.ttl').read_bytes(), saved)
        with patch('map_jsonl.Graph.serialize', side_effect=ValueError('serializer failure')):
            self.assert_fails()
        self.assertEqual((self.folder / 'candidate/snapshot.ttl').read_bytes(), saved)

    def test_private_bundle_integrity_hashes_and_cli_reports(self):
        env = os.environ.copy()
        command = [sys.executable, str(ROOT / 'opencanary/map_jsonl.py'), '--manifest', str(self.path), '--output', str(self.folder / 'candidate')]
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('synthetic-password', result.stdout + result.stderr)
        report = json.loads((self.folder / 'candidate/report.json').read_text())
        for name, expected in report['files'].items():
            path = self.folder / 'candidate' / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.folder / 'candidate').stat().st_mode), 0o700)
        before_index = self.index().read_bytes()
        self.raw.write_bytes(b'{"PASSWORD":"do-not-log-me",broken}\n')
        result = subprocess.run(command[:-1] + [str(self.folder / 'failed')], env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('do-not-log-me', result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stderr)['status'], 'failed')
        self.assertFalse((self.folder / 'failed').exists())
        self.assertEqual(self.index().read_bytes(), before_index)


if __name__ == '__main__':
    unittest.main()
