# Two-source SPARQL federation

- [Web query interface](INTERFACE.md)
- [Persistent fixture/snapshot launcher and import contract](SOURCES.md)
- [Short report and observed results](REPORT.md)
- [Tutorial: start, inspect, query with curl, interrupt a source, and manage its lifecycle](TUTORIAL.md)
- [Executed query files](queries/01-shared-credentials.rq)
- [Saved machine-readable verification](evidence/verification.json)

`demo.py` starts the browser interface and creates an isolated Cowrie SQL/Ontop source, OpenCanary native JSONL/RDF/Fuseki source, and empty query-only Fuseki coordinator. Actual SPARQL SERVICE clauses perform the remote joins. This fixture uses synthetic data; the preceding acceptance test separately covers real SSH capture and resource dereferencing. Generated credentials/configuration are ignored by Git and Docker's build context.

Both sources load the published Honeystuff closure from `semantic/cache/`; the Cowrie entry point is selected from its XML catalog. No sibling ontology checkout is needed. After updating the launcher, choose a new demo directory because existing directories retain their generated Compose configuration.

Quick start from the repository root after preparing the semantic Python environment/cache:

```bash
DEMO_DIR="$PWD/federation/generated/my-demo"
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" start
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" run
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" prove-failure
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" stop
```

`stop` now preserves volumes; `reset --yes` explicitly deletes only the selected runtime's volumes. `up` reuses existing images/data, while `up --build` rebuilds. See SOURCES.md for snapshot mode.

Read the tutorial before using an existing demo directory or custom repository paths/ports. It includes direct curl commands so you can inspect the query execution independently of the helper's result checks.
