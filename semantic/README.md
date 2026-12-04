# Honey semantic publication

Ontop translates SPARQL queries into read-only SQL over the existing PostgreSQL database. The R2RML and metadata remain explicit, versioned templates. A small startup renderer replaces their identity markers; it does not construct semantic rules, SQL, ontology definitions, or JDBC settings. Query execution does not call Python, and no capture tables, functions, schemas, or extensions are changed.

Nginx exposes /sparql through Ontop and forwards /data/ to the existing Rust web server. The semantic Rust module returns resource descriptions using Ontop; it does not connect to PostgreSQL or maintain a second RDF store. No production deployment is configured or performed by these files.

The ontology is loaded from the sibling repository, including its current placeholder vocabulary IRIs. Those identifiers need not resolve on the public web for local catalog-based loading. Public instance IRIs use the separately configured TARGET_HOST. Cowrie remains the temporary capture baseline; publication and the isolated fixture run without starting capture.

## File responsibilities

| File | Responsibility |
|---|---|
| mapping.ttl | Versioned R2RML template: logical SQL tables, canonical identity names, classes, and predicates. Only identity/publication markers are substituted. |
| mapping-coverage.md | Implemented table/term associations, interpretation limits, and the procedure for updating an existing endpoint. |
| ontop.properties.example | Connection example. Copy to the ignored ontop.properties and fill it manually. |
| facts.ttl | Versioned deployment/dataset/software/persona metadata template. Identity values are substituted at startup. |
| semantic-rendered volume | Final mapping.ttl and facts.ttl, mounted read-only by Ontop. |
| ../honeypotOntology/ontology | Original ontology modules mounted separately; their imports are preserved. |
| cache/catalog.xml | Offline resolution of external imports, followed by the original local ontology catalog. |
| dependencies.py | Explicit dependency acquisition/integrity check before deployment or an ontology update. |
| identity.py | Explicit initial identity generation and deterministic marker substitution using existing configuration. |
| check_config.py | Optional offline consistency checks of rendered files and the manual JDBC properties. |
| ../src/semantic.rs | Resource validation, 303 redirects, RDF description requests and HTTP errors. |
| database-role.sql | Explicit administrative provisioning of the reader role. |

The ontology is the source of class/property definitions and named authentication outcomes. The mapping refers to those terms. The facts file contains only installation-specific assertions, including the known software components and presented persona; it does not repeat AuthenticationAccepted or AuthenticationRejected declarations.

UCO and PROV-O are loaded through the ontology's versioned imports. The mapping preserves observation information, source records, and session context as distinct resources. Evidential support does not automatically assert a PROV derivation or a UCO action status.

## One-time configuration

Run these commands from the Honey-Open-Canary repository directory. Keep the ontology repository available as its sibling honeypotOntology.

    python3 -m venv semantic/.venv
    semantic/.venv/bin/python -m pip install -r semantic/requirements.txt
    cp semantic/ontop.properties.example semantic/ontop.properties

Generate this fork's own identities once for its first installation/source:

    python3 semantic/identity.py --new

Copy the printed SEMANTIC_DEPLOYMENT_ID and SEMANTIC_SOURCE_NAMESPACE_UUID values into the existing .env. Keep TARGET_HOST configured as the external publication hostname plus HTTPS port when clients use a nonstandard port. Persist and back up these values; startup must reuse them, including after the generated volume is recreated. The additional hexadecimal namespace and dataset UUID printed by the helper are derived values for inspection, not extra settings to maintain.

This fork is a separate deployment from the original honey installation. Create its .env and ontop.properties from the templates, choose a distinct persistent publication authority, and set new database and reader passwords for its own PostgreSQL instance/database. Do not inherit the original deployment's UUIDs, JDBC credentials, rendered mapping/facts, or data volumes. The fixed UUIDs, honey.test hostname and passwords in semantic/tests are synthetic test settings and must not become installation settings.

Preserve the publication domain too: changing TARGET_HOST changes complete instance IRIs despite unchanged UUIDs. Check it against the running endpoint before rerendering an existing installation; domain changes require an explicit publication migration.

For updates to an already configured fork installation, retain its own identities. The helper can print the corresponding namespace encoding and dataset UUID without rotating them:

    python3 semantic/identity.py --deployment EXISTING_DEPLOYMENT_UUID --namespace EXISTING_SOURCE_NAMESPACE_UUID

The renderer fills these markers in memory without modifying either template:

| Marker | Value |
|---|---|
| __PUBLIC_HOST__ | The publication hostname and optional HTTPS port configured as TARGET_HOST, without a scheme or path. |
| __DEPLOYMENT_UUID__ | Persistent installation UUID. |
| __SOURCE_NAMESPACE_UUID__ | Persistent source lifecycle UUID, with hyphens. |
| __SOURCE_NAMESPACE_HEX__ | The same source UUID's 32 hexadecimal digits, without hyphens. |
| __DATASET_UUID__ | Deterministic UUIDv8 for the logical dataset, derived from the source namespace. |

Infrastructure UUID markers are derived from the persistent deployment UUID rather than the SQL source namespace. They require no additional .env settings:

| Marker | Resource |
|---|---|
| __COWRIE_SOFTWARE_UUID__ | Installed Cowrie component. |
| __POSTGRESQL_SOFTWARE_UUID__ | PostgreSQL component. |
| __ONTOP_SOFTWARE_UUID__ | Ontop component. |
| __PRESENTED_ENVIRONMENT_UUID__ | Presented environment/persona. |

SoftwareFacet descriptors are inline blank nodes in facts.ttl and require no UUID markers.

These identities survive a SQL source lifecycle change within the same deployment. Their canonical names are explicit in identity.py; the script only computes UUIDs and substitutes markers. The RDF statements and literal values remain manually maintained in facts.ttl. Keep component versions aligned with their Dockerfiles/image tags and the persona name aligned with config/cowrie.cfg. PostgreSQL's declared version is its configured major series, not an asserted minor build.

Cowrie 3.1.2 is still the installed capture component at this stage. Keep its software marker, canonical identity seed, configuration-checker expectation and facts aligned with the manifests. When OpenCanary is installed, update those capture-specific definitions together to describe the replacement; retain the fork's deployment identity and apply the documented source-lifecycle policy to the new source.


Fill ontop.properties with the fork database name and reader password. Within Compose, use JDBC host postgres and port 5432; these are container addresses, independent of published proxy ports. Preserve both JDBC read-only options. It follows Java Properties escaping rules, including escaping literal backslashes. Keep this credential file outside version control.

The same configured identities fill the publication host, resource IRIs, namespace literals, SQL namespace bytes, and metadata links consistently. Rendering fails on missing identities, invalid UUIDs/hosts, unknown remaining markers, or an output path that would overwrite a source template. It never generates random identities as a fallback. R2RML column placeholders such as {record_uuid} remain intact for Ontop.

Normal startup writes the two final files to the semantic-rendered volume. For an optional local inspection and consistency check, render a copy using the same Compose environment:

    mkdir -p semantic/generated/runtime
    docker compose run --rm --build -v ./semantic/generated/runtime:/generated semantic-render
    semantic/.venv/bin/python semantic/check_config.py --target-host YOUR_PUBLICATION_HOST

Alternatively, run identity.py --render with --host, --deployment, and --namespace explicitly; it writes to semantic/generated/runtime by default. The checker's defaults point to that local directory and the manually maintained semantic/ontop.properties. No database connection is needed for the check.

The checker verifies UUID syntax, source namespace agreement, deployment/dataset relationships, publication bases, unfilled markers, and required connection settings. It does not prove global uniqueness or detect the reuse of old source keys for unrelated records.

## Dependencies and ontology loading

Prepare the full import closure explicitly:

    semantic/.venv/bin/python semantic/dependencies.py

This fetches the pinned UCO 1.5.0 and dated PROV-O dependencies, resolves the broken Collections Ontology PURL using its official repository at commit 619e7b02646321174635fd04be658e338bf7d1d7, and follows the remaining transitive imports. Preserve the cache and its manifest, especially for unversioned upstream documents.

To verify the existing cache without downloading anything:

    semantic/.venv/bin/python semantic/dependencies.py --offline

The utility writes the external XML catalog and integrity manifest. It does not merge ontologies, remove imports, define instances, write SQL, or generate R2RML. The catalog paths match the sibling ontology/cache mounts in Compose. Ontop opens the original honeypot.ttl entry point with that catalog.

Ontop mounts the ontology, cache, rendered mapping/facts, and properties read-only. It loads configuration at startup. Semantic rule changes are made in the templates; changing the source schema or ontology does not automatically adapt those rules. Dependency acquisition and ontology handling remain separate from identity substitution.

Ontop provides OWL 2 QL inference, not complete OWL 2 DL reasoning. Imported constructs outside its supported profile may be logged as unsupported. Validation using shapes is reserved for a future project iteration; no shape engine or shape tests are included here.

## Reader role and startup

Provision the dedicated database reader explicitly before the first endpoint start:

    docker compose up -d --wait postgres
    docker compose run --rm postgres-init
    docker compose --profile semantic-admin run --rm semantic-db-init

Set SEMANTIC_DB_PASSWORD for this administrative command, and enter the same reader password in ontop.properties. The command grants SELECT explicitly on the seven mapped tables: auth, sessions, clients, input, ttylog, downloads and keyfingerprints. Default transactions are read-only, with a 15-second statement timeout and a 3-second lock timeout. It creates/configures only the dedicated role and grants; it does not migrate capture schema objects. A reused role must not carry unrelated privileges. Within one transaction, the script resets the dedicated reader's table privileges in public and then applies the seven SELECT grants. This revokes grants from earlier mappings even if retired tables remain, and also works on a fresh schema where they do not exist.

Existing installations adopting the reduced capture-only mapping must rerun this administrative command before rendering the mapping and recreating Ontop. Keep the existing identity settings and reader password.

The role setup is an optional Compose profile. Normal endpoint startup has no dependency on this administrative service. It waits for semantic-render to finish substituting the configured identities before loading the final files.

    docker compose up -d --build --wait --wait-timeout 300 ontop web nginx certbot

This starts publication without Cowrie or its log/state mounts. Start the optional temporary capture baseline separately with docker compose up -d --build cowrie. See the root README for publication ports, certificate issuance and verification commands.

PostgreSQL listens inside the private Compose network and has no published host port. Ontop listens on 0.0.0.0:8380 inside its container, also without a published port. Rust listens on 0.0.0.0:8373. Nginx reaches them as ontop:8380 and web:8373, using Docker DNS to refresh backend addresses after recreation. Only the configured proxy ports expose publication routes. Missing manual configuration files fail the bind mounts rather than being created as directories.

After editing templates or identity settings, explicitly render and recreate the endpoint:

    docker compose run --rm --build --no-deps semantic-render
    docker compose up -d --force-recreate ontop

Restarting the Ontop container alone does not rerun marker substitution. Do not change persistent identity settings as part of routine maintenance. JDBC settings remain manual and are never rewritten by identity.py.

## Identity and mapping contract

Every logical source is associated with one registered installation. Check this association before publishing existing data; sensor labels do not establish installation identity.

The installation IRI is:

    https://PUBLIC_HOST/data/deployments/DEPLOYMENT_UUID

Named resources use /datasets/{uuid}, /records/{uuid}, /observations/{uuid}, /sessions/{uuid}, /objects/{uuid}, /artifacts/{uuid}, /hashes/{uuid}, /software/{uuid}, or /environments/{uuid}. UUIDv8 uses SHA-256(namespace UUID bytes + canonical UTF-8 name), retains the first 16 bytes, and sets version 8 and RFC variant bits, following RFC 9562 Appendix B.2.

The calculation is written directly in the SELECT expressions inside mapping.ttl. No SQL helper function is installed. The original source names remain:

| Resource | Name within the source namespace |
|---|---|
| Logical dataset | dataset:logical-current-v1 |
| Authentication record | record-v1:public.auth:id:int4:{id} |
| Authentication observation | observation:authentication-v1:public.auth:id:int4:{id} |
| Session record | record-v1:public.sessions:id:bpchar:{id} |
| Session observation | observation:session-state-v1:public.sessions:id:bpchar:{id} |
| Session context | session-v1:public.sessions:id:bpchar:{id} |

The capture mapping preserves these original identity rules within each configured source namespace. Additional queries expose their exact canonical inputs as *_name columns and scope additional report identities to versioned interpretation rules. See [mapping-coverage.md](mapping-coverage.md) for table coverage, resource paths, and interpretation limits.

Locators use locator-v1:public.auth:id:int4:{id} and locator-v1:public.sessions:id:bpchar:{id}. Integer keys use decimal text. PostgreSQL CHAR-to-text conversion removes type padding; no additional trimming, case folding, or Unicode normalization is applied. A fixed prefix followed by one final key has unambiguous boundaries.

Record and observation identities remain stable when current field values change. Changed mapping interpretations require an explicit new observation-rule version in the SQL. A replaced source or unrelated key reuse requires a new source lifecycle. Preserve identities across ordinary restarts and continuity-preserving restores. This mode retains no historical revisions and provides no cross-request snapshot guarantee.

Authentication observations expose stored usernames, passwords, timestamps, and named outcomes. SQL true maps to AuthenticationAccepted, false to AuthenticationRejected, and NULL yields no outcome triple. Empty strings remain empty. The source's original missing/empty distinctions cannot be reconstructed after producer substitutions. Authentication methods, original event IDs and unrecorded processes are not invented.

Session state observations expose available start/end times, separate records, and a shared session context. Matching keys or credentials across sources do not establish shared sessions or actors. Distinct source records with equal contents retain distinct identities.

Additional session reports expose available source-address context, stored protocol labels, client banners and safely decoded terminal dimensions. Stored protocol labels can contain historical defaults. Fingerprints and captured files/recordings remain separate descriptions, with UCO facets for their known characteristics.

Input true identifies command submission under the current producers, not successful execution. False/NULL input rows remain generic event observations without command text or an interpreted outcome. GeoIP and campaign tables are excluded from the fork schema and mappings. Existing tables are not dropped automatically, and reader provisioning removes their direct table grants. See the coverage guide for all remaining gaps.

Internal UCO facets are blank nodes. SQL maps use matching `rr:column` maps with `rr:termType rr:BlankNode` on subjects and objects. The canonical `*_facet_name` values include the persistent source namespace; no facet UUID/hash expressions are evaluated. Column maps avoid the template-hashing path that can require pgcrypto when Ontop 5.5.0 combines heterogeneous blank-node results. These labels are local implementation details, not portable identifiers. Keep a complete characteristic traversal inside one source request or SERVICE block. Existing example queries use property paths and continue to return principal resources or values.

The former /facets/{uuid} IRIs are retired from publication. This includes network, address, recording/file, content, URL, autonomous-system and software facets. Reacquire their descriptions through the unchanged parent resource IRI; queries that address an old facet IRI directly must change. Independently cited facets can retain IRIs under the ontology's provisional identity policy, but the current mappings have none. Facet classes and core:hasFacet are retained. UCO 1.5.0's original validation shapes require facet IRIs; no SHACL validation is implemented or executed in this iteration.

The PostgreSQL-specific UUID expressions may be treated as black-box logical tables by Ontop. The explicit metadata-retrieval property allows read-only probes for column types. Optimizer pushdown may be limited; production-scale performance still requires measurement. No new indexes are installed.

## Querying

Run from the fork repository, replacing the publication host:

    curl --get 'https://YOUR_PUBLICATION_HOST/sparql' --data-urlencode 'query=ASK {}' -H 'Accept: application/sparql-results+json'
    curl 'https://YOUR_PUBLICATION_HOST/sparql' --data-urlencode 'query@semantic/queries/authentications.rq' -H 'Accept: application/sparql-results+json'

The queries directory also includes traceability, accepted sessions, and shared credentials. The cross-deployment query requires a future federator with two independent sources; this endpoint does not create that federation.

infrastructure.rq lists the curated software versions and presented environment; commands.rq lists known command submissions; captured-files.rq shows reported artifacts, storage paths, URLs and valid hashes; network-context.rq follows sessions to their captured source-address descriptions without enrichment.

## Resource descriptions

honey-web serves only the /data/ resource-description routes. TARGET_HOST and SEMANTIC_DEPLOYMENT_ID are required and validated before the server binds; TARGET_HOST must match the publication domain. For standalone execution, SEMANTIC_SPARQL_URL defaults to http://127.0.0.1:3030/ds/sparql and BIND defaults to 127.0.0.1:8373. Root Compose and the legacy fixture explicitly set them to http://ontop:8380/sparql and 0.0.0.0:8373. An explicit endpoint value must be a valid HTTP(S) URL without credentials, query parameters or a fragment. The old SEMANTIC_ONTOP_URL setting produces a startup error requesting its rename. The server does not require dashboard files, reCAPTCHA settings, stats, wordlists, or a Cowrie log. It can start while its SPARQL backend is unavailable; requests then receive the backend errors described below. Paths outside /data/ return 404.

Nginx uses SPARQL_UPSTREAM with the full backend query URL, including its path. Root Compose supplies http://ontop:8380/sparql; the opt-in [OpenCanary/Fuseki profile](../opencanary/PUBLICATION.md) supplies http://fuseki:3030/ds/sparql. The former ONTOP_UPSTREAM setting is rejected with a rename message; its previous origin-only value must also gain the endpoint path. Nginx forwards GET query parameters and POST bodies to the configured path and exposes only /sparql, /data/ and ACME challenges.

The four GET routes are:

| Path below /data/ | Response |
|---|---|
| deployments/{deployment} | 303 to the deployment's /description. |
| deployments/{deployment}/description | RDF description of the deployment. |
| deployments/{deployment}/{kind}/{uuid} | 303 to that resource's /description. |
| deployments/{deployment}/{kind}/{uuid}/description | RDF description of that resource. |

Published resource kinds are datasets, records, observations, sessions, objects, artifacts, hashes, software and environments. The generic description handler still recognizes the results path family, but this mapping emits no result resources; retired result IRIs return 404 when no subject triples remain. The configured deployment and canonical lowercase UUID syntax are checked before querying. Retired facets paths and unsupported kinds return 404. Redirects use the configured HTTPS publication domain, independently of request Host headers or query parameters.

A fixed ASK query checks for currently available subject triples before either redirecting or requesting a description. Missing descriptions return 404; this is not an ontological assertion of nonexistence. Backend failures and invalid responses return 502, timeouts return 504, and unsupported formats return 406. GET routes also support HEAD. Responses use Cache-Control: no-store and Vary: Accept.

Descriptions contain the resource's outgoing triples and all outgoing triples of its directly attached blank-node facets, retrieved in the same CONSTRUCT request. Current mappings use direct facets; linked named objects remain references and can be dereferenced separately. Artifact descriptions contain metadata, not captured file bytes. The HTTP layer introduces no vocabulary terms, identity changes or SHACL validation. Existence and description are separate live queries, without a cross-query snapshot guarantee.

Turtle (text/turtle) is the default. JSON-LD (application/ld+json) is selected using Accept, including quality weights, wildcards and explicit exclusions. The SPARQL backend serializes both formats; Rust forwards the RDF body. Both the retained Ontop baseline and the opt-in Fuseki profile have been verified with these formats. The Ontop image includes a pinned full Temurin 11.0.30 runtime because its reduced upstream runtime omits java.net.http, required by the bundled JSON-LD writer. Ontop remains at version 5.5.0.

```bash
curl -L 'https://YOUR_PUBLICATION_HOST/data/deployments/DEPLOYMENT_UUID' \
  -H 'Accept: text/turtle'
curl -L 'https://YOUR_PUBLICATION_HOST/data/deployments/DEPLOYMENT_UUID/software/SOFTWARE_UUID' \
  -H 'Accept: application/ld+json'
```

For Compose testing, request https://YOUR_PUBLICATION_HOST/data/deployments/DEPLOYMENT_UUID/description through the configured proxy port. Direct loopback access on port 8373 applies only when running Rust outside Compose. A resource request without /description redirects to the configured public domain; curl -L therefore needs that domain reachable. This does not change the identifiers to localhost.

Existing installations can rebuild only the affected services after these code/runtime changes:

```bash
docker compose up -d --build --no-deps --wait ontop
docker compose up -d --build --no-deps web
```

Nginx forwards exactly /sparql to Ontop and /data/ paths to Rust. ACME challenge files are served directly; other paths return 404. HTTP publication requests redirect with status 308 to the full configured HTTPS authority, including its port. Certificate paths and server-name matching use the hostname without the port. No administrative SQL or capture restart is required.

## Isolated tests

Run from the Honey-Open-Canary repository directory after installing semantic/requirements.txt and preparing the dependency cache as described in the root README. A fresh cache needs dependencies.py without --offline first. The fixture supplies its own settings and does not require a deployment .env or production JDBC credentials:

    semantic/.venv/bin/python semantic/dependencies.py --offline
    semantic/.venv/bin/python -m unittest discover -s semantic/tests -p test_contract.py -v
    semantic/.venv/bin/python semantic/tests/configure.py
    docker compose -f semantic/tests/compose.yml up -d --build --wait --wait-timeout 300
    env HONEY_SEMANTIC_INTEGRATION=1 semantic/.venv/bin/python -m unittest discover -s semantic/tests -p test_endpoint.py -v

The fixture has its own bridge network and project name, with no PostgreSQL, Ontop or Rust ports published directly. HONEY_SEMANTIC_TEST_HTTP_PORT and HONEY_SEMANTIC_TEST_HTTPS_PORT override its published ports; use the same values when rendering and running Python tests and Compose. It uses the capture schema and small synthetic SQL fixture directly, without Cowrie logs or any dashboard-worker files or volumes. Reserve the image build and endpoint suite for changes affecting runtime, mappings, ontology or routing; documentation-only edits can reuse the last integration result when those inputs are unchanged.

The fixture runs the production renderer with fixed synthetic identifiers and the actual versioned templates. It does not construct mapping rules or alter production files. Its JDBC properties are written explicitly in tests/ontop.properties. The fixture also runs the real honey-web binary against Ontop and enumerates every local instance IRI appearing as a subject or object. Each must return a canonical 303 redirect and valid, equivalent Turtle and JSON-LD descriptions with the same resource identity. Additional checks cover facet information, 404/406/405 behavior, HEAD, and removed dashboard, stats, wordlist and live-stream routes returning 404 through Nginx on both HTTP and HTTPS. The isolated Nginx serves HTTPS on 127.0.0.1:19443 and HTTP on 127.0.0.1:19080, using the honey.test:19443 publication authority and a self-signed certificate; only the synthetic test client disables certificate verification.

Conditional RDF types use constant class IRIs and nullable subject identifiers in the mapping. Ontop expands class-valued columns using the data available at startup; that would miss types whose first records arrive later. A regression test recreates Ontop without command, file or IP-address classifications, then inserts records and checks their types without another restart. It restores the fixture afterward and also exercises proxy recovery after container recreation.

Tests exercise unchanged templates, repeatable rendering, invalid/unfilled inputs, the template SQL against the RFC UUID vector and an independent Python calculation, read-only privileges, null/empty fields, traceability, current-state identity, imported outcome individuals without repeated facts, and superclass inference from the ontology. The fixture uses the production schema with synthetic data for the seven published tables, excluded sensor rows, and an unrelated table that the reader cannot access. Extended checks cover conservative input, typed file hashes, partial recordings/fingerprints, terminal truncation, session/source-address paths, curated infrastructure metadata, blank-node facet links and Turtle export, exact capture-only reader privileges, and absence of enrichment/analytical results. Reprovisioning tests verify that stale table grants are removed while existing rows remain intact.

Deployment checks validate real Compose interpolation and private-service wiring without starting containers, and stub Docker for certificate-helper checks:

    python3 -m unittest discover -s semantic/tests -p test_deployment.py -v

Stop and remove the synthetic fixture when finished:

    docker compose -f semantic/tests/compose.yml down --volumes

Rust HTTP tests use a synthetic Ontop server to verify resource descriptions and that removed dashboard routes return 404. Binary startup tests verify that missing or invalid publication settings are rejected before binding:

```bash
cargo fmt --check
cargo test --locked --lib --test semantic --test server
cargo clippy --locked --all-targets -- -D warnings
```

The Cowrie importer integration test runs when HONEY_TEST_PG points to an isolated PostgreSQL test database whose name contains "test". It loads the capture schema, resets fixture tables, and verifies imported records and repeated imports. Run it with `cargo test --locked --test pipeline_pg`; without HONEY_TEST_PG it skips database execution. CI supplies PostgreSQL 17. The semantic Compose fixture separately verifies the actual Ontop/PostgreSQL publication path.

CI runs the Rust checks, retained-image checks, offline semantic checks and isolated endpoint tests. The semantic job checks out honeypotOntology as a sibling at revision 72a0170a80a052725234590838408ebb508fc8c8; update that explicit pin when adopting ontology changes. It acquires external imports before verifying their offline cache, renders only synthetic settings, and always removes the test containers and volumes. Fixture logs are printed on failure. Docker image checks require honey-web and honey-import and reject the removed worker binaries and scripts.

Dependency acquisition uses a pinned upstream SPAR Error Ontology document instead of its unreliable PURL download route. Its graph matches the previously cached import. The imported IRI, local ontology placeholder IRIs, and catalog-based loading remain unchanged; CI does not require the honeypot ontology to be published on the web.
