"""Black-box tests against the standalone capture Compose stack; no publication services."""

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
import uuid

COMPOSE = Path(__file__).resolve().parents[1] / "compose.yml"


def compose(*args):
    return subprocess.run(["docker", "compose", "-f", str(COMPOSE), *args],
                          check=True, text=True, capture_output=True).stdout


def records():
    return json.loads(compose("exec", "-T", "opencanary", "python", "-c",
        "import json; from pathlib import Path; "
        "print(json.dumps([json.loads(line) for line in "
        "Path('/var/log/opencanary/events.jsonl').read_text().splitlines() if line]))"))


@unittest.skipUnless(os.environ.get("HONEY_OPENCANARY_INTEGRATION") == "1",
                     "Requires the standalone capture Compose stack and Paramiko")
class SSHCapture(unittest.TestCase):
    def test_native_password_attempt_ports_and_persistent_keys(self):
        import paramiko

        username = "step2-" + uuid.uuid4().hex[:12]
        password = "synthetic-password-only"
        port = int(os.environ.get("OPENCANARY_SSH_PORT", "3222"))

        def attempt():
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                with self.assertRaises(paramiko.AuthenticationException):
                    client.connect("127.0.0.1", port=port, username=username, password=password,
                                   look_for_keys=False, allow_agent=False,
                                   timeout=15, auth_timeout=15, banner_timeout=15)
                transport = client.get_transport()
                self.assertIsNotNone(transport)
                key = transport.get_remote_server_key().asbytes()
                banner = transport.remote_version
                return key, banner
            finally:
                client.close()

        first_key, first_banner = attempt()

        def matching_attempts(count):
            deadline = time.monotonic() + 15
            while True:
                all_records = records()
                matches = [row for row in all_records if row.get("logtype") == 4002
                           and row.get("logdata", {}).get("USERNAME") == username]
                if len(matches) >= count:
                    self.assertEqual(len(matches), count)
                    return all_records, matches
                if time.monotonic() >= deadline:
                    self.fail("Password attempt did not reach the native JSONL log")
                time.sleep(0.25)

        all_records, matches = matching_attempts(1)
        self.assertTrue({4000, 4001, 4002}.issubset({row.get("logtype") for row in all_records}))
        row = matches[0]
        self.assertEqual(row["node_id"], "honey-open-canary-ssh")
        self.assertEqual(row["logdata"]["PASSWORD"], password)
        self.assertEqual(row["logdata"]["LOCALVERSION"], first_banner)
        self.assertTrue(row["logdata"]["REMOTEVERSION"].startswith("SSH-2.0-paramiko"))
        self.assertNotIn("SESSION", row["logdata"])
        for name in ["success", "outcome", "authenticationOutcome"]:
            self.assertNotIn(name, row)
            self.assertNotIn(name, row["logdata"])
        for name in ["utc_time", "local_time", "local_time_adjusted"]:
            datetime.strptime(row[name], "%Y-%m-%d %H:%M:%S.%f")
        for name in ["src_host", "dst_host"]:
            self.assertIsInstance(row[name], str)
            self.assertTrue(row[name])
        self.assertIsInstance(row["src_port"], int)
        self.assertGreater(row["src_port"], 0)
        self.assertEqual(row["dst_port"], 2222)
        for other in all_records:
            if other.get("logtype") == 4000:
                self.assertIsInstance(other["logdata"]["SESSION"], str)
            if other.get("logtype") == 4001:
                self.assertNotIn("SESSION", other["logdata"])

        # Check actual socket tables, including unexposed ports and UDP services.
        sockets = json.loads(compose("exec", "-T", "opencanary", "python", "-c", """
import json
from pathlib import Path
listeners = []
for protocol in ['tcp', 'tcp6', 'udp', 'udp6']:
    for line in Path('/proc/net/' + protocol).read_text().splitlines()[1:]:
        parts = line.split()
        if protocol.startswith('tcp') and parts[3] != '0A':
            continue
        address, port = parts[1].split(':')
        if address == '0B00007F':  # Docker's embedded DNS resolver.
            continue
        listeners.append([protocol, int(port, 16)])
print(json.dumps(listeners))
"""))
        self.assertEqual(sockets, [["tcp", 2222]])
        container = compose("ps", "-q", "opencanary").strip()
        details = json.loads(subprocess.check_output(["docker", "inspect", container], text=True))[0]
        self.assertEqual(details["Config"]["User"], "10001:10001")
        self.assertTrue(details["HostConfig"]["ReadonlyRootfs"])
        self.assertEqual(details["HostConfig"]["CapDrop"], ["ALL"])
        self.assertEqual(set(details["HostConfig"]["PortBindings"]), {"2222/tcp"})
        self.assertNotEqual(details["HostConfig"]["NetworkMode"], "host")
        before_health = records()
        subprocess.run(["docker", "exec", container, *details["Config"]["Healthcheck"]["Test"][1:]],
                       check=True, capture_output=True, text=True)
        self.assertEqual(records(), before_health, "Health checks must not generate capture records")

        # New container, same named volumes: keys and prior log records must survive.
        compose("up", "-d", "--no-deps", "--force-recreate", "--wait",
                "--wait-timeout", "120", "opencanary")
        second_key, second_banner = attempt()
        self.assertEqual(first_key, second_key)
        self.assertEqual(first_banner, second_banner)
        _, matches = matching_attempts(2)
        self.assertEqual(matches[0], row)
        self.assertEqual(matches[1]["logdata"]["PASSWORD"], password)


if __name__ == "__main__":
    unittest.main()
