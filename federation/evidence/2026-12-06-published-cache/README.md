# Published-cache federation validation — 6 December 2026

The corrected launcher loads the Cowrie ontology entry point from the prepared OpenCanary cache, selected by the Honeystuff ontology alias in `catalog.xml`. Both sources now use the published Honeystuff 0.1.0 closure. The sibling ontology checkout is neither read nor mounted by the launcher. UCO and PROV-O resources continue to resolve through the same pinned import closure; their terms and modeling were not changed.

## Results

- The offline federation suite passed: 13 tests, 10 passed and 3 opt-in checks skipped. The new regression check generates Compose configuration without any sibling ontology checkout.
- All five live federation queries passed: 4 Cowrie and 6 OpenCanary authentication observations; one shared credential pair with occurrence counts 1 and 2; all 10 observations retained by optional context traversal; no OpenCanary rows when unsupported outcome/session fields are mandatory.
- The coordinator graph contained 0 triples before and after the queries.
- Stopping only this fixture's OpenCanary source made the federated query fail; restoring it recovered the original shared pair.
- All three interface tests passed against the same running fixture, including federation through the HTTP proxy.
- A stop/up cycle preserved OpenCanary publication revision 1 and the 4/6 source counts.
- Docker inspection confirmed the actual Cowrie command loads `/opt/ontop/cache/b6c20154a758198b9eea9bf5a1e530c840140a90ace964ced4e656ed5ff93daa.ttl`. The cache and rendered-input bind mounts are read-only. The image also has a writable temporary volume at `/tmp`. There is no ontology-checkout mount.

See [verification.json](verification.json), [source-failure-proof.json](source-failure-proof.json), and [execution.json](execution.json) for query results, hashes, effective container mounts and provenance. JSON and TSV results are retained alongside this record. The earlier run under `../2026-12-06/` remains historical evidence of the previous launcher.

## Reproduction and lifecycle

From the OpenCanary repository root, with the Python environment and published cache prepared:

```bash
semantic/.venv/bin/python -m unittest discover -s federation/tests -v
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN start
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN run
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN prove-failure
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN stop
```

Use a new directory: existing runtimes retain their previously generated Compose configuration. This run used `federation/generated/published-cache-2026-12-06`, project `honey-federation-6067eb7c5db6`, and interface `http://127.0.0.1:49830/`. Live interface tests were run with `HONEY_INTERFACE_URL` set to that address. The fixture was stopped after verification; generated configuration, logs and volumes remain available locally. Credentials were excluded from the versionable evidence.

The snapshot restore/reset integration test was not enabled. This run covers the synthetic fixture and does not test production capture, public HTTPS, SHACL conformance or complete OWL reasoning.
