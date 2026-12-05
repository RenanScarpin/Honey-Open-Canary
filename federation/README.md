# Two-source SPARQL federation

- [Short report and observed results](REPORT.md)
- [Tutorial: start, inspect, query with curl, interrupt a source, and clean up](TUTORIAL.md)
- [Executed query files](queries/01-shared-credentials.rq)
- [Saved machine-readable verification](evidence/verification.json)

`demo.py` creates an isolated Cowrie SQL/Ontop source, OpenCanary native JSONL/RDF/Fuseki source, and empty query-only Fuseki coordinator. Actual SPARQL SERVICE clauses perform the remote joins. This fixture uses synthetic data; the preceding acceptance test separately covers real SSH capture and resource dereferencing. Generated credentials/configuration are ignored by Git and Docker's build context.

Quick start from the repository root after preparing the semantic Python environment/cache:

```bash
DEMO_DIR="$PWD/federation/generated/my-demo"
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" start
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" run
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" prove-failure
semantic/.venv/bin/python federation/demo.py --directory "$DEMO_DIR" stop
```

Read the tutorial before using an existing demo directory or custom repository paths/ports. It includes direct curl commands so you can inspect the query execution independently of the helper's result checks.
