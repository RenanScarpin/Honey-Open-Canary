# Synthetic acceptance data

These files are **artificial inputs**, not a capture from an exposed honeypot. They use documentation addresses and fixed fixture identities. Never copy their host, UUIDs or credentials into deployment configuration. The original three-record contract/golden example remains unchanged.

`manifest.json` binds `events.jsonl` to the synthetic stream `8c3a56d2-56d3-42b4-bca6-8b42a3be7c72` and node label `acceptance-synthetic-ssh`. The explicit publication profile adds the pinned OpenCanary/Fuseki installation facts.

| Zero-based physical line | Case |
|---|---|
| 0 | Connection report with native SESSION retained only in JSON. |
| 1 | Nonempty remote client banner. |
| 2–3 | Byte-identical password-attempt records at distinct positions, sharing root / synthetic-password with Cowrie's controlled fixture. |
| 4 | OpenCanary-only credential pair, Unicode and reserved characters, IPv6 endpoints. |
| 5 | Missing username and explicitly empty password. |
| 6 | Null credentials, unavailable endpoints and invalid UTC time; the observation survives without invented values. |
| 7 | Explicitly empty username and missing password. |
| 8 | Explicitly empty client banner and IPv6 context. |
| 9 | Valid synthetic diagnostic JSON retained as native input but not projected as an observation. |

The fixture has ten complete lines, nine published records/observations, six authentication observations, two client observations, seven event-scoped connection objects and four IP address objects. It yields 165 asserted triples and 34 local instance IRIs including installation metadata. `append.jsonl` contains one additional synthetic attempt, adding one record, observation, connection description and new address object. Acceptance appends it only to a disposable copy of the synthetic stream.

`cowrie-reference.json` is a credential inventory of the original honey repository's controlled `semantic/tests/fixture.sql`, with the source revision and file digest recorded when inspected. It is a reference for overlap checks, not a new SQL implementation, live capture or second SPARQL endpoint. The shared complete pair is root / synthetic-password; root / wrong is Cowrie-only. The OpenCanary fixture has its own complete pair and the appended event's unique values. Missing/null fields do not become complete credential pairs.

The acceptance run captures one actual local SSH attempt separately in stream `66d41436-4255-48ba-8b36-c24c89a172fc`, with OpenCanary's configured producer label. Its mixed-input manifest sets synthetic=false because it contains a real controlled capture as well as this artificial stream. The stream IDs, node labels, archive paths and acceptance report distinguish their origins; no per-record synthetic-origin vocabulary is invented. The test never writes artificial events into OpenCanary's capture log. Both streams retain their original bytes inside the private candidate archives.

Run the inexpensive fixture specification checks with:

```bash
semantic/.venv/bin/python -m unittest discover \
  -s opencanary/tests -p test_acceptance_fixture.py -v
```

Actual `SERVICE` queries against two independently running source endpoints are now demonstrated in the [federation report](../../federation/REPORT.md); inventory overlap alone is not federation evidence.
