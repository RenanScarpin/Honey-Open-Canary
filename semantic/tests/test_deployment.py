"""Check Compose wiring without a daemon and certificate commands without ACME calls."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class ComposeDeployment(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compose = shlex.split(os.environ.get("HONEY_COMPOSE_COMMAND", "docker compose"))
        try:
            result = subprocess.run(cls.compose + ["version", "--short"], capture_output=True, text=True)
        except FileNotFoundError as error:
            raise unittest.SkipTest("Requires Docker Compose v2") from error
        if result.returncode:
            raise unittest.SkipTest("Requires Docker Compose v2")

    def config(self, fixture=False, **overrides):
        values = {
            "SNAPSHOT_TOKEN": "fixture-control-only",
            "TARGET_HOST": "canary.test:18443",
            "SEMANTIC_DEPLOYMENT_ID": "5dc6ee46-12a8-421c-b901-1ae2d69aca1f",
            "SEMANTIC_SOURCE_NAMESPACE_UUID": "80cead13-5025-4ead-a92c-9665ff343342",
        }
        values.update(overrides)
        prefixes = ("POSTGRES_", "SEMANTIC_", "PROXY_", "OPENCANARY_", "SNAPSHOT_", "COMPOSE_", "HONEY_SEMANTIC_TEST_")
        env = {key: value for key, value in os.environ.items()
               if key != "TARGET_HOST" and not key.startswith(prefixes)}
        source = ROOT / "docker-compose.yml"
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            env_file = folder / ".env"
            env_file.write_text("".join(f"{key}={value}\n" for key, value in values.items()))
            result = subprocess.run(
                self.compose + ["--env-file", str(env_file), "-f", str(source), "--profile", "*",
                                "config", "--no-env-resolution", "--format", "json"],
                cwd=ROOT, env=env, text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_reduced_stack_uses_private_project_scoped_services(self):
        config = self.config()
        self.assertEqual(config["name"], "honey-open-canary")
        services = config["services"]
        self.assertEqual(set(services), {'opencanary', 'publisher', 'fuseki', 'web', 'nginx', 'certbot'})
        self.assertEqual(set(config['volumes']), {'ssh-keys', 'capture-logs', 'publication-data', 'candidates'})
        for name, service in services.items():
            self.assertNotIn('container_name', service)
            self.assertNotIn('network_mode', service)
            if name not in {'nginx', 'opencanary'}:self.assertFalse(service.get('ports'), name)
        self.assertEqual(services['fuseki']['environment']['ALLOW_TEST_FAULTS'], '0')
        mounts = {volume['target']: volume for volume in services['fuseki']['volumes']}
        self.assertNotIn('/ontology', mounts)
        self.assertTrue(mounts['/cache']['read_only'])
        self.assertTrue(mounts['/input']['read_only'])
        self.assertEqual(services['publisher']['profiles'], ['publication-admin'])
        logs = next(v for v in services['publisher']['volumes'] if v['target'] == '/capture')
        self.assertTrue(logs['read_only'])
        self.assertEqual(services["web"]["image"], "honey-open-canary:local")
        self.assertEqual(services["web"]["environment"]["BIND"], "0.0.0.0:8373")
        self.assertEqual(services["web"]["environment"]["SEMANTIC_SPARQL_URL"], "http://fuseki:3030/ds/sparql")
    def test_published_ports_and_publication_authority_are_configurable(self):
        services = self.config(PROXY_BIND_ADDRESS="0.0.0.0", PROXY_HTTP_PORT="28080",
                               PROXY_HTTPS_PORT="28443", OPENCANARY_SSH_PORT="4222", TARGET_HOST="canary.test:28443")["services"]
        ports = {(port["target"], port["published"], port["host_ip"]) for port in services["nginx"]["ports"]}
        self.assertEqual(ports, {(80, "28080", "0.0.0.0"), (443, "28443", "0.0.0.0")})
        self.assertEqual({port["published"] for port in services["opencanary"]["ports"]}, {"4222"})
        for name in ["web", "nginx"]:
            self.assertEqual(services[name]["environment"]["TARGET_HOST"], "canary.test:28443")
        self.assertEqual(services["nginx"]["environment"]["SPARQL_UPSTREAM"], "http://fuseki:3030/ds/sparql")
        self.assertEqual(services["nginx"]["environment"]["RUST_UPSTREAM"], "http://web:8373")



class CertificateCommands(unittest.TestCase):
    def test_certificate_helper_uses_compose_and_a_hostname_without_the_public_port(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            capture = folder / "calls.jsonl"
            docker = folder / "docker"
            docker.write_text("#!/usr/bin/env python3\nimport json, os, sys\n"
                              "with open(os.environ['CAPTURE_CALLS'], 'a') as log:\n"
                              "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n")
            docker.chmod(0o755)
            env = os.environ.copy()
            env.update({"PATH": str(folder) + ":" + env["PATH"], "CAPTURE_CALLS": str(capture),
                        "TARGET_HOST": "canary.test:28443", "CERTBOT_EMAIL": "fixture@example.test"})
            result = subprocess.run(["bash", str(ROOT / "scripts/init-letsencrypt.sh")],
                                    cwd=ROOT, env=env, check=True, capture_output=True, text=True)
            calls = [json.loads(line) for line in capture.read_text().splitlines()]
        self.assertEqual(calls[0], ["compose", "up", "-d", "nginx"])
        self.assertEqual(calls[-1], ["compose", "restart", "nginx"])
        self.assertEqual(calls[1][:8], ["compose", "run", "--rm", "--no-deps", "--entrypoint", "certbot", "certbot", "certonly"])
        self.assertEqual(calls[1][-2:], ["-d", "canary.test"])
        self.assertIn("live/canary.test/", result.stdout)


if __name__ == "__main__":
    unittest.main()
