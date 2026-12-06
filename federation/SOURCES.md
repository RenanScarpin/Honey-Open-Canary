# Persistent federation runtime: fixture and database snapshot modes

The launcher prepares reusable data sources and starts the [web query interface](INTERFACE.md). It prints the interface URL alongside the three diagnostic SPARQL URLs.

## Fixture mode

After preparing the semantic Python environment and offline dependency cache as described in the [tutorial](TUTORIAL.md):

```bash
DEMO_DIR="$PWD/federation/generated/interface-fixture"
PY=semantic/.venv/bin/python
"$PY" federation/demo.py --directory "$DEMO_DIR" start --mode fixture
"$PY" federation/demo.py --directory "$DEMO_DIR" run
"$PY" federation/demo.py --directory "$DEMO_DIR" stop
"$PY" federation/demo.py --directory "$DEMO_DIR" up
```

`start` creates a new private runtime directory, generates local database/control credentials, stages input files, builds the images and initializes the sources. It refuses to overwrite an existing directory. Fixture mode preserves the original demonstration's known SQL data, source identities and strict expected-result checks.

`stop` removes containers and the bridge network while retaining PostgreSQL, RDF and candidate volumes. `up` uses the saved configuration and existing images. It does not rebuild images, reload an initialized database or republish an accepted RDF snapshot. Use `up --build` explicitly when images need rebuilding. An interrupted build can be resumed once preparation produced compose.json; a preparation failure requires correcting the inputs and choosing a new directory.

## Snapshot mode

Use a PostgreSQL 17 `pg_dump -Fc` custom-format archive containing schema and data, plus the rendered mapping/facts actually used by the original Ontop deployment. Plain SQL dumps and other PostgreSQL/Ontop versions are deliberately rejected in this first implementation. The supported Ontop runtime is 5.5.0. The supplied files must be trusted exports from your own deployment.

Production `.env`, JDBC passwords and database roles are not imported. New local credentials and a local read-only reader are provisioned. Original deployment/source UUIDs and publication authority are preserved so restored records retain their original IRIs. The snapshot endpoint's loopback URL is independent of that publication authority.

Place the bundle outside Git or under the ignored `federation/generated/` tree, with private directory permissions. Create snapshot.json beside the archive, mapping and facts:

```json
{
  "format_version": 1,
  "data_origin": "captured",
  "archive": "cowrie.dump",
  "archive_sha256": "REPLACE_WITH_SHA256_OF_ARCHIVE",
  "captured_at": "2026-12-05T12:00:00Z",
  "postgres_major": 17,
  "ontop_version": "5.5.0",
  "deployment_uuid": "REPLACE_WITH_ORIGINAL_DEPLOYMENT_UUID",
  "source_namespace_uuid": "REPLACE_WITH_ORIGINAL_SOURCE_NAMESPACE_UUID",
  "publication_authority": "REPLACE_WITH_ORIGINAL_PUBLICATION_AUTHORITY",
  "mapping": "mapping.ttl",
  "facts": "facts.ttl",
  "code_revision": "REPLACE_WITH_DEPLOYED_CODE_REVISION"
}
```

Replace the example timestamp with the export's actual timestamp, including its timezone. Paths resolve relative to snapshot.json. Use `sha256sum cowrie.dump` to obtain its checksum. `data_origin` is `captured` for an actual honeypot export or `synthetic` for a generated test archive. These origin labels describe the supplied data; the launcher cannot attest how an archive was collected.

The mapper/facts must already be rendered, with no identity placeholders. The launcher checks their deployment/dataset/source bindings, stages exact private copies, verifies the archive checksum, and runs the original honey configuration checker. It never rewrites the supplied mapping or facts to fit the fixture identities. The local honey checkout supplies the compatible Ontop image and administrative reader setup.

```bash
DEMO_DIR="$PWD/federation/generated/interface-snapshot"
PY=semantic/.venv/bin/python
"$PY" federation/demo.py --directory "$DEMO_DIR" start \
  --mode snapshot --snapshot /absolute/path/to/snapshot.json
"$PY" federation/demo.py --directory "$DEMO_DIR" run
```

The restore runs only in the new project's PostgreSQL database using `pg_restore --single-transaction --exit-on-error --no-owner --no-acl`. There is no connection to the original database/server. Its primary keys, relationships, timestamps and stored values are retained. Original server roles/permissions are replaced by the local provisioning policy.

Snapshot mode verifies source identities and that the authentication mappings can be queried; `run` executes the same federated queries and records observed results without enforcing the fixture's four Cowrie observations or shared credential pair. Zero overlap is valid. The OpenCanary source remains the explicitly artificial JSONL fixture. This step does not generate synthetic overlap from captured values automatically.

The database records a fingerprint and initialization status in a private `_honey_federation_runtime` schema. A matching ready source is reused. A changed fingerprint or interrupted/failed restore blocks automatic reinitialization. Restore failure cannot silently become a successful initialized source. After diagnosing the problem, use explicit reset or prepare a new runtime. When exporting an already-created demo database for testing, exclude this bookkeeping schema; it is not part of the original honeypot data.

## Metadata, persistence and cleanup

- `sources.json`: source kinds/origins, snapshot timestamp/version/identity metadata and endpoint URLs, without credentials or input paths. The interface receives a sanitized subset in web-public/sources.json.
- `source-checks.json`: current source authentication counts from startup validation.
- `state.json` and `compose.json`: private configuration including newly generated local credentials.
- `source-inputs/`: private staged archive or SQL inputs. Keep adequate disk space for both the archive and restored database.
- `cowrie-rendered/`: exact source mapping/facts plus the local JDBC configuration.

The whole runtime directory is private and ignored by Git/Docker build context when using the documented generated directory. Original data exports can contain captured credentials and IP addresses. Keep them private; source and coordinator query ports bind to localhost.

To deliberately remove only the selected runtime's database/RDF/candidate volumes:

```bash
"$PY" federation/demo.py --directory "$DEMO_DIR" reset --yes
```

Configuration, staged inputs and prior result files remain. A subsequent `up` initializes fresh volumes from those same staged inputs. Use a new directory for a different dump, identity or mapping configuration. No existing deployment volumes are adopted or migrated. Legacy step-10 directories are not silently upgraded; create a new directory for runtime version 2.

## Focused verification

```bash
semantic/.venv/bin/python -m unittest discover -s federation/tests -v
HONEY_FEDERATION_RUNTIME_TEST=1 semantic/.venv/bin/python -m unittest discover \
  -s federation/tests -p test_runtime.py -v
```

The opt-in runtime test creates a fixture, changes its local database and verifies stop/up preserves the change and RDF publication revision. It exports a synthetic custom-format archive, restores it into snapshot mode, checks preserved source identities and a valid zero-overlap federation, verifies another restart, and tests explicit reset/reinitialization. It cleans up only its own projects. It does not require or claim validation against your production export and does not repeat the capture/description acceptance suites.

## Verification result

On 5 December 2026, eight offline checks passed (the live test is skipped unless enabled). The focused Docker runtime test passed in 156 seconds. It preserved a fifth inserted authentication row across fixture stop/up, restored a synthetic custom-format archive with five authentication rows and no shared credential pair, preserved the original source identity and RDF publication revision across snapshot restart, and restored the snapshot again only after explicit reset. Its temporary projects and all six data volumes were removed. No production export was used, and the earlier capture/description integration suites were not repeated.

Current execution limits retain the existing 15-minute Compose command timeout, 35-second client query timeout and original reader's 15-second SQL statement timeout. Large production datasets may require separately measured/tuned limits; this validation is not a performance benchmark.
