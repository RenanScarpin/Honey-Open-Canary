# Native JSONL → asserted RDF candidate mapper

[map_jsonl.py](map_jsonl.py) implements version 1 of the [direct RDF mapping contract](contract/mapping-v1.md). It uses RDFLib and the existing deterministic UUID helper. It does not contact OpenCanary, PostgreSQL, Ontop or Fuseki, alter deployment identities, load ontology imports or add inferred triples.

## Build a candidate

Install the existing semantic development requirements if not already available. A source manifest follows [the synthetic example](contract/example-manifest.json): it supplies the publication authority, persistent deployment/source UUIDs, and a list of registered streams with UUIDs, expected node labels and paths. Input paths resolve relative to the manifest. The demonstration manifest and fixture identifiers must not become deployment settings.

From the repository root:

```bash
semantic/.venv/bin/python opencanary/map_jsonl.py \
  --manifest opencanary/contract/example-manifest.json \
  --output opencanary/generated/example-candidate
```

The output directory must not already exist. The example produces the 68 asserted triples in example-expected.ttl, including blank-node facets. Rebuilt graphs are equivalent by RDF graph isomorphism; serialization order, blank-node labels and artifact byte hashes need not be identical. Instance IRIs and literal values are stable.

A candidate bundle contains:

| File | Purpose |
|---|---|
| snapshot.ttl | Asserted RDF graph; no ontology closure or inferred types. Installation metadata is included only with the explicit publication profile. |
| manifest.json | Same explicit identity/stream bindings and optional publication profile, with paths pointing to the bundled raw inputs. |
| inputs/STREAM_UUID.jsonl | Exact source bytes read for this build, including an incomplete trailing fragment if present. |
| integrity.json | Versioned publication binding, stream node bindings and SHA-256 per completed physical line, including its LF/CRLF bytes. |
| report.json | Counts, field diagnostics and hashes of the RDF/raw artifacts; status is candidate and published is false. |

The completed bundle is assembled in a private temporary sibling directory, then renamed into place. Files are mode 0600 and directories are 0700. The source files are never rewritten. These files can contain presented passwords: keep candidate bundles and raw inputs private. No raw values are printed in the CLI summary or record-level error messages.

## Verify continuity against a baseline

For an update, supply the integrity index from the last accepted publication:

```bash
semantic/.venv/bin/python opencanary/map_jsonl.py \
  --manifest /absolute/path/to/deployment-inputs.json \
  --previous-index /absolute/path/to/last-accepted/integrity.json \
  --output /absolute/path/to/new-candidate
```

Omitting --previous-index is for a new source or independent first candidate. The mapper cannot determine whether an arbitrary index was actually published. The [transactional publisher](../fuseki/publication/README.md) selects the authoritative accepted baseline from TDB2 and commits the new index with the dataset in one transaction. Creating this bundle does not advance accepted state.

The mapper checks exact completed-line hashes at existing coordinates. Truncation, edits, reordering, removed registered streams, changed node bindings or changed publication identities fail the build. File renaming/copying is allowed when the stream identity and bytes remain the same. New streams and appended complete records are allowed. Identical lines at different positions remain distinct occurrences; replaying a complete snapshot does not accumulate records.

Candidate manifests are self-contained: they can be passed back to the mapper to rebuild from archived inputs, without the original input paths. The output directory is immutable through this CLI; use a new directory for every build.

The opt-in [publication metadata profile](PUBLICATION.md) adds OpenCanary/Fuseki version facts and the configured SSH presentation without changing record or observation identities. The original event-only example and its 68-triple golden graph remain unchanged. A publication-profile manifest must agree with the current checked-in software pins and SSH configuration, including when reconstructing an archived bundle.

## Input handling and diagnostics

Completed physical lines must be strict UTF-8 JSON, without duplicate keys, nonstandard numeric constants or unpaired surrogates. Blank completed lines fail as malformed JSON rather than being silently skipped. Unexpected node labels fail the build. Supported SSH events with optional missing/invalid fields remain observations, with missing/invalid interpreted fields omitted and field diagnostics reported. Other valid JSON values/events are counted as unpublished without shifting later record coordinates.

The mapper withholds a final unterminated fragment. It archives those bytes and reports incomplete_final_line, but does not put the fragment in the completed-line integrity index. It may be completed or revised before acceptance as a full record; earlier completed bytes stay protected. An empty stream is valid and produces only the deployment/dataset metadata.

Tabs, newlines, carriage returns, quotes, backslashes and valid Unicode in credential/banner strings round-trip without trimming or normalization. Version 1 fails explicitly for mapped strings containing other C0 controls, including escaped NUL, rather than silently stripping them or assuming backend compatibility. Their original input remains untouched. Unknown raw fields are not projected into RDF.

The Turtle output is parsed again and checked for graph equivalence before the bundle is committed. Serialization failure, invalid input or an integrity conflict yields exit code 2 with a JSON error on stderr and leaves prior bundles and the supplied index unchanged. Successful builds return code 0 with counts on stdout; detailed non-value diagnostics remain in report.json.

Reading is currently a whole-file, whole-graph operation suitable for this small demonstration. It produces a snapshot of the bytes read, not a transaction across concurrently edited input files. Registered streams must be append-only; no continuous follower, external publication, online replacement or bounded-memory large-log processing is implemented in this step.

## Offline tests and next stage

```bash
semantic/.venv/bin/python -m unittest discover -s opencanary/tests -p test_mapper.py -v
semantic/.venv/bin/python -m unittest discover -s opencanary/tests -p test_rdf_contract.py -v
```

The tests check the full golden RDF graph and identity vectors, input replay/relocation, appends, identical occurrences, multiple streams, physical coordinates, partial lines, field distinctions, IP/port validation, strict JSON, escaped values, conflicts, private output permissions, serialization failures and CLI behavior. They require no running containers or backend.

Step 6 is implemented by the [transactional publisher](../fuseki/publication/README.md). A mapper-only success still creates an unpublished candidate; use the separate publisher to validate and commit it through the selected Fuseki/RDFS policy.
