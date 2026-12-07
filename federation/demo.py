"""Reproducible, isolated SPARQL SERVICE demonstration over Ontop and Fuseki."""
import argparse
import csv
import hashlib
import io
import json
import os
import re
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
import shutil

from source import digest, snapshot_config, stage_snapshot

ROOT = Path(__file__).resolve().parents[1]
QUERIES = Path(__file__).with_name('queries')
DEFAULT = Path(__file__).with_name('generated')/'demo'
COWRIE_DEPLOYMENT = 'https://cowrie-federation.test/data/deployments/5dc6ee46-12a8-421c-b901-1ae2d69aca1f'
CANARY_DEPLOYMENT = 'https://opencanary-federation.test/data/deployments/bd8fb83d-e63b-45f1-9449-2687e4a36d9a'
OPENER = build_opener(ProxyHandler({}))


class DemoError(RuntimeError):pass


def write_json(path, value, private=False):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n')
    if private:path.chmod(0o600)


def http_query(url, text):
    request=Request(url,data=text.encode(),headers={'Content-Type':'application/sparql-query',
                                                  'Accept':'application/sparql-results+json'})
    try:
        with OPENER.open(request,timeout=35) as response:return json.load(response)
    except HTTPError as error:
        raise DemoError(f'HTTP {error.code} from {url}: '+error.read(1000).decode(errors='replace')) from error
    except (OSError, ValueError) as error:
        raise DemoError(f'Query failed at {url}: {error}') from error


def rows(result):
    return [{key:value['value'] for key,value in row.items()} for row in result['results']['bindings']]


def table(result):
    names=result['head']['vars']; data=rows(result)
    output=io.StringIO();writer=csv.writer(output,delimiter='\t',lineterminator='\n')
    writer.writerow(names)
    for row in data:writer.writerow([row.get(key,'[unbound]') for key in names])
    return output.getvalue()


class Demo:
    def __init__(self, directory):
        self.directory=Path(directory).resolve()
        self.env={k:v for k,v in os.environ.items() if not k.startswith('COMPOSE_')}

    def state(self):
        try:state=json.loads((self.directory/'state.json').read_text())
        except (OSError,ValueError) as error:raise DemoError('No valid demo state; run start with a new directory first') from error
        if not re.fullmatch(r'honey-federation-[0-9a-f]{12}',state['project']):
            raise DemoError('Refusing to operate on a non-demonstration project')
        return state

    def compose(self,*args,check=True):
        state=self.state()
        command=['docker','compose','--env-file',str(self.directory/'compose.env'),'-p',state['project'],
                 '-f',str(self.directory/'compose.json'),*args]
        result=subprocess.run(command,cwd=ROOT,env=self.env,capture_output=True,text=True,timeout=900)
        with (self.directory/'compose.log').open('a') as stream:
            stream.write('\nCOMMAND: '+' '.join(args)+'\n'+result.stdout+result.stderr)
        if result.returncode and check:
            raise DemoError(f'Compose {args[0]} failed ({result.returncode}); see {self.directory/"compose.log"}')
        return result

    def start(self,honey,ports,mode="fixture",snapshot=None,interface_port=0):
        honey=Path(honey).resolve()
        required=['semantic/identity.py','semantic/mapping.ttl','semantic/facts.ttl','semantic/database-role.sql',
                  'semantic/tests/fixture.sql','semantic/Dockerfile','postgres/schema.sql']
        for name in required:
            if not (honey/name).is_file():raise DemoError(f'Missing original honey source: {honey/name}')
        metadata=files=None
        if mode=='snapshot':
            if snapshot is None:raise DemoError('Snapshot mode requires --snapshot metadata.json')
            try:metadata,files=snapshot_config(snapshot)
            except (ValueError,TypeError,KeyError) as error:raise DemoError(str(error)) from error
        elif snapshot is not None:raise DemoError('--snapshot requires --mode snapshot')
        source=(honey/'semantic/tests/fixture.sql').read_bytes()
        reference=json.loads((ROOT/'opencanary/fixtures/cowrie-reference.json').read_text())
        if mode=='fixture' and hashlib.sha256(source).hexdigest()!=reference['source_sha256']:
            raise DemoError('Cowrie fixture differs from the reviewed reference; review expected results before running')
        if self.directory.exists():raise DemoError('Demo directory already exists; use status/run/stop or choose a NEW directory')
        subprocess.run([sys.executable,str(ROOT/'fuseki/proof/prepare.py')],cwd=ROOT,check=True)
        reservations=[]
        try:
            for port in [*ports,interface_port]:
                if not 0<=port<=65535:raise DemoError('Ports must be between 0 and 65535')
                sock=socket.socket();sock.bind(('127.0.0.1',port));reservations.append(sock)
            selected=[sock.getsockname()[1] for sock in reservations]
            self.directory.mkdir(mode=0o700,parents=True)
            (self.directory/'compose.env').write_text('')
            project='honey-federation-'+uuid.uuid4().hex[:12]
            endpoints=dict(zip(['cowrie','opencanary','coordinator'],[
                f'http://127.0.0.1:{selected[0]}/sparql',f'http://127.0.0.1:{selected[1]}/ds/sparql',
                f'http://127.0.0.1:{selected[2]}/federation/sparql']))
            provenance={name:hashlib.sha256((honey/name).read_bytes()).hexdigest() for name in required}
            state={'runtime_version':2,'mode':mode,'project':project,'status':'starting','endpoints':endpoints,'honey_repository':str(honey),
                   'honey_revision':subprocess.check_output(['git','-C',str(honey),'rev-parse','HEAD'],text=True).strip(),
                   'honey_source_sha256':provenance,'cowrie_deployment':COWRIE_DEPLOYMENT,'canary_deployment':CANARY_DEPLOYMENT}
            state['source_metadata']={'kind':'synthetic-fixture','data_origin':'synthetic','label':'Controlled Cowrie SQL fixture'} if mode=='fixture' else {'kind':'database-snapshot','label':'Cowrie database snapshot',**{key:value for key,value in metadata.items() if key not in {'archive','mapping','facts'}}}
            state['created_at']=datetime.now(timezone.utc).isoformat()
            state['interface_url']=f'http://127.0.0.1:{selected[3]}/'
            write_json(self.directory/'state.json',state)
            (self.directory/'endpoints.env').write_text(''.join(f'{key.upper()}_URL={value}\n' for key,value in endpoints.items())+'INTERFACE_URL='+state['interface_url']+'\n')
            # Preparation uses only the published ontology cache; vocabulary IRIs remain unchanged.
            rendered=self.directory/'cowrie-rendered'
            if mode=='fixture':
                subprocess.run([sys.executable,str(honey/'semantic/identity.py'),'--render','--host','cowrie-federation.test',
                    '--deployment','5dc6ee46-12a8-421c-b901-1ae2d69aca1f','--namespace','80cead13-5025-4ead-a92c-9665ff343342',
                    '--output',str(rendered)],cwd=ROOT,check=True)
                inputs=self.directory/'source-inputs';inputs.mkdir(mode=0o700)
                for name,file in [('schema.sql',honey/'postgres/schema.sql'),('fixture.sql',honey/'semantic/tests/fixture.sql')]:
                    shutil.copyfile(file,inputs/name);(inputs/name).chmod(0o600)
                state['source_fingerprint']=hashlib.sha256((digest(inputs/'schema.sql')+digest(inputs/'fixture.sql')).encode()).hexdigest()
            else:
                hashes=stage_snapshot(metadata,files,self.directory/'source-inputs')
                rendered.mkdir(mode=0o755)
                for name in ['mapping.ttl','facts.ttl']:shutil.copyfile(self.directory/'source-inputs'/name,rendered/name)
                state['cowrie_deployment']='https://'+metadata['publication_authority']+'/data/deployments/'+metadata['deployment_uuid']
                state['source_fingerprint']=hashlib.sha256(json.dumps({'metadata':metadata,'files':hashes},sort_keys=True).encode()).hexdigest()
            for file in rendered.glob('*.ttl'):file.chmod(0o644)
            state['runtime_input_sha256']={str(file.relative_to(self.directory)):digest(file)
                for file in [*rendered.glob('*.ttl'),*(self.directory/'source-inputs').glob('*.sql')]}
            state['runtime_input_sha256']['init-source.sh']=digest(ROOT/'federation/init-source.sh')
            shutil.copyfile(ROOT/'federation/init-source.sh',self.directory/'init-source.sh')
            (self.directory/'init-source.sh').chmod(0o644)
            state['database_password']=secrets.token_hex(24)
            state['reader_password']=secrets.token_hex(24)
            write_json(self.directory/'state.json',state,private=True)
            (rendered/'ontop.properties').write_text(f'''# Project-local credentials only.
jdbc.url=jdbc:postgresql://cowrie-db:5432/semantic_test?ApplicationName=honey-federation-demo&readOnly=true&readOnlyMode=always
jdbc.driver=org.postgresql.Driver
jdbc.user=honey_semantic
jdbc.password={state["reader_password"]}
ontop.allowRetrievingBlackBoxViewMetadataFromDB=true
''')
            (self.directory/'artificial-inputs').mkdir(mode=0o755)
            shutil.copyfile(ROOT/'opencanary/fixtures/events.jsonl',self.directory/'artificial-inputs/events.jsonl')
            (self.directory/'artificial-inputs/events.jsonl').chmod(0o644)
            manifest=json.loads((ROOT/'opencanary/fixtures/manifest.json').read_text())
            manifest['publication_authority']='opencanary-federation.test'
            manifest['streams'][0]['path']='/fixtures/events.jsonl'
            write_json(self.directory/'canary-manifest.json',manifest)
            (self.directory/'canary-manifest.json').chmod(0o644)
            for name in ['canary-manifest.json','artificial-inputs/events.jsonl']:
                state['runtime_input_sha256'][name]=digest(self.directory/name)
            state['runtime_input_sha256']['cowrie-rendered/ontop.properties']=digest(rendered/'ontop.properties')
            write_json(self.directory/'state.json',state,private=True)
            if mode=='snapshot':
                subprocess.run([sys.executable,str(honey/'semantic/check_config.py'),'--mapping',str(rendered/'mapping.ttl'),'--facts',str(rendered/'facts.ttl'),'--properties',str(rendered/'ontop.properties'),'--target-host',metadata['publication_authority']],check=True,cwd=ROOT)
            self.configure(honey,selected,secrets.token_hex(32))
        finally:
            for sock in reservations:sock.close()
        self.up(build=True)

    def up(self,build=False):
        state=self.state()
        if not (self.directory/'compose.json').is_file():raise DemoError('Runtime preparation did not complete; inspect inputs and use a new directory')
        if state.get('runtime_version')!=2:raise DemoError('Legacy demo directory: use the legacy launcher to clean up or create a new runtime directory')
        for name,expected in state['honey_source_sha256'].items():
            if digest(Path(state['honey_repository'])/name)!=expected:
                raise DemoError('Original honey source changed; use a new demonstration directory')
        for name,expected in state['runtime_input_sha256'].items():
            if digest(self.directory/name)!=expected:raise DemoError('Staged input changed; create a new runtime directory')
        added_interface=self.ensure_interface()
        print('Starting persistent federation runtime; build='+str(build),flush=True)
        try:
            if build:self.compose('build','cowrie-ontop','opencanary-fuseki','publisher','coordinator','interface')
            elif added_interface:self.compose('build','interface')
            self.compose('up','-d','cowrie-ontop','opencanary-fuseki','coordinator','interface')
            self.wait_ready()
            control=self.compose('run','--rm','--no-deps','--entrypoint','python','publisher','-c',
                "import sys,os,json;sys.path.insert(0,'/app/opencanary');from publish_snapshot import Control;print(json.dumps(Control('http://opencanary-fuseki:3031',os.environ['SNAPSHOT_TOKEN']).state()))")
            accepted=json.loads(control.stdout)
            if accepted['revision']==0:
                published=self.compose('run','--rm','publisher','--manifest','/config/manifest.json',
                    '--output','/candidates/federation-'+uuid.uuid4().hex[:8],'--control-url','http://opencanary-fuseki:3031')
                accepted=json.loads(published.stdout)
                write_json(self.directory/'publication.json',accepted)
            else:
                manifest=json.loads((self.directory/'canary-manifest.json').read_text())
                expected={key:manifest[key] for key in ['contract_version','publication_authority','deployment_uuid','source_namespace_uuid']}
                if accepted['integrity']['binding']!=expected:raise DemoError('Accepted RDF publication belongs to different source identities')
                print('OpenCanary snapshot already published; preserving accepted revision '+str(accepted['revision']))
            self.check_sources()
            state=self.state()
            public={'cowrie':state['source_metadata'],'opencanary':{'kind':'synthetic-jsonl','label':'Artificial OpenCanary SSH events'},'endpoints':state['endpoints']}
            write_json(self.directory/'sources.json',public)
            self.publish_interface_metadata(accepted.get('revision',1))
            self.wait_interface()
            state['status']='running';write_json(self.directory/'state.json',state,private=True)
            print('Both source endpoints and the empty federation coordinator are ready.',flush=True)
            self.status()
        except Exception:
            print('Startup failed; generated state/logs retained. Run stop to remove only this demo project.',file=sys.stderr)
            raise

    def configure(self,honey,ports,token):
        def bind(source,target):return {'type':'bind','source':str(source),'target':target,'read_only':True,'bind':{'create_host_path':False}}
        root=ROOT; d=self.directory;state=self.state()
        cache = root / 'semantic/cache'
        catalog = ET.parse(cache / 'catalog.xml')
        entry = catalog.find("{urn:oasis:names:tc:entity:xmlns:xml:catalog}uri[@name='https://w3id.org/honeystuff/']")
        filename = entry.get('uri', '') if entry is not None else ''
        if not filename or Path(filename).name != filename or not (cache / filename).is_file():
            raise DemoError('Missing cached Honeystuff entry point; run semantic/dependencies.py --offline')
        ontology = '/opt/ontop/cache/' + filename
        services={
          'cowrie-db':{'image':'postgres:17','environment':{'POSTGRES_DB':'semantic_test','POSTGRES_USER':'fixture_admin','POSTGRES_PASSWORD':state['database_password']},
            'volumes':['cowrie-db:/var/lib/postgresql/data'],
            'healthcheck':{'test':['CMD-SHELL','pg_isready -U fixture_admin -d semantic_test'],'interval':'2s','timeout':'3s','retries':30}},
          'cowrie-reader':{'image':'postgres:17','environment':{'PGPASSWORD':state['database_password'],'SEMANTIC_DB_PASSWORD':state['reader_password']},
            'entrypoint':['psql'],'command':['-h','cowrie-db','-U','fixture_admin','-d','semantic_test','-v','db=semantic_test','-f','/role.sql'],
            'volumes':[bind(honey/'semantic/database-role.sql','/role.sql')], 'depends_on':{'cowrie-init':{'condition':'service_completed_successfully'}}},
          'cowrie-ontop':{'build':{'context':str(honey/'semantic'),'dockerfile':'Dockerfile'},'image':'honey-federation-ontop:5.5.0',
            'environment':{'ONTOP_JAVA_ARGS':'-Dserver.address=0.0.0.0 -Djava.net.preferIPv4Stack=true'},
            'command':['--port=8380','--mapping=/opt/ontop/input/mapping.ttl','--ontology='+ontology,
                       '--xml-catalog=/opt/ontop/cache/catalog.xml','--facts=/opt/ontop/input/facts.ttl',
                       '--properties=/opt/ontop/input/ontop.properties','--disable-portal-page'],
            'volumes':[bind(d/'cowrie-rendered','/opt/ontop/input'),bind(root/'semantic/cache','/opt/ontop/cache')],
            'ports':[f'127.0.0.1:{ports[0]}:8380'],'depends_on':{'cowrie-reader':{'condition':'service_completed_successfully'}}},
          'opencanary-fuseki':{'build':{'context':str(root),'dockerfile':'fuseki/publication/Dockerfile'},'image':'honey-federation-opencanary:6.3.0',
            'user':'10001:10001','read_only':True,'tmpfs':['/tmp'],'cap_drop':['ALL'],'security_opt':['no-new-privileges:true'],
            'environment':{'SNAPSHOT_TOKEN':token,'ALLOW_TEST_FAULTS':'0'},'command':['/input/imports.json','/data/db'],
            'volumes':['canary-rdf:/data',bind(root/'fuseki/proof/generated','/input'),bind(root/'semantic/cache','/cache')],
            'ports':[f'127.0.0.1:{ports[1]}:3030']},
          'publisher':{'profiles':['admin'],'build':{'context':str(root),'dockerfile':'opencanary/Dockerfile.publisher'},'image':'honey-federation-publisher:local',
            'user':'10001:10001','read_only':True,'tmpfs':['/tmp'],'environment':{'SNAPSHOT_TOKEN':token},
            'volumes':['canary-candidates:/candidates',bind(d/'canary-manifest.json','/config/manifest.json'),bind(d/'artificial-inputs','/fixtures')]},
          'coordinator':{'build':{'context':str(root),'dockerfile':'federation/Dockerfile'},'image':'honey-federation-coordinator:6.3.0',
            'user':'10001:10001','read_only':True,'tmpfs':['/tmp'],'cap_drop':['ALL'],'security_opt':['no-new-privileges:true'],
            'ports':[f'127.0.0.1:{ports[2]}:3030']}}
        services['cowrie-init']={'image':'postgres:17','entrypoint':['bash','/init-source.sh'],
            'environment':{'PGHOST':'cowrie-db','PGDATABASE':'semantic_test','PGUSER':'fixture_admin',
                'PGPASSWORD':state['database_password'],'SOURCE_MODE':state['mode'],
                'SOURCE_FINGERPRINT':state['source_fingerprint'],
                'ARCHIVE_SHA256':state['source_metadata'].get('archive_sha256','')},
            'volumes':[bind(d/'source-inputs','/source'),bind(d/'init-source.sh','/init-source.sh')],
            'depends_on':{'cowrie-db':{'condition':'service_healthy'}}}
        services['interface']=self.interface_service(state['interface_url'])
        write_json(d/'compose.json',{'services':services,'networks':{'default':{'driver':'bridge'}},
                    'volumes':{'cowrie-db':{},'canary-rdf':{},'canary-candidates':{}}},private=True)

    def interface_service(self,url):
        port=url.rsplit(':',1)[1].rstrip('/')
        return {'build':{'context':str(ROOT),'dockerfile':'federation/web/Dockerfile'},
            'image':'honey-federation-interface:local','user':'101:101','read_only':True,
            'tmpfs':['/tmp:uid=101,gid=101,mode=0700'],'cap_drop':['ALL'],
            'security_opt':['no-new-privileges:true'],'ports':[f'127.0.0.1:{port}:8080'],
            'volumes':[{'type':'bind','source':str(self.directory/'web-public'),'target':'/public','read_only':True,'bind':{'create_host_path':False}}],
            'depends_on':{'coordinator':{'condition':'service_started'}}}

    def ensure_interface(self):
        state=self.state();compose=json.loads((self.directory/'compose.json').read_text())
        added='interface' not in compose['services']
        if not state.get('interface_url'):
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));state['interface_url']=f'http://127.0.0.1:{sock.getsockname()[1]}/'
            write_json(self.directory/'state.json',state,private=True)
            with (self.directory/'endpoints.env').open('a') as stream:stream.write('INTERFACE_URL='+state['interface_url']+'\n')
        compose['services']['interface']=self.interface_service(state['interface_url'])
        write_json(self.directory/'compose.json',compose,private=True)
        public=self.directory/'web-public';public.mkdir(mode=0o755,exist_ok=True)
        queries=public/'examples';queries.mkdir(mode=0o755,exist_ok=True)
        titles=[('Shared credentials','Find equal presented values across two deployments; preserve separate occurrences.'),
            ('Authentication counts','Compare attempts and the availability of outcome and session information.'),
            ('Source address context','Keep optional values and follow complete network facets inside each source.'),
            ('Credential inventory','List shared and source-only complete credential pairs.'),
            ('Mandatory-field counterexample','See how requiring unsupported fields excludes OpenCanary attempts.')]
        catalog=[]
        for path,(title,description) in zip(sorted(QUERIES.glob('*.rq')),titles,strict=True):
            shutil.copyfile(path,queries/path.name);(queries/path.name).chmod(0o644)
            catalog.append({'id':path.name[:2],'file':path.name,'title':title,'description':description})
        write_json(public/'examples.json',catalog)
        self.publish_interface_metadata()
        return added

    def publish_interface_metadata(self,revision=None):
        state=self.state()
        metadata=state['source_metadata'];counts={}
        if (self.directory/'source-checks.json').exists():counts=json.loads((self.directory/'source-checks.json').read_text())
        cowrie={key:metadata[key] for key in ['kind','label','data_origin','captured_at','postgres_major','ontop_version'] if key in metadata}
        cowrie['deployment_iri']=state['cowrie_deployment']
        canary={'kind':'synthetic-jsonl','label':'Artificial OpenCanary SSH events','data_origin':'synthetic',
                'deployment_iri':state['canary_deployment']}
        for name,item in [('cowrie',cowrie),('opencanary',canary)]:
            if name in counts:item['authentication_count']=counts[name]
        if revision is not None:canary['publication_revision']=revision
        public=self.directory/'web-public'
        temporary=public/'sources.json.tmp'
        write_json(temporary,{'cowrie':cowrie,'opencanary':canary})
        temporary.chmod(0o644);temporary.replace(public/'sources.json')

    def wait_interface(self):
        url=self.state()['interface_url']+'api/sparql';deadline=time.monotonic()+60
        query='ASK { SERVICE <http://cowrie-ontop:8380/sparql> { } SERVICE <http://opencanary-fuseki:3030/ds/sparql> { } }'
        while True:
            try:
                if http_query(url,query)['boolean']:return
            except DemoError:pass
            if time.monotonic()>deadline:raise DemoError('Interface query proxy did not become ready')
            time.sleep(.5)

    def wait_ready(self, names=None):
        endpoints=self.state()['endpoints'];pending=set(names or endpoints)
        deadline=time.monotonic()+240
        print('Waiting for '+', '.join(sorted(pending))+'...',flush=True)
        while pending:
            for name in list(pending):
                try:
                    if http_query(endpoints[name],'ASK {}')['boolean']:
                        pending.remove(name);print('Ready: '+name,flush=True)
                except DemoError:pass
            if pending:
                if time.monotonic()>deadline:raise DemoError('Timed out waiting for '+', '.join(sorted(pending))+'; inspect compose.log and demo logs')
                time.sleep(1)

    def status(self):
        state=self.state()
        if state.get('interface_url'):print('Web interface: '+state['interface_url'])
        print('Project: '+state['project'])
        for name,url in state['endpoints'].items():print(name+': '+url)
        print('State: '+state['status'])
        print('Source mode: '+state.get('mode','legacy fixture'))

    def query(self,name):
        path=next((p for p in sorted(QUERIES.glob('*.rq')) if p.stem==name or p.name==name or p.stem.startswith(name+'-')),None)
        if path is None:raise DemoError('Choose one of: '+', '.join(p.stem for p in sorted(QUERIES.glob('*.rq'))))
        result=http_query(self.state()['endpoints']['coordinator'],path.read_text())
        print(table(result),end='');return result

    def run(self):
        state=self.state();results={}
        empty=rows(http_query(state['endpoints']['coordinator'],'SELECT (COUNT(*) AS ?triples) WHERE { ?s ?p ?o }'))
        if empty!=[{'triples':'0'}]:raise DemoError('Coordinator local graph is not empty')
        for path in sorted(QUERIES.glob('*.rq')):
            print('\n'+path.stem,flush=True)
            result=self.query(path.stem);results[path.stem]=result
        if state.get('mode','fixture')=='fixture':validate_results(results,state)
        else:self.check_sources()
        after=rows(http_query(state['endpoints']['coordinator'],'SELECT (COUNT(*) AS ?triples) WHERE { ?s ?p ?o }'))
        if after!=empty:raise DemoError('Coordinator local graph changed during federation')
        out=self.directory/'results';out.mkdir(exist_ok=True)
        for name,result in results.items():
            write_json(out/(name+'.json'),result)
            (out/(name+'.tsv')).write_text(table(result))
        report={'status':'passed','coordinator_local_triples':0,'source_authentication_counts':{'Cowrie':0,'OpenCanary':0,**{r['source']:int(r['attempts']) for r in rows(results['02-counts-by-deployment'])}},
                'shared_pair_count':len(rows(results['01-shared-credentials'])),'mode':state.get('mode','fixture'),
                'queries':{name:len(rows(result)) for name,result in results.items()},
                'honey_revision':state['honey_revision'],'honey_source_sha256':state['honey_source_sha256'],
                'source_metadata':state.get('source_metadata',{'kind':'legacy-fixture'}),
                'source_fingerprint':state.get('source_fingerprint'),
                'canary_fixture_sha256':digest(self.directory/'artificial-inputs/events.jsonl') if state.get('runtime_version')==2 else digest(ROOT/'opencanary/fixtures/events.jsonl'),
                'query_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in QUERIES.glob('*.rq')},
                'ontology_import_sha256':json.loads((ROOT/'fuseki/proof/generated/imports.json').read_text()),
                'software_versions':{'Ontop':'5.5.0','Fuseki':'6.3.0','PostgreSQL':'17'}}
        write_json(out/'verification.json',report)
        print('\nPASS: fixture federation results verified.' if state.get('mode','fixture')=='fixture' else '\nPASS: snapshot source identities and queries verified; observed results saved without fixture-count assumptions.')
        print('Machine-readable results: '+str(out))
        return report

    def prove_failure(self):
        endpoint=self.state()['endpoints']['coordinator'];query=(QUERIES/'01-shared-credentials.rq').read_text()
        baseline=rows(http_query(endpoint,query))
        if not baseline:
            query=(QUERIES/'02-counts-by-deployment.rq').read_text()
            baseline=rows(http_query(endpoint,query))
        print('Stopping ONLY this demo\'s OpenCanary endpoint; the non-SILENT federated query must fail.',flush=True)
        self.compose('stop','opencanary-fuseki')
        failure=None
        try:
            try:http_query(endpoint,query)
            except DemoError as error:failure=str(error)
        finally:
            self.compose('up','-d','opencanary-fuseki');self.wait_ready(['opencanary'])
        if failure is None:raise DemoError('Federated query unexpectedly succeeded with one source unavailable')
        deadline=time.monotonic()+60
        while True:
            try:
                recovered=rows(http_query(endpoint,query))
                if recovered==baseline:break
            except DemoError:pass
            if time.monotonic()>deadline:raise DemoError('Shared pair not recovered through coordinator after restoring source')
            time.sleep(.5)
        proof={'status':'passed','unavailable_source':'opencanary-fuseki','query_failed':True,
               'error':failure,'rows_after_restart':len(recovered)}
        out=self.directory/'results';out.mkdir(exist_ok=True);write_json(out/'source-failure-proof.json',proof)
        print('PASS: source outage caused a query error; restoring the endpoint restored the prior results.')
        return proof

    def logs(self):
        result=self.compose('logs','--no-color');print(result.stdout+result.stderr)

    def check_sources(self):
        state=self.state();observed={}
        for name,expected in [('cowrie',state['cowrie_deployment']),('opencanary',state['canary_deployment'])]:
            endpoint=state['endpoints'][name]
            pattern=f'PREFIX e: <https://w3id.org/honeystuff/evidence/> ASK {{ ?dataset a e:SourceDataset ; e:sourceDeployment <{expected}> }}'
            if not http_query(endpoint,pattern)['boolean']:raise DemoError(name+' source identity is not available')
            query='PREFIX e: <https://w3id.org/honeystuff/evidence/> SELECT (COUNT(DISTINCT ?o) AS ?attempts) WHERE { ?o a e:AuthenticationObservation }'
            observed[name]=int(rows(http_query(endpoint,query))[0]['attempts'])
        write_json(self.directory/'source-checks.json',observed)
        print('Source identities and authentication queries verified: '+str(observed))

    def stop(self):
        state=self.state();self.compose('--profile','admin','down','--remove-orphans')
        state['status']='stopped';write_json(self.directory/'state.json',state,private=True)
        print('Stopped ONLY '+state['project']+'; persistent volumes, configuration and results retained.')

    def reset(self,confirmed=False):
        if not confirmed:raise DemoError('Reset deletes this runtime database/RDF/candidate volumes; supply --yes explicitly')
        state=self.state();self.compose('--profile','admin','down','--volumes','--remove-orphans')
        remaining=subprocess.check_output(['docker','volume','ls','--filter','label=com.docker.compose.project='+state['project'],'--format','{{.Name}}'],env=self.env,text=True)
        if remaining.strip():raise DemoError('Some runtime volumes remain')
        state['status']='reset';write_json(self.directory/'state.json',state,private=True)
        print('Reset ONLY '+state['project']+' volumes; staged inputs and results retained. Run up to initialize again.')


def validate_results(results,state):
    def require(condition,message):
        if not condition:raise DemoError('Unexpected result: '+message)
    shared=rows(results['01-shared-credentials'])
    require(len(shared)==1,'one shared credential pair')
    require(shared[0]=={'username':'root','password':'synthetic-password','cowrieDeployment':state['cowrie_deployment'],
        'canaryDeployment':state['canary_deployment'],'cowrieAttempts':'1','canaryAttempts':'2'},'shared values and occurrence counts')
    counts={r['source']:r for r in rows(results['02-counts-by-deployment'])}
    require(set(counts)=={'Cowrie','OpenCanary'},'two independent deployments')
    for name,total,outcomes,sessions,deploy in [('Cowrie','4','3','3',state['cowrie_deployment']),('OpenCanary','6','0','0',state['canary_deployment'])]:
        require(counts[name]=={'source':name,'deployment':deploy,'attempts':total,'withOutcome':outcomes,'withSession':sessions},name+' counts')
    context=rows(results['03-source-address-context'])
    require(len(context)==10,'ten observations survive optional fields')
    for name,total,addressed in [('Cowrie',4,3),('OpenCanary',6,4)]:
        selected=[r for r in context if r['source']==name]
        require(len(selected)==total and sum('sourceAddress' in r for r in selected)==addressed,name+' source address coverage')
        for r in selected:
            if name=='OpenCanary':require('outcome' not in r and 'session' not in r,'no manufactured OpenCanary outcome/session')
            if r.get('username')=='root' and r.get('password')=='synthetic-password':
                require(r.get('sourceAddress')=='203.0.113.10',name+' shared-pair source address')
    inventory={(r['source'],r['username'],r['password'],r['attempts']) for r in rows(results['04-credential-inventory'])}
    require(inventory=={('Cowrie','root','wrong','1'),('Cowrie','root','synthetic-password','1'),
        ('OpenCanary','root','synthetic-password','2'),('OpenCanary','canary-only','demo-only-ç + & "','1')},'shared and source-only complete credentials')
    require(not rows(results['05-required-unsupported-fields']),'mandatory unsupported fields exclude OpenCanary observations')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,default=DEFAULT,help='Persistent demo state/results directory')
    sub=parser.add_subparsers(dest='action',required=True)
    start=sub.add_parser('start');start.add_argument('--honey',type=Path,default=ROOT.parent/'honey')
    start.add_argument('--mode',choices=['fixture','snapshot'],default='fixture')
    start.add_argument('--snapshot',type=Path,help='Snapshot metadata JSON; requires --mode snapshot')
    start.add_argument('--interface-port',type=int,default=0,help='Interface loopback port; 0 selects a free port')
    for name in ['cowrie','opencanary','coordinator']:start.add_argument('--'+name+'-port',type=int,default=0,help='0 selects a free loopback port')
    up=sub.add_parser('up');up.add_argument('--build',action='store_true')
    reset=sub.add_parser('reset');reset.add_argument('--yes',action='store_true')
    for action in ['status','run','prove-failure','logs','stop']:sub.add_parser(action)
    query=sub.add_parser('query');query.add_argument('name',help='Query number, filename or stem, e.g. 01')
    args=parser.parse_args();demo=Demo(args.directory)
    try:
        if args.action=='start':demo.start(args.honey,[args.cowrie_port,args.opencanary_port,args.coordinator_port],args.mode,args.snapshot,args.interface_port)
        elif args.action=='up':demo.up(args.build)
        elif args.action=='reset':demo.reset(args.yes)
        elif args.action=='prove-failure':demo.prove_failure()
        elif args.action=='query':demo.query(args.name)
        else:getattr(demo,args.action)()
    except (DemoError,OSError,ValueError,subprocess.SubprocessError) as error:
        parser.exit(2,f'Demonstration failed: {error}\n')
    return 0


if __name__=='__main__':raise SystemExit(main())
