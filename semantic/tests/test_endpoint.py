"""Exercise the actual Ontop endpoint and PostgreSQL fixture; opt in explicitly."""

import json
import os
import ssl
from pathlib import Path
import subprocess
import sys
import unittest
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from rdflib import Graph, Namespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_config import EVIDENCE
from identity import uuid_v8

COMPOSE = Path(__file__).with_name("compose.yml")
SEMANTIC = Path(__file__).resolve().parents[1]
RR = Namespace("http://www.w3.org/ns/r2rml#")
MAPPING = Namespace("urn:honey:mapping:")
ENDPOINT = "https://127.0.0.1:18443/sparql"
NAMESPACE = "80cead13-5025-4ead-a92c-9665ff343342"
BASE = "https://honey.test/data/deployments/5dc6ee46-12a8-421c-b901-1ae2d69aca1f"
PREFIXES = f"PREFIX evidence: <{EVIDENCE}>\n"


def sql(query, reader=False, check=True):
    command = ["docker", "compose", "-f", str(COMPOSE), "exec", "-T"]
    if reader:
        command += ["-e", "PGPASSWORD=fixture-reader-only"]
    command += ["db", "psql", "-h", "127.0.0.1", "-U", "honey_semantic" if reader else "fixture_admin", "-d", "semantic_test", "-At", "-v", "ON_ERROR_STOP=1", "-c", query]
    return subprocess.run(command, text=True, capture_output=True, check=check)


def sparql(query, method="POST", accept="application/sparql-results+json"):
    if method == "GET":
        request = Request(ENDPOINT + "?" + urlencode({"query": query}), headers={"Accept": accept})
    elif method == "RAW":
        request = Request(ENDPOINT, data=query.encode(), headers={"Accept": accept, "Content-Type": "application/sparql-query"})
    else:
        request = Request(ENDPOINT, data=urlencode({"query": query}).encode(), headers={"Accept": accept, "Content-Type": "application/x-www-form-urlencoded"})
    request.add_header("Host", "honey.test")
    # The isolated Nginx fixture intentionally uses its self-signed bootstrap certificate.
    with urlopen(request, timeout=25, context=ssl._create_unverified_context()) as response:
        return response.read()


def bindings(query):
    return json.loads(sparql(PREFIXES + query))["results"]["bindings"]


@unittest.skipUnless(os.environ.get("HONEY_SEMANTIC_INTEGRATION") == "1", "Requires the isolated Compose fixture")
class EndpointIntegration(unittest.TestCase):
    def test_sql_matches_rfc_vector_and_python(self):
        vector = Path(__file__).with_name("uuid-vector.sql").read_text()
        self.assertEqual(sql(vector).stdout.strip(), "5c146b14-3c52-8afd-938a-375d0df1fbf6")
        mapping = Graph().parse(SEMANTIC / "generated/test/mapping.ttl")
        for logical, table, rule, key_type in [
            (MAPPING.authSQL, "auth", "authentication-v1", "int4"),
            (MAPPING.sessionsSQL, "sessions", "session-state-v1", "bpchar"),
        ]:
            query = str(mapping.value(logical, RR.sqlQuery))
            rows = json.loads(sql(f"SELECT json_agg(result) FROM ({query}) result").stdout)
            for row in rows:
                key = row["local_id"]
                record_name = f"record-v1:public.{table}:id:{key_type}:{key}"
                observation_name = f"observation:{rule}:public.{table}:id:{key_type}:{key}"
                self.assertEqual(row["record_uuid"], uuid_v8(NAMESPACE, record_name))
                self.assertEqual(row["observation_uuid"], uuid_v8(NAMESPACE, observation_name))

    def test_ontology_individuals_are_available_without_duplicated_facts(self):
        rows = bindings('''SELECT ?outcome WHERE {
            VALUES ?outcome { evidence:AuthenticationAccepted evidence:AuthenticationRejected }
            ?outcome a evidence:AuthenticationOutcome
        }''')
        self.assertEqual({row["outcome"]["value"] for row in rows}, {
            str(EVIDENCE.AuthenticationAccepted), str(EVIDENCE.AuthenticationRejected)
        })

    def test_ontology_superclass_inference(self):
        rows = bindings("SELECT (COUNT(?o) AS ?count) WHERE { ?o a evidence:Observation }")
        expected = int(sql("SELECT (SELECT count(*) FROM auth) + (SELECT count(*) FROM sessions)").stdout)
        self.assertEqual(int(rows[0]["count"]["value"]), expected)

    def test_get_ask_and_authentication_count(self):
        self.assertTrue(json.loads(sparql("ASK {}", method="GET"))["boolean"])
        self.assertTrue(json.loads(sparql("ASK {}", method="RAW"))["boolean"])
        count = bindings("SELECT (COUNT(?o) AS ?count) WHERE { ?o a evidence:AuthenticationObservation }")[0]["count"]["value"]
        self.assertEqual(int(count), int(sql("SELECT count(*) FROM public.auth").stdout))

    def test_outcomes_unknown_and_session_context(self):
        rows = bindings("SELECT ?o ?s ?outcome WHERE { ?o a evidence:AuthenticationObservation . OPTIONAL { ?o evidence:inSession ?s } OPTIONAL { ?o evidence:authenticationOutcome ?outcome } }")
        self.assertEqual(len(rows), 4)
        outcomes = [row.get("outcome", {}).get("value") for row in rows]
        self.assertEqual(outcomes.count(str(EVIDENCE.AuthenticationAccepted)), 1)
        self.assertEqual(outcomes.count(str(EVIDENCE.AuthenticationRejected)), 2)
        self.assertEqual(outcomes.count(None), 1)
        sessions = bindings("SELECT DISTINCT ?s WHERE { ?a evidence:inSession ?s ; evidence:authenticationOutcome evidence:AuthenticationAccepted . ?b evidence:inSession ?s ; evidence:authenticationOutcome evidence:AuthenticationRejected }")
        self.assertEqual(len(sessions), 1)

    def test_null_and_empty_values(self):
        rows = bindings('SELECT ?password ?username ?time WHERE { ?o evidence:presentedPassword "" . OPTIONAL { ?o evidence:presentedPassword ?password } OPTIONAL { ?o evidence:presentedUsername ?username } OPTIONAL { ?o evidence:observedAtTime ?time } }')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["password"]["value"], "")
        self.assertNotIn("username", rows[0])
        self.assertNotIn("time", rows[0])

    def test_traceability_and_identity(self):
        rows = bindings("SELECT ?o ?record ?dataset ?locator ?deployment WHERE { ?o a evidence:AuthenticationObservation ; evidence:observedAtDeployment ?deployment ; evidence:supportedByRecord ?record . ?record evidence:recordLocator ?locator ; evidence:inSourceDataset ?dataset }")
        self.assertEqual(len(rows), 4)
        expected = BASE + "/observations/" + uuid_v8(NAMESPACE, "observation:authentication-v1:public.auth:id:int4:1")
        self.assertIn(expected, {row["o"]["value"] for row in rows})
        self.assertTrue(all(row["o"]["value"] != row["record"]["value"] for row in rows))
        self.assertEqual({row["deployment"]["value"] for row in rows}, {BASE})

    def test_current_updates_preserve_identity(self):
        iri = BASE + "/observations/" + uuid_v8(NAMESPACE, "observation:authentication-v1:public.auth:id:int4:2")
        try:
            sql("UPDATE public.auth SET username = 'updated-reader' WHERE id = 2")
            rows = bindings(f"SELECT ?username WHERE {{ <{iri}> evidence:presentedUsername ?username }}")
            self.assertEqual(rows[0]["username"]["value"], "updated-reader")
        finally:
            sql("UPDATE public.auth SET username = 'root' WHERE id = 2")

    def test_reader_has_no_write_grant(self):
        result = sql("SET transaction_read_only = off; UPDATE public.auth SET username = 'must-not-write' WHERE id = 1", reader=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("permission denied", result.stderr.lower())
        self.assertEqual(sql("SELECT username FROM public.auth WHERE id = 1").stdout.strip(), "root")



if __name__ == "__main__":
    unittest.main()
