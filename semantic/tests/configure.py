"""Render the synthetic fixture with the production marker-substitution helper."""

from pathlib import Path
import shutil
import sys


SEMANTIC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SEMANTIC))
from identity import render_templates

HOST = "honey.test"
DEPLOYMENT_ID = "5dc6ee46-12a8-421c-b901-1ae2d69aca1f"
SOURCE_NAMESPACE = "80cead13-5025-4ead-a92c-9665ff343342"


def write_fixture(output):
    render_templates(
        HOST, DEPLOYMENT_ID, SOURCE_NAMESPACE,
        SEMANTIC / "mapping.ttl", SEMANTIC / "facts.ttl.example", output,
    )
    shutil.copyfile(Path(__file__).with_name("ontop.properties"), output / "ontop.properties")


if __name__ == "__main__":
    write_fixture(SEMANTIC / "generated/test")
    print("Configured fixed synthetic fixture values; no production file was changed.")
