# Full pipeline acceptance

This opt-in test starts one fresh **root Compose** project containing OpenCanary, Fuseki, Rust and Nginx. It invokes the real mapper/publisher container as an administrative job. It does not start the standalone capture/proof/web projects or repeat the transaction crash suite. Certbot issuance is excluded; the isolated Nginx uses its disposable bootstrap certificate.

The test uses random free loopback ports, a unique project name, a temporary token and a fixture manifest. It supplies the synthetic publication Host header and checks canonical HTTPS IRIs, including the assigned HTTPS port. Root `.env`, persistent deployment bindings, public DNS and existing project volumes are not used. The original honey deployment and ontology repository are not modified.

## Run

Install the existing semantic requirements and pinned host-side SSH test client, prepare imports, and run the offline tests first:

```bash
semantic/.venv/bin/python -m pip install \
  -r semantic/requirements.txt -r opencanary/tests/requirements.txt
semantic/.venv/bin/python semantic/dependencies.py --offline
semantic/.venv/bin/python fuseki/proof/prepare.py
semantic/.venv/bin/python -m unittest discover -s opencanary/tests -p 'test_*.py' -v
HONEY_OPENCANARY_ACCEPTANCE=1 semantic/.venv/bin/python -m unittest discover \
  -s opencanary/acceptance -p test_pipeline.py -v
```

If the dependency cache is absent, acquire it explicitly with `semantic/dependencies.py` before the offline command. The endpoint never downloads ontology imports at startup. Docker Compose/Buildx and socket access are required; builds use the existing Docker cache. With no opt-in environment flag, the acceptance test is skipped.

To retain private evidence, set `HONEY_ACCEPTANCE_ARTIFACTS` to a **new** directory before running. It must not already exist. The test writes a count/status/schema/candidate summary and a private `candidates.tar` containing asserted RDF, reports, manifests, integrity indexes and archived native inputs. These artifacts contain synthetic credentials and controlled capture data; they are not public website assets. Without this setting, disposable artifacts are removed with the test stack. The temporary control token is not included in the archive or summary.

## Checks

1. Make a real local SSH password attempt and observe client-side rejection. Confirm native 4000/4001/4002 records and their fields; the password-attempt record itself still asserts no authentication outcome. Stop capture after this attempt to freeze its native input for repeatable rebuilds.
2. Publish the controlled native capture and the [separate artificial stream](../fixtures/README.md) through the private Fuseki control interface. Query the live presented values and verify record counts.
3. Retry the identical candidate without advancing its revision, then rebuild the same inputs and verify equivalent graphs, stable instance identities and no facet accumulation.
4. Append one artificial event to its own stream, publish a replacement, and check that old IRIs persist while the new record/observation/context appears.
5. Enumerate **all local instance IRIs appearing as subjects or objects** before and after replacement. Every IRI must return a canonical 303 and valid Turtle and JSON-LD descriptions. Compare each complete description, including facet property values, with the effective backend graph by RDF isomorphism.
6. Verify actual ontology superclass entailments for observations, PROV source records and IP addresses, and availability of ontology definitions and outcome individuals. Check that superclass assertions were not added by the mapper. This retains the documented Jena RDFS policy; it does not claim full OWL reasoning.
7. Reject a malformed appended input while preserving the accepted revision, integrity state and effective local graph. Check absent session, outcome and command assertions; invalid/missing resources; unsupported descriptions; removed routes; HTTPS redirects; and rejection of public writes.
8. Archive evidence when requested and remove only the unique fixture project's containers, bridge network and volumes. Verify no fixture volumes remain.

CI now runs this complete root-stack acceptance instead of separately running the narrower Fuseki/Rust/Nginx fixture. Retained Rust tests remain in CI. The narrower fixtures and fault-injection tests remain available for focused diagnostics when their inputs change.

## Verified result

On 2026-12-04, the complete test passed against a fresh root Compose project in 30.6 seconds using cached images. Nine supported synthetic events plus three controlled live SSH events produced 12 initial records and 45 local instance IRIs. Appending one synthetic event produced 13 records, 49 local instance IRIs, 242 asserted triples and 25,244 effective triples. Every initial and final instance IRI passed canonical 303, Turtle and JSON-LD checks, including exact outgoing properties and complete facet values.

The accepted graph and integrity state survived rejection of the malformed append. Required RDFS queries and ontology individuals were available, while session/outcome/command assertions remained absent. The final accepted revision was 2; a graph-equivalent rebuild can be the same candidate and remain idempotent. The isolated containers, network and all four volumes were removed. The machine-readable [verification record](verified-result.json) records the schema fingerprint and candidate ID for this run. Effective triple counts and identifiers describe this particular schema/capture run, not a fixed requirement for every future run.

The 50 offline mapper/fixture/identity/publisher tests also passed, with the standalone live-capture test skipped. Workflow lint and documentation checks passed. Rust code was unchanged; its step-8 verification was not repeated. No separate capture, proof, web or crash integration suite was repeated. Step 10 now demonstrates [actual federation across independently running endpoints](../../federation/REPORT.md).
