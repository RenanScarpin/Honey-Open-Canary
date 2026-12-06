"""Resolve the existing ontology import closure offline for the isolated Fuseki proof."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "semantic"))
from dependencies import resolve_imports


def prepare():
    cache = ROOT / "semantic/cache"
    files = {}
    for _, _, filename, metadata in resolve_imports(cache, offline=True):
        files["/cache/" + filename] = metadata["sha256"]
    output = Path(__file__).with_name("generated")
    output.mkdir(exist_ok=True)
    (output / "imports.txt").write_text("".join(name + "\n" for name in sorted(files)))
    (output / "imports.json").write_text(json.dumps(files, indent=2) + "\n")
    print(f"Resolved {len(files)} local documents offline; original ontology and cache unchanged.")


if __name__ == "__main__":
    prepare()
