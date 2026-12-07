"""Cheap parser, identity-display and destructive-operation boundaries; no Docker."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from rdflib.plugins.sparql.parser import parseQuery

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo import Demo, DemoError, QUERIES, table, http_query


class DemonstrationChecks(unittest.TestCase):
    def test_connection_reset_is_an_error_that_readiness_can_retry(self):
        with patch('demo.OPENER.open',side_effect=ConnectionResetError('fixture restart')):
            with self.assertRaises(DemoError):http_query('http://127.0.0.1:1/sparql','ASK {}')

    def test_all_federated_queries_parse(self):
        queries=sorted(QUERIES.glob('*.rq'))
        self.assertEqual(len(queries),5)
        for path in queries:
            with self.subTest(query=path.name):parseQuery(path.read_text())

    def test_printed_empty_literal_and_unbound_value_stay_distinct(self):
        data={'head':{'vars':['username','password']},'results':{'bindings':[
            {'username':{'type':'literal','value':''}},
            {'password':{'type':'literal','value':'synthetic-password'}}]}}
        self.assertEqual(table(data),'username\tpassword\n\t[unbound]\n[unbound]\tsynthetic-password\n')

    def test_stop_refuses_nonfixture_projects_before_calling_docker(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)
            for project in ['honey','honey-open-canary','honey-federation-production']:
                (path/'state.json').write_text(json.dumps({'project':project}))
                with patch('demo.subprocess.run') as run:
                    with self.assertRaises(DemoError):Demo(path).stop()
                    run.assert_not_called()

    def test_unreviewed_sql_fixture_does_not_create_state_or_start_services(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);honey=root/'honey';target=root/'demo'
            for name in ['semantic/identity.py','semantic/mapping.ttl','semantic/facts.ttl','semantic/database-role.sql',
                         'semantic/tests/fixture.sql','semantic/Dockerfile','postgres/schema.sql']:
                path=honey/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('changed')
            with patch('demo.subprocess.run') as run:
                with self.assertRaisesRegex(DemoError,'differs from the reviewed reference'):Demo(target).start(honey,[0,0,0])
                run.assert_not_called()
            self.assertFalse(target.exists())

    def test_cowrie_loads_published_cache_without_sibling_ontology(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'opencanary'
            cache = root / 'semantic/cache'
            cache.mkdir(parents=True)
            (cache / 'release.ttl').write_text('cached ontology')
            (cache / 'catalog.xml').write_text(
                '<catalog xmlns="urn:oasis:names:tc:entity:xmlns:xml:catalog">'
                '<uri name="https://w3id.org/honeystuff/" uri="release.ttl"/>'
                '</catalog>')
            folder = Path(temp) / 'runtime'
            folder.mkdir()
            (folder / 'state.json').write_text(json.dumps({
                'project': 'honey-federation-123456789abc',
                'database_password': 'fixture', 'reader_password': 'fixture',
                'interface_url': 'http://127.0.0.1:19323/',
                'mode': 'fixture', 'source_fingerprint': 'fixture', 'source_metadata': {}}))
            runtime = Demo(folder)
            with patch('demo.ROOT', root):
                runtime.configure(Path(temp) / 'honey', [19320, 19321, 19322], 'fixture')
            service = json.loads((folder / 'compose.json').read_text())['services']['cowrie-ontop']
            self.assertIn('--ontology=/opt/ontop/cache/release.ttl', service['command'])
            self.assertIn('--xml-catalog=/opt/ontop/cache/catalog.xml', service['command'])
            self.assertFalse(any('honeypotOntology' in mount['source'] for mount in service['volumes']))
            self.assertTrue(all(mount['read_only'] for mount in service['volumes']))
