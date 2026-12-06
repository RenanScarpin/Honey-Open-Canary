"""Check pinned imports, offline closure and rejection of invalid dependency bytes."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dependencies import CATALOG, ONTOLOGY_IRI, cache_import, prepare_dependencies, resolve_imports

PREFIX = "https://w3id.org/honeystuff/"
MODULE = PREFIX + "evidence/0.1.0"


def document(iri, imports=()):
    ontology = PREFIX if iri == ONTOLOGY_IRI else iri.rsplit("/", 1)[0]
    text = (f"<{ontology}> a <http://www.w3.org/2002/07/owl#Ontology> ; "
            f"<http://www.w3.org/2002/07/owl#versionIRI> <{iri}> .\n")
    for target in imports:
        text += f"<{ontology}> <http://www.w3.org/2002/07/owl#imports> <{target}> .\n"
    return text.encode()


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)
        self.documents = {ONTOLOGY_IRI: document(ONTOLOGY_IRI, [MODULE]),
                          MODULE: document(MODULE, [ONTOLOGY_IRI])}

    def response(self, request, timeout):
        result = io.BytesIO(self.documents[request.full_url])
        result.headers = {"Content-Type": "text/plain"}
        self.assertIn("text/turtle", request.get_header("Accept"))
        return result

    def test_download_then_resolve_complete_closure_without_network(self):
        with patch("dependencies.urlopen", side_effect=self.response) as fetch:
            prepare_dependencies(self.cache)
            self.assertEqual(fetch.call_count, 2)
        with patch("dependencies.urlopen", side_effect=AssertionError("Network forbidden")):
            prepare_dependencies(self.cache, offline=True)
            self.assertEqual({iri for iri, *_ in resolve_imports(self.cache)}, set(self.documents))
        catalog = ET.parse(self.cache / "catalog.xml").getroot()
        aliases = {item.attrib["name"]: item.attrib["uri"]
                   for item in catalog.findall(f"{{{CATALOG}}}uri")}
        self.assertEqual(aliases[PREFIX], aliases[ONTOLOGY_IRI])
        self.assertEqual(aliases[PREFIX + "evidence"], aliases[MODULE])
        self.assertIsNone(catalog.find(f"{{{CATALOG}}}nextCatalog"))
        self.assertTrue(all((self.cache / name).is_file() for name in aliases.values()))

    def test_missing_transitive_import_fails_offline(self):
        with patch("dependencies.urlopen", side_effect=self.response):
            cache_import(ONTOLOGY_IRI, self.cache, offline=False)
        with patch("dependencies.urlopen", side_effect=AssertionError("Network forbidden")):
            with self.assertRaisesRegex(ValueError, "Missing offline dependency"):
                list(resolve_imports(self.cache))

    def test_wrong_declared_version_is_rejected_before_caching(self):
        self.documents[ONTOLOGY_IRI] = document(PREFIX + "0.2.0")
        with patch("dependencies.urlopen", side_effect=self.response):
            with self.assertRaisesRegex(ValueError, "version declaration mismatch"):
                cache_import(ONTOLOGY_IRI, self.cache, offline=False)
        self.assertFalse(list(self.cache.iterdir()))

    def test_tampered_cache_is_rejected(self):
        with patch("dependencies.urlopen", side_effect=self.response):
            _, filename, _ = cache_import(ONTOLOGY_IRI, self.cache, offline=False)
        (self.cache / filename).write_bytes(document(PREFIX + "0.2.0"))
        with self.assertRaisesRegex(ValueError, "integrity failure"):
            cache_import(ONTOLOGY_IRI, self.cache, offline=True)

    def test_cached_version_is_checked_even_with_matching_hash(self):
        with patch("dependencies.urlopen", side_effect=self.response):
            _, filename, _ = cache_import(ONTOLOGY_IRI, self.cache, offline=False)
        path = self.cache / filename
        path.write_bytes(document(PREFIX + "0.2.0"))
        lock = path.with_suffix(".json")
        metadata = json.loads(lock.read_text())
        metadata["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        lock.write_text(json.dumps(metadata))
        with self.assertRaisesRegex(ValueError, "version declaration mismatch"):
            cache_import(ONTOLOGY_IRI, self.cache, offline=True)


if __name__ == "__main__":
    unittest.main()
