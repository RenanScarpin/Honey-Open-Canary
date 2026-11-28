"""Check template rendering, configuration consistency, and identity without an endpoint."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
import uuid

from rdflib import Graph, RDF
from rdflib.namespace import OWL

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_config import EVIDENCE, validate_configuration
from configure import DEPLOYMENT_ID, HOST, SEMANTIC, SOURCE_NAMESPACE, write_fixture
from identity import render_templates, uuid_v8

ONTOLOGY = SEMANTIC.parents[1] / "honeypotOntology"


class PublicationContract(unittest.TestCase):
    def test_startup_requires_persistent_identity_settings(self):
        environment = {
            key: value for key, value in os.environ.items()
            if key not in {"SEMANTIC_DEPLOYMENT_ID", "SEMANTIC_SOURCE_NAMESPACE_UUID", "TARGET_HOST"}
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            result = subprocess.run(
                [sys.executable, str(SEMANTIC / "identity.py"), "--render", "--host", HOST, "--output", str(output)],
                env=environment, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("existing deployment/source UUIDs", result.stderr)
            self.assertFalse(output.exists())

    def test_rendering_preserves_templates_and_reuses_identities(self):
        mapping = SEMANTIC / "mapping.ttl"
        facts = SEMANTIC / "facts.ttl.example"
        original = (mapping.read_bytes(), facts.read_bytes())
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            render_templates(HOST, DEPLOYMENT_ID, SOURCE_NAMESPACE, mapping, facts, output)
            first = ((output / "mapping.ttl").read_bytes(), (output / "facts.ttl").read_bytes())
            render_templates(HOST, DEPLOYMENT_ID, SOURCE_NAMESPACE, mapping, facts, output)
            second = ((output / "mapping.ttl").read_bytes(), (output / "facts.ttl").read_bytes())
            self.assertEqual(first, second)
            self.assertIn(b"{record_uuid}", first[0])
            self.assertIn(b"{observation_uuid}", first[0])
            self.assertIn(b"{session_uuid}", first[0])
            self.assertNotIn(b"__PUBLIC_HOST__", first[0])
            self.assertIn(b"75cacf34-febe-8c77-8c20-79f003c3add8", first[1])
        self.assertEqual(original, (mapping.read_bytes(), facts.read_bytes()))

    def test_renderer_rejects_unknown_markers_without_partial_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            write_fixture(output)
            original = (output / "mapping.ttl").read_bytes()
            facts = Path(directory) / "facts.example"
            facts.write_text((SEMANTIC / "facts.ttl.example").read_text() + "\n# __UNKNOWN_MARKER__\n")
            with self.assertRaisesRegex(ValueError, "Unfilled markers"):
                render_templates(HOST, DEPLOYMENT_ID, SOURCE_NAMESPACE, SEMANTIC / "mapping.ttl", facts, output)
            self.assertEqual(original, (output / "mapping.ttl").read_bytes())

    def test_renderer_rejects_invalid_inputs_and_template_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            mapping, facts = SEMANTIC / "mapping.ttl", SEMANTIC / "facts.ttl.example"
            for host, deployment in [("honey.test/other", DEPLOYMENT_ID), (HOST, "invalid-uuid")]:
                with self.assertRaises(ValueError):
                    render_templates(host, deployment, SOURCE_NAMESPACE, mapping, facts, output)
                self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "overwrite"):
                render_templates(HOST, DEPLOYMENT_ID, SOURCE_NAMESPACE, mapping, facts, SEMANTIC)

    def test_rfc9562_appendix_b2(self):
        self.assertEqual(uuid_v8(uuid.NAMESPACE_DNS, "www.example.com"), "5c146b14-3c52-8afd-938a-375d0df1fbf6")

    def test_identity_is_scoped_and_repeatable(self):
        self.assertEqual(uuid_v8(uuid.NAMESPACE_DNS, "record:1"), uuid_v8(uuid.NAMESPACE_DNS, "record:1"))
        self.assertNotEqual(uuid_v8(uuid.NAMESPACE_DNS, "record:1"), uuid_v8(uuid.NAMESPACE_DNS, "observation:1"))
        self.assertNotEqual(uuid_v8(uuid.NAMESPACE_DNS, "record:1"), uuid_v8(uuid.NAMESPACE_URL, "record:1"))

    def test_outcomes_are_defined_only_in_ontology(self):
        ontology = Graph().parse(ONTOLOGY / "ontology/evidence.ttl")
        self.assertIn((EVIDENCE.authenticationOutcome, RDF.type, OWL.ObjectProperty), ontology)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_fixture(output)
            facts = Graph().parse(output / "facts.ttl")
            for outcome in [EVIDENCE.AuthenticationAccepted, EVIDENCE.AuthenticationRejected]:
                self.assertIn((outcome, RDF.type, EVIDENCE.AuthenticationOutcome), ontology)
                self.assertEqual(list(facts.triples((outcome, None, None))), [])

    def test_configuration_rejects_inconsistent_namespaces(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_fixture(output)
            args = [output / "mapping.ttl", output / "facts.ttl", output / "ontop.properties"]
            validate_configuration(*args, target_host="honey.test")
            mapping = args[0].read_text().replace(
                "80cead1350254eada92c9665ff343342", "00000000000000000000000000000001"
            )
            args[0].write_text(mapping)
            with self.assertRaisesRegex(ValueError, "namespace"):
                validate_configuration(*args)

    def test_unfilled_configuration_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            write_fixture(output)
            with self.assertRaisesRegex(ValueError, "Unfilled"):
                validate_configuration(
                    SEMANTIC / "mapping.ttl", output / "facts.ttl", output / "ontop.properties"
                )


if __name__ == "__main__":
    unittest.main()
