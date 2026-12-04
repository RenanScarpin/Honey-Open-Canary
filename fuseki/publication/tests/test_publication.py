"""Focused live TDB2 publication, rollback and restart-recovery acceptance test."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'opencanary'))
from map_jsonl import BuildError, build_candidate
from publish_snapshot import Control, PublishError, UncertainPublication, prepare_request, canonical


@unittest.skipUnless(os.environ.get('HONEY_SNAPSHOT_INTEGRATION') == '1', 'Requires isolated publication service with test faults enabled')
class TransactionalPublication(unittest.TestCase):
    def test_atomic_snapshots_integrity_visibility_and_restart_recovery(self):
        origin = 'http://127.0.0.1:' + os.environ.get('SNAPSHOT_QUERY_PORT', '19305')
        control = Control('http://127.0.0.1:' + os.environ.get('SNAPSHOT_CONTROL_PORT', '19306'), os.environ['SNAPSHOT_TOKEN'])
        opener = build_opener(ProxyHandler({}))
        def wait():
            deadline = time.monotonic() + 60
            while True:
                try:return control.state()
                except (OSError, ValueError):
                    if time.monotonic() > deadline:raise
                    time.sleep(.2)
        def query(text):
            req = Request(origin + '/ds/sparql', data=text.encode(), headers={'Content-Type':'application/sparql-query','Accept':'application/sparql-results+json'})
            with opener.open(req, timeout=30) as result:return json.load(result)
        def count():
            return int(query('SELECT (COUNT(*) AS ?n) WHERE { ?s a <https://example.org/honeypot/evidence/SourceRecord> }')['results']['bindings'][0]['n']['value'])
        def assert_private():
            for text in [
                'ASK { ?s <urn:honey:private:state-json> ?o }',
                'ASK { GRAPH <urn:honey:private:publication-state> { ?s ?p ?o } }',
                'ASK FROM <urn:honey:private:publication-state> { ?s ?p ?o }',
                'ASK FROM NAMED <urn:honey:private:publication-state> { GRAPH ?g { ?s ?p ?o } }',
            ]:self.assertFalse(query(text)['boolean'], text)
            self.assertEqual(query('SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }')['results']['bindings'], [])
        compose = ['docker','compose','-f',str(ROOT / 'fuseki/publication/compose.yml')]
        def restart():
            subprocess.run(compose + ['up','-d','--no-deps','--force-recreate','fuseki'], check=True)
            return wait()
        self.assertEqual(wait()['revision'], 0, 'Use a fresh isolated volume for this test')
        with self.assertRaises(HTTPError):Control(control.url, 'wrong' * 10).state()
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            manifest = json.loads((ROOT / 'opencanary/contract/example-manifest.json').read_text())
            events = [json.loads(line) for line in (ROOT / 'opencanary/contract/example-events.jsonl').read_text().splitlines()]
            raw = folder / 'events.jsonl';manifest['streams'][0]['path'] = raw.name
            manifest_path = folder / 'manifest.json';manifest_path.write_text(json.dumps(manifest))
            def candidate(name, values):
                raw.write_text(''.join(json.dumps(event) + '\n' for event in values))
                path = folder / name;build_candidate(manifest_path, path);return path
            a = candidate('a', events)
            # Exercise the actual CLI on the first publication.
            cli = subprocess.run([sys.executable,str(ROOT/'opencanary/publish_snapshot.py'),'--candidate',str(a),'--control-url',control.url],capture_output=True,text=True)
            self.assertEqual(cli.returncode,0,cli.stderr)
            state_a = control.state();self.assertEqual(state_a['revision'],1);self.assertEqual(count(),3)
            self.assertEqual(control.publish(prepare_request(a,state_a))['revision'],1)
            assert_private()
            extra = deepcopy(events[-1]);extra['logdata']['USERNAME'] = 'second-synthetic-user'
            b = candidate('b', events + [extra])
            branch = deepcopy(extra);branch['logdata']['USERNAME'] = 'other-branch'
            c = candidate('stale-branch', events + [branch])
            payload_b = prepare_request(b,state_a);stale = prepare_request(c,state_a)
            payload_b['test_fault'] = 'pause_before_commit'
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(control.publish,payload_b)
                observed = []
                while not pending.done():
                    observed.append(count());time.sleep(.02)
                state_b = pending.result()
            self.assertTrue(observed)
            self.assertEqual(set(observed) - {3,4}, set(), observed)
            self.assertIn(3,observed)
            self.assertEqual(count(),4);self.assertEqual(state_b['revision'],2)
            self.assertEqual(len(next(iter(state_b['integrity']['streams'].values()))['line_sha256']),4)
            with self.assertRaises(PublishError):control.publish(stale)
            self.assertEqual(control.state()['candidate_id'],state_b['candidate_id']);self.assertEqual(count(),4)
            # A modified RDF graph is rejected even when its report hash is updated.
            damaged = candidate('damaged',events+[extra])
            path=damaged/'snapshot.ttl';path.write_bytes(path.read_bytes()+b'\n<urn:fake> <urn:p> <urn:o> .\n')
            report_path=damaged/'report.json';report=json.loads(report_path.read_text());report['files']['snapshot.ttl']=hashlib.sha256(path.read_bytes()).hexdigest();report_path.write_text(json.dumps(report))
            with self.assertRaises(PublishError):prepare_request(damaged,control.state())
            self.assertEqual(count(),4)
            later=deepcopy(extra);later['logdata']['USERNAME']='third-synthetic-user'
            d=candidate('d',events+[extra,later]);payload_d=prepare_request(d,control.state())
            # Both graph replacement and state writes occur before this injected abort.
            with self.assertRaises(UncertainPublication):control.publish(payload_d | {'test_fault':'abort_before_commit'})
            self.assertEqual(control.state()['candidate_id'],state_b['candidate_id']);self.assertEqual(count(),4)
            # Kill the JVM inside the transaction; TDB2 must recover the prior pair.
            with self.assertRaises(UncertainPublication):control.publish(payload_d | {'test_fault':'halt_before_commit'})
            recovered=restart();self.assertEqual(recovered['revision'],2)
            self.assertEqual(recovered['integrity'],state_b['integrity']);self.assertEqual(count(),4)
            # Commit succeeds but the response is lost: reconcile to the durable state.
            committed=control.publish(payload_d | {'test_fault':'after_commit'})
            self.assertEqual(committed['revision'],3);self.assertEqual(count(),5)
            rebuilt=candidate('rebuilt',events+[extra,later])
            accepted=control.publish(prepare_request(rebuilt,control.state()))
            self.assertEqual(count(),5)
            facets=int(query('SELECT (COUNT(DISTINCT ?f) AS ?n) WHERE { ?s <https://ontology.unifiedcyberontology.org/uco/core/hasFacet> ?f }')['results']['bindings'][0]['n']['value'])
            self.assertEqual(facets,9,'Snapshot replacement must not accumulate blank-node facets')
            persisted=restart();self.assertEqual(persisted['revision'],accepted['revision'])
            self.assertEqual(persisted['candidate_id'],accepted['candidate_id']);self.assertEqual(persisted['integrity'],accepted['integrity'])
            self.assertEqual(count(),5);assert_private()
            self.assertTrue(query('ASK { <https://example.org/honeypot/evidence/AuthenticationAccepted> a <https://example.org/honeypot/evidence/AuthenticationOutcome> }')['boolean'])
            # Public service remains query-only after replacement/restart.
            req=Request(origin+'/ds/sparql',data=b'INSERT DATA { <urn:forbidden> <urn:p> <urn:o> }',headers={'Content-Type':'application/sparql-update'})
            with self.assertRaises(HTTPError):opener.open(req,timeout=10)
            self.assertFalse(query('ASK { <urn:forbidden> ?p ?o }')['boolean'])


if __name__ == '__main__':unittest.main()
