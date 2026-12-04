"""Explicit installation facts for the opt-in OpenCanary/Fuseki publication profile."""
from pathlib import Path
import json
import sys
from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDFS, XSD

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'semantic'))
from identity import infrastructure_uuids, uuid_v8

PROFILE = 'opencanary-fuseki-v1'
E = Namespace('https://example.org/honeypot/evidence/')
I = Namespace('https://example.org/honeypot/infrastructure/')
C = Namespace('https://ontology.unifiedcyberontology.org/uco/core/')
O = Namespace('https://ontology.unifiedcyberontology.org/uco/observable/')


def configured_publication():
    """Describe the pinned target configuration; never inspect or mutate a deployment."""
    capture = json.loads((ROOT / 'opencanary/opencanary.conf').read_text())
    enabled = {key for key, value in capture.items() if key.endswith('.enabled') and value}
    if enabled != {'ssh.enabled'}:
        raise ValueError('The direct RDF metadata profile requires SSH-only capture')
    return {'profile': PROFILE,
            'opencanary_version': json.loads((ROOT / 'opencanary/upstream.lock.json').read_text())['release'],
            'fuseki_version': json.loads((ROOT / 'fuseki/proof/upstream.lock.json').read_text())['version'],
            'ssh_banner': capture['ssh.version']}


def validate_publication(value):
    expected = configured_publication()
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError('publication requires the profile, pinned software versions and configured SSH banner')
    if value != expected:
        raise ValueError('publication facts disagree with the pinned OpenCanary/Fuseki configuration')
    return dict(value)


def render_facts(config, publication):
    publication = validate_publication(publication)
    base = f'https://{config["publication_authority"]}/data/deployments/{config["deployment_uuid"]}'
    deployment = URIRef(base)
    dataset = URIRef(base + '/datasets/' + uuid_v8(config['source_namespace_uuid'], 'dataset:logical-current-v1'))
    ids = infrastructure_uuids(config['deployment_uuid'], PROFILE)
    graph = Graph()
    for prefix, namespace in [('evidence', E), ('infra', I), ('core', C), ('observable', O)]:
        graph.bind(prefix, namespace)
    graph.add((deployment, RDF.type, I.HoneypotDeployment))
    graph.add((deployment, I.deploymentIdentifier, Literal(config['deployment_uuid'], datatype=XSD.string)))
    graph.add((dataset, RDF.type, E.SourceDataset))
    graph.add((dataset, E.sourceDeployment, deployment))
    graph.add((dataset, RDFS.label, Literal('Current RDF projection of registered native JSONL streams', lang='en')))
    for key, name, version in [
        ('OPENCANARY', 'OpenCanary', publication['opencanary_version']),
        ('FUSEKI', 'Apache Jena Fuseki', publication['fuseki_version']),
    ]:
        software = URIRef(base + '/software/' + ids[key + '_SOFTWARE_UUID'])
        facet = BNode()
        graph.add((deployment, I.hasSoftware, software))
        graph.add((software, RDF.type, O.Software))
        graph.add((software, C.name, Literal(name, datatype=XSD.string)))
        graph.add((software, C.hasFacet, facet))
        graph.add((facet, RDF.type, O.SoftwareFacet))
        graph.add((facet, O.version, Literal(version, datatype=XSD.string)))
    environment = URIRef(base + '/environments/' + ids['PRESENTED_ENVIRONMENT_UUID'])
    graph.add((deployment, I.presentsEnvironment, environment))
    graph.add((environment, RDF.type, I.PresentedEnvironment))
    graph.add((environment, C.name, Literal('Configured SSH service presentation', datatype=XSD.string)))
    graph.add((environment, C.description, Literal('Configured advertised SSH identification: ' + publication['ssh_banner'], datatype=XSD.string)))
    return graph


def validate_facts(graph, config, publication):
    expected = render_facts(config, publication)
    software = set(expected.subjects(RDF.type, O.Software))
    environments = set(expected.subjects(RDF.type, I.PresentedEnvironment))
    deployments = set(expected.subjects(RDF.type, I.HoneypotDeployment))
    datasets = set(expected.subjects(RDF.type, E.SourceDataset))
    for kind, identities in [(O.Software, software), (I.PresentedEnvironment, environments),
                             (I.HoneypotDeployment, deployments), (E.SourceDataset, datasets)]:
        if set(graph.subjects(RDF.type, kind)) != identities:
            raise ValueError('Unexpected deployment, dataset, installed software or presented environment identities')
    owners = {subject for subject in expected.subjects() if isinstance(subject, URIRef)}
    subjects = owners | {facet for owner in software for facet in graph.objects(owner, C.hasFacet)}
    actual = Graph()
    for subject in subjects:
        for triple in graph.triples((subject, None, None)):
            actual.add(triple)
    if not isomorphic(actual, expected):
        raise ValueError('Installation facts, versions, facet structure or persona disagree with configuration')
