# OpenCanary SSH capture contract — version 1

This directory records the decisions for the OpenCanary replacement. The root stack still uses Cowrie; its services, schema, mappings, deployment identity and software facts have not been switched. The opt-in [OpenCanary/Fuseki publication profile](PUBLICATION.md) supplies the replacement's metadata and Rust/Nginx wiring independently. The capture contract is based on inspected release source and distribution artifacts and has been checked against a controlled live password attempt in the standalone capture container. This container remains separate from the Cowrie publication stack.

## Release and dependency pins

Use OpenCanary **0.9.10**, release tag `v0.9.10`, commit `fb12e4fefbdb1b9acd1e5561a2614f827ab639ff`. The selected PyPI wheel's SSH module and logger match this commit byte for byte.

- [upstream.lock.json](upstream.lock.json) records artifact URLs/SHA-256 values, reviewed source hashes, the Python base-image digest and lock provenance.
- [requirements.lock](requirements.lock) freezes the 36-package runtime closure for CPython 3.12 on Linux amd64. It is derived from the release's `uv.lock`, selecting runtime dependencies only, with no extras or development dependencies. The Dockerfile enforces these hashes and disables isolated build resolution.
- The selected base is `python:3.12-slim-bookworm` at the immutable index digest in the manifest. The inspected amd64 image declares Python 3.12.16. Other platforms require their own dependency/compatibility review.

The runtime lock includes packages required unconditionally by OpenCanary even when their protocol modules are disabled. They do not authorize enabling those protocols. Do not install `required-for-snmp`, Scapy, pcapy-ng or Samba. The upstream Dockerfile installs optional SNMP dependencies and an unversioned OpenCanary package; do not copy those installation commands.

The standalone image has passed installation, pip dependency checks and a live SSH password-attempt test on Linux amd64. [build-requirements.lock](build-requirements.lock) pins pip, wheel, setuptools and packaging before runtime installation. Source archives are built with --no-build-isolation; ntlmlib, ordereddict and simplejson built successfully without an OS compiler or additional apt packages. Simplejson uses its pure-Python implementation in this image. These source-build results do not imply byte-identical image rebuilds.

## SSH-only configuration

Enable only `ssh.enabled`. Explicitly disable every other service, including FTP (enabled in the upstream default), Telnet, HTTP/HTTPS, portscan, SMB and all TCP banner modules. Do not enable user modules or honeycred hooks. Keep `ip.ignorelist` and `logtype.ignorelist` empty in the controlled demonstration so records are not suppressed.

Listen on container TCP port 2222 and publish one configurable SSH host port, initially loopback 3222. Retain Compose bridge networking. Do not publish Telnet or add host-network/packet-capture privileges. Configure `device.listen_addr` explicitly for the container, a distinct `device.node_id`, persistent SSH keys via `ssh.key_path`, and a declared SSH version/banner. The advertised version is a persona string, not evidence of installed OpenSSH.

Configure `PyLogger` with a dedicated `logging.FileHandler` using the message-only formatter `%(message)s`. This produces one JSON object per line in a capture-only log; do not feed mixed console/diagnostic output to the importer. Persist that log for replay. The image runs the same upstream Twisted application as --dev directly in the foreground, with its PID file in /run/opencanary. It runs as UID/GID 10001 with a read-only root filesystem, no capabilities, and writable key/log volumes and runtime tmpfs mounts. The health check inspects the SSH listening socket without generating capture events.

## Native JSON record envelope

The logger supplies these fields; preserve original names, case, values and unknown fields in native storage:

| Field | Interpretation |
|---|---|
| `node_id` | Configured producer label. It is not the deployment UUID or proof of origin. Bind an accepted input stream to the fork's configured deployment during ingestion. |
| `logtype` | Numeric event discriminator. The three SSH types below are the initial publication allowlist. |
| `logdata` | Event-specific nested JSON object. |
| `src_host`, `src_port` | Peer endpoint as observed by the producer. |
| `dst_host`, `dst_port` | Local endpoint as observed by the producer, potentially a container address/port behind NAT. |
| `utc_time` | Logger-created UTC timestamp, formatted `YYYY-MM-DD HH:MM:SS.ffffff` without a timezone suffix. Interpret as UTC because this pinned logger uses `datetime.utcnow()`. It measures logging time. |
| `local_time` | Also generated using UTC in this release; despite its name, do not interpret it as machine-local time. |
| `local_time_adjusted` | Machine-local naive timestamp. Retain it, but use `utc_time` for publication; do not guess a timezone or substitute this field automatically. |

The logger calls its clock separately for the three timestamp fields, so they need not be identical. Missing endpoint fields are defaulted upstream to `""` and `-1`. Those are unavailable values, not address objects or usable ports. Publish only valid individual IP addresses and ports in 1–65535; retain invalid values in the native record. Never replace recorded container endpoints with configured public proxy/capture endpoints.

Missing, null and empty credential/banner fields must remain distinguishable. Do not invent credentials, trim or case-fold them. Unrecognized field types remain available in the native record and must not be coerced into published credentials. A malformed timestamp yields no interpreted observation time, with a diagnostic. Preserve raw input. The direct RDF strategy replaces the earlier PostgreSQL/JSONB proposal; escaped control characters must round-trip through the future RDF serializer or fail explicitly, without silent stripping.

## SSH events and publication limits

| `logtype` | Native event and payload | Intended semantic treatment |
|---|---|---|
| `4000` | `LOG_SSH_NEW_CONNECTION`; `logdata.SESSION` is a string form of Twisted's transport session number. | Generic `EventObservation` describing a connection report, plus valid reported network context. Retain `SESSION` as source data. |
| `4001` | `LOG_SSH_REMOTE_VERSION_SENT`; `LOCALVERSION`, `REMOTEVERSION`, emitted when the SSH user-authentication service starts. | `ClientAttributeObservation` with the available remote client banner and valid network context. The local banner is not a client attribute. |
| `4002` | `LOG_SSH_LOGIN_ATTEMPT`; `USERNAME`, `PASSWORD`, `LOCALVERSION`, `REMOTEVERSION`. | `AuthenticationObservation` with available presented values, logging time, supporting record and valid network context. |

Every published observation has its own `SourceRecord`, source locator, dataset and deployment association. Source records must not be identified by credentials or endpoint tuples. Ontology terms retain their existing placeholder namespace IRIs; this work does not require publishing or renaming the ontology.

### Authentication outcomes

The password-attempt event is logged **before** `portal.login` is called. The installed password and public-key checkers reject authentication, but the event does not report the completed result. Therefore do not emit `authenticationOutcome` for `4002`, including no automatic `AuthenticationRejected` triple. There is no successful-login, command, terminal-recording or captured-file contract in this SSH-only source.

The inspected public-key path emits no corresponding structured SSH credential/key event. Do not promise a key/fingerprint mapping based on diagnostic prints. The upstream logger passes native data through `simplejson`; preservation of arbitrary non-UTF-8 credential bytes is not established by this source review and must not be claimed.

### Sessions and connections

Only `4000` includes `SESSION`; `4001` and `4002` do not carry it. The transport number is not a globally unique identifier, and no durable lifecycle scope is emitted with it. Do not infer `inSession`, session opening/closing times, or cross-record connection identity from address tuples, nearby timestamps or file order.

For initial publication, omit session resources and session links. Where endpoints are valid, publish an event-scoped UCO network-connection description linked from that observation. This describes reported context without asserting that separate events with the same tuple identify one connection. Repeated client banner values also do not identify a shared client entity.

## Record handling and identity boundary for ingestion

The native envelope supplies no durable global event identifier. Ingestion will need a persistent log-stream/generation ID and record position; neither `node_id`, `SESSION`, timestamp nor content hash alone identifies a record occurrence.

The direct RDF [mapping and identity contract](contract/mapping-v1.md) now freezes the stream scope, physical line coordinates, source locator syntax and canonical UUID names. Identical lines at different positions remain separate occurrences. Rebuilds preserve identities, and altered accepted input is a conflict. Snapshot publication and integrity bookkeeping replace the earlier proposal for database insertion checkpoints.

Retain non-SSH startup/diagnostic or unknown event types as distinguishable native records when they are valid JSON, but do not turn them into authentication observations merely because similar fields exist. Malformed input must be reported and retained or quarantined by an explicit ingestion policy, never silently skipped. Partial final lines in a growing log must wait for completion.

The deterministic UUID algorithm stays unchanged. New OpenCanary records will use a separate source lifecycle and versioned canonical names. No production UUID is generated or rotated by this contract. The original honey deployment and its data are outside this change.

## Run the standalone capture container

The root Compose stack and its Cowrie capture are unchanged. This separate Compose file has its own project/network and only two capture volumes. Its configuration is baked into the image; changing opencanary.conf requires a rebuild.

From the repository root, choose a free SSH port (4222 below avoids the temporary Cowrie default):

```bash
export COMPOSE_PROJECT_NAME=honey-open-canary-capture
export OPENCANARY_SSH_PORT=4222
docker compose -f opencanary/compose.yml up -d --build --wait --wait-timeout 120
ssh -p "$OPENCANARY_SSH_PORT" root@127.0.0.1
```

Authentication is expected to fail. Read the native records independently of console diagnostics:

```bash
docker compose -f opencanary/compose.yml exec -T opencanary cat /var/log/opencanary/events.jsonl
```

The named ssh-keys volume retains host keys and capture-logs retains append-only JSONL across container recreation. Do not delete those volumes during normal use. No database connection or automatic importer is configured in this stage. Treat existing named volumes as belonging to this deployment; bind-mounted directories require explicit UID/GID 10001 ownership.

## Focused capture verification

The opt-in test requires Docker Compose and the host-side client in tests/requirements.txt. Use a dedicated local virtual environment if needed:

```bash
python3 -m venv opencanary/.venv
opencanary/.venv/bin/python -m pip install -r opencanary/tests/requirements.txt
HONEY_OPENCANARY_INTEGRATION=1 opencanary/.venv/bin/python -m unittest discover -s opencanary/tests -p test_capture.py -v
```

Keep COMPOSE_PROJECT_NAME and OPENCANARY_SSH_PORT identical to startup. The test records synthetic credentials, verifies rejection and native fields, checks actual TCP/UDP listeners, verifies a non-writing health check, and recreates the capture container to check key and log persistence. It does not start PostgreSQL, Ontop, Rust or Nginx. Run it against an isolated capture project, not an active deployment.

After an isolated test, remove only its project and synthetic volumes:

```bash
docker compose -f opencanary/compose.yml down --volumes --remove-orphans
```

Validation on 2026-12-04: the pinned image built, pip check passed, the controlled login emitted 4000/4001/4002, password authentication was rejected, and the JSONL values matched the documented field types. Both subsequent container recreation and socket inspection passed: only TCP 2222 was listening (apart from Docker's embedded DNS), with stable host keys and preserved prior records. Credential/banner values were JSON strings and ports were integers. No authentication result or SESSION field appeared in the password-attempt record. This establishes the ASCII password-attempt path exercised by the test; arbitrary non-UTF-8 credentials remain outside the verified contract.

The direct RDF strategy uses native JSONL as the source of truth, generates deterministic RDF snapshots, and publishes them through Fuseki. The mapping contract and synthetic expected examples are in [contract/mapping-v1.md](contract/mapping-v1.md); the offline [JSONL-to-RDF candidate mapper](MAPPER.md) builds private snapshots without publishing them. The separate [transactional publisher](../fuseki/publication/README.md) validates and commits those candidates to its isolated Fuseki service. The opt-in [publication metadata and web profile](PUBLICATION.md) supplies OpenCanary/Fuseki configuration facts and connects Rust/Nginx. The isolated [Fuseki backend and RDFS-policy proof](../fuseki/README.md) is also available. Root publication mappings, reader grants, persistent identities and software facts still describe the temporary Cowrie baseline until cutover.

## Reviewed upstream sources

All source links are pinned to the selected release commit:

- [SSH module](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/opencanary/modules/ssh.py)
- [Logger and SSH event codes](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/opencanary/logger.py)
- [Common event-envelope construction](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/opencanary/modules/__init__.py)
- [Default configuration](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/opencanary/data/settings.json)
- [Runtime and optional dependencies](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/pyproject.toml)
- [Upstream dependency lock](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/uv.lock)
- [Launcher](https://github.com/thinkst/opencanary/blob/fb12e4fefbdb1b9acd1e5561a2614f827ab639ff/bin/opencanaryd)
- [PyPI release metadata](https://pypi.org/pypi/opencanary/0.9.10/json)
