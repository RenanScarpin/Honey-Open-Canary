"""Offline checks for the specified RDF examples; these do not implement the mapper."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import unittest

from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import XSD

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "opencanary/contract"
sys.path.insert(0, str(ROOT / "semantic"))
from identity import uuid_v8

E = Namespace("https://example.org/honeypot/evidence/")
I = Namespace("https://example.org/honeypot/infrastructure/")
C = Namespace("https://ontology.unifiedcyberontology.org/uco/core/")
O = Namespace("https://ontology.unifiedcyberontology.org/uco/observable/")


class RDFContractExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads((CONTRACT / "example-manifest.json").read_text())
        cls.stream = cls.manifest["streams"][0]
        cls.events = [json.loads(line) for line in (CONTRACT / cls.stream["path"]).read_text().splitlines()]
        cls.vectors = json.loads((CONTRACT / "identity-vectors.json").read_text())
        cls.ids = {item["key"]: URIRef(item["iri"]) for item in cls.vectors["vectors"]}
        cls.graph = Graph().parse(CONTRACT / "example-expected.ttl", format="turtle")
        cls.base = URIRef(cls.vectors["deployment"])

    def test_uuid_vectors_and_all_local_references(self):
        self.assertTrue(self.manifest["synthetic"])
        self.assertEqual(self.vectors["namespace"], self.manifest["source_namespace_uuid"])
        self.assertEqual(str(self.base), "https://" + self.manifest["publication_authority"]
                         + "/data/deployments/" + self.manifest["deployment_uuid"])
        for item in self.vectors["vectors"]:
            with self.subTest(name=item["name"]):
                self.assertEqual(uuid_v8(self.vectors["namespace"], item["name"]), item["uuid"])
                self.assertEqual(item["iri"], f'{self.base}/{item["kind"]}/{item["uuid"]}')
        local = {node for s, _, o in self.graph for node in (s, o)
                 if isinstance(node, URIRef) and str(node).startswith("https://" + self.manifest["publication_authority"] + "/data/")}
        self.assertEqual(local, set(self.ids.values()) | {self.base})
        self.assertEqual(len(local), 15)
        for iri in local:
            self.assertTrue(list(self.graph.triples((iri, None, None))), iri)

    def test_source_coordinates_classes_values_and_times(self):
        classes = [E.EventObservation, E.ClientAttributeObservation, E.AuthenticationObservation]
        rules = ["ssh-connection", "ssh-client-version", "ssh-password-attempt"]
        for line, (event, expected_class, rule) in enumerate(zip(self.events, classes, rules, strict=True)):
            record = self.ids[f"record-{line}"]
            observation = self.ids[f"observation-{line}"]
            self.assertEqual(event["node_id"], self.stream["expected_node_id"])
            self.assertIn((record, RDF.type, E.SourceRecord), self.graph)
            self.assertEqual(self.graph.value(record, E.inSourceDataset), self.ids["dataset"])
            self.assertEqual(self.graph.value(record, E.recordLocator),
                             Literal(f'jsonl-v1:stream:{self.stream["stream_uuid"]}:line:{line}', datatype=XSD.string))
            suffix = f'stream:{self.stream["stream_uuid"]}:line:{line}'
            self.assertEqual(record, URIRef(f'{self.base}/records/' + uuid_v8(self.vectors["namespace"], "record:opencanary-jsonl-v1:" + suffix)))
            self.assertEqual(observation, URIRef(f'{self.base}/observations/' + uuid_v8(self.vectors["namespace"], f"observation:opencanary-{rule}-v1:" + suffix)))
            self.assertEqual(set(self.graph.objects(observation, RDF.type)), {expected_class})
            self.assertEqual(self.graph.value(observation, E.supportedByRecord), record)
            self.assertEqual(self.graph.value(observation, E.observedAtDeployment), self.base)
            time = datetime.strptime(event["utc_time"], "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
            self.assertEqual(self.graph.value(observation, E.observedAtTime).toPython(), time)
        client = self.ids["observation-1"]
        auth = self.ids["observation-2"]
        self.assertEqual(self.graph.value(client, E.clientBanner), Literal(self.events[1]["logdata"]["REMOTEVERSION"], datatype=XSD.string))
        for key, predicate in [("USERNAME", E.presentedUsername), ("PASSWORD", E.presentedPassword)]:
            self.assertEqual(self.graph.value(auth, predicate), Literal(self.events[2]["logdata"][key], datatype=XSD.string))

    def test_network_context_is_event_scoped_and_facets_are_complete(self):
        connections = []
        for line, event in enumerate(self.events):
            connection = self.graph.value(self.ids[f"observation-{line}"], E.networkConnection)
            self.assertEqual(connection, self.ids[f"connection-{line}"])
            connections.append(connection)
            self.assertIn((connection, RDF.type, O.NetworkConnection), self.graph)
            facet = self.graph.value(connection, C.hasFacet)
            self.assertIsInstance(facet, BNode)
            self.assertIn((facet, RDF.type, O.NetworkConnectionFacet), self.graph)
            for key, predicate in [("src_port", O.sourcePort), ("dst_port", O.destinationPort)]:
                self.assertEqual(self.graph.value(facet, predicate), Literal(event[key], datatype=XSD.integer))
            for key, predicate in [("src_host", O.src), ("dst_host", O.dst)]:
                address = self.graph.value(facet, predicate)
                self.assertEqual(address, self.ids["address-" + event[key]])
                address_facet = self.graph.value(address, C.hasFacet)
                self.assertIsInstance(address_facet, BNode)
                version = 6 if ":" in event[key] else 4
                self.assertIn((address, RDF.type, O[f"IPv{version}Address"]), self.graph)
                self.assertIn((address_facet, RDF.type, O[f"IPv{version}AddressFacet"]), self.graph)
                self.assertEqual(self.graph.value(address_facet, O.addressValue), Literal(event[key], datatype=XSD.string))
        self.assertEqual(len(set(connections)), 3)
        self.assertEqual(self.graph.value(self.ids["dataset"], E.sourceDeployment), self.base)

    def test_unsupported_assertions_are_absent(self):
        for predicate in [E.authenticationOutcome, E.inSession, E.localIdentifier, E.sequencePosition,
                          E.authenticationMethod, URIRef("http://www.w3.org/2002/07/owl#sameAs")]:
            self.assertFalse(list(self.graph.triples((None, predicate, None))), predicate)
        self.assertEqual(set(self.graph.subjects(E.clientBanner, None)), {self.ids["observation-1"]})
        for node in self.graph.all_nodes():
            if isinstance(node, URIRef):
                self.assertNotIn("/sessions/", str(node))
                self.assertNotIn("/facets/", str(node))
                self.assertNotIn("/artifacts/", str(node))
        self.assertEqual(len(self.graph), 68)

    def test_vocabulary_terms_exist_in_local_ontology_and_cached_imports(self):
        ontology = ROOT.parent / "honeypotOntology/ontology"
        cache = ROOT / "semantic/cache"
        if not list(cache.glob("*.ttl")):
            self.skipTest("Prepare the ontology dependency cache first; this test never downloads imports")
        vocabulary = Graph()
        for path in [*ontology.glob("*.ttl"), *cache.glob("*.ttl")]:
            vocabulary.parse(path, format="turtle")
        for triple in self.graph:
            for node in triple:
                if isinstance(node, URIRef) and any(str(node).startswith(str(prefix)) for prefix in [E, I, C, O]):
                    self.assertTrue(list(vocabulary.triples((node, None, None))), node)


if __name__ == "__main__":
    unittest.main()
