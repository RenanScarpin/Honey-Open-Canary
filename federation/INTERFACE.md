# Federation query interface

The interface is a local, read-only workspace for executing SPARQL queries through the existing federation coordinator. It includes the five demonstration queries, an editable query area, tables, charts, RDF previews and downloads. Source cards distinguish synthetic inputs from captured-data snapshots and show the supplied snapshot export time.

## Start and open

With the Python environment and ontology dependency cache prepared as in [the tutorial](TUTORIAL.md):

```bash
DEMO_DIR="$PWD/federation/generated/my-interface"
PY=semantic/.venv/bin/python
"$PY" federation/demo.py --directory "$DEMO_DIR" start --mode fixture
```

The launcher initializes the sources, publishes the artificial OpenCanary snapshot, starts the interface, verifies a federated query through its proxy and prints **Web interface: http://127.0.0.1:PORT/**. Open that URL in your browser. No Node.js/npm installation is required to run the interface.

To choose a particular free interface port, add `--interface-port 8088` to `start`. The existing Cowrie, OpenCanary and coordinator ports remain available on loopback for CLI diagnostics. The browser uses only the interface's URL.

An existing version-2 fixture or snapshot runtime can receive the interface without resetting its data:

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" up --build
```

The launcher adds the interface service/port while preserving source configuration, generated credentials and volume names. Ordinary `up` detects a version-2 runtime with no interface and builds only that missing service. Subsequent `up` uses existing images and data. After frontend code changes, use `up --build` and reload the browser.

The same interface is included when starting `--mode snapshot --snapshot /path/to/snapshot.json`; see [the source-mode guide](SOURCES.md). No real production export is bundled with this interface.

## Run a query

1. Select an example; Authentication counts is loaded initially.
2. Edit it if desired, then press **Run query**, or Ctrl/Command+Enter.
3. Inspect the result type, row count and execution time.
4. Switch between Table, Chart and Raw result, or download the result.

Editing the query selects Custom query. Use SERVICE blocks to access the remote sources: the coordinator has no local data. Existing examples use Docker-network SERVICE addresses; those addresses must remain resolvable from the coordinator, rather than being replaced by the browser's localhost address.

| Query form | Presentation |
|---|---|
| SELECT | Sortable table, 25 rows per page, full SPARQL JSON and CSV downloads. |
| ASK | Explicit True or False answer, plus JSON. |
| CONSTRUCT / DESCRIBE | Turtle preview and download. |
| Updates | Rejected by the coordinator's query-only endpoint. |

Numeric RDF columns sort numerically; other columns sort by their literal values. Missing bindings are displayed as **Unbound**, while recorded empty strings are shown as `"" (empty string)`. Hover over a value to inspect its RDF type, datatype or language tag. HTTP(S) IRIs can be opened in a separate tab; fixture publication IRIs are identifiers and may have no externally reachable description host.

JSON downloads preserve the original SPARQL bindings, datatypes and language tags. CSV exports literal values in the endpoint's returned order; quoted empty strings and empty unbound fields differ in the file, but CSV readers may collapse that distinction. Use JSON when exact RDF binding information matters. Table sorting does not rewrite the downloaded result.

## Charts

A SELECT result with finite numeric RDF columns enables Chart. Choose a category column and a numeric value column. Each bar represents one result row; the browser performs no further aggregation or inferred grouping. Use GROUP BY and aggregate expressions in SPARQL when you want grouped counts.

The Authentication counts example produces bars for Cowrie (4) and OpenCanary (6) in fixture mode. The context example has no numeric metric and therefore keeps Chart disabled. Unbound numeric values are omitted rather than plotted as zero. Negative values are supported.

## Source and error states

Check connections sends lightweight SERVICE queries through the same proxy used for editor queries. Each source receives its own Connected/Unavailable badge. The displayed authentication counts are those verified at launcher startup, not a continuous statistics feed. Snapshot export times are supplied source metadata, not observation timestamps or runtime attestation.

Invalid SPARQL and unavailable sources produce explicit errors, distinct from successful queries with zero rows. Starting a new query clears the old result to avoid presenting stale data as a new answer. Cancel request aborts the browser request; backend work may continue. No automatic query retries or query-text rewriting occur in the editor.

The browser request timeout is 30 seconds and the maximum received result is 10 MiB. Oversized responses are rejected with an explanation; partial results are not displayed. Tables display at most 10,000 returned rows, with an explicit notice and full received-result downloads. Charts show at most the first 100 rows. These display limits do not insert a LIMIT into your query. Narrow expensive queries explicitly, especially against larger captured snapshots.

## Architecture and lifecycle

A dedicated Nginx container serves the static HTML/CSS/JavaScript and forwards `/api/sparql` to the query-only coordinator. `/api/sources`, `/api/examples` and `/examples/` expose only sanitized metadata and example query files. The runtime directory, database credentials, control token and original source archive are not mounted into the web server. The browser neither queries Docker hostnames directly nor joins data locally.

The interface is independent of OpenCanary's retained honey-web `/data/` service and introduces no dashboard workers, enrichment components or new application data store. Its port binds to localhost. `stop` preserves the data volumes; `reset --yes` explicitly deletes the selected runtime's volumes. The selected interface URL is saved in state.json and endpoints.env as INTERFACE_URL.

## Verification

Frontend utility checks require Node.js (20 or newer); there are no npm package dependencies:

```bash
node --test federation/web/tests/*.test.js
semantic/.venv/bin/python -m unittest discover -s federation/tests -v
HONEY_INTERFACE_URL=http://127.0.0.1:PORT/ semantic/.venv/bin/python \
  -m unittest discover -s federation/tests -p test_interface.py -v
```

The opt-in HTTP checks use an already-running fixture interface and do not compose a second stack. They verify actual federation through the proxy, SELECT/ASK/RDF responses, invalid queries, rejected updates and private-file isolation. The offline upgrade check verifies that adding the interface preserves existing source configuration and excludes credentials from public metadata.

## Verified on 5 December 2026

The browser was exercised against the actual fixture backends through the interface proxy. The counts table/chart showed Cowrie 4 and OpenCanary 6; the shared-credential example showed one Cowrie occurrence and two OpenCanary occurrences. The context table retained 23 unbound cells and three recorded empty-string cells. JSON/CSV downloads were read back and verified. ASK, Turtle graph preview, 31-row pagination, numeric ascending/descending sorting, invalid SPARQL errors and source outage/recovery were checked. Private metadata/credential paths and public updates were rejected by HTTP checks.

Six JavaScript utility tests and nine offline Python checks passed; the opt-in HTTP checks also passed against this same running fixture. The snapshot restore, live SSH capture and description suites were not repeated for this frontend change. The interface's source-metadata upgrade was checked independently to preserve existing source configuration/volumes and omit credentials.
