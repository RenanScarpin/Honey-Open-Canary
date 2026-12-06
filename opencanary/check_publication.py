"""Check the explicit OpenCanary/Fuseki publication configuration offline."""
import argparse
import json
from pathlib import Path
from rdflib import Graph
from map_jsonl import BuildError, binding, canonical_uuid, strict_json
from publication_metadata import validate_publication, validate_facts


def check(manifest_path, snapshot=None):
    manifest = strict_json(Path(manifest_path).read_bytes())
    config = binding(manifest)
    publication = validate_publication(manifest.get('publication'))
    streams = manifest.get('streams')
    if not isinstance(streams, list) or not streams:
        raise ValueError('Configuration requires registered streams')
    seen = set()
    for item in streams:
        if not isinstance(item, dict):
            raise ValueError('Invalid stream entry')
        stream = canonical_uuid(item.get('stream_uuid'), 'stream_uuid')
        if stream in seen or not isinstance(item.get('expected_node_id'), str) or not item['expected_node_id'] or not isinstance(item.get('path'), str) or not item['path']:
            raise ValueError('Invalid or duplicate stream registration')
        seen.add(stream)
    if snapshot is not None:
        validate_facts(Graph().parse(snapshot, format='turtle'), config, publication)
    return config, publication


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, required=True)
    parser.add_argument('--snapshot', type=Path, help='Optional asserted snapshot containing installation facts')
    args = parser.parse_args()
    try:
        config, publication = check(args.manifest, args.snapshot)
    except (BuildError, OSError, ValueError) as error:
        parser.exit(2, f'Publication configuration check failed: {error}\n')
    print(json.dumps({'status': 'valid', 'profile': publication['profile'], 'deployment_uuid': config['deployment_uuid']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
