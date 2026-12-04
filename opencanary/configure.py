"""Write a new deployment manifest using explicitly assigned persistent identities."""
import argparse
import json
import os
from pathlib import Path
from map_jsonl import binding, canonical_uuid
from publication_metadata import configured_publication


def configure(output, env):
    manifest = binding({'contract_version': 1, 'publication_authority': env.get('TARGET_HOST'),
                        'deployment_uuid': env.get('SEMANTIC_DEPLOYMENT_ID'),
                        'source_namespace_uuid': env.get('SEMANTIC_SOURCE_NAMESPACE_UUID')})
    manifest.update(synthetic=False, publication=configured_publication(), streams=[{
        'stream_uuid': canonical_uuid(env.get('OPENCANARY_STREAM_UUID'), 'OPENCANARY_STREAM_UUID'),
        'expected_node_id': json.loads(Path(__file__).with_name('opencanary.conf').read_text())['device.node_id'],
        'path': '/capture/events.jsonl'}])
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Never overwrite an existing source binding during setup or upgrade.
    with open(output, 'x', opener=lambda path, flags: os.open(path, flags, 0o644)) as stream:
        json.dump(manifest, stream, indent=2)
        stream.write('\n')
    # This contains public identities/configuration, never tokens or raw events.
    # The container's distinct UID must be able to read the bind-mounted file.
    output.chmod(0o644)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path(__file__).with_name('generated')/'deployment/manifest.json')
    args = parser.parse_args()
    try:
        configure(args.output, os.environ)
    except (OSError, ValueError) as error:
        parser.exit(2, f'Configuration failed: {error}\n')
    print(f'Wrote explicit deployment manifest: {args.output}')
