"""Opt-in protocol and reasoning gates for the isolated Fuseki proof."""
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

from rdflib import BNode, Graph, Namespace, URIRef
from rdflib.compare import isomorphic

ROOT = Path(__file__).resolve().parents[3]
COMPOSE = ROOT / 'fuseki/proof/compose.yml'
CONTRACT = ROOT / 'opencanary/contract'
ORIGIN = 'http://127.0.0.1:' + os.environ.get('FUSEKI_PROOF_PORT', '19303')
PREFIX = '''PREFIX e: <https://example.org/honeypot/evidence/>
PREFIX core: <https://ontology.unifiedcyberontology.org/uco/core/>
PREFIX o: <https://ontology.unifiedcyberontology.org/uco/observable/>
PREFIX p: <urn:honey:fuseki-proof:>
PREFIX prov: <http://www.w3.org/ns/prov#>
'''
OPENER = build_opener(ProxyHandler({}))


def request(path, data=None, content='application/sparql-query', accept='application/sparql-results+json'):
    req = Request(ORIGIN + path, data=data, headers={'Content-Type': content, 'Accept': accept})
    try:
        result = OPENER.open(req, timeout=30)
    except HTTPError as error:
        result = error
    with result:
        return result.code, result.headers, result.read()


def query(text, accept='application/sparql-results+json'):
    code, headers, body = request('/ds/sparql', (PREFIX + text).encode(), accept=accept)
    if code != 200:
        raise AssertionError((code, body[:500]))
    return headers, body


def ask(text):
    return json.loads(query(text)[1])['boolean']


def wait_ready():
    deadline = time.monotonic() + 90
    while True:
        try:
            if ask('ASK {}'):
                return
        except (AssertionError, URLError, TimeoutError, ConnectionError):
            pass
        if time.monotonic() > deadline:
            raise AssertionError('Fuseki did not become ready')
        time.sleep(.5)


@unittest.skipUnless(os.environ.get('HONEY_FUSEKI_PROOF') == '1', 'Requires the isolated Fuseki proof')
class FusekiProof(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        wait_ready()
        cls.vectors = json.loads((CONTRACT / 'identity-vectors.json').read_text())
        cls.ids = {x['key']: x['iri'] for x in cls.vectors['vectors']}
        cls.base = cls.vectors['deployment']

    def test_query_protocol_get_form_and_raw(self):
        path = '/ds/sparql?' + urlencode({'query': 'ASK {}'})
        self.assertTrue(json.loads(request(path)[2])['boolean'])
        self.assertTrue(ask('ASK {}'))
        code, _, body = request('/ds/sparql', urlencode({'query': 'ASK {}'}).encode(),
                                content='application/x-www-form-urlencoded')
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)['boolean'])
        rows = json.loads(query('SELECT ?s WHERE { ?s a e:AuthenticationObservation }')[1])['results']['bindings']
        self.assertEqual([row['s']['value'] for row in rows], [self.ids['observation-2']])

    def test_rdfs_subclasses_and_imported_superclasses(self):
        for kind in ['AuthenticationObservation', 'EventObservation', 'Observation']:
            self.assertTrue(ask(f'ASK {{ <{self.ids["observation-2"]}> a e:{kind} }}'))
        self.assertTrue(ask(f'ASK {{ <{self.ids["record-2"]}> a prov:Entity, core:UcoObject }}'))
        for name, iri in self.ids.items():
            if name.startswith('address-'):
                self.assertTrue(ask(f'ASK {{ <{iri}> a o:IPAddress }}'))
        rows = json.loads(query('SELECT ?s WHERE { ?s a e:Observation FILTER(STRSTARTS(STR(?s), "' + self.base + '")) }')[1])['results']['bindings']
        self.assertEqual(len(rows), 3)

    def test_actual_ontology_subproperty_domain_and_range(self):
        self.assertTrue(ask('ASK { p:observation e:describes p:object }'))
        self.assertTrue(ask('ASK { p:observation a e:Observation }'))
        self.assertTrue(ask('ASK { p:object a o:ObservableObject }'))

    def test_owl_inferences_are_explicitly_outside_policy(self):
        self.assertTrue(ask('ASK { p:ClassA <http://www.w3.org/2002/07/owl#equivalentClass> p:ClassB }'))
        self.assertFalse(ask('ASK { p:member a p:ClassB }'))
        self.assertFalse(ask('ASK { p:target p:reverse p:subject }'))

    def test_ontology_individuals_and_absent_event_outcomes(self):
        for kind in ['AuthenticationAccepted', 'AuthenticationRejected']:
            self.assertTrue(ask(f'ASK {{ e:{kind} a e:AuthenticationOutcome }}'))
        self.assertFalse(ask('ASK { ?s e:authenticationOutcome ?v }'))
        self.assertFalse(ask(f'ASK {{ ?s e:inSession ?v FILTER(STRSTARTS(STR(?s), "{self.base}")) }}'))
        self.assertTrue(ask('ASK { <https://example.org/honeypot> a <http://www.w3.org/2002/07/owl#Ontology> }'))

    def test_every_instance_supports_rust_style_construct_in_both_formats(self):
        rows = json.loads(query(f'''SELECT DISTINCT ?r WHERE {{
            {{ ?r ?p ?o }} UNION {{ ?s ?p ?r }}
            FILTER(isIRI(?r) && STRSTARTS(STR(?r), "{self.base}"))
        }}''')[1])['results']['bindings']
        resources = {row['r']['value'] for row in rows}
        self.assertEqual(resources, set(self.ids.values()) | {self.base})
        for iri in sorted(resources):
            with self.subTest(iri=iri):
                self.assertTrue(ask(f'ASK {{ <{iri}> ?p ?o }}'))
                text = f'''CONSTRUCT {{ <{iri}> ?p ?o . ?facet ?fp ?fo }} WHERE {{
                    <{iri}> ?p ?o . OPTIONAL {{ <{iri}> core:hasFacet ?facet .
                    FILTER(isBlank(?facet)) ?facet ?fp ?fo }} }}'''
                graphs = []
                for accept, format in [('text/turtle', 'turtle'), ('application/ld+json', 'json-ld')]:
                    headers, body = query(text, accept)
                    self.assertEqual(headers.get_content_type(), accept)
                    graph = Graph().parse(data=body, format=format)
                    self.assertTrue(list(graph.triples((URIRef(iri), None, None))))
                    for facet in graph.objects(URIRef(iri), URIRef('https://ontology.unifiedcyberontology.org/uco/core/hasFacet')):
                        self.assertIsInstance(facet, BNode)
                        self.assertTrue(list(graph.triples((facet, None, None))))
                    graphs.append(graph)
                self.assertTrue(isomorphic(*graphs))
        connection = self.ids['connection-2']
        self.assertTrue(ask(f'''ASK {{ <{connection}> core:hasFacet ?f .
            ?f o:sourcePort 41001 ; o:destinationPort 2222 ; o:src/core:hasFacet/o:addressValue "2001:db8::20" }}'''))

    def test_query_only_service_rejects_writes_and_has_no_ui(self):
        update = b'INSERT DATA { <urn:honey:forbidden-write> <urn:honey:p> <urn:honey:o> }'
        for path in ['/ds/sparql', '/ds/update', '/ds']:
            code, _, _ = request(path, update, content='application/sparql-update')
            self.assertGreaterEqual(code, 400, path)
        code, _, _ = request('/ds/data?default', b'<urn:honey:forbidden-write> <urn:honey:p> <urn:honey:o> .', content='text/turtle')
        self.assertGreaterEqual(code, 400)
        self.assertFalse(ask('ASK { <urn:honey:forbidden-write> ?p ?o }'))
        for path in ['/index.html', '/$/datasets']:
            self.assertEqual(request(path)[0], 404, path)

    def test_z_dataset_persists_without_rerunning_loader(self):
        def count():
            return json.loads(query('SELECT (COUNT(*) AS ?count) WHERE { ?s ?p ?o }')[1])['results']['bindings'][0]['count']['value']
        before = count()
        command = ['docker', 'compose', '-f', str(COMPOSE)]
        loader = subprocess.check_output(command + ['ps', '-a', '-q', 'load'], text=True).strip()
        subprocess.run(command + ['up', '-d', '--no-deps', '--force-recreate', 'fuseki'], check=True)
        wait_ready()
        self.assertEqual(count(), before)
        self.assertTrue(ask(f'ASK {{ <{self.ids["observation-2"]}> a e:Observation }}'))
        self.assertEqual(subprocess.check_output(command + ['ps', '-a', '-q', 'load'], text=True).strip(), loader)


if __name__ == '__main__':
    unittest.main()
