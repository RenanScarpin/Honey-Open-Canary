# Semantic publication support

The active pipeline is [OpenCanary JSONL → RDF → Fuseki](../README.md). This directory retains offline dependency/cache handling, deterministic identity helpers, generic ontology queries and deployment checks. PostgreSQL, JDBC, reader provisioning, Ontop and R2RML implementation have been removed; their history remains in Git.

`dependencies.py` downloads `https://w3id.org/honeystuff/0.1.0` and traverses its `owl:imports`, including UCO 1.5.0 and PROV-O 20130430, into `semantic/cache`. Each Honeystuff document must declare the requested `owl:versionIRI` and ontology identity. The cache verifies SHA-256 digests on every read. `--offline` fails if any reachable document is missing or invalid; it never requests the network. `--cache PATH` selects a separate cache directory. The former `--ontology-dir` option is retired.

The generated `catalog.xml` maps ontology and version IRIs directly to cached files, without a sibling catalog or checkout. `manifest.json` records the reachable closure. `fuseki/proof/prepare.py` uses the same resolver offline to generate `imports.txt` and `imports.json` with `/cache/` paths and fingerprints. Fuseki reads only these verified files at runtime. Vocabulary term IRIs remain unversioned, for example `https://w3id.org/honeystuff/evidence/Observation`.

After changing the pinned version, prepare dependencies and regenerate the import inventory, restart Fuseki with the new schema, and publish a fresh complete snapshot. Old candidates have a different schema fingerprint and must be rebuilt. The namespace migration does not rotate deployment or source identities.

`identity.py --new` generates two initial identities; with `--deployment` and `--namespace` it inspects existing identities. The RFC 9562 SHA-256 UUID algorithm is unchanged. OpenCanary/Fuseki infrastructure identities are the default. SQL-template rendering is retired. [Publication metadata](../opencanary/PUBLICATION.md) describes deployment/source scope and configured software facts.

## Resource descriptions

Rust honey-web serves only `/data/`. TARGET_HOST and SEMANTIC_DEPLOYMENT_ID are required. SEMANTIC_SPARQL_URL defaults to http://127.0.0.1:3030/ds/sparql outside Compose; root Compose supplies http://fuseki:3030/ds/sparql. BIND defaults to 127.0.0.1:8373; Compose binds internally on 0.0.0.0:8373. Old SEMANTIC_ONTOP_URL is rejected with a rename message. Nginx uses SPARQL_UPSTREAM with the full query URL.

`/data/deployments/{deployment}` and `/data/deployments/{deployment}/{kind}/{uuid}` redirect with 303 to their `/description`. Redirects use the configured HTTPS authority, independently of request Host headers. Descriptions return the resource's outgoing triples and outgoing triples of directly attached blank-node facets in one CONSTRUCT query. Named linked objects remain references and dereference separately.

Turtle is the default; Accept negotiates JSON-LD as well. Fuseki serializes RDF, and Rust forwards it. Responses use Cache-Control: no-store and Vary: Accept. Missing/invalid resources return 404, unsupported formats 406, backend failures 502 and timeouts 504. Existence and description use separate live queries, so there is no cross-request snapshot guarantee. HEAD is supported. The preserved router recognizes datasets, records, observations, sessions, objects, artifacts, hashes, results, software and environments; families absent from the active snapshot return 404.

Generic queries in `queries/` use ontology terms. Optional concepts absent from OpenCanary, such as session outcomes or captured files, may yield no results. The endpoint does not itself create a federation: the separate [demonstration coordinator](../federation/TUTORIAL.md) runs actual SERVICE queries over both sources.
