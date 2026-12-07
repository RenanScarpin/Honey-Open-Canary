# Run and inspect the federation demonstration

**Migration status:** Cowrie and OpenCanary use published Honeystuff 0.1.0 from the integrity-checked OpenCanary cache. End-to-end fixture federation, including source outage and recovery, passed on 6 December 2026; see [the published-cache validation](evidence/2026-12-06-published-cache/README.md). No sibling ontology checkout is required. Earlier evidence remains unchanged.

The launcher now also opens a browser-ready query workspace: follow [INTERFACE.md](INTERFACE.md) to inspect results as tables/charts. The curl and CLI steps below remain available.

For persistent fixture/snapshot modes and real-data input requirements, see [SOURCES.md](SOURCES.md). This tutorial runs two independent local SPARQL sources and an empty federation coordinator. You can inspect the query files, submit them yourself with curl, see the returned bindings, and deliberately interrupt one source. The source data stays in PostgreSQL/Ontop and OpenCanary's materialized RDF/Fuseki; the coordinator does not import either dataset.

The demonstration uses the original honey repository's controlled SQL fixture and the derivative's synthetic native JSONL fixture. It does not replay production logs, change deployment credentials, or repeat live SSH capture. Step 9 separately verified actual OpenCanary capture through publication. This harness focuses on query federation, so it starts source backends, the one-shot publisher, the coordinator and the federation interface. Public HTTPS and `/data/` description services are covered by the preceding acceptance test, rather than started again here.

## 1. Prepare the local repositories and Python environment

Use this layout, which matches the existing checkouts:

```text
/home/renan/Documents/GitHub/
├── honey/
└── Honey-Open-Canary/
```

You need Docker with Compose v2/Buildx and permission to use its socket, Python 3 with venv/pip, and curl. The original historical run used honey revision `a7be794aedc4afd6b1a949e66b730ed24b2ee0fd`; the current validated revision and input hashes are recorded in the dated verification files. The launcher checks the reviewed Cowrie fixture's digest and records hashes of the original mapping, facts, schema and role script. It reads those files without editing them. An unrelated honey checkout can be supplied with `start --honey /path/to/honey`.

```bash
cd /home/renan/Documents/GitHub/Honey-Open-Canary
docker info
python3 -m venv semantic/.venv
semantic/.venv/bin/python -m pip install -r semantic/requirements.txt
semantic/.venv/bin/python semantic/dependencies.py --offline
```

If the cache has not yet been acquired, run `semantic/.venv/bin/python semantic/dependencies.py` once, then repeat the offline check. OpenCanary imports the published Honeystuff 0.1.0 closure from its integrity-checked cache at runtime. The launcher prepares Fuseki's import inventory automatically. Cowrie selects its cached entry point from the same XML catalog and mounts only that cache, its rendered inputs, and the role script. Use a new demo directory after updating the launcher: an existing directory retains its previously generated Compose configuration.

## 2. Start one isolated demo

Choose a new directory. Keep the same directory for subsequent commands:

```bash
DEMO_DIR="$PWD/federation/generated/my-demo"
PY=semantic/.venv/bin/python
"$PY" federation/demo.py --directory "$DEMO_DIR" start
```

The first build may download pinned runtime artifacts. Subsequent builds use Docker's cache. Startup prints readiness for `cowrie`, `opencanary` and `coordinator`, followed by their loopback URLs. Docker names use a unique `honey-federation-…` project. Three free ports are selected automatically; no production `.env` is loaded, no fixed container names are used, and PostgreSQL/control ports stay private.

If you prefer known free ports:

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" start \
  --cowrie-port 19320 --opencanary-port 19321 --coordinator-port 19322
```

Use only one of those start commands for a given directory. The demo directory contains fixture configuration, a generated private control token, logs, endpoint URLs and results. Do not publish the generated directory. `start` refuses to overwrite it. After an interrupted build, `up` resumes that same fixture using its existing configuration; `logs` shows container diagnostics:

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" up
"$PY" federation/demo.py --directory "$DEMO_DIR" logs
```

## 3. Run the five queries and inspect the returned tables

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" run
```

This sends the actual `.rq` files to the coordinator and prints its returned bindings. Python validates the results; it does not implement the joins. The final message should begin `PASS: actual SERVICE join…`. JSON results, readable TSV files and `verification.json` are saved in `$DEMO_DIR/results/`.

The important expected results are:

| Observation | Cowrie | OpenCanary |
|---|---:|---:|
| Authentication observations | 4 | 6 |
| Observations with reported outcomes | 3 | 0 |
| Observations with session associations | 3 | 0 |
| Attempts presenting root / synthetic-password | 1 | 2 |
| Authentication observations with available source addresses | 3 | 4 |

The shared-credential query returns **one shared pair**, not one shared event. OpenCanary's two identical source lines remain distinct observations. The context query returns all ten authentication observations, including those with missing credentials or context. `[unbound]` in the printed tables means no RDF binding; an empty cell can represent a recorded empty string.

You can run queries individually:

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" query 01
"$PY" federation/demo.py --directory "$DEMO_DIR" query 02
"$PY" federation/demo.py --directory "$DEMO_DIR" query 03
"$PY" federation/demo.py --directory "$DEMO_DIR" query 04
"$PY" federation/demo.py --directory "$DEMO_DIR" query 05
```

Query 04 shows `root` / `wrong` only in Cowrie and `canary-only` / its demonstration password only in OpenCanary. Query 05 deliberately requires outcome and session fields from OpenCanary, and therefore returns zero rows. Compare that with query 02's six OpenCanary attempts: missing optional information must not be interpreted as missing observations.

## 4. Submit a query yourself with curl

Load the generated loopback URLs; this file contains no control credentials:

```bash
. "$DEMO_DIR/endpoints.env"
printf '%s\n' "$COWRIE_URL" "$OPENCANARY_URL" "$COORDINATOR_URL"
cat federation/queries/01-shared-credentials.rq
curl --fail-with-body --show-error "$COORDINATOR_URL" \
  --data-urlencode 'query@federation/queries/01-shared-credentials.rq' \
  -H 'Accept: application/sparql-results+json' | "$PY" -m json.tool
```

Inspect `results.bindings`: it should contain username `root`, password `synthetic-password`, two **different deployment IRIs**, `cowrieAttempts` equal to `1`, and `canaryAttempts` equal to `2`.

The `SERVICE` addresses in the query are Docker-network URLs, not the host's loopback URLs. The coordinator can resolve `cowrie-ontop` and `opencanary-fuseki` inside its bridge network. Your curl request goes to `$COORDINATOR_URL`; replacing the internal SERVICE addresses with `127.0.0.1` would point them at the coordinator container itself.

Prove that the coordinator's own graph contains no imported source data:

```bash
curl --fail-with-body --show-error "$COORDINATOR_URL" \
  --data-urlencode 'query=SELECT (COUNT(*) AS ?triples) WHERE { ?s ?p ?o }' \
  -H 'Accept: application/sparql-results+json' | "$PY" -m json.tool
```

Expected `triples`: `0`. You can query the sources individually as a comparison:

```bash
curl --fail-with-body --show-error "$COWRIE_URL" \
  --data-urlencode 'query=PREFIX e: <https://w3id.org/honeystuff/evidence/> SELECT (COUNT(DISTINCT ?o) AS ?attempts) WHERE { ?o a e:AuthenticationObservation }' \
  -H 'Accept: application/sparql-results+json' | "$PY" -m json.tool
curl --fail-with-body --show-error "$OPENCANARY_URL" \
  --data-urlencode 'query=PREFIX e: <https://w3id.org/honeystuff/evidence/> SELECT (COUNT(DISTINCT ?o) AS ?attempts) WHERE { ?o a e:AuthenticationObservation }' \
  -H 'Accept: application/sparql-results+json' | "$PY" -m json.tool
```

Expected counts: `4` and `6`. The source publication IRIs use fictional fixture authorities; they are identity values, not aliases for these loopback query URLs. This SPARQL-only harness does not serve their HTTP descriptions.

## 5. Watch a source outage affect federation

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" prove-failure
```

This stops only the demo's OpenCanary/Fuseki service, submits query 01 and requires an error. It then restores that service, waits for readiness and requires the shared pair to reappear. It saves `source-failure-proof.json`. The queries use `SERVICE` without `SILENT`, so an unavailable source cannot masquerade as a successful empty dataset. This follows the [SPARQL federation failure semantics](https://www.w3.org/TR/sparql11-federated-query/#serviceFailure).

The outage is limited to this disposable project. It demonstrates that the successful join depends on the remote source rather than a copied local graph.

## 6. Stop and retain the evidence

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" stop
```

This stops only the demo project's containers and network. Volumes, results, configuration and logs remain. `up` restarts it using existing images/data without reloading the sources; `up --build` explicitly rebuilds images. To delete only this runtime's volumes, run `reset --yes`. That explicit action retains staged inputs and result files. Choose a new directory to record a separate source configuration. Existing honey/OpenCanary deployments and their volumes are untouched. Do not repeat the earlier acceptance suites merely to inspect saved results.

## Using published deployment endpoints later

To query existing deployments, copy a query file and replace its two literal SERVICE URLs with their actual public `/sparql` URLs. Submit that copy directly to the coordinator with curl. The `run` command's fixed expected counts are only for this controlled fixture. Keep optional session/outcome fields optional and keep complete facet paths inside each source's SERVICE block. Matching values do not establish a common actor or session.

See [REPORT.md](REPORT.md) for the executed demonstration's findings and limits.
