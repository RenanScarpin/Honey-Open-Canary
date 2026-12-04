"""Build an immutable asserted-RDF candidate bundle from registered native JSONL streams.

This command never publishes to Fuseki or advances an accepted publication index.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from urllib.parse import urlsplit
import uuid

from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import XSD

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "semantic"))
from identity import uuid_v8
from publication_metadata import validate_publication, render_facts

E = Namespace("https://example.org/honeypot/evidence/")
I = Namespace("https://example.org/honeypot/infrastructure/")
C = Namespace("https://ontology.unifiedcyberontology.org/uco/core/")
O = Namespace("https://ontology.unifiedcyberontology.org/uco/observable/")
RULES = {4000: ("ssh-connection", E.EventObservation),
         4001: ("ssh-client-version", E.ClientAttributeObservation),
         4002: ("ssh-password-attempt", E.AuthenticationObservation)}


class BuildError(ValueError):
    """Invalid input or a conflict with the supplied integrity baseline."""


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def strict_json(data: bytes):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise BuildError("duplicate JSON object key")
            result[key] = value
        return result

    def constant(_):
        raise BuildError("nonstandard numeric constant")

    def validate(value):
        if isinstance(value, str):
            value.encode("utf-8", errors="strict")
        elif isinstance(value, float) and not math.isfinite(value):
            raise BuildError("non-finite numeric value")
        elif isinstance(value, dict):
            for key, item in value.items():
                validate(key)
                validate(item)
        elif isinstance(value, list):
            for item in value:
                validate(item)

    try:
        value = json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=constant)
        validate(value)
        return value
    except BuildError:
        raise
    except (ValueError, RecursionError) as error:
        raise BuildError("invalid UTF-8/JSON or unpaired Unicode surrogate") from error


def canonical_uuid(value, field):
    if not isinstance(value, str):
        raise BuildError(f"{field} must be a UUID string")
    try:
        return str(uuid.UUID(value))
    except ValueError as error:
        raise BuildError(f"invalid {field}") from error


def binding(manifest):
    if not isinstance(manifest, dict) or type(manifest.get("contract_version")) is not int or manifest["contract_version"] != 1:
        raise BuildError("manifest requires contract_version 1")
    host = manifest.get("publication_authority")
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?", host):
        raise BuildError("invalid publication_authority; use hostname and optional HTTPS port")
    try:
        url = urlsplit("https://" + host)
        if not url.hostname or (url.port is not None and not 1 <= url.port <= 65535):
            raise ValueError("invalid port")
    except ValueError as error:
        raise BuildError("invalid publication_authority port") from error
    return {"contract_version": 1, "publication_authority": host,
            "deployment_uuid": canonical_uuid(manifest.get("deployment_uuid"), "deployment_uuid"),
            "source_namespace_uuid": canonical_uuid(manifest.get("source_namespace_uuid"), "source_namespace_uuid")}


def previous_streams(path, config):
    if path is None:
        return {}
    index = strict_json(Path(path).read_bytes())
    if not isinstance(index, dict) or type(index.get("index_version")) is not int or index["index_version"] != 1 or binding(index.get("binding")) != config:
        raise BuildError("integrity index version/publication binding mismatch")
    streams = index.get("streams")
    if not isinstance(streams, dict) or not streams:
        raise BuildError("invalid integrity index streams")
    for stream, item in streams.items():
        if canonical_uuid(stream, "indexed stream UUID") != stream or not isinstance(item, dict):
            raise BuildError("invalid indexed stream")
        hashes = item.get("line_sha256")
        if not isinstance(item.get("expected_node_id"), str) or not isinstance(hashes, list) or any(
                not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes):
            raise BuildError("invalid indexed stream hashes/node binding")
    return streams


class Projection:
    def __init__(self, config):
        self.config = config
        self.base = f'https://{config["publication_authority"]}/data/deployments/{config["deployment_uuid"]}'
        self.namespace = config["source_namespace_uuid"]
        self.graph = Graph()
        for prefix, namespace in [("evidence", E), ("infra", I), ("core", C), ("observable", O)]:
            self.graph.bind(prefix, namespace)
        self.dataset = self.resource("datasets", "dataset:logical-current-v1")
        self.graph.add((URIRef(self.base), RDF.type, I.HoneypotDeployment))
        self.graph.add((URIRef(self.base), I.deploymentIdentifier, Literal(config["deployment_uuid"], datatype=XSD.string)))
        self.graph.add((self.dataset, RDF.type, E.SourceDataset))
        self.graph.add((self.dataset, E.sourceDeployment, URIRef(self.base)))
        self.addresses = {}
        self.diagnostics = []

    def resource(self, kind, name):
        return URIRef(f"{self.base}/{kind}/{uuid_v8(self.namespace, name)}")

    def diagnose(self, stream, line, code, field=None):
        self.diagnostics.append({"stream_uuid": stream, "line": line, "code": code,
                                 **({"field": field} if field else {})})

    def string(self, values, key, subject, predicate, stream, line):
        value = values.get(key)
        if key not in values or value is None:
            return
        if not isinstance(value, str):
            self.diagnose(stream, line, "wrong_field_type", key)
            return
        # Do not silently strip characters that are not portable RDF text.
        # Tabs/newlines/CR and valid Unicode are retained. A failed build keeps raw input intact.
        if any(ord(char) < 32 and char not in "\t\n\r" for char in value):
            raise BuildError(f"stream {stream} line {line}: unsupported RDF control character in {key}")
        self.graph.add((subject, predicate, Literal(value, datatype=XSD.string)))

    def network(self, event, observation, suffix, stream, line):
        components = {}
        for field in ["src_host", "dst_host"]:
            value = event.get(field)
            try:
                if not isinstance(value, str) or not value or value != value.strip() or "/" in value or "%" in value:
                    raise ValueError("not a plain literal")
                version = ipaddress.ip_address(value).version
                components[field] = (value, version)
            except ValueError:
                self.diagnose(stream, line, "unavailable_address", field)
        for field in ["src_port", "dst_port"]:
            value = event.get(field)
            if type(value) is int and 1 <= value <= 65535:
                components[field] = value
            else:
                self.diagnose(stream, line, "unavailable_port", field)
        if not components:
            return
        connection = self.resource("objects", "connection:opencanary-endpoints-v1:" + suffix)
        facet = BNode()
        self.graph.add((observation, E.networkConnection, connection))
        self.graph.add((connection, RDF.type, O.NetworkConnection))
        self.graph.add((connection, C.hasFacet, facet))
        self.graph.add((facet, RDF.type, O.NetworkConnectionFacet))
        for field, predicate in [("src_host", O.src), ("dst_host", O.dst)]:
            if field not in components:
                continue
            value, version = components[field]
            if value not in self.addresses:
                address = self.resource("objects", "object:opencanary-ip-literal-v1:" + value)
                self.addresses[value] = address
                address_facet = BNode()
                self.graph.add((address, RDF.type, O[f"IPv{version}Address"]))
                self.graph.add((address, C.hasFacet, address_facet))
                self.graph.add((address_facet, RDF.type, O[f"IPv{version}AddressFacet"]))
                self.graph.add((address_facet, O.addressValue, Literal(value, datatype=XSD.string)))
            self.graph.add((facet, predicate, self.addresses[value]))
        for field, predicate in [("src_port", O.sourcePort), ("dst_port", O.destinationPort)]:
            if field in components:
                self.graph.add((facet, predicate, Literal(components[field], datatype=XSD.integer)))

    def event(self, value, stream, line, expected_node):
        if not isinstance(value, dict):
            self.diagnose(stream, line, "unpublished_non_object")
            return False
        if value.get("node_id") != expected_node:
            raise BuildError(f"stream {stream} line {line}: node_id mismatch")
        event_type = value.get("logtype")
        if type(event_type) is not int or event_type not in RULES or not isinstance(value.get("logdata"), dict):
            self.diagnose(stream, line, "unpublished_event")
            return False
        rule, event_class = RULES[event_type]
        suffix = f"stream:{stream}:line:{line}"
        record = self.resource("records", "record:opencanary-jsonl-v1:" + suffix)
        observation = self.resource("observations", f"observation:opencanary-{rule}-v1:" + suffix)
        for triple in [(record, RDF.type, E.SourceRecord), (record, E.inSourceDataset, self.dataset),
                       (record, E.recordLocator, Literal(f"jsonl-v1:{suffix}", datatype=XSD.string)),
                       (observation, RDF.type, event_class), (observation, E.supportedByRecord, record),
                       (observation, E.observedAtDeployment, URIRef(self.base))]:
            self.graph.add(triple)
        timestamp = value.get("utc_time")
        try:
            if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}", timestamp):
                raise ValueError("not pinned format")
            parsed = datetime.strptime(timestamp, "%Y-%m-%d %H:%M:%S.%f").replace(tzinfo=timezone.utc)
            self.graph.add((observation, E.observedAtTime, Literal(parsed.isoformat(timespec="microseconds").replace("+00:00", "Z"), datatype=XSD.dateTime)))
        except ValueError:
            self.diagnose(stream, line, "unavailable_utc_time", "utc_time")
        payload = value["logdata"]
        if event_type == 4001:
            self.string(payload, "REMOTEVERSION", observation, E.clientBanner, stream, line)
        if event_type == 4002:
            for field, predicate in [("USERNAME", E.presentedUsername), ("PASSWORD", E.presentedPassword)]:
                self.string(payload, field, observation, predicate, stream, line)
        self.network(value, observation, suffix, stream, line)
        return True


def build_candidate(manifest_path, output, previous_index=None):
    """Write one new candidate directory atomically; leave accepted state untouched."""
    manifest_path, output = Path(manifest_path), Path(output)
    if output.exists() or output.is_symlink():
        raise BuildError("candidate output already exists; choose a new directory")
    manifest = strict_json(manifest_path.read_bytes())
    config = binding(manifest)
    publication = None
    if 'publication' in manifest:
        try:
            publication = validate_publication(manifest['publication'])
        except ValueError as error:
            raise BuildError(str(error)) from error
    if "synthetic" in manifest and type(manifest["synthetic"]) is not bool:
        raise BuildError("synthetic must be a boolean when supplied")
    streams = manifest.get("streams")
    if not isinstance(streams, list) or not streams:
        raise BuildError("manifest requires a nonempty streams array")
    baseline = previous_streams(previous_index, config)
    projection = Projection(config)
    archive, registered, paths, index_streams = {}, {}, set(), {}
    counts = {"complete_lines": 0, "published_records": 0, "unpublished_records": 0,
              "incomplete_streams": 0, "incomplete_bytes": 0}
    for item in streams:
        if not isinstance(item, dict):
            raise BuildError("stream entry must be an object")
        stream = canonical_uuid(item.get("stream_uuid"), "stream_uuid")
        expected_node, input_path = item.get("expected_node_id"), item.get("path")
        if not isinstance(expected_node, str) or not expected_node or not isinstance(input_path, str) or not input_path:
            raise BuildError("stream requires expected_node_id and path strings")
        source = (manifest_path.parent / input_path).resolve()
        if stream in registered or source in paths:
            raise BuildError("duplicate stream UUID or input path")
        registered[stream] = {"stream_uuid": stream, "expected_node_id": expected_node,
                              "path": f"inputs/{stream}.jsonl"}
        paths.add(source)
        raw = source.read_bytes()
        archive[stream] = raw
        pieces = raw.split(b"\n")
        tail = pieces.pop()
        lines = [piece + b"\n" for piece in pieces]
        hashes = [digest(line) for line in lines]
        if stream in baseline:
            old = baseline[stream]
            old_hashes = old["line_sha256"]
            if old["expected_node_id"] != expected_node or len(hashes) < len(old_hashes) or hashes[:len(old_hashes)] != old_hashes:
                raise BuildError(f"stream {stream}: accepted input changed or was truncated")
        index_streams[stream] = {"expected_node_id": expected_node, "line_sha256": hashes}
        for line, data in enumerate(lines):
            try:
                value = strict_json(data)
            except BuildError as error:
                raise BuildError(f"stream {stream} line {line}: {error}") from error
            published = projection.event(value, stream, line, expected_node)
            counts["published_records" if published else "unpublished_records"] += 1
        counts["complete_lines"] += len(lines)
        if tail:
            counts["incomplete_streams"] += 1
            counts["incomplete_bytes"] += len(tail)
            projection.diagnose(stream, len(lines), "incomplete_final_line")
    if set(baseline) - set(registered):
        raise BuildError("manifest removed a previously accepted stream")
    graph = projection.graph
    if publication is not None:
        graph += render_facts(config, publication)
    try:
        turtle = graph.serialize(format="turtle", encoding="utf-8")
        if not isomorphic(graph, Graph().parse(data=turtle, format="turtle")):
            raise BuildError("RDF serialization changed graph values")
    except Exception as error:
        raise BuildError("RDF serialization/round-trip failed") from error
    index = {"index_version": 1, "binding": config, "streams": index_streams}
    report = {"status": "candidate", "published": False, "contract_version": 1,
              **counts, "triples": len(graph), "diagnostic_count": len(projection.diagnostics),
              "diagnostics": projection.diagnostics,
              "files": {"snapshot.ttl": digest(turtle),
                        **{f"inputs/{stream}.jsonl": digest(raw) for stream, raw in archive.items()}}}
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix="." + output.name + "-", dir=output.parent))
    try:
        # The bundle contains raw credentials: private by default, regardless of umask.
        (temporary / "inputs").mkdir(mode=0o700)
        (temporary / "snapshot.ttl").write_bytes(turtle)
        for stream, raw in archive.items():
            (temporary / "inputs" / f"{stream}.jsonl").write_bytes(raw)
        bundled_manifest = {**config, "synthetic": manifest.get("synthetic", False),
                            "streams": list(registered.values())}
        if publication is not None:
            bundled_manifest['publication'] = publication
        for name, data in [("manifest.json", bundled_manifest), ("integrity.json", index), ("report.json", report)]:
            (temporary / name).write_text(json.dumps(data, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
        for path in temporary.rglob("*"):
            if path.is_file():
                path.chmod(0o600)
        if output.exists() or output.is_symlink():
            raise BuildError("candidate output appeared during build")
        os.rename(temporary, output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New, immutable candidate directory")
    parser.add_argument("--previous-index", type=Path, help="Integrity baseline from the last accepted publication")
    args = parser.parse_args()
    try:
        report = build_candidate(args.manifest, args.output, args.previous_index)
    except (BuildError, OSError) as error:
        print(json.dumps({"status": "failed", "error": str(error)}), file=sys.stderr)
        return 2
    # Do not print credentials, source lines or absolute input paths.
    print(json.dumps({key: value for key, value in report.items() if key not in {"files", "diagnostics"}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
