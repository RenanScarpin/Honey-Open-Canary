"""Persistent deployment setup must be explicit and refuse rebinding on rerun."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from configure import configure
from check_publication import check
from identity import uuid_v8
import uuid


class DeploymentSetup(unittest.TestCase):
    def test_rfc9562_appendix_b2_is_unchanged(self):
        self.assertEqual(uuid_v8(uuid.NAMESPACE_DNS, "www.example.com"),
                         "5c146b14-3c52-8afd-938a-375d0df1fbf6")

    def test_explicit_bindings_and_existing_manifest_are_preserved(self):
        env = {'TARGET_HOST': 'canary.test:18443',
               'SEMANTIC_DEPLOYMENT_ID': '92379263-9148-4233-b242-2462ccffb024',
               'SEMANTIC_SOURCE_NAMESPACE_UUID': 'aee1f892-0996-44f5-92b6-21366ffb2646',
               'OPENCANARY_STREAM_UUID': '46d25355-e247-4931-81e8-dbf279998702'}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'manifest.json'
            configure(path, env)
            check(path)
            manifest = json.loads(path.read_text())
            self.assertEqual(manifest['deployment_uuid'], env['SEMANTIC_DEPLOYMENT_ID'])
            self.assertEqual(manifest['streams'][0]['path'], '/capture/events.jsonl')
            original = path.read_bytes()
            with self.assertRaises(FileExistsError):configure(path, env | {'TARGET_HOST':'other.test'})
            self.assertEqual(original, path.read_bytes())
            other = Path(temp)/'invalid.json'
            with self.assertRaises(ValueError):configure(other, env | {'OPENCANARY_STREAM_UUID':''})
            self.assertFalse(other.exists())
