# honey

SSH/Telnet honeypot that captures attacker sessions and publishes them through SPARQL and dereferenceable RDF resource descriptions.

**Stack:** Cowrie → PostgreSQL → Ontop (SPARQL) / Rust (RDF descriptions) → Nginx (HTTPS)

It also has a Semantic Web publication that adds a public `/sparql` endpoint backed by Ontop and read-only PostgreSQL access, plus `/data/` resource descriptions served by Rust. The implementation follows `UCO`, `PROV-O` and `R2RML` vocabularies, and a new [application ontology](https://github.com/OGabiruuu/honeypotOntology) for honeypot federation.

Cowrie listens on 2222/2223 (redirected from 22/23 via iptables). Sessions, logins, commands, and downloads go to PostgreSQL. The Rust web service serves only /data/ descriptions. Cowrie remains the capture baseline until the OpenCanary replacement is implemented.

---

## Prerequisites

- Linux VPS with a public IP and a domain pointed at it
- Python 3 with pip and venv support
- Docker and Docker Compose v2
- Root / sudo access

---

## Setup

### 1. Clone

```bash
git clone <fork-repo-url> ~/Honey-Open-Canary
git clone https://github.com/OGabiruuu/honeypotOntology.git ~/honeypotOntology
cd ~/Honey-Open-Canary
```

### 2. Move your real SSH off port 22

Do this **before** touching iptables or you will lock yourself out.

```bash
echo "Port 22222" | sudo tee -a /etc/ssh/sshd_config
sudo systemctl restart sshd
```

Open a new terminal and confirm login on the new port before continuing.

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
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=5432
POSTGRES_DB=cowrie
POSTGRES_USER=cowrie
POSTGRES_PASSWORD=strong-password-here

TARGET_HOST=canary.example.com

SEMANTIC_DEPLOYMENT_ID=generated-deployment-uuid
SEMANTIC_SOURCE_NAMESPACE_UUID=generated-source-uuid
SEMANTIC_DB_PASSWORD=strong-reader-password-here
```

Configure a PostgreSQL instance/database dedicated to this fork. Keep its `.env`, JDBC properties, rendered metadata and data volumes separate from the original `honey` deployment. The checked-in test identifiers and fixture passwords are for isolated tests only.

Back up the chosen UUIDs and hostname and reuse them for this fork's restarts and updates. Run `--new` only for initial setup of a separate installation/source; changing these values changes published identities. Replace `canary.example.com` in the examples below with your chosen publication hostname.

### 4. Prepare semantic publication

```bash
python3 -m venv semantic/.venv
semantic/.venv/bin/python -m pip install -r semantic/requirements.txt
semantic/.venv/bin/python semantic/dependencies.py

cp semantic/ontop.properties.example semantic/ontop.properties
nano semantic/ontop.properties
```

Set `jdbc.password` at `semantic/ontop.properties` to the same value as `SEMANTIC_DB_PASSWORD`. Adjust the JDBC URL if you changed the database connection settings.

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
| `web` | RDF resource descriptions on localhost:8373 |
| `nginx` | Routes 80/443 by domain |
| `certbot` | Renews SSL every 12 hours |
| `semantic-db-init` | Provisions the database reader for the SPARQL endpoint |
| `semantic-render` | Renders mapping and metadata templates (runs once, exits) |
| `ontop` | SPARQL endpoint on localhost:8380 |


### 6. Obtain SSL certificate

```bash
TARGET_HOST=canary.example.com CERTBOT_EMAIL=you@example.com ./scripts/init-letsencrypt.sh
docker compose restart nginx
```

### 7. Redirect ports 22 and 23 to Cowrie

```bash
sudo bash scripts/setup-port-redirect.sh
sudo apt-get install -y iptables-persistent
sudo netfilter-persistent save
```

### 8. Verify

Start attempting a login at your honeypot's fake shell:

```bash
ssh root@your-server-ip    # should land in a fake shell
```

After this attempt, this query should return at least one **authentication observation** (hopefully, not many bots will be atacking you at this initialization and you'll be able to see the credentials used in your attempt):

```bash
curl 'https://canary.example.com/sparql' \
  --data-urlencode 'query@semantic/queries/authentications.rq' \
  -H 'Accept: application/sparql-results+json'
```

Follow a deployment resource to its RDF description, replacing DEPLOYMENT_UUID with your configured deployment UUID:

```bash
curl -L 'https://canary.example.com/data/deployments/DEPLOYMENT_UUID' \
  -H 'Accept: text/turtle'
```

The root URL and former dashboard API/static paths return 404.

---

## Importing existing Cowrie logs

If you have existing Cowrie JSON logs, import them into the database:

```bash
cargo run --release --bin honey-import -- /path/to/cowrie.json*
```

- Reads DB credentials from the environment, then from `.env` in the current directory
- Each file imports in one transaction
- Re-runs skip known sessions, sensors and clients, but insert auth, input, download and fingerprint rows again
- Ontop queries the imported rows directly; no background worker or RDF export is needed.

---

## Notes

- All containers use `network_mode: host` and communicate via `127.0.0.1`.
- `.env` is gitignored. Never commit it.
- `setup-port-redirect.sh` is idempotent, so you can run it again.
- Back up the semantic UUIDs, `semantic/ontop.properties` and dependency cache.
- `/sparql` and `/data/` are public; the Rust server has no reCAPTCHA integration.
- Worker services, wordlists, Bloom filters and GeoIP lookups are removed. GeoIP mappings and cache/campaign table definitions are removed. Existing tables retain their data; rerun semantic reader provisioning to revoke their old grants, then rerender and recreate Ontop as described in semantic/mapping-coverage.md.
- For semantic configuration, maintenance and tests, see [semantic/README.md](semantic/README.md).
