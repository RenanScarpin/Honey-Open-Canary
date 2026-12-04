"""Generate initial identities or inspect existing persistent publication identities."""

import argparse
import hashlib
import uuid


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


def infrastructure_uuids(deployment, profile="opencanary-fuseki-v1"):
    """Derive stable component/descriptor UUIDs within the deployment namespace."""
    if profile != "opencanary-fuseki-v1":
        raise ValueError("Unknown infrastructure profile")
    return {key: uuid_v8(deployment, name) for key, name in DIRECT_RDF_INFRASTRUCTURE_NAMES.items()}


def print_identities(namespace, deployment):
    namespace = uuid.UUID(str(namespace))
    print(f"SEMANTIC_DEPLOYMENT_ID={uuid.UUID(str(deployment))}")
    print(f"SEMANTIC_SOURCE_NAMESPACE_UUID={namespace}")
    print(f"SOURCE_NAMESPACE_HEX={namespace.hex}")
    print(f"DATASET_UUID={uuid_v8(namespace, 'dataset:logical-current-v1')}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--new", action="store_true", help="Print two new identities once for a new installation/source")
    parser.add_argument("--deployment", help="Existing deployment UUID; never rotated implicitly")
    parser.add_argument("--namespace", help="Existing source namespace UUID")
    args = parser.parse_args()
    if args.new:
        if args.deployment or args.namespace:
            parser.error("--new cannot be combined with existing identities")
        print_identities(uuid.uuid4(), uuid.uuid4())
    elif args.deployment and args.namespace:
        try:
            print_identities(args.namespace, args.deployment)
        except ValueError:
            parser.error("Invalid UUID")
    else:
        parser.error("Use --new or provide both --deployment and --namespace")
