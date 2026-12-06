# Fuseki backend proof

Step 4 of the OpenCanary direct-RDF plan is implemented in [proof/](proof/). This is an isolated backend/inference proof, not a production cutover. The root stack now uses OpenCanary and the transactional Fuseki publisher; this separate historical proof remains available for focused inference diagnostics.

The proof uses Apache Jena Fuseki **6.3.0**, its Fuseki Main command (no administration UI), Java 21 and persistent TDB2 storage. [The lock](proof/upstream.lock.json) pins the official archive's SHA-512 and the Java image digest. The Dockerfile verifies the archive before using its bundled dependencies; it does not resolve additional Maven artifacts. The proof image includes the JDK to compile the small offline loader; runtime image minimization is outside this proof.

## Local ontology loading

Run preparation with the existing semantic Python requirements and prepared dependency cache:

```bash
semantic/.venv/bin/python fuseki/proof/prepare.py
```

Preparation resolves the import closure starting at `https://w3id.org/honeystuff/0.1.0`, using integrity-checked cached documents for Honeystuff and all external dependencies. Missing imports fail offline; nothing is downloaded by this command. The generated file list and content-digest inventory are ignored prepared inputs under proof/generated/.

The loader reads those explicit mounted file paths with Jena's plain RDF loader. It does not dereference owl:imports or fetch vocabulary IRIs. The published ontology statements and unversioned term namespaces remain intact. No sibling ontology checkout is needed. The complete reachable closure is included in the effective query graph, so ontology definitions and imported named individuals are visible without a GRAPH clause.

## Reasoning policy: materialized Jena RDFS

The loader combines the schema closure, the 68 asserted triples in the synthetic OpenCanary example, and five diagnostic probe triples. It applies Jena's RDFS reasoner and materializes the resulting finite graph before opening the TDB2 write transaction. It then replaces the proof database's default graph in one transaction.

This explicitly supports the tested subclass, subproperty, domain and range entailments. For example, the authentication observation is queryable as EventObservation/Observation, source records as PROV entities, and IPv4/IPv6 objects as IPAddress. The ontology's accepted/rejected outcome individuals are visible, but no outcome or session association is invented for an OpenCanary observation.

This policy is **not full OWL reasoning and not a claim of equivalence to Ontop's OWL 2 QL profile**. The probe tests explicitly show that owl:equivalentClass and owl:inverseOf assertions remain stored without their corresponding OWL entailments. OWL restrictions, equality, cardinality, datatype reasoning and ontology consistency validation are outside the promised profile. Queries requiring those features need a separate explicit decision and tests before cutover. No ontology axioms are removed or rewritten to obtain the selected behavior.

The mapper's asserted RDF remains independent of inference. It must not hardcode superclass triples to make an inference test pass. A changed schema or inference policy requires rebuilding the effective snapshot; it does not rotate instance identities.

## Run the isolated proof

From the repository root, choose a separate project name and free loopback port:

```bash
export COMPOSE_PROJECT_NAME=honey-fuseki-proof
export FUSEKI_PROOF_PORT=19303
semantic/.venv/bin/python fuseki/proof/prepare.py
docker compose -f fuseki/proof/compose.yml up -d --build
HONEY_FUSEKI_PROOF=1 semantic/.venv/bin/python -m unittest discover -s fuseki/proof/tests -p test_endpoint.py -v
```

The loader has networking disabled and mounts the cache and examples read-only. The server publishes only its loopback proof port. It runs as UID/GID 10001 with a read-only root filesystem and writable TDB2 volume. The sole dataset service is query-only at /ds/sparql:

```bash
curl "http://127.0.0.1:${FUSEKI_PROOF_PORT}/ds/sparql" \
  --data-urlencode 'query=ASK {}' -H 'Accept: application/sparql-results+json'
```

No SPARQL Update, Graph Store write, upload or administration endpoint is configured. There is no public Nginx route in this proof. The future publication integration will forward /sparql to this query endpoint and direct Rust to the same backend URL.

The offline loader is the internal loading mechanism for this proof. It must own the database exclusively: do not run it against a TDB2 directory held open by a server. Starting the complete Compose project can rerun the one-shot loader. To test server persistence without reloading data, recreate only the server with --no-deps; the endpoint test does this. This is not the production online snapshot-replacement implementation; that belongs to step 6.

The tests exercise GET, form POST and raw SPARQL POST; SELECT/ASK/CONSTRUCT; actual ontology inference; explicit unsupported OWL entailments; read-only service behavior; and persistence across server recreation without reloading. Every one of the example's 15 local instance IRIs is queried using the current Rust description query pattern, in Turtle and JSON-LD, with equivalent graphs and available blank-node facets. HTTP 303 behavior through Rust/Nginx is deferred to publication integration; those services are not started here.

The diagnostic URNs in reasoning-probes.ttl exist only to test inference boundaries. Never include that file in production RDF. The actual synthetic contract example remains unchanged.

After inspecting the isolated results, delete only the proof resources:

```bash
docker compose -f fuseki/proof/compose.yml down --volumes --remove-orphans
```

## Verified result

On 2026-12-04, the build, offline import resolution and all eight focused endpoint tests passed. The import closure contained 19 local files (five application ontology modules and 14 cached external documents). The loader reported 68 example triples, five diagnostic probe triples, 15,338 schema triples and 24,796 effective triples. TDB2 retained the effective dataset and inferred query results across server recreation. JSON-LD and Turtle matched for all 15 local instance IRIs, and attempted writes were rejected.

The existing PostgreSQL/Ontop integration suite and OpenCanary live-capture suite were not repeated. The deterministic [JSONL-to-RDF candidate mapper](../opencanary/MAPPER.md) is now implemented against the mapping contract. The separate [transactional publication service](publication/README.md) now implements controlled snapshot replacement and accepted-state recovery. The root service switch is complete, and the [full pipeline acceptance](../opencanary/acceptance/README.md) checks live capture and publication together.

## Upstream references

- [Apache Jena downloads and Java requirements](https://jena.apache.org/download/)
- [Fuseki service and dataset configuration](https://jena.apache.org/documentation/fuseki2/fuseki-configuration.html)
- [Jena inference support and limitations](https://jena.apache.org/documentation/inference/)
