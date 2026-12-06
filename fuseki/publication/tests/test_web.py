"""Opt-in focused wiring/description check for Fuseki, Rust and Nginx."""
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, ProxyHandler, HTTPSHandler, HTTPRedirectHandler, build_opener
from rdflib import BNode, Graph, URIRef
from rdflib.compare import isomorphic

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'opencanary'))
from publish_snapshot import Control, build_and_publish
from check_publication import check


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):return None


@unittest.skipUnless(os.environ.get('HONEY_PUBLICATION_WEB') == '1', 'Requires the opt-in publication web overlay')
class PublicationWeb(unittest.TestCase):
    def test_neutral_backend_routing_metadata_and_every_instance_description(self):
        manifest_path = ROOT / 'opencanary/contract/example-publication-manifest.json'
        manifest = json.loads(manifest_path.read_text())
        host = manifest['publication_authority']
        local_prefix = 'https://' + host + '/data/'
        base = 'https://' + host + '/data/deployments/' + manifest['deployment_uuid']
        https = 'https://127.0.0.1:' + os.environ.get('PUBLICATION_HTTPS_PORT', '19308')
        http = 'http://127.0.0.1:' + os.environ.get('PUBLICATION_HTTP_PORT', '19307')
        control = Control('http://127.0.0.1:' + os.environ.get('SNAPSHOT_CONTROL_PORT', '19306'), os.environ['SNAPSHOT_TOKEN'])
        opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl._create_unverified_context()))
        def response(path, accept='application/sparql-results+json', data=None, content='application/sparql-query', secure=True):
            req = Request((https if secure else http) + path, data=data,
                          headers={'Host':host,'Accept':accept,'Content-Type':content})
            try:r=opener.open(req,timeout=25)
            except HTTPError as error:r=error
            with r:return r.code,r.headers,r.read()
        deadline=time.monotonic()+90
        while True:
            try:
                control.state()
                if response('/sparql?'+urlencode({'query':'ASK {}'}))[0]==200:break
            except (OSError, URLError):pass
            if time.monotonic()>deadline:self.fail('Publication services did not become ready')
            time.sleep(.5)
        with tempfile.TemporaryDirectory() as temp:
            bundle=Path(temp)/'candidate'
            accepted=build_and_publish(manifest_path,bundle,control)
            self.assertEqual(accepted['asserted_triples'],85)
            check(bundle/'manifest.json',bundle/'snapshot.ttl')
        def sparql(text):
            code,_,body=response('/sparql',data=text.encode())
            self.assertEqual(code,200,body[:200])
            return json.loads(body)
        self.assertTrue(sparql('ASK {}')['boolean'])
        # GET query parameters and reserved characters must survive the /ds/sparql rewrite.
        text='SELECT ?value WHERE { VALUES ?value { "a+b & c" } }'
        code,_,body=response('/sparql?'+urlencode({'query':text}))
        self.assertEqual(code,200,body[:200]);self.assertEqual(json.loads(body)['results']['bindings'][0]['value']['value'],'a+b & c')
        code,_,body=response('/sparql',data=urlencode({'query':'ASK {}'}).encode(),content='application/x-www-form-urlencoded')
        self.assertEqual(code,200);self.assertTrue(json.loads(body)['boolean'])
        rows=sparql(f'''SELECT DISTINCT ?r WHERE {{ {{ ?r ?p ?o }} UNION {{ ?s ?p ?r }}
            FILTER(isIRI(?r) && STRSTARTS(STR(?r), "{local_prefix}")) }}''')['results']['bindings']
        resources={row['r']['value'] for row in rows}
        self.assertEqual(len(resources),18)
        for iri in sorted(resources):
            with self.subTest(resource=iri):
                path=urlsplit(iri).path
                code,headers,_=response(path,accept='text/turtle')
                self.assertEqual(code,303);self.assertEqual(headers['Location'],iri+'/description')
                graphs=[]
                for accept,fmt in [('text/turtle','turtle'),('application/ld+json','json-ld')]:
                    code,headers,body=response(path+'/description',accept=accept)
                    self.assertEqual(code,200,(iri,body[:200]));self.assertEqual(headers.get_content_type(),accept)
                    graph=Graph().parse(data=body,format=fmt)
                    self.assertTrue(list(graph.triples((URIRef(iri),None,None))))
                    for facet in graph.objects(URIRef(iri),URIRef('https://ontology.unifiedcyberontology.org/uco/core/hasFacet')):
                        self.assertIsInstance(facet,BNode);self.assertTrue(list(graph.triples((facet,None,None))))
                    graphs.append(graph)
                self.assertTrue(isomorphic(*graphs))
        rows=sparql('''SELECT ?name ?version WHERE {
            ?s a <https://ontology.unifiedcyberontology.org/uco/observable/Software> ;
              <https://ontology.unifiedcyberontology.org/uco/core/name> ?name ;
              <https://ontology.unifiedcyberontology.org/uco/core/hasFacet> ?f .
            ?f <https://ontology.unifiedcyberontology.org/uco/observable/version> ?version }''')['results']['bindings']
        self.assertEqual({(row['name']['value'],row['version']['value']) for row in rows},
                         {('OpenCanary','0.9.10'),('Apache Jena Fuseki','6.3.0')})
        for path in ['/', '/state','/publish','/ds/update','/api/stats','/api/wordlist','/api/live','/data']:
            self.assertEqual(response(path)[0],404,path)
        missing=urlsplit(base).path+'/software/00000000-0000-8000-8000-000000000000'
        self.assertEqual(response(missing)[0],404)
        code,headers,_=response('/sparql?'+urlencode({'query':'ASK {}'}),secure=False)
        self.assertEqual(code,308)
        self.assertEqual(headers['Location'],'https://'+host+'/sparql?'+urlencode({'query':'ASK {}'}))


if __name__ == '__main__':unittest.main()
