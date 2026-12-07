# Honeystuff fixture federation validation — 6 December 2026

The existing federation launcher completed `start`, `run`, and `prove-failure` successfully using the current local Cowrie and OpenCanary fixtures. No launcher, mapping, ontology, UCO or PROV-O modeling changes were made. The fixture project was stopped after validation; runtime logs, configuration and persistent volumes were retained.

## Observed results

| Check | Result |
|---|---|
| Five federated query assertions | Passed |
| Authentication observations | Cowrie: 4; OpenCanary: 6 |
| Shared credential pairs | 1; Cowrie occurrences: 1; OpenCanary occurrences: 2 |
| Optional context query | All 10 authentication observations retained |
| Required unsupported OpenCanary session/outcome fields | 0 rows, as expected |
| Coordinator local graph before and after queries | 0 triples |
| OpenCanary source interruption | Federated query failed |
| Source restoration | Original shared-pair result recovered |

The returned JSON and TSV files are saved alongside this record. See [verification.json](verification.json), [source-failure-proof.json](source-failure-proof.json), and [execution.json](execution.json) for assertions, input/query hashes, ontology hashes and execution provenance. Earlier evidence in the parent directory remains unchanged.

## Scope and ontology loading

Both mappings use the Honeystuff vocabulary. OpenCanary uses the integrity-checked cached published 0.1.0 closure of 19 documents. Cowrie still uses `honeypotOntology/ontology/honeypot.ttl` from the sibling checkout as its entry point and resolves versioned imports through the OpenCanary cache catalog. Its local entry point declares version 0.1.0. The local ontology files are not byte-identical to the published cache documents; their hashes are recorded separately in `execution.json`. This run validates the existing launcher configuration, and does not establish that Cowrie starts using only published artifacts without the sibling checkout.

The checked-in launcher and modeling were not changed. Ontop reported warnings about unsupported OWL constructs from the import closure, including UCO, while starting successfully; this validation does not establish complete OWL reasoning or SHACL conformance. No production deployment or live capture was exercised.

## Reproduction

From the OpenCanary repository root, choose a new directory and run:

```bash
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN start
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN run
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN prove-failure
semantic/.venv/bin/python federation/demo.py --directory federation/generated/NEW-RUN stop
```

This run used `federation/generated/validation-2026-12-06` and Docker project `honey-federation-4d656bcc6291`. Only result files and explicit provenance were copied here; generated credentials and runtime configuration were excluded.
