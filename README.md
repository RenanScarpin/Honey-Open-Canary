# Honey-Open-Canary

Publishes honeypot records through a read-only SPARQL endpoint and dereferenceable RDF resource descriptions.

**Publication stack:** PostgreSQL → Ontop → Rust `honey-web` → Nginx HTTPS.

This fork currently retains **Cowrie 3.1.2 as a temporary SSH/Telnet capture baseline**, including its PostgreSQL adapter and `honey-import` binary. The root stack does not run OpenCanary yet. Its later replacement will use SSH only; the current metadata truthfully describes Cowrie.

The selected OpenCanary release, dependency pins, SSH capture contract and independently tested capture container are documented in [opencanary/README.md](opencanary/README.md). The standalone container prepares the replacement; the root publication stack still uses Cowrie.

The opt-in [OpenCanary/Fuseki publication profile](opencanary/PUBLICATION.md) now supplies configured software and SSH presentation facts and connects the retained Rust/Nginx services to Fuseki. It has a focused isolated test for `/sparql` and every local instance IRI. The root stack keeps its Cowrie/PostgreSQL/Ontop configuration until the cutover step.

The publication services run independently of capture. They need no dashboard, stats/campaign workers, wordlists, Bloom filters, GeoIP downloads, or their files and volumes. Rust serves `/data/` descriptions by querying the configured SPARQL backend and does not connect to PostgreSQL. Its backend setting is now `SEMANTIC_SPARQL_URL`; Nginx uses `SPARQL_UPSTREAM` with the full query URL. Root Compose explicitly supplies the existing Ontop URL to both.

## Prerequisites and source layout

- Docker with Compose v2 and Buildx support.
- Python 3 with pip and venv support for semantic preparation and tests.
- The [honeypot ontology repository](https://github.com/OGabiruuu/honeypotOntology) beside this repository:

```text
parent/
├── Honey-Open-Canary/
└── honeypotOntology/ontology/
```

For a new checkout:

```bash
git clone https://github.com/RenanScarpin/Honey-Open-Canary.git
git clone https://github.com/OGabiruuu/honeypotOntology.git
cd Honey-Open-Canary
```

CI pins the ontology revision documented in [semantic/README.md](semantic/README.md#isolated-tests). An existing development checkout can use its local ontology revision. The ontology is loaded from disk with an import catalog; it need not be publicly published. Placeholder vocabulary IRIs such as `example.org` remain unchanged.

Prepare the external dependency cache before starting an endpoint:

```bash
python3 -m venv semantic/.venv
semantic/.venv/bin/python -m pip install -r semantic/requirements.txt
semantic/.venv/bin/python semantic/dependencies.py
semantic/.venv/bin/python semantic/dependencies.py --offline
```

The first dependency command downloads external imports; subsequent offline checks verify the cache. Preserve `semantic/cache/` and the sibling ontology directory. Ontop mounts both read-only and preserves the original ontology imports.

## Isolated verification

This fixture needs no deployment `.env`, real credentials, public DNS, certificate issuance or running Cowrie. It creates a fresh PostgreSQL database with synthetic records, provisions the reader, renders fixed test identities, and starts Ontop, Rust and Nginx on its own bridge network.

After the preparation above:

```bash
semantic/.venv/bin/python semantic/tests/configure.py
semantic/.venv/bin/python -m unittest discover -s semantic/tests -p test_contract.py -v
python3 -m unittest discover -s semantic/tests -p test_deployment.py -v
docker compose -f semantic/tests/compose.yml up -d --build --wait --wait-timeout 300
HONEY_SEMANTIC_INTEGRATION=1 semantic/.venv/bin/python -m unittest discover -s semantic/tests -p test_endpoint.py -v
```

The endpoint tests answer SPARQL queries and enumerate **every local instance IRI appearing as a subject or object** in the small fixture. Each must redirect with `303` to a valid description; Turtle and JSON-LD must preserve identity and equivalent graphs. Tests also cover facets, missing/invalid resources, removed routes returning `404`, and read-only database privileges.

Only the fixture proxy publishes ports: HTTP `127.0.0.1:19080`, HTTPS `127.0.0.1:19443`. The test client supplies the `honey.test:19443` hostname and accepts its self-signed certificate. PostgreSQL, Ontop and Rust stay private. To override ports, set `HONEY_SEMANTIC_TEST_HTTP_PORT` and `HONEY_SEMANTIC_TEST_HTTPS_PORT` consistently for configuration, Compose and the test process.

After checking results, remove only the synthetic fixture and its volumes:

```bash
docker compose -f semantic/tests/compose.yml down --volumes --remove-orphans
```

Run the integration fixture when runtime, mappings, ontology or proxy behavior changes. Documentation-only changes do not require another image build or integration run. CI runs these checks alongside the retained Rust description, Cowrie parser and PostgreSQL importer tests.

## Configure a persistent publication deployment

Copy the templates and generate this fork's own identity values once:

```bash
cp .env.example .env
cp semantic/ontop.properties.example semantic/ontop.properties
python3 semantic/identity.py --new
```

Edit `.env` and the JDBC properties:

- Enter the generated deployment UUID and source namespace UUID. Never use the original honey installation's identities or the fixture identities.
- Choose a distinct, persistent `TARGET_HOST`: the external publication hostname, including its HTTPS port if clients use a port other than 443, for example `canary.example.com:18443`.
- Set new PostgreSQL and semantic-reader passwords. Enter the reader password manually as `jdbc.password` in `semantic/ontop.properties`. Keep `jdbc.user=honey_semantic`.
- Match the JDBC database name to `POSTGRES_DB`. The internal JDBC address is `postgres:5432`; preserve `readOnly=true` and `readOnlyMode=always` and follow Java Properties escaping rules for the password.

The default Compose project `honey-open-canary`, image `honey-open-canary:local`, bridge network and named volumes are separate from the original honey stack. Proxy ports default to loopback `18080/18443`, and capture ports to loopback `3222/3223`. Change the published bind addresses and ports in `.env` when needed. PostgreSQL and Ontop have no published host ports.

Back up `.env`, the JDBC properties, both UUIDs, the publication hostname, the PostgreSQL data and the dependency cache. Reuse the same identities across restarts and ordinary updates. Changing the hostname changes complete instance IRIs. The source-lifecycle rules are documented in [semantic/README.md](semantic/README.md#identity-and-mapping-contract). Keep credentials, rendered configuration and volumes separate from the original deployment.

## Start publication services

Initialize the database schema before provisioning the reader, then start publication:

```bash
docker compose up -d --wait postgres
docker compose run --rm postgres-init
docker compose --profile semantic-admin run --rm semantic-db-init
docker compose up -d --build --wait --wait-timeout 300 ontop web nginx certbot
```

`postgres-init` and `semantic-render` are one-shot jobs that exit successfully. Reader provisioning is an explicit administrative action; normal endpoint startup does not rerun it. The renderer substitutes configured identities into the versioned mapping and facts, then Ontop loads those files read-only.

| Public path | Behavior |
|---|---|
| `/sparql` | Queries Ontop |
| `/data/…` | Rust RDF descriptions and canonical `303` redirects |
| `/.well-known/acme-challenge/…` | Certificate challenge files |
| Other paths | `404` |

HTTP publication requests redirect with `308` to the configured HTTPS authority. Nginx uses a self-signed bootstrap certificate until a real certificate is installed. For local verification only, use `curl -k`; once a trusted certificate is installed, omit `-k`:

```bash
curl -k 'https://canary.example.com:18443/sparql' \
  --data-urlencode 'query=ASK {}' -H 'Accept: application/sparql-results+json'
curl -k -L 'https://canary.example.com:18443/data/deployments/DEPLOYMENT_UUID' \
  -H 'Accept: text/turtle'
```

Replace the example authority and UUID with the configured values and make that hostname resolve to the proxy. Empty capture tables still allow deployment metadata queries and descriptions.

For public HTTPS, point DNS at the publication frontend. HTTP-01 issuance requires public port 80 to reach this fork's ACME route. If an existing frontend owns port 80, forward this hostname's challenge requests to the fork's HTTP port; exposing port 18080 alone is insufficient. The helper takes explicit environment settings and strips the port from the certificate hostname:

```bash
TARGET_HOST=canary.example.com:18443 CERTBOT_EMAIL=you@example.com ./scripts/init-letsencrypt.sh
```

The helper restarts Nginx after issuance. The Compose Certbot service attempts renewal every 12 hours.

## Temporary Cowrie capture and import

To add the retained capture baseline to the configured publication stack:

```bash
docker compose up -d --build cowrie
ssh -p 3222 root@127.0.0.1
```

Cowrie publishes container SSH/Telnet ports `2222/2223` on the configured host ports. Its own log/state mounts remain solely for capture; the publication services do not need them. After a controlled login, query the stored authentication observations:

```bash
curl 'https://canary.example.com:18443/sparql' \
  --data-urlencode 'query@semantic/queries/authentications.rq' \
  -H 'Accept: application/sparql-results+json'
```

The retained importer can load existing Cowrie JSON logs through the private network:

```bash
docker compose run --rm --no-deps \
  --user "$(id -u):$(id -g)" \
  --entrypoint honey-import --workdir /import \
  -v "$PWD/.env:/import/.env:ro" \
  -v /absolute/path/to/logs:/logs:ro \
  web /logs/cowrie.json
```

Each file imports in one transaction. Repeated imports skip known sessions, sensors and clients but insert authentication, input, download and fingerprint rows again. Ontop reads the resulting tables directly. Cowrie-specific mappings and software facts remain until the OpenCanary replacement is installed.

For mapping coverage, reader reprovisioning, identity-preserving updates and RDF behavior, see [semantic/README.md](semantic/README.md) and [semantic/mapping-coverage.md](semantic/mapping-coverage.md).
