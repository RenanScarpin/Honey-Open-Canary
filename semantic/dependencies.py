"""Fetch/cache ontology imports and write their XML catalog; run before deployment, never at startup."""

import argparse
import hashlib
import json
import re
from pathlib import Path
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

from rdflib import Graph, RDF, URIRef
from rdflib.namespace import OWL


ONTOLOGY_IRI = "https://w3id.org/honeystuff/0.1.0"
CATALOG = "urn:oasis:names:tc:entity:xmlns:xml:catalog"


def upstream_url(iri):
    prefix = "https://ontology.unifiedcyberontology.org/"
    if iri.startswith(prefix):
        path, version = iri[len(prefix):].rsplit("/", 1)
        if version != "1.5.0":
            raise ValueError(f"Unexpected UCO dependency version: {iri}")
        module = path.rsplit("/", 1)[-1]
        return f"https://raw.githubusercontent.com/ucoProject/UCO/1.5.0/ontology/{path}/{module}.ttl"
    if iri == "http://www.w3.org/ns/prov-o-20130430":
        return "https://www.w3.org/ns/prov-o-20130430.ttl"
    if iri == "http://purl.org/co":
        return "https://raw.githubusercontent.com/collections-ontology/collections-ontology/619e7b02646321174635fd04be658e338bf7d1d7/collections.owl"
    if iri == "http://purl.org/spar/error":
        return "https://raw.githubusercontent.com/SPAROntologies/error/736b2ab7b5fa8be47e4bc3e1ee010dc152add4df/docs/current/error.ttl"
    return iri.replace("http://", "https://", 1)


def validate_ontology(iri, graph):
    """Require each Honeystuff document to declare the requested pinned version."""
    prefix = "https://w3id.org/honeystuff/"
    if not iri.startswith(prefix):
        return
    if not re.fullmatch(re.escape(prefix) + r"(?:(?:infrastructure|interaction|evidence|enrichment)/)?0\.1\.0", iri):
        raise ValueError(f"Unexpected Honeystuff dependency version: {iri}")
    ontology = iri.rsplit("/", 1)[0]
    if ontology == prefix.rstrip("/"):
        ontology = prefix
    subject = URIRef(ontology)
    if ((subject, RDF.type, OWL.Ontology) not in graph
            or set(graph.objects(subject, OWL.versionIRI)) != {URIRef(iri)}):
        raise ValueError(f"Ontology version declaration mismatch: {iri}")


def cache_import(iri, cache, offline):
    key = hashlib.sha256(iri.encode()).hexdigest()
    path, lock = cache / f"{key}.ttl", cache / f"{key}.json"
    if not path.exists():
        if offline:
            raise ValueError(f"Missing offline dependency: {iri}")
        url = upstream_url(iri)
        print(f"Fetching {iri}", flush=True)
        request = Request(url, headers={
            "Accept": "text/turtle, application/rdf+xml;q=0.9",
            "User-Agent": "Honey-Open-Canary/1.0",
        })
        with urlopen(request, timeout=45) as response:
            data = response.read()
            content_type = response.headers.get("Content-Type", "")
        fmt = "xml" if "xml" in content_type or data.lstrip().startswith(b"<?xml") else "turtle"
        graph = Graph().parse(data=data, format=fmt, publicID=iri)
        validate_ontology(iri, graph)
        graph.serialize(path, format="turtle")
        metadata = {"iri": iri, "url": url, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        lock.write_text(json.dumps(metadata, indent=2) + "\n")
    metadata = json.loads(lock.read_text())
    if metadata["iri"] != iri or metadata["sha256"] != hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError(f"Dependency cache integrity failure: {iri}")
    graph = Graph().parse(path, format="turtle")
    validate_ontology(iri, graph)
    return graph, path.name, metadata


def resolve_imports(cache, offline=True):
    """Resolve only the pinned entry point's reachable import closure."""
    pending, visited = [ONTOLOGY_IRI], set()
    while pending:
        iri = pending.pop()
        if iri in visited:
            continue
        visited.add(iri)
        graph, filename, metadata = cache_import(iri, cache, offline)
        pending.extend(sorted(str(value) for value in graph.objects(None, OWL.imports)))
        yield iri, graph, filename, metadata


def prepare_dependencies(cache, offline=False):
    cache.mkdir(parents=True, exist_ok=True)
    aliases, manifest = {}, []
    for iri, graph, filename, metadata in resolve_imports(cache, offline):
        manifest.append(metadata)
        aliases[iri] = filename
        for subject in graph.subjects(RDF.type, OWL.Ontology):
            aliases[str(subject)] = filename
            for version in graph.objects(subject, OWL.versionIRI):
                aliases[str(version)] = filename

    # Catalog paths are relative to this cache; no sibling checkout is required.
    # Original documents and owl:imports remain intact; no merged ontology is produced.
    ET.register_namespace("", CATALOG)
    root = ET.Element(f"{{{CATALOG}}}catalog", {"prefer": "public"})
    for iri, filename in sorted(aliases.items()):
        ET.SubElement(root, f"{{{CATALOG}}}uri", {"name": iri, "uri": filename})
    ET.indent(root)
    ET.ElementTree(root).write(cache / "catalog.xml", encoding="utf-8", xml_declaration=True)
    (cache / "manifest.json").write_text(json.dumps(
        sorted(manifest, key=lambda item: item["iri"]), indent=2
    ) + "\n")
    print(f"Verified {len(manifest)} ontology documents; catalog: {cache / 'catalog.xml'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path(__file__).with_name("cache"))
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    try:
        prepare_dependencies(args.cache, args.offline)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"Dependency preparation failed: {exc}\n")
