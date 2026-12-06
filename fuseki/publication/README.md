# Transactional snapshot publication

This implements step 6 for the OpenCanary direct-RDF strategy. It is also used by the root OpenCanary stack after step 8. It reuses the pinned Fuseki 6.3.0/Java image and the offline import closure from the step-4 proof. No diagnostic reasoning probes are loaded into published snapshots.

## Commit boundary

One JVM owns the TDB2 directory and serves two interfaces:

| Interface | Address in container | Access |
|---|---|---|
| Public SPARQL query | 3030, `/ds/sparql` | Read-only view of the effective default graph. |
| Administrative control | 3031, `/state` and `/publish` | Bearer token required; use only the internal network or host loopback. |

For the standalone implementation both ports bind to host loopback with independent configurable ports. No UI, SPARQL Update or Graph Store write service is configured. The opt-in [publication web overlay](../../opencanary/PUBLICATION.md) forwards only the query endpoint through Nginx; it does not route the control port publicly.

The default graph contains asserted RDF, the local ontology/import closure and materialized Jena RDFS entailments. The accepted integrity index and publication revision are stored in a separate private TDB2 graph. A Jena read-only filtered dataset view exposes only the default graph, including for explicit GRAPH/FROM requests. Integrity metadata is available only through authenticated control access.

Publication prepares the complete RDFS closure before starting a write transaction. That transaction checks the expected revision and input continuity again, replaces the whole default graph, and writes the new accepted index/revision. Either all changes commit or none do. Concurrent queries see a complete prior or new graph. The service does not stop, restart, or open a second process on the database during publication.

This uses the same RDFS policy and explicit OWL limitations as [the backend proof](../README.md). It does not add inferred authentication outcomes or session membership. The schema fingerprint covers the selected policy and every local ontology/import file; file hashes are checked at startup and imports are never fetched online.

## Candidate validation and replay

[The publisher CLI](../../opencanary/publish_snapshot.py) gets the authoritative accepted state from the control service. It stages candidate bytes privately, verifies artifact hashes, rebuilds RDF and integrity metadata from the archived native JSONL using that baseline, and compares the complete asserted graphs. Updating a snapshot's reported checksum does not make altered RDF acceptable. Paths outside the candidate input archive and corrupt reports/indexes are rejected.

The validated staged bytes become the request; the publisher does not reread mutable source paths after validation. Candidate identity includes the exact asserted Turtle, canonical integrity/input hashes and active schema fingerprint. Reposting the exact accepted candidate is idempotent. A graph-equivalent rebuild may have different blank-node labels and a new candidate ID/revision, but full graph replacement does not accumulate facets or duplicate record instances.

The server also checks completed-line prefix continuity and deployment/source bindings inside the write transaction. A concurrent publisher with an outdated expected revision is rejected rather than overwriting newer accepted state. The caller must rebuild/revalidate against the latest accepted state; stale writes are not automatically retried.

Native JSONL remains the source of truth. Retain private candidate bundles and capture logs. The server persists input hashes/indexes, not raw log archives. Back up the complete TDB2 store as well as those sources; a query-only RDF export omits the private accepted index. Do not edit the database outside the owning JVM or use the step-4 offline loader while this service owns it.

## Start the standalone service

From the repository root, acquire the published Honeystuff 0.1.0 closure and verify it offline. No sibling ontology checkout is required:

```bash
semantic/.venv/bin/python semantic/dependencies.py
semantic/.venv/bin/python semantic/dependencies.py --offline
semantic/.venv/bin/python fuseki/proof/prepare.py
export COMPOSE_PROJECT_NAME=honey-snapshot-publication
export SNAPSHOT_QUERY_PORT=19305
export SNAPSHOT_CONTROL_PORT=19306
export SNAPSHOT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
docker compose -f fuseki/publication/compose.yml up -d --build
```

Keep the token private and reuse the same value for the running server and CLI. It is read from the environment rather than a CLI argument. The default disables fault injection. Preserve the named publication-data volume across normal restarts; the accepted graph and index survive together.

The initial state is revision 0 with no accepted snapshot. `/state` reports the loaded schema fingerprint; the query dataset receives ontology and data together on the first successful publication. Once the service responds, one command builds and publishes a snapshot:

```bash
semantic/.venv/bin/python opencanary/publish_snapshot.py \
  --manifest opencanary/contract/example-manifest.json \
  --output opencanary/generated/first-publication \
  --control-url "http://127.0.0.1:${SNAPSHOT_CONTROL_PORT}"
```

This example is synthetic. Use the deployment's persistent manifest for actual capture data and a new output directory for each candidate. The command obtains the correct previous index automatically. It never copies an authoritative index into a separately advanced local checkpoint. The immutable local report remains `candidate`/`published: false`; it records build status. The authenticated TDB2 state and successful CLI acknowledgement establish acceptance.

An existing reviewed candidate can be published or retried with:

```bash
semantic/.venv/bin/python opencanary/publish_snapshot.py \
  --candidate opencanary/generated/first-publication \
  --control-url "http://127.0.0.1:${SNAPSHOT_CONTROL_PORT}"
```

Query the current snapshot:

```bash
curl "http://127.0.0.1:${SNAPSHOT_QUERY_PORT}/ds/sparql" \
  --data-urlencode 'query=ASK {}' -H 'Accept: application/sparql-results+json'
```

The authenticated control API trusts the authorized operator/publisher. It is not an alternative untrusted native-event ingestion API: raw-record reconstruction is enforced by the publisher CLI, while the server enforces transaction, revision, digest and continuity checks. Request bodies are limited to 64 MiB; this is a small-dataset, whole-graph publication implementation.

## Failures and recovery

- Invalid inputs, inconsistent candidates and changed accepted bytes fail before any request that could replace data.
- Invalid RDF/preparation failures and transaction aborts leave the last committed graph/index pair intact.
- The write transaction uses an expected revision. A stale publisher gets an explicit conflict, with no automatic overwrite.
- An identical candidate retry returns its accepted revision rather than publishing it twice.
- A timeout or failed response after sending a request may conceal a successful commit. The CLI queries accepted state and reports success only if the candidate ID is confirmed. Otherwise it reports `uncertain`, not a false claim that the old snapshot is still current.
- After a process crash/restart, TDB2 recovers the committed graph and private state together. Read `/state` or retry the same candidate to resolve a lost acknowledgement.

Exit codes: 0 = confirmed published; 2 = validation/control rejection or failure before sending publication; 3 = publication outcome uncertain after sending. There is no local accepted-state promotion to repair after a client crash. Keep a failed/uncertain candidate for inspection or retry rather than deleting its source archive.

## Focused tests

Offline candidate/transport checks:

```bash
semantic/.venv/bin/python -m unittest discover -s opencanary/tests -p test_publisher.py -v
```

The opt-in live test requires a fresh isolated publication volume, free loopback ports, and **ALLOW_TEST_FAULTS=1** set only for that disposable service. It injects an abort, a JVM halt inside the transaction, a delay before commit and a lost acknowledgement after commit. It also recreates the service. Never enable this mode on an active deployment.

```bash
# Use a distinct project and free ports for this disposable test.
export COMPOSE_PROJECT_NAME=honey-snapshot-publication-test
export ALLOW_TEST_FAULTS=1
docker compose -f fuseki/publication/compose.yml up -d --build
HONEY_SNAPSHOT_INTEGRATION=1 semantic/.venv/bin/python -m unittest discover -s fuseki/publication/tests -p test_publication.py -v
docker compose -f fuseki/publication/compose.yml down --volumes --remove-orphans
unset ALLOW_TEST_FAULTS
```

The test checks snapshot visibility during a paused write, accepted-index consistency, stale revisions, raw/RDF tampering, rollback/crash recovery, lost-response reconciliation, duplicate-free rebuilt graphs, metadata privacy and public write rejection. It starts only this Fuseki service; it does not rerun the old PostgreSQL/Ontop/Rust/Nginx fixture or live OpenCanary capture test.

Step 7 adds [backend-neutral Rust/Nginx settings, explicit software metadata and a focused web integration](../../opencanary/PUBLICATION.md). Step 8 wires these services into root Compose and removes the legacy backend.

## Verified result

On 2026-12-04, 11 offline publisher tests passed. The focused live acceptance test passed with concurrent reads, stale-writer rejection, a transaction abort, a JVM halt before commit, response loss after commit, duplicate-free rebuilds, private-state filtering and restart persistence. A final check exercised the one-command CLI with fault injection disabled, rejected malformed RDF without changing accepted state, and compared Turtle/JSON-LD snapshot graphs. Only the isolated publication service was built and run; previous capture and publication integration suites were not repeated.
