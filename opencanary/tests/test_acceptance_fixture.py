"""Offline specification checks for the broader synthetic acceptance fixture."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from rdflib import Graph, Literal, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import XSD

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'opencanary'))
from map_jsonl import build_candidate, E, C, O

FIXTURE = ROOT/'opencanary/fixtures'


class AcceptanceFixture(unittest.TestCase):
    def test_occurrences_optional_fields_and_source_overlap(self):
        manifest = json.loads((FIXTURE/'manifest.json').read_text())
        raw = (FIXTURE/'events.jsonl').read_bytes().splitlines(keepends=True)
        self.assertEqual(raw[2], raw[3])
        self.assertEqual(len(raw), 10)
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp)/'first'
            report = build_candidate(FIXTURE/'manifest.json', output)
            self.assertEqual((report['published_records'],report['unpublished_records']), (9,1))
            graph = Graph().parse(output/'snapshot.ttl')
            records = set(graph.subjects(RDF.type,E.SourceRecord))
            auth = set(graph.subjects(RDF.type,E.AuthenticationObservation))
            self.assertEqual(len(records),9)
            self.assertEqual(len(auth),6)
            self.assertEqual(len(set(graph.subjects(RDF.type,E.ClientAttributeObservation))),2)
            prefix = 'https://'+manifest['publication_authority']+'/data/'
            local = {n for s,_,o in graph for n in (s,o) if isinstance(n,URIRef) and str(n).startswith(prefix)}
            self.assertEqual(len(local),34)
            self.assertEqual(len(graph),165)
            for iri in local:self.assertTrue(list(graph.triples((iri,None,None))))
            stream = manifest['streams'][0]['stream_uuid']
            def observation(line):
                record = graph.value(predicate=E.recordLocator,object=Literal(f'jsonl-v1:stream:{stream}:line:{line}',datatype=XSD.string))
                return graph.value(predicate=E.supportedByRecord,object=record)
            self.assertNotEqual(observation(2),observation(3))
            for line in [2,3]:
                self.assertEqual(str(graph.value(observation(line),E.presentedPassword)),'synthetic-password')
            self.assertIsNone(graph.value(observation(5),E.presentedUsername))
            self.assertEqual(graph.value(observation(5),E.presentedPassword),Literal('',datatype=XSD.string))
            for predicate in [E.presentedUsername,E.presentedPassword,E.observedAtTime,E.networkConnection]:
                self.assertIsNone(graph.value(observation(6),predicate))
            self.assertEqual(graph.value(observation(7),E.presentedUsername),Literal('',datatype=XSD.string))
            self.assertIsNone(graph.value(observation(7),E.presentedPassword))
            self.assertEqual(graph.value(observation(8),E.clientBanner),Literal('',datatype=XSD.string))
            self.assertEqual(len(set(graph.subjects(RDF.type,O.IPv4Address))),2)
            self.assertEqual(len(set(graph.subjects(RDF.type,O.IPv6Address))),2)
            self.assertEqual(len(set(graph.subjects(RDF.type,O.NetworkConnection))),7)
            for p in [E.authenticationOutcome,E.inSession,E.commandText]:self.assertFalse(list(graph.triples((None,p,None))))
            pairs={(str(graph.value(s,E.presentedUsername)),str(graph.value(s,E.presentedPassword))) for s in auth
                   if graph.value(s,E.presentedUsername) is not None and graph.value(s,E.presentedPassword) is not None}
            reference=json.loads((FIXTURE/'cowrie-reference.json').read_text())
            cowrie={(r['username'],r['password']) for r in reference['authentications'] if r['username'] is not None and r['password'] is not None}
            self.assertEqual(pairs & cowrie,{tuple(p) for p in reference['expected_shared_pairs']})
            self.assertEqual(cowrie-pairs,{tuple(p) for p in reference['expected_cowrie_only_complete_pairs']})
            self.assertIn(('canary-only','demo-only-ç + & "'),pairs-cowrie)
            second=Path(temp)/'rebuilt'
            build_candidate(FIXTURE/'manifest.json',second,output/'integrity.json')
            self.assertTrue(isomorphic(graph,Graph().parse(second/'snapshot.ttl')))
