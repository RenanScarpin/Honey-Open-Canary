"""Check manually maintained publication files offline; never rewrite them."""

import argparse
from pathlib import Path
import re
from urllib.parse import urlsplit
import uuid

from rdflib import BNode, Graph, Namespace, RDF, URIRef

from identity import infrastructure_uuids, uuid_v8


EVIDENCE = Namespace("https://example.org/honeypot/evidence/")
INFRA = Namespace("https://example.org/honeypot/infrastructure/")
INTER = Namespace("https://example.org/honeypot/interaction/")
RR = Namespace("http://www.w3.org/ns/r2rml#")
CORE = Namespace("https://ontology.unifiedcyberontology.org/uco/core/")
OBSERVABLE = Namespace("https://ontology.unifiedcyberontology.org/uco/observable/")


def single(values, description):
    values = set(values)
    if len(values) != 1:
        raise ValueError(f"Expected exactly one {description}")
    return next(iter(values))


def validate_configuration(mapping_path, facts_path, properties_path, target_host=None):
    for path in [mapping_path, facts_path, properties_path]:
        content = "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith(("#", "!")))
        if re.search(r"__[A-Z_]+__", content):
            raise ValueError(f"Unfilled configuration markers in {path.name}")

    mapping, facts = Graph().parse(mapping_path, format="turtle"), Graph().parse(facts_path, format="turtle")
    deployment = single(facts.subjects(RDF.type, INFRA.HoneypotDeployment), "deployment")
    address = urlsplit(str(deployment))
    match = re.fullmatch(r"/data/deployments/([0-9a-f-]+)", address.path)
    if address.scheme != "https" or not address.hostname or address.username or address.query or address.fragment or not match:
        raise ValueError("Invalid HTTPS deployment IRI")
    deployment_id = str(uuid.UUID(match[1]))
    if str(single(facts.objects(deployment, INFRA.deploymentIdentifier), "deployment identifier")) != deployment_id:
        raise ValueError("Deployment literal and IRI disagree")
    if target_host and address.netloc != target_host:
        raise ValueError("Deployment IRI does not match TARGET_HOST")

    scopes = []
    for pair in mapping.subjects(RR.predicate, INTER.sessionScope):
        scopes.extend(mapping.objects(pair, RR.object))
        for obj in mapping.objects(pair, RR.objectMap):
            scopes.extend(mapping.objects(obj, RR.constant))
    namespace = uuid.UUID(str(single(scopes, "source namespace")))
    dataset = single(facts.subjects(RDF.type, EVIDENCE.SourceDataset), "logical dataset")
    expected_dataset = str(deployment) + "/datasets/" + uuid_v8(namespace, "dataset:logical-current-v1")
    if str(dataset) != expected_dataset:
        raise ValueError("Dataset IRI does not match the source namespace")
    if set(facts.objects(dataset, EVIDENCE.sourceDeployment)) != {deployment}:
        raise ValueError("Dataset origin does not match the deployment")

    identities = infrastructure_uuids(deployment_id)
    # Validate the installed Cowrie baseline until the OpenCanary replacement.
    for component in ["COWRIE", "POSTGRESQL", "ONTOP"]:
        software = URIRef(f"{deployment}/software/{identities[component + '_SOFTWARE_UUID']}")
        if (deployment, INFRA.hasSoftware, software) not in facts:
            raise ValueError(f"Missing or inconsistent infrastructure identity: {component}")
        facet = single(facts.objects(software, CORE.hasFacet), f"{component} software facet")
        if not isinstance(facet, BNode):
            raise ValueError(f"Expected a blank-node SoftwareFacet: {component}")
        expected = [
            (deployment, INFRA.hasSoftware, software),
            (software, RDF.type, OBSERVABLE.Software),
            (software, CORE.hasFacet, facet),
            (facet, RDF.type, OBSERVABLE.SoftwareFacet),
        ]
        if any(triple not in facts for triple in expected):
            raise ValueError(f"Missing or inconsistent infrastructure identity: {component}")
    environment = URIRef(f"{deployment}/environments/{identities['PRESENTED_ENVIRONMENT_UUID']}")
    if (deployment, INFRA.presentsEnvironment, environment) not in facts or (environment, RDF.type, INFRA.PresentedEnvironment) not in facts:
        raise ValueError("Missing or inconsistent presented-environment identity")

    for term_map in mapping.subjects(RR.termType, RR.BlankNode):
        if not str(mapping.value(term_map, RR.column)).endswith("_facet_name"):
            raise ValueError("Expected a canonical column for an internal facet blank node")
    for template in mapping.objects(None, RR.template):
        if not str(template).startswith(str(deployment) + "/"):
            raise ValueError("A resource template uses a different publication base")
    for predicate, expected in [
        (EVIDENCE.inSourceDataset, dataset),
        (EVIDENCE.observedAtDeployment, deployment),
        (INTER.sessionAtDeployment, deployment),
    ]:
        for pair in mapping.subjects(RR.predicate, predicate):
            values = set(mapping.objects(pair, RR.object))
            for obj in mapping.objects(pair, RR.objectMap):
                values.update(mapping.objects(obj, RR.constant))
            if values != {expected}:
                raise ValueError(f"Mapping constant disagrees with facts: {predicate}")

    seeds = set()
    facet_scopes = set()
    for query in mapping.objects(None, RR.sqlQuery):
        seeds.update(re.findall(r"decode\('([0-9a-fA-F]{32})',\s*'hex'\)", str(query)))
        facet_scopes.update(re.findall(r"'([0-9a-f-]{36}):[a-z-]*facet-v1:", str(query)))
    if {seed.lower() for seed in seeds} != {namespace.hex}:
        raise ValueError("SQL UUID namespace and session scope disagree")
    if facet_scopes != {str(namespace)}:
        raise ValueError("Facet blank-node scope and source namespace disagree")

    properties = {}
    for line in properties_path.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith(("#", "!")) and "=" in line:
            key, value = line.split("=", 1)
            properties[key.strip()] = value.strip()
    for key in ["jdbc.url", "jdbc.driver", "jdbc.user", "jdbc.password"]:
        if not properties.get(key):
            raise ValueError(f"Missing {key}")
    if not properties["jdbc.url"].startswith("jdbc:postgresql://"):
        raise ValueError("Expected a PostgreSQL JDBC URL")
    return str(deployment), str(namespace), str(dataset)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    folder = Path(__file__).resolve().parent
    parser.add_argument("--mapping", type=Path, default=folder / "generated/runtime/mapping.ttl")
    parser.add_argument("--facts", type=Path, default=folder / "generated/runtime/facts.ttl")
    parser.add_argument("--properties", type=Path, default=folder / "ontop.properties")
    parser.add_argument("--target-host")
    args = parser.parse_args()
    try:
        deployment, namespace, dataset = validate_configuration(
            args.mapping, args.facts, args.properties, args.target_host
        )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Configuration check failed: {exc}\n")
    print(f"Configuration valid for {deployment}; source namespace {namespace}")
