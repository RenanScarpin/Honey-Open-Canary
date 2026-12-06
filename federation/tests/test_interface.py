"""Focused HTTP checks against an already-running interface, plus offline metadata isolation."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request,build_opener,ProxyHandler
from rdflib import Graph

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo import Demo,QUERIES


class InterfaceConfiguration(unittest.TestCase):
    def test_existing_runtime_upgrade_preserves_source_config_and_hides_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            state={'project':'honey-federation-123456789abc','source_metadata':{'kind':'database-snapshot','data_origin':'captured',
                'captured_at':'2026-12-05T12:00:00Z','archive':'private.dump','password':'must-not-leak'},
                'cowrie_deployment':'https://cowrie.test/data/1','canary_deployment':'https://canary.test/data/2',
                'database_password':'db-secret','reader_password':'reader-secret'}
            (folder/'state.json').write_text(json.dumps(state));(folder/'endpoints.env').write_text('COWRIE_URL=unchanged\n')
            (folder/'canary-manifest.json').write_text('{}')
            source={'environment':{'SNAPSHOT_TOKEN':'unchanged-token'},'volumes':['existing-data:/data']}
            (folder/'compose.json').write_text(json.dumps({'services':{'opencanary-fuseki':source},'volumes':{'existing-data':{}}}))
            runtime=Demo(folder);self.assertTrue(runtime.ensure_interface())
            self.assertFalse(runtime.ensure_interface())
            config=json.loads((folder/'compose.json').read_text())
            self.assertEqual(config['services']['opencanary-fuseki'],source)
            self.assertEqual(config['volumes'],{'existing-data':{}})
            self.assertTrue(config['services']['interface']['ports'][0].startswith('127.0.0.1:'))
            public=(folder/'web-public/sources.json').read_text()
            for secret in ['db-secret','reader-secret','unchanged-token','must-not-leak','private.dump']:self.assertNotIn(secret,public)
            self.assertEqual(json.loads(public)['cowrie']['data_origin'],'captured')
            self.assertEqual(len(json.loads((folder/'web-public/examples.json').read_text())),5)


@unittest.skipUnless(os.environ.get('HONEY_INTERFACE_URL'),'Requires a running fixture interface; does not start another stack')
class InterfaceHTTP(unittest.TestCase):
    def request(self,path,data=None,accept='application/sparql-results+json'):
        req=Request(os.environ['HONEY_INTERFACE_URL'].rstrip('/')+path,data=data,
            headers={'Accept':accept,'Content-Type':'application/sparql-query'})
        try:r=build_opener(ProxyHandler({})).open(req,timeout=40)
        except HTTPError as error:r=error
        with r:return r.code,r.headers,r.read()

    def test_real_federation_through_same_origin_proxy_and_public_metadata(self):
        code,headers,body=self.request('/')
        self.assertEqual(code,200);self.assertIn(b'Query workspace',body)
        self.assertIn("script-src 'self'",headers['Content-Security-Policy'])
        code,_,body=self.request('/api/sources');self.assertEqual(code,200)
        sources=json.loads(body);self.assertEqual(sources['opencanary']['data_origin'],'synthetic')
        self.assertNotIn('password',body.decode())
        code,_,body=self.request('/api/examples');self.assertEqual(len(json.loads(body)),5)
        query=(QUERIES/'01-shared-credentials.rq').read_bytes()
        code,_,body=self.request('/api/sparql',query);self.assertEqual(code,200)
        rows=json.loads(body)['results']['bindings'];self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['canaryAttempts']['value'],'2')
        self.assertEqual(rows[0]['cowrieAttempts']['value'],'1')

    def test_query_forms_errors_and_private_paths(self):
        for text,expected in [('ASK {}',True),('ASK { <urn:absent> <urn:p> <urn:o> }',False)]:
            code,_,body=self.request('/api/sparql',text.encode());self.assertEqual(code,200)
            self.assertEqual(json.loads(body)['boolean'],expected)
        for query,size in [('CONSTRUCT { <urn:s> <urn:p> "ok" } WHERE {}',1),('DESCRIBE <urn:absent>',0)]:
            code,headers,body=self.request('/api/sparql',query.encode(),accept='application/sparql-results+json, text/turtle;q=0.9')
            self.assertEqual(code,200);self.assertEqual(headers.get_content_type(),'text/turtle')
            self.assertEqual(len(Graph().parse(data=body,format='turtle')),size)
        self.assertGreaterEqual(self.request('/api/sparql',b'not valid SPARQL')[0],400)
        self.assertGreaterEqual(self.request('/api/sparql',b'INSERT DATA { <urn:s> <urn:p> <urn:o> }')[0],400)
        for path in ['/state.json','/compose.json','/api/publish','/publish','/state','/cowrie-rendered/ontop.properties']:
            self.assertEqual(self.request(path)[0],404,path)
