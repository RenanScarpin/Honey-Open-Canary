# Federated honeypot ontology demonstration

A subsequent Honeystuff 0.1.0 fixture run passed on 6 December 2026 using published cached artifacts for both sources, without a sibling ontology checkout; see [the published-cache validation record](evidence/2026-12-06-published-cache/README.md). The original report and evidence below describe the earlier run.

**Executed successfully on 5 December 2026.** Standard SPARQL `SERVICE` queries combined two independently served datasets without importing them into the coordinator. This is the distributed query behavior defined by the [SPARQL 1.1 federation specification](https://www.w3.org/TR/sparql11-federated-query/).

The Cowrie source used the original honey repository's synthetic SQL fixture, unchanged mappings and read-only PostgreSQL 17/Ontop 5.5.0 configuration. The OpenCanary source used the derivative's native-format synthetic JSONL, deterministic RDF mapper and transactional Fuseki 6.3.0 publication service. An empty Fuseki coordinator executed five query files against these endpoints. Original honey revision: `a7be794aedc4afd6b1a949e66b730ed24b2ee0fd`. Local ontology imports and placeholder vocabulary IRIs were preserved.

| Observed result | Cowrie | OpenCanary |
|---|---:|---:|
| Authentication observations | 4 | 6 |
| With reported authentication outcomes | 3 | 0 |
| With session associations | 3 | 0 |
| Presenting root / synthetic-password | 1 | 2 |
| With available source-address context | 3 | 4 |

The cross-endpoint join returned **one shared credential pair** with distinct deployment IRIs. OpenCanary's two byte-identical input occurrences retained separate observation identities. The context query returned all ten authentication observations, keeping unavailable credentials, outcomes, sessions and addresses unbound. Both sources associated the shared pair with `203.0.113.10`; IPv6 context was also returned. Source-only credential values remained distinguishable.

A deliberate counterexample requiring session and outcome fields returned zero OpenCanary rows despite its six authentication observations. The successful queries therefore use optional fields and a common ontology path supporting either event-level or session-level connection context. Complete blank-node facet traversals stay within each SERVICE block.

The coordinator contained **zero local triples before and after execution**. Stopping the demo's OpenCanary endpoint caused the non-SILENT join to fail; restoring it restored the shared pair. An independent curl submission reproduced the join. [Saved query results](evidence/01-shared-credentials.json), [input/query fingerprints and verification](evidence/verification.json), and the [outage/recovery proof](evidence/source-failure-proof.json) accompany this report. The disposable containers, network and volumes were subsequently removed.

This establishes interoperability for the demonstrated authentication, provenance and network-context questions across virtual relational RDF and materialized native-event RDF. It does **not** prove universal ontology completeness, equivalent OWL reasoning, production-scale performance, or common actors from matching credentials. This run used controlled artificial datasets and did not repeat live capture; step 9 separately verified real OpenCanary SSH capture, publication and resource dereferencing. HTTPS/descriptions were not restarted for this SPARQL-only experiment.

Follow the [tutorial](TUTORIAL.md) to reproduce the execution, inspect individual queries with curl, interrupt a source, and retain your own results.
