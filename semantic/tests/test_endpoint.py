"""Exercise the actual Ontop endpoint and PostgreSQL fixture; opt in explicitly."""

import json
import os
import ssl
from pathlib import Path
import subprocess
import sys
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener, urlopen

from rdflib import BNode, Graph, Namespace, URIRef
from rdflib.compare import isomorphic

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_config import CORE, EVIDENCE
from identity import uuid_v8

COMPOSE = Path(__file__).with_name("compose.yml")
SEMANTIC = Path(__file__).resolve().parents[1]
RR = Namespace("http://www.w3.org/ns/r2rml#")
MAPPING = Namespace("urn:honey:mapping:")
ENDPOINT = "https://127.0.0.1:18443/sparql"
NAMESPACE = "80cead13-5025-4ead-a92c-9665ff343342"
BASE = "https://honey.test/data/deployments/5dc6ee46-12a8-421c-b901-1ae2d69aca1f"
PREFIXES = f"PREFIX evidence: <{EVIDENCE}>\n"
PREFIXES += """PREFIX infra: <https://example.org/honeypot/infrastructure/>
PREFIX inter: <https://example.org/honeypot/interaction/>
PREFIX enrich: <https://example.org/honeypot/enrichment/>
PREFIX core: <https://ontology.unifiedcyberontology.org/uco/core/>
PREFIX observable: <https://ontology.unifiedcyberontology.org/uco/observable/>
PREFIX types: <https://ontology.unifiedcyberontology.org/uco/types/>
"""


def sql(query, reader=False, check=True):
    command = ["docker", "compose", "-f", str(COMPOSE), "exec", "-T"]
    if reader:
        command += ["-e", "PGPASSWORD=fixture-reader-only"]
    command += ["db", "psql", "-h", "127.0.0.1", "-U", "honey_semantic" if reader else "fixture_admin", "-d", "semantic_test", "-At", "-v", "ON_ERROR_STOP=1", "-c", query]
    return subprocess.run(command, text=True, capture_output=True, check=check)


def provision_reader():
    subprocess.run(["docker", "compose", "-f", str(COMPOSE), "run", "--rm", "role"], check=True)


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


def resource(kind, name):
    return BASE + "/" + kind + "/" + uuid_v8(NAMESPACE, name)


def observation(table, rule, key, key_type="int4"):
    return resource("observations", f"observation:{rule}:public.{table}:id:{key_type}:{key}")


def ask(query):
    return json.loads(sparql(PREFIXES + query))["boolean"]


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
        # 4 auth, 4 session state, 4 network, 2 catalog banners, 3 session client
        # states, 3 fingerprints, 3 recordings, 6 file reports, and 5 inputs.
        self.assertEqual(int(rows[0]["count"]["value"]), 34)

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

    def test_reader_reprovisioning_revokes_stale_table_grants(self):
        try:
            sql("CREATE TABLE public.legacy_fixture (id integer); "
                "INSERT INTO public.legacy_fixture VALUES (1); "
                "GRANT SELECT ON public.legacy_fixture, public.private_fixture TO honey_semantic")
            self.assertEqual(sql("SELECT id FROM public.legacy_fixture", reader=True).stdout.strip(), "1")
            provision_reader()
            for table in ["legacy_fixture", "private_fixture", "sensors"]:
                result = sql(f"SELECT * FROM public.{table}", reader=True, check=False)
                self.assertNotEqual(result.returncode, 0, table)
                self.assertIn("permission denied", result.stderr.lower())
            self.assertEqual(sql("SELECT count(*) FROM public.auth", reader=True).stdout.strip(), "4")
            self.assertEqual(sql("SELECT count(*) FROM public.legacy_fixture").stdout.strip(), "1")
        finally:
            sql("REVOKE ALL PRIVILEGES ON public.private_fixture FROM honey_semantic; "
                "DROP TABLE IF EXISTS public.legacy_fixture")

    def test_all_extended_sql_uuids_match_python_with_reader_privileges(self):
        mapping = Graph().parse(SEMANTIC / "generated/test/mapping.ttl")
        count = 0
        for logical, value in mapping.subject_objects(RR.sqlQuery):
            if not str(logical).startswith(str(MAPPING) + "extension"):
                continue
            rows = json.loads(sql(f"SELECT json_agg(result) FROM ({value}) result", reader=True).stdout)
            for row in rows or []:
                for key, name in row.items():
                    if key.endswith("_name") and key[:-5] + "_uuid" in row:
                        expected = uuid_v8(NAMESPACE, name) if name is not None else None
                        self.assertEqual(row[key[:-5] + "_uuid"], expected)
            count += 1
        self.assertEqual(count, 7)

    def test_source_records_cover_published_tables_without_broad_database_grants(self):
        rows = bindings("SELECT ?locator WHERE { ?record a evidence:SourceRecord ; evidence:recordLocator ?locator ; evidence:inSourceDataset ?dataset }")
        tables = {row["locator"]["value"].split(":")[1] for row in rows}
        self.assertEqual(tables, {"public." + name for name in [
            "auth", "sessions", "clients", "input", "ttylog",
            "downloads", "keyfingerprints",
        ]})
        result = sql("SELECT * FROM public.private_fixture", reader=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("permission denied", result.stderr.lower())
        result = sql("SET transaction_read_only = off; UPDATE public.downloads SET outfile = 'must-not-write' WHERE id = 1", reader=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("permission denied", result.stderr.lower())

    def test_conservative_input_classification_never_invents_outcomes(self):
        first = observation("input", "input-conservative-v1", 1)
        empty = observation("input", "input-conservative-v1", 5)
        self.assertTrue(ask(f'ASK {{ <{first}> a evidence:CommandSubmissionObservation ; evidence:commandText "whoami" }}'))
        self.assertTrue(ask(f'ASK {{ <{empty}> evidence:commandText "" }}'))
        for key in [2, 3, 4]:
            iri = observation("input", "input-conservative-v1", key)
            self.assertTrue(ask(f"ASK {{ <{iri}> a evidence:EventObservation }}"))
            self.assertFalse(ask(f"ASK {{ <{iri}> a evidence:CommandObservation }}"))
            self.assertFalse(ask(f"ASK {{ <{iri}> evidence:commandText ?text }}"))
        self.assertFalse(ask('ASK { ?s ?p "ambiguous imported submission" }'))
        for key in range(1, 6):
            iri = observation("input", "input-conservative-v1", key)
            self.assertFalse(ask(f"ASK {{ <{iri}> evidence:reportedOutcome ?outcome }}"))
        null_session = observation("input", "input-conservative-v1", 4)
        self.assertFalse(ask(f"ASK {{ <{null_session}> evidence:inSession ?session }}"))

    def test_client_catalog_time_and_current_session_attributes_are_distinct(self):
        catalog = observation("clients", "client-banner-v1", 1)
        session = observation("sessions", "session-client-state-v1", "00000000000000000000000000000001", "bpchar")
        rows = bindings(f"""SELECT ?columns ?rows ?time WHERE {{
            <{session}> evidence:clientBanner "SSH-2.0-fixture" ;
                evidence:terminalColumns ?columns ; evidence:terminalRows ?rows .
            <{catalog}> evidence:supportedByRecord ?record .
            ?record core:objectCreatedTime ?time
        }}""")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["columns"]["value"], rows[0]["rows"]["value"]), ("80", "24"))
        self.assertTrue(rows[0]["time"]["value"].startswith("2000-01-01"))
        self.assertFalse(ask(f"ASK {{ <{catalog}> evidence:observedAtTime ?time }}"))
        self.assertFalse(ask(f"ASK {{ <{session}> evidence:observedAtTime ?time }}"))
        truncated = observation("sessions", "session-client-state-v1", "00000000000000000000000000000002", "bpchar")
        self.assertTrue(ask(f'ASK {{ <{truncated}> evidence:clientBanner "SSH-2.0-second" }}'))
        self.assertFalse(ask(f"ASK {{ <{truncated}> evidence:terminalColumns ?columns }}"))

    def test_network_context_preserves_session_source_addresses(self):
        rows = bindings('''SELECT ?session ?ip WHERE {
            ?observation evidence:inSession ?session ; evidence:networkConnection ?connection .
            ?session inter:sessionConnection ?connection .
            ?connection core:hasFacet/observable:src ?address .
            ?address a observable:IPv4Address ; core:hasFacet/observable:addressValue ?ip .
        }''')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ip"]["value"], "203.0.113.10")
        addresses = bindings('SELECT DISTINCT ?address WHERE { ?address a observable:IPAddress }')
        self.assertEqual(len(addresses), 2)
        self.assertTrue(ask('ASK { ?address a observable:IPv6Address ; core:hasFacet/observable:addressValue "2001:db8::1" }'))
        for invalid in ["not-an-ip", "192.0.2.1/24"]:
            self.assertFalse(ask(f'ASK {{ ?address a observable:IPAddress ; core:hasFacet/observable:addressValue "{invalid}" }}'))
        self.assertFalse(ask("ASK { ?facet observable:sourcePort ?port }"))
        self.assertFalse(ask('ASK { ?sensor a observable:IPAddress ; core:hasFacet/observable:addressValue "fixture-sensor" }'))

    def test_fingerprints_and_recordings_preserve_partial_information(self):
        key = observation("keyfingerprints", "client-key-fingerprint-v1", 1)
        self.assertTrue(ask(f'''ASK {{ <{key}> evidence:presentedUsername "root" ; evidence:hasFingerprint ?fingerprint .
            ?fingerprint inter:fingerprintKind "ssh-public-key" ; inter:fingerprintValue "SHA256:reported-fixture" }}'''))
        self.assertFalse(ask(f"ASK {{ <{key}> evidence:authenticationOutcome ?outcome }}"))
        self.assertFalse(ask("ASK { ?fingerprint inter:fingerprintHashAlgorithm ?algorithm }"))
        empty = observation("keyfingerprints", "client-key-fingerprint-v1", 2)
        self.assertFalse(ask(f"ASK {{ <{empty}> evidence:hasFingerprint ?fingerprint }}"))
        recording = observation("ttylog", "terminal-recording-v1", 1)
        self.assertTrue(ask(f'''ASK {{ <{recording}> evidence:hasSupportingArtifact ?artifact .
            ?artifact a evidence:TerminalRecording, evidence:CapturedFile ;
                core:hasFacet/observable:filePath "var/lib/cowrie/tty/synthetic-recording" }}'''))
        missing = observation("ttylog", "terminal-recording-v1", 2)
        self.assertFalse(ask(f"ASK {{ <{missing}> evidence:hasSupportingArtifact ?artifact }}"))

    def test_file_reports_keep_urls_artifacts_and_hashes_separate(self):
        rows = bindings('''SELECT ?artifact ?url ?hash ?digest WHERE {
            ?observation a evidence:FileCaptureObservation, evidence:FileTransferObservation ;
                evidence:hasSupportingArtifact ?artifact ; evidence:requestedURL ?url .
            ?artifact a evidence:CapturedFile ; core:hasFacet/observable:hash ?hash .
            ?hash types:hashMethod "SHA256" ; types:hashValue ?digest .
            ?url a observable:URL ; core:hasFacet/observable:fullValue "https://example.test/file"
        }''')
        self.assertEqual(len(rows), 1)
        self.assertNotEqual(rows[0]["artifact"]["value"], rows[0]["url"]["value"])
        self.assertEqual(rows[0]["digest"]["datatype"], "http://www.w3.org/2001/XMLSchema#hexBinary")
        self.assertEqual(rows[0]["digest"]["value"].lower(), "a" * 64)
        hashes = bindings('SELECT ?hash WHERE { ?hash a types:Hash ; types:hashValue ?value }')
        self.assertEqual(len(hashes), 2)
        url_only = observation("downloads", "file-report-v1", 2)
        self.assertTrue(ask(f"ASK {{ <{url_only}> a evidence:FileTransferObservation }}"))
        self.assertFalse(ask(f"ASK {{ <{url_only}> a evidence:FileCaptureObservation }}"))
        self.assertFalse(ask(f"ASK {{ <{url_only}> evidence:hasSupportingArtifact ?artifact }}"))
        self.assertFalse(ask(f"ASK {{ <{url_only}> evidence:reportedOutcome ?outcome }}"))
        redirection = observation("downloads", "file-report-v1", 3)
        self.assertTrue(ask(f'ASK {{ <{redirection}> evidence:captureMethod "redirection" ; evidence:targetPath "/tmp/payload" }}'))
        self.assertFalse(ask(f"ASK {{ <{redirection}> evidence:hasSupportingArtifact/core:hasFacet/observable:hash ?hash }}"))
        self.assertFalse(ask('ASK { ?s ?p "not-a-hash" }'))

    def test_capture_schema_and_reader_grants_exclude_retired_tables(self):
        tables = sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public'").stdout.splitlines()
        self.assertEqual(set(tables), {
            "sensors", "clients", "sessions", "auth", "input", "ttylog",
            "downloads", "keyfingerprints", "private_fixture",
        })
        grants = sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                     "AND has_table_privilege('honey_semantic', format('%I.%I', schemaname, tablename), 'SELECT')").stdout.splitlines()
        self.assertEqual(set(grants), {
            "clients", "sessions", "auth", "input", "ttylog", "downloads", "keyfingerprints",
        })
        self.assertFalse(ask("ASK { ?result a enrich:EnrichmentResult }"))
        self.assertFalse(ask("ASK { ?result a enrich:AnalyticalResult }"))
        self.assertFalse(ask(f'ASK {{ ?result ?p ?o . FILTER(isIRI(?result) && STRSTARTS(STR(?result), "{BASE}/results/")) }}'))

    def test_deployment_software_and_persona_replace_the_sensor_catalog(self):
        rows = bindings('''SELECT ?name ?version WHERE {
            ?deployment a infra:HoneypotDeployment ; infra:hasSoftware ?software .
            ?software a observable:Software ; core:name ?name ;
                core:hasFacet/observable:version ?version
        }''')
        self.assertEqual({(r["name"]["value"], r["version"]["value"]) for r in rows}, {
            ("Cowrie", "3.1.2"), ("PostgreSQL", "17"), ("Ontop", "5.5.0"),
        })
        self.assertTrue(ask('''ASK {
            ?deployment infra:presentsEnvironment ?environment .
            ?environment a infra:PresentedEnvironment ; core:name "db-prod-02"
        }'''))
        self.assertFalse(ask('ASK { ?software a observable:Software ; core:name "OpenSSH" }'))
        self.assertFalse(ask('ASK { ?record evidence:recordLocator "locator-v1:public.sensors:id:int4:100" }'))
        retired = resource("records", "record-v1:public.sensors:id:int4:100")
        self.assertFalse(ask(f"ASK {{ ?observation evidence:supportedByRecord <{retired}> }}"))
        self.assertEqual(sql("SELECT count(*) FROM public.sensors").stdout.strip(), "2")
        result = sql("SELECT * FROM public.sensors", reader=True, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("permission denied", result.stderr.lower())

    def test_session_updates_keep_report_and_connection_identity(self):
        key = "00000000000000000000000000000001"
        report = observation("sessions", "session-network-v1", key, "bpchar")
        connection = resource("objects", "connection-v1:public.sessions:id:bpchar:" + key)
        try:
            sql(f"UPDATE public.sessions SET ip = '198.51.100.20' WHERE id = '{key}'")
            self.assertTrue(ask(f'''ASK {{ <{report}> evidence:networkConnection <{connection}> .
                <{connection}> core:hasFacet/observable:src/core:hasFacet/observable:addressValue "198.51.100.20" }}'''))
        finally:
            sql(f"UPDATE public.sessions SET ip = '203.0.113.10' WHERE id = '{key}'")

    def test_extended_example_queries(self):
        for name, expected in [("commands.rq", 2), ("captured-files.rq", 5), ("network-context.rq", 2), ("infrastructure.rq", 3)]:
            with self.subTest(query=name):
                query = (SEMANTIC / "queries" / name).read_text()
                rows = json.loads(sparql(query))["results"]["bindings"]
                self.assertEqual(len(rows), expected)

    def test_internal_facets_are_blank_nodes_and_keep_complete_paths(self):
        rows = bindings("SELECT DISTINCT ?owner ?facet ?class WHERE { ?owner core:hasFacet ?facet . ?facet a ?class }")
        self.assertTrue(rows)
        self.assertTrue(all(row["owner"]["type"] == "uri" for row in rows))
        self.assertTrue(all(row["facet"]["type"] == "bnode" for row in rows))
        self.assertTrue({
            "SoftwareFacet", "NetworkConnectionFacet", "IPv4AddressFacet", "IPv6AddressFacet",
            "FileFacet", "ContentDataFacet", "URLFacet",
        }.issubset({row["class"]["value"].rsplit("/", 1)[-1] for row in rows}))
        self.assertFalse(ask('ASK { ?s ?p ?o . FILTER(isIRI(?s) && CONTAINS(STR(?s), "/facets/")) }'))
        self.assertFalse(ask('ASK { ?s ?p ?o . FILTER(isIRI(?o) && CONTAINS(STR(?o), "/facets/")) }'))
        self.assertEqual(len(bindings('''SELECT ?facet WHERE {
            ?address core:hasFacet ?facet . ?facet observable:addressValue "203.0.113.10"
        }''')), 1)
        self.assertEqual(bindings('''SELECT ?facet WHERE {
            ?owner core:hasFacet ?facet
        } GROUP BY ?facet HAVING(COUNT(DISTINCT ?owner) > 1)'''), [])

    def test_construct_exports_facet_description_from_artifact_iri(self):
        artifact = resource("artifacts", "captured-file-v1:public.downloads:id:int4:1")
        query = PREFIXES + f'''CONSTRUCT {{ <{artifact}> core:hasFacet ?facet . ?facet ?p ?value }}
            WHERE {{ <{artifact}> core:hasFacet ?facet . ?facet ?p ?value }}'''
        graph = Graph().parse(data=sparql(query, accept="text/turtle"), format="turtle")
        core = Namespace("https://ontology.unifiedcyberontology.org/uco/core/")
        observable = Namespace("https://ontology.unifiedcyberontology.org/uco/observable/")
        facets = list(graph.objects(URIRef(artifact), core.hasFacet))
        self.assertEqual(len(facets), 2)
        self.assertTrue(all(isinstance(facet, BNode) for facet in facets))
        self.assertTrue(list(graph.objects(None, observable.filePath)))
        self.assertTrue(list(graph.objects(None, observable.hash)))



class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        return None


def data_response(path, accept='text/turtle', method='GET'):
    opener = build_opener(HTTPSHandler(context=ssl._create_unverified_context()), NoRedirect())
    request = Request('https://127.0.0.1:18443' + path, method=method,
                      headers={'Host': 'honey.test', 'Accept': accept})
    try:
        response = opener.open(request, timeout=25)
    except HTTPError as error:
        response = error
    with response:
        return response.code, response.headers, response.read()


@unittest.skipUnless(os.environ.get('HONEY_SEMANTIC_INTEGRATION') == '1', 'Requires the isolated Compose fixture')
class ResourceDescriptions(unittest.TestCase):
    def test_every_published_instance_iri_has_a_description(self):
        rows = bindings(f'''SELECT DISTINCT ?resource WHERE {{
            {{ ?resource ?p ?o }} UNION {{ ?s ?p ?resource }}
            FILTER(isIRI(?resource) && STRSTARTS(STR(?resource), "{BASE}"))
        }}''')
        resources = {row['resource']['value'] for row in rows}
        self.assertIn(BASE, resources)
        kinds = {iri.removeprefix(BASE + '/').split('/')[0] for iri in resources if iri != BASE}
        self.assertEqual(kinds, {
            'datasets', 'records', 'observations', 'sessions', 'objects',
            'artifacts', 'hashes', 'software', 'environments',
        })
        for iri in sorted(resources):
            with self.subTest(resource=iri):
                path = urlsplit(iri).path
                code, headers, _ = data_response(path)
                self.assertEqual(code, 303)
                self.assertEqual(headers['Location'], iri + '/description')
                code, headers, body = data_response(path + '/description')
                self.assertEqual(code, 200)
                self.assertEqual(headers.get_content_type(), 'text/turtle')
                self.assertEqual(headers['Cache-Control'], 'no-store')
                graph = Graph().parse(data=body, format='turtle')
                self.assertTrue(list(graph.triples((URIRef(iri), None, None))))
                self.assertTrue(all(subject == URIRef(iri) or isinstance(subject, BNode)
                                    for subject in graph.subjects()))

    def test_turtle_and_jsonld_include_facets_and_preserve_resource_identity(self):
        cases = [
            resource('artifacts', 'captured-file-v1:public.downloads:id:int4:1'),
            resource('artifacts', 'terminal-recording-v1:public.ttylog:id:int4:1'),
        ]
        cases += [row['software']['value'] for row in bindings('SELECT ?software WHERE { ?software a observable:Software }')]
        for iri in cases:
            with self.subTest(resource=iri):
                graphs = []
                for accept, fmt in [('text/turtle', 'turtle'), ('application/ld+json', 'json-ld')]:
                    code, headers, body = data_response(urlsplit(iri).path + '/description', accept)
                    self.assertEqual(code, 200)
                    self.assertEqual(headers.get_content_type(), accept)
                    graph = Graph().parse(data=body, format=fmt)
                    facets = list(graph.objects(URIRef(iri), CORE.hasFacet))
                    self.assertTrue(facets)
                    self.assertTrue(all(isinstance(facet, BNode) for facet in facets))
                    self.assertTrue(all(list(graph.triples((facet, None, None))) for facet in facets))
                    graphs.append(graph)
                self.assertTrue(isomorphic(*graphs))

    def test_missing_resources_retired_facets_and_unknown_paths_are_404(self):
        missing = BASE + '/objects/00000000-0000-8000-8000-000000000000'
        for iri in [missing, missing + '/description', BASE + '/facets/' + NAMESPACE,
                    BASE + '/results/' + NAMESPACE, BASE + '/results/' + NAMESPACE + '/description',
                    BASE + '/unknown/' + NAMESPACE, BASE + '/objects/not-a-uuid', BASE + '/description/extra']:
            code, headers, _ = data_response(urlsplit(iri).path)
            self.assertEqual(code, 404, iri)
            self.assertNotIn('Location', headers)

    def test_http_negotiation_head_and_method_errors(self):
        path = urlsplit(BASE).path
        code, headers, _ = data_response(path + '/description', 'application/ld+json;q=0.9,text/turtle;q=0.1')
        self.assertEqual(code, 200)
        self.assertEqual(headers.get_content_type(), 'application/ld+json')
        self.assertEqual(headers['Vary'], 'Accept')
        self.assertEqual(data_response(path + '/description', 'application/json')[0], 406)
        code, headers, body = data_response(path + '/description', method='HEAD')
        self.assertEqual(code, 200)
        self.assertEqual(body, b'')
        self.assertEqual(data_response(path, method='POST')[0], 405)


if __name__ == "__main__":
    unittest.main()
