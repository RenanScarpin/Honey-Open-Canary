"""Check Compose wiring without a daemon and certificate commands without ACME calls."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit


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
            "POSTGRES_DB": "fixture", "POSTGRES_USER": "fixture_admin",
            "POSTGRES_PASSWORD": "fixture-admin-only", "SEMANTIC_DB_PASSWORD": "fixture-reader-only",
            "TARGET_HOST": "canary.test:18443",
            "SEMANTIC_DEPLOYMENT_ID": "5dc6ee46-12a8-421c-b901-1ae2d69aca1f",
            "SEMANTIC_SOURCE_NAMESPACE_UUID": "80cead13-5025-4ead-a92c-9665ff343342",
        }
        values.update(overrides)
        prefixes = ("POSTGRES_", "SEMANTIC_", "PROXY_", "COWRIE_", "COMPOSE_", "HONEY_SEMANTIC_TEST_")
        env = {key: value for key, value in os.environ.items()
               if key != "TARGET_HOST" and not key.startswith(prefixes)}
        source = ROOT / ("semantic/tests/compose.yml" if fixture else "docker-compose.yml")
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
        self.assertEqual(set(services), {
            "postgres", "postgres-init", "cowrie", "semantic-db-init", "semantic-render",
            "ontop", "web", "nginx", "certbot",
        })
        self.assertEqual(set(config["volumes"]), {"postgres-data", "semantic-rendered"})
        self.assertEqual(config["networks"]["default"]["driver"], "bridge")
        self.assertEqual(config["networks"]["default"]["name"], "honey-open-canary_default")
        for name, service in services.items():
            self.assertNotIn("container_name", service, name)
            self.assertNotIn("network_mode", service, name)
            if name not in {"nginx", "cowrie"}:
                self.assertFalse(service.get("ports"), name)
        self.assertEqual(services["web"]["image"], "honey-open-canary:local")
        self.assertEqual(services["web"]["environment"]["BIND"], "0.0.0.0:8373")
        self.assertEqual(services["web"]["environment"]["SEMANTIC_SPARQL_URL"], "http://ontop:8380/sparql")
        self.assertIn("-Dserver.address=0.0.0.0", services["ontop"]["environment"]["ONTOP_JAVA_ARGS"])
        self.assertEqual(services["cowrie"]["environment"]["POSTGRES_HOST"], "postgres")
        for name in ["postgres-init", "semantic-db-init"]:
            self.assertEqual(services[name]["command"][:4], ["-h", "postgres", "-p", "5432"])
        for volume in services["ontop"]["volumes"]:
            self.assertTrue(volume["read_only"])
        url = next(line.split("=", 1)[1] for line in (ROOT / "semantic/ontop.properties.example").read_text().splitlines()
                   if line.startswith("jdbc.url="))
        parsed = urlsplit(url.removeprefix("jdbc:"))
        self.assertEqual(parsed.hostname, "postgres")
        self.assertEqual(parse_qs(parsed.query)["readOnly"], ["true"])
        self.assertEqual(parse_qs(parsed.query)["readOnlyMode"], ["always"])

    def test_published_ports_and_publication_authority_are_configurable(self):
        services = self.config(PROXY_BIND_ADDRESS="0.0.0.0", PROXY_HTTP_PORT="28080",
                               PROXY_HTTPS_PORT="28443", COWRIE_SSH_PORT="4222",
                               COWRIE_TELNET_PORT="4223", TARGET_HOST="canary.test:28443")["services"]
        ports = {(port["target"], port["published"], port["host_ip"]) for port in services["nginx"]["ports"]}
        self.assertEqual(ports, {(80, "28080", "0.0.0.0"), (443, "28443", "0.0.0.0")})
        self.assertEqual({port["published"] for port in services["cowrie"]["ports"]}, {"4222", "4223"})
        for name in ["web", "semantic-render", "nginx"]:
            self.assertEqual(services[name]["environment"]["TARGET_HOST"], "canary.test:28443")
        self.assertEqual(services["nginx"]["environment"]["SPARQL_UPSTREAM"], "http://ontop:8380/sparql")
        self.assertEqual(services["nginx"]["environment"]["RUST_UPSTREAM"], "http://web:8373")

    def test_fixture_has_independent_proxy_ports_and_no_shared_network_namespace(self):
        config = self.config(fixture=True, HONEY_SEMANTIC_TEST_HTTP_PORT="29080",
                             HONEY_SEMANTIC_TEST_HTTPS_PORT="29443")
        self.assertEqual(config["name"], "honey-open-canary-semantic-test")
        for name, service in config["services"].items():
            self.assertNotIn("network_mode", service, name)
            if name != "nginx":
                self.assertFalse(service.get("ports"), name)
        ports = config["services"]["nginx"]["ports"]
        self.assertEqual({port["published"] for port in ports}, {"29080", "29443"})
        for name in ["render", "web", "nginx"]:
            self.assertEqual(config["services"][name]["environment"]["TARGET_HOST"], "honey.test:29443")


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
