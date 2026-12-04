"""Resolve the existing ontology import closure offline for the isolated Fuseki proof."""
from pathlib import Path
import hashlib
import json
import sys
from rdflib import Graph, RDF
from rdflib.namespace import OWL

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "semantic"))
from dependencies import cache_import


def prepare():
    ontology, cache = ROOT.parent / "honeypotOntology/ontology", ROOT / "semantic/cache"
    local = {}
    for path in sorted(ontology.glob("*.ttl")):
        graph = Graph().parse(path, format="turtle")
        for subject in graph.subjects(RDF.type, OWL.Ontology):
            local[str(subject)] = (graph, path)
            for version in graph.objects(subject, OWL.versionIRI):
                local[str(version)] = (graph, path)
    pending, visited, files = ["https://example.org/honeypot"], set(), {}
    if pending[0] not in local:
        raise ValueError("Local honeypot ontology entry point is missing")
    while pending:
        iri = pending.pop()
        if iri in visited:
            continue
        visited.add(iri)
        if iri in local:
            graph, path = local[iri]
            mounted = "/ontology/" + path.name
        else:
            graph, filename, _ = cache_import(iri, cache, offline=True)
            path, mounted = cache / filename, "/cache/" + filename
        files[mounted] = hashlib.sha256(path.read_bytes()).hexdigest()
        pending.extend(str(value) for value in graph.objects(None, OWL.imports))
    output = Path(__file__).with_name("generated")
    output.mkdir(exist_ok=True)
    (output / "imports.txt").write_text("".join(name + "\n" for name in sorted(files)))
    (output / "imports.json").write_text(json.dumps(files, indent=2) + "\n")
    print(f"Resolved {len(files)} local documents offline; original ontology and cache unchanged.")


if __name__ == "__main__":
    prepare()
