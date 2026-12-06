"""Opt-in focused database restore/persistence test; uses only synthetic source data."""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo import Demo, ROOT, http_query, rows
from source import digest


@unittest.skipUnless(os.environ.get('HONEY_FEDERATION_RUNTIME_TEST')=='1','Requires Docker and prepared dependency cache')
class PersistentRuntime(unittest.TestCase):
    def test_fixture_restart_and_snapshot_restore(self):
        with tempfile.TemporaryDirectory(prefix='honey-runtime-test-') as temp:
            folder=Path(temp);fixture=Demo(folder/'fixture');snapshot=Demo(folder/'snapshot')
            runtimes=[]
            try:
                runtimes.append(fixture)
                fixture.start(ROOT.parent/'honey',[0,0,0])
                fixture.run()
                def sql(runtime,text):
                    return runtime.compose('exec','-T','cowrie-db','psql','-X','-U','fixture_admin','-d','semantic_test','-At','-v','ON_ERROR_STOP=1','-c',text).stdout.strip()
                def publication(runtime):
                    r=runtime.compose('run','--rm','--no-deps','--entrypoint','python','publisher','-c',
                        "import sys,os,json;sys.path.insert(0,'/app/opencanary');from publish_snapshot import Control;print(json.dumps(Control('http://opencanary-fuseki:3031',os.environ['SNAPSHOT_TOKEN']).state()))")
                    return json.loads(r.stdout)
                revision=publication(fixture)['revision']
                sql(fixture,"INSERT INTO auth (username,password,success) VALUES ('snapshot-only',NULL,false)")
                marker=sql(fixture,'SELECT * FROM _honey_federation_runtime.source')
                fixture.stop();fixture.up()
                self.assertEqual(sql(fixture,'SELECT COUNT(*) FROM auth'),'5')
                self.assertEqual(marker,sql(fixture,'SELECT * FROM _honey_federation_runtime.source'))
                self.assertEqual(revision,publication(fixture)['revision'])
                # A valid snapshot may have no credential overlap with OpenCanary.
                sql(fixture,"UPDATE auth SET password='snapshot-nonoverlap' WHERE password IS NOT NULL AND password<>''")
                archive=folder/'cowrie.dump';state=fixture.state()
                command=['docker','compose','--env-file',str(fixture.directory/'compose.env'),'-p',state['project'],'-f',str(fixture.directory/'compose.json'),
                    'exec','-T','cowrie-db','pg_dump','-U','fixture_admin','-d','semantic_test','-Fc','--no-owner','--no-acl','--exclude-schema=_honey_federation_runtime']
                with archive.open('wb') as stream:subprocess.run(command,stdout=stream,stderr=subprocess.PIPE,env=fixture.env,check=True)
                archive.chmod(0o600)
                metadata={'format_version':1,'data_origin':'synthetic','archive':'cowrie.dump','archive_sha256':digest(archive),
                    'captured_at':datetime.now(timezone.utc).isoformat(),'postgres_major':17,'ontop_version':'5.5.0',
                    'publication_authority':'cowrie-federation.test','deployment_uuid':'5dc6ee46-12a8-421c-b901-1ae2d69aca1f',
                    'source_namespace_uuid':'80cead13-5025-4ead-a92c-9665ff343342','mapping':'mapping.ttl','facts':'facts.ttl','code_revision':'synthetic-runtime-validation'}
                for name in ['mapping.ttl','facts.ttl']:shutil.copyfile(fixture.directory/'cowrie-rendered'/name,folder/name)
                (folder/'snapshot.json').write_text(json.dumps(metadata))
                runtimes.append(snapshot)
                snapshot.start(ROOT.parent/'honey',[0,0,0],mode='snapshot',snapshot=folder/'snapshot.json')
                result=snapshot.run();self.assertEqual(result['source_authentication_counts'],{'Cowrie':5,'OpenCanary':6})
                self.assertEqual(result['shared_pair_count'],0)
                self.assertEqual(sql(snapshot,'SELECT COUNT(*) FROM auth'),'5')
                identity=snapshot.state()['cowrie_deployment']
                self.assertEqual(identity,state['cowrie_deployment'])
                self.assertEqual(snapshot.state()['source_metadata']['data_origin'],'synthetic')
                revision=publication(snapshot)['revision']
                snapshot.stop();snapshot.up()
                self.assertEqual(sql(snapshot,'SELECT COUNT(*) FROM auth'),'5')
                self.assertEqual(revision,publication(snapshot)['revision'])
                snapshot.prove_failure()
                snapshot.reset(confirmed=True);snapshot.up()
                self.assertEqual(sql(snapshot,'SELECT COUNT(*) FROM auth'),'5')
                print('PASS: fixture persistence, custom archive restore, source identity, zero-overlap queries, RDF revision persistence, explicit reset.',flush=True)
            finally:
                for runtime in reversed(runtimes):
                    if (runtime.directory/'compose.json').exists():runtime.reset(confirmed=True)
