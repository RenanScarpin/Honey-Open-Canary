# OpenCanary/Fuseki publication profile

Step 7 adapts the retained Rust resource-description service and Nginx to the direct-RDF backend. The opt-in profile combines the transactional Fuseki service with these web services and supplies explicit installation metadata. Root Compose still runs the temporary Cowrie/PostgreSQL/Ontop baseline; its renderer, checker and facts continue to describe those components until the cutover step.

## Publication settings and routes

| Setting | Meaning | Opt-in Compose value |
|---|---|---|
| TARGET_HOST | Persistent external publication authority, including a nonstandard public HTTPS port. | canary-contract.test for the synthetic fixture. |
| SEMANTIC_DEPLOYMENT_ID | Persistent deployment UUID used to validate resource paths. | Synthetic fixture UUID. |
| SEMANTIC_SPARQL_URL | Rust's full SPARQL query URL. | http://fuseki:3030/ds/sparql |
| SPARQL_UPSTREAM | Nginx's full SPARQL query URL, without a query or fragment. | http://fuseki:3030/ds/sparql |
| RUST_UPSTREAM | Nginx's resource-description service origin. | http://web:8373 |

The standalone Rust default is http://127.0.0.1:3030/ds/sparql; its bind default remains 127.0.0.1:8373. Compose binds Rust inside its network. Both old backend setting names, SEMANTIC_ONTOP_URL and ONTOP_UPSTREAM, cause an explicit rename error. Existing root/legacy fixture Compose files already supply the new names with the Ontop query URL.

Nginx forwards public `/sparql` to `/ds/sparql`, preserving GET query parameters and both SPARQL-query and form POST bodies. `/data/` goes to Rust, ACME challenges use the existing certificate challenge directory, and other paths return 404. Control `/state`, `/publish` and backend update paths have no public route. HTTPS, canonical 303 redirects and certificate handling retain their existing behavior.

## Explicit configuration facts

[example-publication-manifest.json](contract/example-publication-manifest.json) adds this section to the existing synthetic stream manifest:

```json
"publication": {
  "profile": "opencanary-fuseki-v1",
  "opencanary_version": "0.9.10",
  "fuseki_version": "6.3.0",
  "ssh_banner": "SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3"
}
```

The mapper checks these values against the checked-in OpenCanary and Fuseki locks and SSH-only OpenCanary configuration. They describe the configured installation; this is not runtime software attestation. No data is taken from the original honey deployment. The source node label remains a capture binding and is not asserted as a presented hostname.

The profile adds OpenCanary and Apache Jena Fuseki software resources, each with a blank-node SoftwareFacet and pinned version. It adds a PresentedEnvironment named “Configured SSH service presentation,” with the configured advertised SSH identification in its description. An OpenSSH-looking banner does not assert that OpenSSH is installed. No Cowrie, PostgreSQL or Ontop software facts are emitted by this profile. This is a curated component description, not a complete software inventory.

The dataset label describes the current RDF projection of registered native JSONL streams. Event/record/source identities and the UUID algorithm are unchanged. Installation identities use these deployment-scoped UUID input names:

| Resource | UUID input name |
|---|---|
| OpenCanary software | software:installed-opencanary-v1 |
| Fuseki software | software:installed-fuseki-v1 |
| Presented environment | environment:presented-v1 |

The environment retains the existing deterministic input name. Software versions do not enter software identity, and changing the source namespace does not change installation identities. Deployment UUID, source namespace and publication authority must remain the fork's own persistent setup values. The example's host and UUIDs are fixtures only. Ontology vocabulary IRIs and the offline ontology/import closure remain unchanged.

Without `publication`, the original event-only example still produces 68 triples and no installation facts. The explicit-profile example produces 85 asserted triples and 18 local instance IRIs. Bundled manifests preserve the profile, and publisher reconstruction checks it again. After changing software pins or the SSH banner, update the deployment manifest explicitly and build a new candidate. An archived bundle with older facts is rejected against the new configuration rather than silently rewritten. This does not invalidate a snapshot already committed to TDB2.

## Offline configuration check

From the repository root, with the existing semantic Python requirements installed:

```bash
semantic/.venv/bin/python opencanary/check_publication.py \
  --manifest opencanary/contract/example-publication-manifest.json
semantic/.venv/bin/python opencanary/map_jsonl.py \
  --manifest opencanary/contract/example-publication-manifest.json \
  --output opencanary/generated/profile-candidate
semantic/.venv/bin/python opencanary/check_publication.py \
  --manifest opencanary/generated/profile-candidate/manifest.json \
  --snapshot opencanary/generated/profile-candidate/snapshot.ttl
semantic/.venv/bin/python -m unittest discover \
  -s opencanary/tests -p test_publication_metadata.py -v
```

The checker validates publication identity syntax, stream registration, profile versions and SSH presentation. With `--snapshot`, it also checks the asserted deployment/dataset/software/environment identities and exact metadata/facet graph. It checks an asserted snapshot, not a schema-expanded query export. Raw input integrity and complete event mapping remain the mapper/publisher's responsibility.

## Focused web integration

Use a fresh isolated project and free loopback ports. Prepare the offline imports as described in [the publication service guide](../fuseki/publication/README.md), then:

```bash
semantic/.venv/bin/python fuseki/proof/prepare.py
export COMPOSE_PROJECT_NAME=honey-publication-web-test
export SNAPSHOT_QUERY_PORT=19305
export SNAPSHOT_CONTROL_PORT=19306
export PUBLICATION_HTTP_PORT=19307
export PUBLICATION_HTTPS_PORT=19308
export SNAPSHOT_TOKEN="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
docker compose -f fuseki/publication/compose.yml \
  -f fuseki/publication/compose.web.yml up -d --build
HONEY_PUBLICATION_WEB=1 semantic/.venv/bin/python -m unittest discover \
  -s fuseki/publication/tests -p test_web.py -v
docker compose -f fuseki/publication/compose.yml \
  -f fuseki/publication/compose.web.yml down --volumes --remove-orphans
unset SNAPSHOT_TOKEN
```

This starts only Fuseki, Rust and Nginx. It publishes the profile fixture, exercises GET and both POST query forms, enumerates every local instance IRI appearing as a subject or object, and checks all 18 for canonical 303 redirects and equivalent Turtle/JSON-LD descriptions with their facets. It also checks software versions, missing resources, removed routes and the HTTPS redirect. The test supplies the synthetic Host header and accepts the disposable bootstrap certificate; it does not change canonical IRIs to loopback addresses.

Run this focused test after changes to backend URL wiring, response formats or description behavior. It does not require repeating the old PostgreSQL/Ontop integration, live OpenCanary capture test or transaction crash tests. The root stack switch, capture-log wiring and removal of the legacy backend belong to the next step.
