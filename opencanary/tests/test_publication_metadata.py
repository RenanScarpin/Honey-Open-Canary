"""Offline checks for explicit installation facts and stable infrastructure identities."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from rdflib import BNode, Graph, Literal, RDF, URIRef
from rdflib.namespace import XSD

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'opencanary'))
from map_jsonl import binding, build_candidate
from publication_metadata import PROFILE, C, E, I, O, configured_publication, render_facts, validate_publication, validate_facts
from check_publication import check
from publish_snapshot import prepare_request
from identity import infrastructure_uuids


class PublicationMetadata(unittest.TestCase):
    def setUp(self):
        self.manifest_path = ROOT / 'opencanary/contract/example-publication-manifest.json'
        self.manifest = json.loads(self.manifest_path.read_text())
        self.config = binding(self.manifest)
        self.publication = self.manifest['publication']

    def test_versions_and_banner_match_pinned_configuration(self):
        self.assertEqual(self.publication, configured_publication())
        check(self.manifest_path)
        graph = render_facts(self.config, self.publication)
        software = set(graph.subjects(RDF.type, O.Software))
        actual = {(str(graph.value(s, C.name)), str(graph.value(graph.value(s, C.hasFacet), O.version))) for s in software}
        self.assertEqual(actual, {('OpenCanary', '0.9.10'), ('Apache Jena Fuseki', '6.3.0')})
        self.assertTrue(all(isinstance(graph.value(s, C.hasFacet), BNode) for s in software))
        environment = next(graph.subjects(RDF.type, I.PresentedEnvironment))
        self.assertIn(self.publication['ssh_banner'], str(graph.value(environment, C.description)))
        self.assertEqual(str(graph.value(environment, C.name)), 'Configured SSH service presentation')
        self.assertFalse(list(graph.subjects(C.name, Literal('OpenSSH', datatype=XSD.string))))

    def test_infrastructure_is_deployment_scoped_and_source_independent(self):
        before = render_facts(self.config, self.publication)
        config = self.config | {'source_namespace_uuid': '00000000-0000-4000-8000-000000000001'}
        after = render_facts(config, self.publication)
        self.assertEqual(set(before.subjects(RDF.type, O.Software)), set(after.subjects(RDF.type, O.Software)))
        self.assertEqual(set(before.subjects(RDF.type, I.PresentedEnvironment)), set(after.subjects(RDF.type, I.PresentedEnvironment)))
        self.assertNotEqual(set(before.subjects(RDF.type, E.SourceDataset)), set(after.subjects(RDF.type, E.SourceDataset)))
        ids = infrastructure_uuids(self.config['deployment_uuid'], PROFILE)
        self.assertEqual(set(ids), {'OPENCANARY_SOFTWARE_UUID', 'FUSEKI_SOFTWARE_UUID', 'PRESENTED_ENVIRONMENT_UUID'})
        legacy = infrastructure_uuids(self.config['deployment_uuid'])
        self.assertEqual(ids['PRESENTED_ENVIRONMENT_UUID'], legacy['PRESENTED_ENVIRONMENT_UUID'])
        self.assertNotIn(ids['OPENCANARY_SOFTWARE_UUID'], legacy.values())
        self.assertNotIn(ids['FUSEKI_SOFTWARE_UUID'], legacy.values())

    def test_opt_in_candidate_contains_dereferenceable_metadata_and_validates(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'candidate'
            report = build_candidate(self.manifest_path, folder)
            self.assertEqual(report['triples'], 85)
            check(folder / 'manifest.json', folder / 'snapshot.ttl')
            manifest = json.loads((folder / 'manifest.json').read_text())
            self.assertEqual(manifest['publication'], self.publication)
            payload = prepare_request(folder, {'revision': 0, 'active_schema_sha256': 'a'*64})
            graph = Graph().parse(data=payload['asserted_turtle'], format='turtle')
            base = 'https://' + self.config['publication_authority'] + '/data/'
            resources = {node for s, _, o in graph for node in [s, o] if isinstance(node, URIRef) and str(node).startswith(base)}
            self.assertEqual(len(resources), 18)
            for iri in resources:self.assertTrue(list(graph.triples((iri, None, None))), iri)
            original = Graph().parse(ROOT / 'opencanary/contract/example-expected.ttl')
            for kind in [E.SourceRecord, E.AuthenticationObservation, E.EventObservation, E.ClientAttributeObservation]:
                self.assertEqual(set(graph.subjects(RDF.type, kind)), set(original.subjects(RDF.type, kind)))

    def test_no_implicit_metadata_for_existing_event_only_contract(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'candidate'
            report = build_candidate(ROOT / 'opencanary/contract/example-manifest.json', folder)
            self.assertEqual(report['triples'], 68)
            self.assertNotIn('publication', json.loads((folder / 'manifest.json').read_text()))
            graph = Graph().parse(folder / 'snapshot.ttl')
            self.assertFalse(list(graph.subjects(RDF.type, O.Software)))

    def test_disagreeing_versions_banner_or_profile_are_rejected(self):
        for key, value in [('profile', 'cowrie-ontop'), ('fuseki_version', '0.0.0'),
                           ('opencanary_version', '0.0.0'), ('ssh_banner', 'SSH-2.0-other')]:
            changed = self.publication | {key: value}
            with self.subTest(field=key), self.assertRaises(ValueError):validate_publication(changed)
        with self.assertRaises(ValueError):validate_publication(None)
        with self.assertRaises(ValueError):validate_publication(self.publication | {'unexpected': 'value'})

    def test_checker_rejects_conflicting_software_persona_and_facets(self):
        for mutation in ['version', 'named-facet', 'persona', 'extra-software', 'extra-dataset']:
            graph = render_facts(self.config, self.publication)
            software = next(graph.subjects(RDF.type, O.Software));facet = graph.value(software, C.hasFacet)
            if mutation == 'version':
                graph.set((facet, O.version, Literal('wrong', datatype=XSD.string)))
            elif mutation == 'named-facet':
                graph.remove((software, C.hasFacet, facet));graph.add((software, C.hasFacet, URIRef('urn:bad-facet')))
            elif mutation == 'persona':
                environment = next(graph.subjects(RDF.type, I.PresentedEnvironment));graph.set((environment,C.name,Literal('db-prod-02')))
            elif mutation == 'extra-software':
                graph.add((URIRef('urn:legacy-cowrie'), RDF.type, O.Software))
            else:
                graph.add((URIRef('urn:other-dataset'), RDF.type, E.SourceDataset))
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):validate_facts(graph,self.config,self.publication)

    def test_legacy_configuration_and_identity_seeds_still_describe_baseline(self):
        graph = Graph().parse(ROOT / 'semantic/facts.ttl')
        self.assertEqual({str(value) for value in graph.objects(None, C.name) if str(value) != 'db-prod-02'}, {'Cowrie', 'PostgreSQL', 'Ontop'})
        with self.assertRaises(ValueError):infrastructure_uuids(self.config['deployment_uuid'], 'unknown')


if __name__ == '__main__':unittest.main()
