"""Validate and stage explicitly identified PostgreSQL snapshots, without credentials."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import uuid
from urllib.parse import urlsplit


def digest(path):
    sha=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):sha.update(block)
    return sha.hexdigest()


def snapshot_config(path):
    path=Path(path).resolve();value=json.loads(path.read_text())
    required={'format_version','archive','archive_sha256','captured_at','postgres_major','ontop_version',
              'deployment_uuid','source_namespace_uuid','publication_authority','mapping','facts','code_revision','data_origin'}
    if not isinstance(value,dict) or set(value)!=required or type(value['format_version']) is not int or value['format_version']!=1:
        raise ValueError('Snapshot metadata must contain exactly the documented version-1 fields')
    for key in required-{'format_version','postgres_major'}:
        if not isinstance(value[key],str) or not value[key]:raise ValueError(key+' must be a nonempty string')
    if type(value['postgres_major']) is not int or value['postgres_major']!=17 or value['ontop_version']!='5.5.0':
        raise ValueError('This runtime supports PostgreSQL 17 and Ontop 5.5.0 snapshots')
    if value['data_origin'] not in {'captured','synthetic'}:raise ValueError('data_origin must be captured or synthetic')
    import re
    if not re.fullmatch('[0-9a-f]{64}',value['archive_sha256']):raise ValueError('Invalid archive SHA-256')
    if not isinstance(value['code_revision'],str) or not value['code_revision'].strip():raise ValueError('code_revision is required')
    when=datetime.fromisoformat(value['captured_at'].replace('Z','+00:00'))
    if when.tzinfo is None:raise ValueError('captured_at requires a timezone')
    for key in ['deployment_uuid','source_namespace_uuid']:
        if str(uuid.UUID(value[key]))!=value[key]:raise ValueError('Snapshot UUIDs must be canonical')
    host=value['publication_authority'];url=urlsplit('https://'+host)
    if not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?',host) or not url.hostname or (url.port is not None and not 1<=url.port<=65535):
        raise ValueError('Invalid snapshot publication authority')
    files={key:(path.parent/value[key]).resolve() for key in ['archive','mapping','facts']}
    for file in files.values():
        if not file.is_file():raise ValueError('Missing snapshot input: '+str(file))
    with files['archive'].open('rb') as stream:
        if stream.read(5)!=b'PGDMP':raise ValueError('Use a pg_dump custom-format archive (-Fc), including schema and data')
    # The rendered files must retain the original source identity and contain no markers.
    from rdflib import Graph,Namespace,RDF,URIRef
    infra=Namespace('https://example.org/honeypot/infrastructure/')
    evidence=Namespace('https://example.org/honeypot/evidence/')
    import sys
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'semantic'))
    from identity import uuid_v8
    graph=Graph().parse(files['facts'],format='turtle')
    deployment=URIRef('https://'+host+'/data/deployments/'+value['deployment_uuid'])
    dataset=URIRef(str(deployment)+'/datasets/'+uuid_v8(value['source_namespace_uuid'],'dataset:logical-current-v1'))
    if set(graph.subjects(RDF.type,infra.HoneypotDeployment))!={deployment} or (dataset,evidence.sourceDeployment,deployment) not in graph:
        raise ValueError('Snapshot facts disagree with deployment/source identities')
    for key in ['mapping','facts']:
        text=files[key].read_text()
        if re.search(r'__[A-Z][A-Z0-9_]*__',text):raise ValueError('Snapshot requires rendered mapping/facts without template markers')
    mapping=files['mapping'].read_text()
    if str(deployment) not in mapping or uuid.UUID(value['source_namespace_uuid']).hex not in mapping:
        raise ValueError('Snapshot mapping disagrees with deployment/source identities')
    return value,files


def stage_snapshot(metadata,files,directory):
    directory.mkdir(mode=0o700)
    for key,name in [('archive','cowrie.dump'),('mapping','mapping.ttl'),('facts','facts.ttl')]:
        target=directory/name;shutil.copyfile(files[key],target);target.chmod(0o600)
    if digest(directory/'cowrie.dump')!=metadata['archive_sha256']:
        raise ValueError('Copied snapshot archive does not match its SHA-256')
    return {key:digest(directory/name) for key,name in [('archive','cowrie.dump'),('mapping','mapping.ttl'),('facts','facts.ttl')]}
