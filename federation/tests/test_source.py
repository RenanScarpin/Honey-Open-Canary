"""Snapshot input/identity checks and explicit destructive-operation boundary."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from demo import Demo,DemoError
from source import snapshot_config,stage_snapshot,digest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'semantic'))
from identity import uuid_v8


class SnapshotChecks(unittest.TestCase):
    def metadata(self,folder):
        deployment='5dc6ee46-12a8-421c-b901-1ae2d69aca1f';namespace='80cead13-5025-4ead-a92c-9665ff343342'
        base='https://snapshot.test/data/deployments/'+deployment
        (folder/'cowrie.dump').write_bytes(b'PGDMPunit-test-placeholder')
        (folder/'mapping.ttl').write_text(f'<{base}> <urn:namespace> "{namespace.replace("-", "")}" .')
        (folder/'facts.ttl').write_text(f'''@prefix e: <https://example.org/honeypot/evidence/> .
@prefix i: <https://example.org/honeypot/infrastructure/> .
<{base}> a i:HoneypotDeployment .
<{base}/datasets/{uuid_v8(namespace,'dataset:logical-current-v1')}> a e:SourceDataset ; e:sourceDeployment <{base}> .''')
        value={'format_version':1,'archive':'cowrie.dump','archive_sha256':digest(folder/'cowrie.dump'),
            'captured_at':'2026-12-05T12:00:00Z','postgres_major':17,'ontop_version':'5.5.0',
            'deployment_uuid':deployment,'source_namespace_uuid':namespace,'publication_authority':'snapshot.test',
            'mapping':'mapping.ttl','facts':'facts.ttl','code_revision':'test-only','data_origin':'synthetic'}
        return value

    def test_stage_keeps_bytes_and_rejects_changed_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);value=self.metadata(folder);meta=folder/'snapshot.json';meta.write_text(json.dumps(value))
            value,files=snapshot_config(meta)
            hashes=stage_snapshot(value,files,folder/'accepted')
            self.assertEqual(hashes['archive'],value['archive_sha256'])
            self.assertEqual((folder/'accepted/cowrie.dump').stat().st_mode&0o777,0o600)
            (folder/'cowrie.dump').write_bytes(b'PGDMPchanged')
            with self.assertRaisesRegex(ValueError,'SHA-256'):stage_snapshot(value,files,folder/'rejected')

    def test_identity_timezone_and_supported_versions_are_required(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp);original=self.metadata(folder);meta=folder/'snapshot.json'
            for key,value in [('deployment_uuid','92379263-9148-4233-b242-2462ccffb024'),
                ('source_namespace_uuid','aee1f892-0996-44f5-92b6-21366ffb2646'),('captured_at','2026-12-05T12:00:00'),
                ('postgres_major',16),('ontop_version','0'),('data_origin','real-ish'),('format_version',True)]:
                meta.write_text(json.dumps(original|{key:value}))
                with self.subTest(key=key),self.assertRaises(ValueError):snapshot_config(meta)

    def test_reset_needs_explicit_confirmation_before_docker(self):
        with patch('demo.subprocess.run') as run:
            with self.assertRaises(DemoError):Demo('/unused').reset()
            run.assert_not_called()
