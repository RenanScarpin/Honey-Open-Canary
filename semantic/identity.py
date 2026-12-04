"""Generate initial identities or fill identity markers in existing publication templates."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
import uuid


# Legacy root installation identities remain independent of the SQL source lifecycle.
# The root stack retains Cowrie facts until cutover; the direct-RDF profile below
# supplies the replacement's identities without changing legacy templates.
INFRASTRUCTURE_NAMES = {
    "COWRIE_SOFTWARE_UUID": "software:installed-cowrie-v1",
    "POSTGRESQL_SOFTWARE_UUID": "software:installed-postgresql-v1",
    "ONTOP_SOFTWARE_UUID": "software:installed-ontop-v1",
    "PRESENTED_ENVIRONMENT_UUID": "environment:presented-v1",
}

# Explicit opt-in profile for the new deployment. The legacy renderer continues
# to use its original seeds until the root stack is switched.
DIRECT_RDF_INFRASTRUCTURE_NAMES = {
    "OPENCANARY_SOFTWARE_UUID": "software:installed-opencanary-v1",
    "FUSEKI_SOFTWARE_UUID": "software:installed-fuseki-v1",
    "PRESENTED_ENVIRONMENT_UUID": "environment:presented-v1",
}


def uuid_v8(namespace, name):
    """RFC 9562 Appendix B.2: namespace bytes plus a UTF-8 name."""
    digest = bytearray(
        hashlib.sha256(uuid.UUID(str(namespace)).bytes + name.encode("utf-8")).digest()[:16]
    )
    digest[6] = (digest[6] & 0x0F) | 0x80
    digest[8] = (digest[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(digest)))


def infrastructure_uuids(deployment, profile="cowrie-ontop"):
    """Derive stable component/descriptor UUIDs within the deployment namespace."""
    if profile == "cowrie-ontop":
        names = INFRASTRUCTURE_NAMES
    elif profile == "opencanary-fuseki-v1":
        names = DIRECT_RDF_INFRASTRUCTURE_NAMES
    else:
        raise ValueError("Unknown infrastructure profile")
    return {key: uuid_v8(deployment, name) for key, name in names.items()}


def print_identities(namespace, deployment):
    namespace = uuid.UUID(str(namespace))
    print(f"SEMANTIC_DEPLOYMENT_ID={uuid.UUID(str(deployment))}")
    print(f"SEMANTIC_SOURCE_NAMESPACE_UUID={namespace}")
    print(f"SOURCE_NAMESPACE_HEX={namespace.hex}")
    print(f"DATASET_UUID={uuid_v8(namespace, 'dataset:logical-current-v1')}")


def render_templates(host, deployment, namespace, mapping_template, facts_template, output):
    """Replace identity markers only; leave SQL, ontology terms, and R2RML rules intact."""
    output = Path(output)
    address = urlsplit("https://" + host)
    if (
        not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?", host)
        or not address.hostname or address.netloc != host or address.path
        or address.query or address.fragment or address.username
    ):
        raise ValueError("Host must contain only the publication host and optional port")
    if address.port is not None and not 1 <= address.port <= 65535:
        raise ValueError("Invalid publication port")
    deployment = str(uuid.UUID(str(deployment)))
    namespace = uuid.UUID(str(namespace))
    values = {
        "__PUBLIC_HOST__": host,
        "__DEPLOYMENT_UUID__": deployment,
        "__SOURCE_NAMESPACE_UUID__": str(namespace),
        "__SOURCE_NAMESPACE_HEX__": namespace.hex,
        "__DATASET_UUID__": uuid_v8(namespace, "dataset:logical-current-v1"),
    }
    values.update({f"__{key}__": value for key, value in infrastructure_uuids(deployment).items()})
    templates = [(Path(mapping_template), "mapping.ttl"), (Path(facts_template), "facts.ttl")]
    source_paths = {path.resolve() for path, _ in templates}
    documents = {}
    for source, filename in templates:
        if (output / filename).resolve() in source_paths:
            raise ValueError("Output must not overwrite a source template")
        text = source.read_text(encoding="utf-8")
        for marker, value in values.items():
            text = text.replace(marker, value)
        remaining = sorted(set(re.findall(r"__[A-Z][A-Z0-9_]*__", text)))
        if remaining:
            raise ValueError(f"Unfilled markers in {source.name}: {', '.join(remaining)}")
        documents[filename] = text

    # Validate/read both templates before publishing either file. Ontop starts only
    # after this one-shot renderer succeeds; its runtime mount is read-only.
    output.mkdir(parents=True, exist_ok=True)
    for filename, text in documents.items():
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=output, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(text)
            temporary.chmod(0o644)
            temporary.replace(output / filename)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--new", action="store_true", help="Print two new identities once for a new installation/source")
    actions.add_argument("--render", action="store_true", help="Fill the templates using existing persistent identities")
    parser.add_argument("--deployment", help="Existing deployment UUID; never rotated implicitly")
    parser.add_argument("--namespace", help="Existing source namespace UUID")
    folder = Path(__file__).resolve().parent
    parser.add_argument("--host", help="Publication host; defaults to TARGET_HOST")
    parser.add_argument("--mapping-template", type=Path, default=folder / "mapping.ttl")
    parser.add_argument("--facts-template", type=Path, default=folder / "facts.ttl")
    parser.add_argument("--output", type=Path, default=folder / "generated/runtime")
    args = parser.parse_args()
    if args.new:
        if args.deployment or args.namespace:
            parser.error("--new cannot be combined with existing identities")
        print_identities(uuid.uuid4(), uuid.uuid4())
    elif args.render:
        host = args.host or os.environ.get("TARGET_HOST")
        deployment = args.deployment or os.environ.get("SEMANTIC_DEPLOYMENT_ID")
        namespace = args.namespace or os.environ.get("SEMANTIC_SOURCE_NAMESPACE_UUID")
        if not host or not deployment or not namespace:
            parser.error("Rendering requires a host and existing deployment/source UUIDs; use --new only during initial setup")
        try:
            render_templates(host, deployment, namespace, args.mapping_template, args.facts_template, args.output)
        except (OSError, ValueError) as exc:
            parser.exit(2, f"Template rendering failed: {exc}\n")
        print(f"Rendered mapping.ttl and facts.ttl in {args.output}")
    elif args.deployment and args.namespace:
        try:
            print_identities(args.namespace, args.deployment)
        except ValueError:
            parser.error("Invalid UUID")
    else:
        parser.error("Use --new, --render, or provide both --deployment and --namespace")
