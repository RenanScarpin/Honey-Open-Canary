# Honey-Open-Canary

SSH/Telnet honeypot that captures attacker sessions and publishes them through SPARQL and dereferenceable RDF resource descriptions.

**Stack:** Cowrie → PostgreSQL → Ontop (SPARQL) / Rust (RDF descriptions) → Nginx (HTTPS)

It also has a Semantic Web publication that adds a public `/sparql` endpoint backed by Ontop and read-only PostgreSQL access, plus `/data/` resource descriptions served by Rust. The implementation follows `UCO`, `PROV-O` and `R2RML` vocabularies, and a new [application ontology](https://github.com/OGabiruuu/honeypotOntology) for honeypot federation.

Cowrie listens on container ports 2222/2223, published on host loopback ports 3222/3223 by default. Sessions, logins, commands, and downloads go to PostgreSQL. The Rust web service serves only /data/ descriptions. Cowrie remains the capture baseline until the OpenCanary replacement is implemented.

---

## Prerequisites

- Linux VPS with a public IP and a domain pointed at it
- Python 3 with pip and venv support
- Docker and Docker Compose v2

---

## Setup

### 1. Clone

```bash
git clone <fork-repo-url> ~/Honey-Open-Canary
git clone https://github.com/OGabiruuu/honeypotOntology.git ~/honeypotOntology
cd ~/Honey-Open-Canary
```

### 2. Choose the publication address and host ports

The fork uses the `honey-open-canary` Compose project, its own bridge network and named volumes, and the `honey-open-canary:local` Rust image. It can run beside the original without sharing container names or host ports.

The defaults publish HTTP on `127.0.0.1:18080`, HTTPS on `127.0.0.1:18443`, and Cowrie SSH/Telnet on `127.0.0.1:3222/3223`. Configure the addresses and ports in `.env`. Set a published bind address to `0.0.0.0` when remote access is needed. Host-level SSH changes and iptables redirects are unnecessary.

`TARGET_HOST` is the external publication authority. Include the HTTPS port when clients use a nonstandard port, such as `canary.example.com:18443`. Use the bare hostname when an existing frontend exposes this fork on public HTTPS port 443. Nginx strips the port for hostname matching and certificate paths while preserving it in canonical redirects and RDF IRIs.

### 3. Configure .env

For this fork's first installation, generate its own deployment UUID and source namespace once:

```bash
python3 semantic/identity.py --new
```

Create `.env` from this fork's template and enter those UUIDs, a distinct publication hostname, and new database and reader passwords:

```bash
cp .env.example .env
nano .env
```

```env
POSTGRES_HOST=postgres
POSTGRES_PORT=5432
POSTGRES_DB=cowrie
POSTGRES_USER=cowrie
POSTGRES_PASSWORD=strong-password-here

TARGET_HOST=canary.example.com:18443
PROXY_BIND_ADDRESS=127.0.0.1
PROXY_HTTP_PORT=18080
PROXY_HTTPS_PORT=18443

COWRIE_BIND_ADDRESS=127.0.0.1
COWRIE_SSH_PORT=3222
COWRIE_TELNET_PORT=3223

SEMANTIC_DEPLOYMENT_ID=generated-deployment-uuid
SEMANTIC_SOURCE_NAMESPACE_UUID=generated-source-uuid
SEMANTIC_DB_PASSWORD=strong-reader-password-here
```

Configure a PostgreSQL instance/database dedicated to this fork. Keep its `.env`, JDBC properties, rendered metadata and data volumes separate from the original `honey` deployment. The checked-in test identifiers and fixture passwords are for isolated tests only.

Back up the chosen UUIDs and hostname and reuse them for this fork's restarts and updates. Run `--new` only for initial setup of a separate installation/source; changing these values changes published identities. Replace `canary.example.com:18443` in the examples below with your chosen publication authority.

### 4. Prepare semantic publication

```bash
python3 -m venv semantic/.venv
semantic/.venv/bin/python -m pip install -r semantic/requirements.txt
semantic/.venv/bin/python semantic/dependencies.py

cp semantic/ontop.properties.example semantic/ontop.properties
nano semantic/ontop.properties
```

Set `jdbc.password` at `semantic/ontop.properties` to the same value as `SEMANTIC_DB_PASSWORD`. The JDBC URL uses `postgres:5432` on the private Compose network; update its database name if you changed POSTGRES_DB. Preserve `readOnly=true` and `readOnlyMode=always`.

The dependency script downloads UCO, PROV-O and their transitive imports for local loading. Keep `semantic/cache/` and the sibling ontology directory available.

### 5. Start the stack

```bash
docker compose up -d --build cowrie
docker compose --profile semantic-admin run --rm semantic-db-init
docker compose up -d --build --wait ontop
docker compose up -d --build
```

| Service | Role |
|---|---|
| `postgres` | Stores all honeypot data |
| `postgres-init` | Applies DB schema (runs once, exits) |
| `cowrie` | SSH/Telnet honeypot on 2222/2223 |
| `web` | RDF resource descriptions at private `web:8373` |
| `nginx` | Publishes configurable HTTP/HTTPS ports and routes the publication hostname |
| `certbot` | Renews SSL every 12 hours |
| `semantic-db-init` | Provisions the database reader for the SPARQL endpoint |
| `semantic-render` | Renders mapping and metadata templates (runs once, exits) |
| `ontop` | SPARQL endpoint at private `ontop:8380` |


### 6. Obtain SSL certificate

For HTTP-01 issuance, public port 80 for the publication hostname must reach this fork's ACME route. When the original already owns port 80, configure the existing frontend to forward this hostname's `/.well-known/acme-challenge/` requests to the fork's HTTP proxy port. Publishing only port 18080 does not satisfy HTTP-01. The helper uses the pinned Compose Certbot service and requests a certificate for the hostname without its port.

```bash
TARGET_HOST=canary.example.com:18443 CERTBOT_EMAIL=you@example.com ./scripts/init-letsencrypt.sh
docker compose restart nginx
```

### 7. Verify

Start attempting a login at your honeypot's fake shell:

```bash
ssh -p 3222 root@127.0.0.1    # default published SSH port
```

After this attempt, this query should return at least one **authentication observation** (hopefully, not many bots will be atacking you at this initialization and you'll be able to see the credentials used in your attempt):

```bash
curl 'https://canary.example.com:18443/sparql' \
  --data-urlencode 'query@semantic/queries/authentications.rq' \
  -H 'Accept: application/sparql-results+json'
```

Follow a deployment resource to its RDF description, replacing DEPLOYMENT_UUID with your configured deployment UUID:

```bash
curl -L 'https://canary.example.com:18443/data/deployments/DEPLOYMENT_UUID' \
  -H 'Accept: text/turtle'
```

Nginx forwards exactly `/sparql` to Ontop and `/data/` paths to Rust, serves ACME challenge files, and returns 404 for other paths. HTTP requests to the two publication routes receive a 308 redirect to the configured HTTPS authority. The bootstrap certificate can be used for local testing with `curl -k`; public use requires the issued certificate.

---

## Importing existing Cowrie logs

Run the retained importer inside the private Compose network. Mount the fork configuration and log directory only for this one-off container:

```bash
docker compose run --rm --no-deps \
  --user "$(id -u):$(id -g)" \
  --entrypoint honey-import --workdir /import \
  -v "$PWD/.env:/import/.env:ro" \
  -v /absolute/path/to/logs:/logs:ro \
  web /logs/cowrie.json
```

- Reads DB credentials from the environment, then from `.env` in the current directory
- Each file imports in one transaction
- Re-runs skip known sessions, sensors and clients, but insert auth, input, download and fingerprint rows again
- Ontop queries the imported rows directly; no background worker or RDF export is needed.

---

## Notes

- Services communicate by Compose DNS on the fork's bridge network. PostgreSQL and Ontop have no published host ports; only Nginx and the temporary capture services publish ports.
- `.env` is gitignored. Never commit it.
- The distinct project name creates separate named volumes. An existing fork installation using the old project name needs an explicit data migration; do not attach the original honey deployment's volumes.
- Back up the semantic UUIDs, `semantic/ontop.properties` and dependency cache.
- `/sparql` and `/data/` are public; the Rust server has no reCAPTCHA integration.
- Worker services, wordlists, Bloom filters and GeoIP lookups are removed. GeoIP mappings and cache/campaign table definitions are removed. Existing tables retain their data; rerun semantic reader provisioning to revoke their old grants, then rerender and recreate Ontop as described in semantic/mapping-coverage.md.
- For semantic configuration, maintenance and tests, see [semantic/README.md](semantic/README.md).
