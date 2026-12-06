"""Opt-in acceptance on a fresh root Compose project; owns and cleans only its fixture."""
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

from rdflib import BNode, Graph, Literal, RDF, URIRef
from rdflib.compare import isomorphic

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'opencanary'))
from map_jsonl import E, C, O, RULES

FIXTURE = ROOT/'opencanary/fixtures'
LIVE_STREAM = '66d41436-4255-48ba-8b36-c24c89a172fc'
PREFIX = '''PREFIX e: <https://w3id.org/honeystuff/evidence/>
PREFIX o: <https://ontology.unifiedcyberontology.org/uco/observable/>
PREFIX core: <https://ontology.unifiedcyberontology.org/uco/core/>
PREFIX prov: <http://www.w3.org/ns/prov#>
'''


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):return None


@unittest.skipUnless(os.environ.get('HONEY_OPENCANARY_ACCEPTANCE') == '1',
                     'Requires Docker, prepared imports and Paramiko; creates an isolated stack')
class PipelineAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='honey-acceptance-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        cls.project = 'honey-acceptance-'+uuid.uuid4().hex[:12]
        # Keep sockets reserved until just before Compose binds the ports.
        reservations = [socket.socket() for _ in range(3)]
        for sock in reservations:sock.bind(('127.0.0.1',0))
        cls.http_port, cls.https_port, cls.ssh_port = [s.getsockname()[1] for s in reservations]
        cls.host = f'acceptance.test:{cls.https_port}'
        cls.origin = f'https://127.0.0.1:{cls.https_port}'
        cls.local_prefix = 'https://'+cls.host+'/data/'
        cls.manifest = json.loads((FIXTURE/'manifest.json').read_text())
        cls.manifest.update(publication_authority=cls.host, synthetic=False)
        cls.manifest['streams'][0]['path'] = '/fixtures/events.jsonl'
        node = json.loads((ROOT/'opencanary/opencanary.conf').read_text())['device.node_id']
        cls.manifest['streams'].append({'stream_uuid': LIVE_STREAM, 'expected_node_id': node,
                                        'path': '/capture/events.jsonl'})
        cls.base = cls.local_prefix+'deployments/'+cls.manifest['deployment_uuid']
        (cls.work/'manifest.json').write_text(json.dumps(cls.manifest))
        (cls.work/'manifest.json').chmod(0o644)
        (cls.work/'fixtures').mkdir(mode=0o755)
        shutil.copyfile(FIXTURE/'events.jsonl',cls.work/'fixtures/events.jsonl')
        (cls.work/'fixtures/events.jsonl').chmod(0o644)
        settings = {'TARGET_HOST':cls.host, 'SEMANTIC_DEPLOYMENT_ID':cls.manifest['deployment_uuid'],
                    'SNAPSHOT_TOKEN':secrets.token_hex(32), 'PROXY_BIND_ADDRESS':'127.0.0.1',
                    'OPENCANARY_BIND_ADDRESS':'127.0.0.1', 'PROXY_HTTP_PORT':str(cls.http_port),
                    'PROXY_HTTPS_PORT':str(cls.https_port), 'OPENCANARY_SSH_PORT':str(cls.ssh_port)}
        (cls.work/'fixture.env').write_text(''.join(k+'='+v+'\n' for k,v in settings.items()))
        (cls.work/'fixture.env').chmod(0o600)
        override = {'services':{'publisher':{'volumes':[
            {'type':'bind','source':str(cls.work/'manifest.json'),'target':'/config/manifest.json','read_only':True},
            str(cls.work/'fixtures')+':/fixtures:ro']}, 'nginx':{'volumes':[
            str(cls.work/'certificates')+':/etc/letsencrypt:ro',
            str(cls.work/'challenges')+':/var/www/certbot:ro']}}}
        (cls.work/'override.json').write_text(json.dumps(override))
        # Host deployment variables must not override the disposable env file.
        cls.env = {k:v for k,v in os.environ.items() if not k.startswith(
            ('COMPOSE_', 'PROXY_', 'OPENCANARY_', 'SEMANTIC_', 'SNAPSHOT_', 'ALLOW_TEST_')) and k != 'TARGET_HOST'}
        cls.command = ['docker','compose','--env-file',str(cls.work/'fixture.env'),'-p',cls.project,
                       '-f',str(ROOT/'docker-compose.yml'),'-f',str(cls.work/'override.json')]
        cls.opener = build_opener(ProxyHandler({}), NoRedirect(), HTTPSHandler(context=ssl._create_unverified_context()))
        cls.summary = {'project':cls.project, 'status':'failed', 'synthetic_stream':cls.manifest['streams'][0]['stream_uuid'],
                       'controlled_live_stream':LIVE_STREAM}
        cls.artifacts = None
        if os.environ.get('HONEY_ACCEPTANCE_ARTIFACTS'):
            cls.artifacts = Path(os.environ['HONEY_ACCEPTANCE_ARTIFACTS']).resolve()
            cls.artifacts.mkdir(mode=0o700, parents=True, exist_ok=False)
        cls.addClassCleanup(cls.cleanup_stack)
        for sock in reservations:sock.close()
        # Build uses Docker cache. No unrelated proof, web or crash suite is started.
        cls.compose('build','opencanary','publisher','fuseki','web','nginx')
        cls.compose('up','-d','opencanary','fuseki','web','nginx')
        deadline = time.monotonic()+90
        while True:
            try:
                ready = cls.response('/sparql?'+urlencode({'query':'ASK {}'}))[0] == 200
                listener = cls.compose('exec','-T','opencanary','python','-c',
                    "from pathlib import Path; assert any(r.split()[1].endswith(':08AE') and r.split()[3]=='0A' for r in Path('/proc/net/tcp').read_text().splitlines()[1:])", check=False)
                if ready and listener.returncode == 0:break
            except (OSError, URLError):pass
            if time.monotonic() > deadline:raise AssertionError('Acceptance services did not become ready')
            time.sleep(.5)

    @classmethod
    def compose(cls, *args, check=True):
        result = subprocess.run(cls.command+list(args),cwd=ROOT,env=cls.env,capture_output=True,text=True,timeout=600)
        if result.returncode and check:
            # Keep complete diagnostics private; errors expose no token or input lines.
            if cls.artifacts:
                path=cls.artifacts/'failure.log'
                path.write_text(result.stdout+result.stderr);path.chmod(0o600)
            raise AssertionError(f'Compose {args[0]} failed (exit {result.returncode}); inspect private artifacts')
        return result

    @classmethod
    def cleanup_stack(cls):
        try:
            if cls.artifacts:
                (cls.artifacts/'summary.json').write_text(json.dumps(cls.summary,indent=2)+'\n')
                (cls.artifacts/'summary.json').chmod(0o600)
                # Candidate archives retain exact native bytes and the asserted RDF.
                with (cls.artifacts/'candidates.tar').open('wb') as target:
                    result = subprocess.run(cls.command+['run','--rm','--no-deps','--entrypoint','tar','publisher',
                        '-C','/candidates','-cf','-','.'],cwd=ROOT,env=cls.env,stdout=target,stderr=subprocess.PIPE,timeout=60)
                (cls.artifacts/'candidates.tar').chmod(0o600)
                if result.returncode:raise AssertionError('Could not archive acceptance candidates')
        finally:
            result = cls.compose('--profile','publication-admin','down','--volumes','--remove-orphans',check=False)
            if result.returncode:raise AssertionError('Acceptance project cleanup failed')
            remaining=subprocess.run(['docker','volume','ls','--filter','label=com.docker.compose.project='+cls.project,
                '--format','{{.Name}}'],env=cls.env,capture_output=True,text=True,check=True)
            if remaining.stdout.strip():raise AssertionError('Acceptance project volumes remain')

    @classmethod
    def response(cls, path, accept='application/sparql-results+json', data=None, content='application/sparql-query', secure=True):
        origin=cls.origin if secure else f'http://127.0.0.1:{cls.http_port}'
        req=Request(origin+path,data=data,headers={'Host':cls.host,'Accept':accept,'Content-Type':content})
        try:r=cls.opener.open(req,timeout=25)
        except HTTPError as error:r=error
        with r:return r.code,r.headers,r.read()

    def query(self, text, accept='application/sparql-results+json'):
        code,headers,body=self.response('/sparql',accept=accept,data=(PREFIX+text).encode())
        self.assertEqual(code,200,'SPARQL query failed')
        if accept=='text/turtle':return Graph().parse(data=body,format='turtle')
        return json.loads(body)

    def state(self):
        result=self.compose('run','--rm','--no-deps','--entrypoint','python','publisher','-c',
            "import os,sys,json;sys.path.insert(0,'/app/opencanary');from publish_snapshot import Control;print(json.dumps(Control('http://fuseki:3031',os.environ['SNAPSHOT_TOKEN']).state()))")
        return json.loads(result.stdout)

    def candidate_graph(self, name):
        result=self.compose('run','--rm','--no-deps','--entrypoint','python','publisher','-c',
            'import sys;from pathlib import Path;print(Path(sys.argv[1]).read_text())',f'/candidates/{name}/snapshot.ttl')
        return Graph().parse(data=result.stdout,format='turtle')

    def publish(self, name, candidate=False, check=True):
        args=['--candidate',f'/candidates/{name}'] if candidate else [
            '--manifest','/config/manifest.json','--output',f'/candidates/{name}']
        result=self.compose('run','--rm','publisher',*args,'--control-url','http://fuseki:3031',check=check)
        return json.loads(result.stdout) if result.returncode == 0 else result

    def local_graph(self):
        return self.query(f'''CONSTRUCT {{ ?s ?p ?o . ?f ?fp ?fo }} WHERE {{
            ?s ?p ?o . FILTER(isIRI(?s) && STRSTARTS(STR(?s), "{self.local_prefix}"))
            OPTIONAL {{ ?s core:hasFacet ?f . FILTER(isBlank(?f)) ?f ?fp ?fo }} }}''',accept='text/turtle')

    def resources(self):
        rows=self.query(f'''SELECT DISTINCT ?r WHERE {{ {{ ?r ?p ?o }} UNION {{ ?s ?p ?r }}
            FILTER(isIRI(?r) && STRSTARTS(STR(?r), "{self.local_prefix}")) }}''')['results']['bindings']
        return {URIRef(row['r']['value']) for row in rows}

    def assert_descriptions(self, resources, reference):
        for iri in sorted(resources):
            with self.subTest(resource=str(iri)):
                path=urlsplit(iri).path
                code,headers,_=self.response(path,accept='text/turtle')
                self.assertEqual(code,303);self.assertEqual(headers['Location'],str(iri)+'/description')
                expected=Graph()
                for subject in [iri,*reference.objects(iri,C.hasFacet)]:
                    for triple in reference.triples((subject,None,None)):expected.add(triple)
                self.assertTrue(list(expected.triples((iri,None,None))))
                for accept,fmt in [('text/turtle','turtle'),('application/ld+json','json-ld')]:
                    code,headers,body=self.response(path+'/description',accept=accept)
                    self.assertEqual(code,200);self.assertEqual(headers.get_content_type(),accept)
                    self.assertEqual(headers['Cache-Control'],'no-store')
                    actual=Graph().parse(data=body,format=fmt)
                    self.assertTrue(isomorphic(expected,actual),'Description lost identity, properties or facet values')
                    for facet in actual.objects(iri,C.hasFacet):
                        self.assertIsInstance(facet,BNode);self.assertTrue(list(actual.triples((facet,None,None))))

    def test_capture_publish_rebuild_replace_and_every_description(self):
        import paramiko
        client=paramiko.SSHClient();client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            with self.assertRaises(paramiko.AuthenticationException):
                client.connect('127.0.0.1',port=self.ssh_port,username='step9-controlled-live',
                    password='synthetic-live-password',look_for_keys=False,allow_agent=False,
                    timeout=15,auth_timeout=15,banner_timeout=15)
        finally:client.close()
        # Freeze this native stream after the controlled attempt. Synthetic data is
        # never appended to the producer log; it stays in its own read-only stream.
        self.compose('stop','opencanary')
        raw=self.compose('run','--rm','--no-deps','--entrypoint','python','publisher','-c',
            "from pathlib import Path;print(Path('/capture/events.jsonl').read_text(),end='')").stdout
        native=[json.loads(line) for line in raw.splitlines()]
        live=[r for r in native if r.get('logtype') in RULES]
        self.assertEqual([r['logtype'] for r in live],[4000,4001,4002])
        self.assertEqual(live[-1]['logdata']['USERNAME'],'step9-controlled-live')
        self.assertEqual(live[-1]['logdata']['PASSWORD'],'synthetic-live-password')
        self.assertNotIn('SESSION',live[-1]['logdata'])
        self.assertTrue(live[1]['logdata']['REMOTEVERSION'].startswith('SSH-2.0-paramiko'))
        self.assertEqual(self.state()['revision'],0)
        initial=self.publish('initial');self.assertEqual(initial['revision'],1)
        asserted=self.candidate_graph('initial')
        self.assertEqual(len(set(asserted.subjects(RDF.type,E.SourceRecord))),12)
        self.assertEqual(len(set(asserted.subjects(RDF.type,E.AuthenticationObservation))),7)
        self.assertTrue(self.query('ASK { ?s e:presentedUsername "step9-controlled-live" ; e:presentedPassword "synthetic-live-password" }')['boolean'])
        before=self.local_graph();ids=self.resources()
        self.assertEqual(ids,{n for s,_,o in asserted for n in (s,o) if isinstance(n,URIRef) and str(n).startswith(self.local_prefix)})
        self.assert_descriptions(ids,before)
        # Idempotent retry and graph-equivalent rebuild are distinct operations.
        retried=self.publish('initial',candidate=True)
        self.assertEqual(retried['revision'],initial['revision'])
        self.assertEqual(retried['candidate_id'],initial['candidate_id'])
        rebuilt=self.publish('rebuilt')
        self.assertTrue(isomorphic(asserted,self.candidate_graph('rebuilt')))
        self.assertTrue(isomorphic(before,self.local_graph()))
        self.assertEqual(ids,self.resources())
        self.assertEqual(initial['effective_triples'],rebuilt['effective_triples'])
        # Append one synthetic occurrence under its existing stream identity.
        source=self.work/'fixtures/events.jsonl'
        with source.open('ab') as stream:stream.write((FIXTURE/'append.jsonl').read_bytes())
        updated=self.publish('appended');self.assertGreater(updated['revision'],rebuilt['revision'])
        final_asserted=self.candidate_graph('appended');after=self.local_graph();final_ids=self.resources()
        self.assertTrue(ids < final_ids)
        self.assertEqual(len(final_ids)-len(ids),4)
        self.assertEqual(len(set(final_asserted.subjects(RDF.type,E.SourceRecord))),13)
        self.assertEqual(len(set(after.subjects(RDF.type,E.Observation))),13)
        self.assertEqual(len(set(after.objects(None,C.hasFacet))),len(set(final_asserted.objects(None,C.hasFacet))))
        self.assertEqual(final_ids,{n for s,_,o in final_asserted for n in (s,o) if isinstance(n,URIRef) and str(n).startswith(self.local_prefix)})
        self.assert_descriptions(final_ids,after)
        # Required inference must come from the ontology, not asserted shortcuts.
        auth=next(final_asserted.subjects(RDF.type,E.AuthenticationObservation))
        self.assertNotIn((auth,RDF.type,E.Observation),final_asserted)
        self.assertTrue(self.query(f'ASK {{ <{auth}> a e:Observation, e:EventObservation }}')['boolean'])
        record=next(final_asserted.subjects(RDF.type,E.SourceRecord))
        self.assertTrue(self.query(f'ASK {{ <{record}> a prov:Entity, core:UcoObject }}')['boolean'])
        address=next(final_asserted.subjects(RDF.type,O.IPv6Address))
        self.assertTrue(self.query(f'ASK {{ <{address}> a o:IPAddress }}')['boolean'])
        self.assertTrue(self.query('ASK { e:AuthenticationAccepted a e:AuthenticationOutcome . e:AuthenticationRejected a e:AuthenticationOutcome }')['boolean'])
        self.assertTrue(self.query('ASK { <https://w3id.org/honeystuff/> a <http://www.w3.org/2002/07/owl#Ontology> }')['boolean'])
        self.assertTrue(self.query('ASK { <https://w3id.org/honeystuff/> <http://www.w3.org/2002/07/owl#versionIRI> <https://w3id.org/honeystuff/0.1.0> }')['boolean'])
        self.assertFalse(self.query('ASK { ?s ?p ?o FILTER(STRSTARTS(STR(?s), "https://example.org/honeypot") || STRSTARTS(STR(?p), "https://example.org/honeypot") || STRSTARTS(STR(?o), "https://example.org/honeypot")) }')['boolean'])
        for p in ['authenticationOutcome','inSession','commandText']:
            self.assertFalse(self.query(f'ASK {{ ?s e:{p} ?v FILTER(STRSTARTS(STR(?s), "{self.local_prefix}")) }}')['boolean'])
        self.assertFalse(self.query(f'ASK {{ ?s a e:CommandObservation FILTER(STRSTARTS(STR(?s), "{self.local_prefix}")) }}')['boolean'])
        accepted=self.state()
        prefix=source.read_bytes()
        with source.open('ab') as stream:stream.write(b'{invalid JSON}\n')
        rejected=self.publish('invalid',check=False)
        self.assertEqual(rejected.returncode,2)
        self.assertEqual(accepted,self.state())
        self.assertTrue(isomorphic(after,self.local_graph()))
        source.write_bytes(prefix)
        for path in ['/', '/stats', '/wordlists', '/wordlist', '/api/stats', '/api/wordlist', '/api/live', '/live', '/ws', '/state', '/publish', '/ds/update']:
            self.assertEqual(self.response(path)[0],404,path)
        for suffix in ['/software/not-a-uuid','/facets/00000000-0000-8000-8000-000000000000',
                       '/records/00000000-0000-8000-8000-000000000000']:
            for ending in ['', '/description']:
                self.assertEqual(self.response(urlsplit(self.base).path+suffix+ending,accept='text/turtle')[0],404)
        self.assertEqual(self.response(urlsplit(next(iter(final_ids))).path+'/description',accept='text/html')[0],406)
        code,_,body=self.response('/sparql',data=urlencode({'query':'ASK {}'}).encode(),content='application/x-www-form-urlencoded')
        self.assertEqual(code,200);self.assertTrue(json.loads(body)['boolean'])
        path='/sparql?'+urlencode({'query':'ASK {}'})
        code,headers,_=self.response(path,secure=False)
        self.assertEqual(code,308);self.assertEqual(headers['Location'],'https://'+self.host+path)
        code,_,_=self.response('/sparql',data=b'INSERT DATA { <urn:forbidden> <urn:p> <urn:o> }',content='application/sparql-update')
        self.assertGreaterEqual(code,400)
        self.assertFalse(self.query('ASK { <urn:forbidden> ?p ?o }')['boolean'])
        self.summary.update(status='passed', initial_instance_iris=len(ids), final_instance_iris=len(final_ids),
            initial_published_records=12, final_published_records=13, native_supported_events=3,
            initial_revision=initial['revision'], final_revision=updated['revision'],
            asserted_triples=updated['asserted_triples'], effective_triples=updated['effective_triples'],
            active_schema_sha256=accepted['active_schema_sha256'], candidate_id=updated['candidate_id'])
        print(json.dumps(self.summary),flush=True)
