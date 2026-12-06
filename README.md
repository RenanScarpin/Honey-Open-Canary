# Honey-Open-Canary

SSH-only OpenCanary capture → native JSONL → deterministic RDF snapshots → Fuseki, with read-only `/sparql` queries and dereferenceable `/data/` descriptions through Rust and Nginx HTTPS. Snapshot publication is explicit; no background follower runs.

The original honey deployment retains Cowrie/PostgreSQL/Ontop. This fork uses native JSONL and TDB2 instead. Vocabulary terms use the published `https://w3id.org/honeystuff/` namespaces. Fuseki loads the local ontology/import closure offline and materializes Jena RDFS entailments; this is not full OWL reasoning or Ontop OWL 2 QL equivalence. See [the reasoning policy](fuseki/README.md).

## Setup

Requirements: Docker Compose v2/Buildx and Python 3 with venv. Preparation downloads the pinned ontology `https://w3id.org/honeystuff/0.1.0` and its imports into `semantic/cache`; no sibling ontology checkout is required. CI uses the same public version and verifies offline resolution. UCO 1.5.0 and PROV-O 20130430 remain unchanged.

```bash
python3 -m venv semantic/.venv
semantic/.venv/bin/python -m pip install -r semantic/requirements.txt
semantic/.venv/bin/python semantic/dependencies.py
semantic/.venv/bin/python semantic/dependencies.py --offline
semantic/.venv/bin/python fuseki/proof/prepare.py
cp .env.example .env
python3 semantic/identity.py --new
python3 -c 'import uuid; print(uuid.uuid4())'
python3 -c 'import secrets; print(secrets.token_hex(32))'
```

Fill `.env` with this fork's own deployment UUID, source namespace UUID, stream UUID and private control token. Assign a persistent publication authority in TARGET_HOST, including a nonstandard external HTTPS port. Never copy the original deployment's identities or credentials, or use fixture identifiers. Keep `.env` private (`chmod 600 .env`). Ordinary restarts preserve all identities. Changing the authority changes published IRIs.

Export the settings to create the manifest, then build/start:

```bash
set -a
. ./.env
set +a
semantic/.venv/bin/python opencanary/configure.py
semantic/.venv/bin/python opencanary/check_publication.py \
  --manifest opencanary/generated/deployment/manifest.json
docker compose build
docker compose --profile publication-admin build publisher
docker compose up -d
```

The setup command refuses to overwrite an existing manifest. Inspect/edit an existing manifest explicitly when registering additional streams or changing pinned software configuration. It binds the configured producer node label and `/capture/events.jsonl` to the assigned stream UUID. OpenCanary configuration is baked into its image; rebuild after editing it and update the metadata manifest explicitly.

The `honey-open-canary` project uses its own bridge network and images. Only Nginx HTTP/HTTPS and OpenCanary SSH publish ports, defaulting to loopback 18080/18443/3222. Configure bind addresses and ports in `.env` for remote access or an existing frontend. Fuseki query/control interfaces and Rust remain private to the network. No PostgreSQL, Ontop, Cowrie, dashboard, workers or enrichment services run.

## Capture and publish

```bash
ssh -p "$OPENCANARY_SSH_PORT" root@127.0.0.1
# Expected: rejected authentication; inspect native JSONL independently.
docker compose exec -T opencanary cat /var/log/opencanary/events.jsonl
# Choose a NEW output directory for each publication.
docker compose run --rm publisher \
  --manifest /config/manifest.json --output /candidates/snapshot-001 \
  --control-url http://fuseki:3031
```

Startup alone does not load a snapshot: publish once to expose ontology, deployment facts and observations, then repeat explicitly after new capture. A failed build leaves the last accepted dataset intact. Raw logs remain the source of truth; a full snapshot replaces data atomically with its accepted integrity index. See [publication/recovery](fuseki/publication/README.md) for retries, uncertainty and transaction behavior, and [mapping limits](opencanary/contract/mapping-v1.md). No outcomes, sessions or commands are invented from password-attempt events.

The named volumes `ssh-keys`, `capture-logs`, `candidates` and `publication-data` preserve host keys, native logs, private immutable bundles and TDB2 state. Candidate bundles contain credentials and use private permissions. Back up all of these together with `.env`, the deployment manifest, software pins and ontology/cache. Do not rotate/truncate an accepted stream in place: register a new generation UUID and retain previously accepted streams for full rebuilds. Stop services with `docker compose down` without `--volumes` for persistent deployments.

```bash
curl --get "https://${TARGET_HOST}/sparql" --data-urlencode 'query=ASK {}' \
  -H 'Accept: application/sparql-results+json'
curl -L "https://${TARGET_HOST}/data/deployments/${SEMANTIC_DEPLOYMENT_ID}" \
  -H 'Accept: text/turtle'
```

The authority must resolve to the proxy for canonical redirects. `/sparql` queries Fuseki, `/data/` uses Rust, ACME challenges use certificate files, and all other paths return 404. Control and update paths are not publicly routed. Rust supports Turtle and JSON-LD with direct blank-node facets; see [resource descriptions](semantic/README.md).

## Certificates

Nginx bootstraps with a self-signed certificate. Public port 80 must reach this hostname's ACME challenge path before issuance:

```bash
TARGET_HOST="$TARGET_HOST" CERTBOT_EMAIL="$CERTBOT_EMAIL" scripts/init-letsencrypt.sh
```

Certbot renews through the existing webroot; Nginx reloads certificates periodically. Preserve `letsencrypt/` and `certbot/www/`.

## Verification

```bash
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked
semantic/.venv/bin/python -m unittest discover -s opencanary/tests -p 'test_*.py' -v
python3 -m unittest discover -s semantic/tests -p test_deployment.py -v
```

The [full acceptance test](opencanary/acceptance/README.md) now covers controlled SSH capture, the [broader artificial fixture](opencanary/fixtures/README.md), publication/replacement, inference and every local instance IRI through 303 and both RDF formats. It owns one fresh root Compose project and cleans it up. CI runs it with the offline mapper/publisher tests and retained Rust tests. Narrower capture, web and transaction crash tests remain opt-in diagnostics. Run costly integrations only when affected inputs change. A [web query interface](federation/INTERFACE.md) now provides an editor, tables and charts over the same coordinator. The [two-endpoint federation demonstration](federation/REPORT.md) is complete; follow its [tutorial](federation/TUTORIAL.md) to run the SERVICE queries yourself and inspect the results.

## Existing deployments

This is a stack replacement, not an automatic data migration. Stop the former fork project before reusing its ports. Do not run `down --volumes` against an existing deployment. The new stack uses different volume keys and never reads, converts or deletes the old database or Cowrie files. Removed containers may remain as orphans; inspect them before stopping/removing them explicitly. Historical implementations remain in Git. The original honey repository and deployment are unaffected.
