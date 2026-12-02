# Mapping coverage and interpretation

[mapping.ttl](mapping.ttl) is the authoritative, manually maintained R2RML template. It contains 38 TriplesMaps and 11 SQL logical tables publishing eight of the ten existing source tables. Identity/publication markers are substituted at startup; semantic assertions remain manually authored in mapping.ttl and facts.ttl.

The implementation uses existing ontology terms. The producers, capture schema and ontology vocabulary are unchanged; the provisional facet publication policy is documented separately. The renderer computes the additional installation-level UUIDs without generating RDF rules. The administrative reader script grants SELECT explicitly on the eight mapped tables and revokes the former sensors/campaign_events grants.

## Table coverage

| Table | Representation | Limits |
|---|---|---|
| auth | AuthenticationObservation, credentials, time, and named authentication outcome. | Original mapping and identities retained. |
| sessions | Existing session/state report; additional network and client-state reports. | Current accumulated state, not attribute-change history. Stored protocol labels include legacy/default values. |
| sensors | Excluded SQL catalog. Curated deployment facts describe the known software instead. | The sensor label does not establish software or deployment identity. |
| clients | SourceRecord and ClientAttributeObservation carrying clientBanner. | Shared banner catalog, not a separately timed event for each session. |
| input | SourceRecord and conservative EventObservation; known submissions use CommandSubmissionObservation and commandText. | No interpreted execution outcome. Ambiguous input text is not forced into commandText. |
| ttylog | TerminalRecordingObservation, TerminalRecording/CapturedFile, and a file-path facet. | No stored timestamp, duration, size, digest, completeness, or availability guarantee. |
| downloads | File-context report with independently justified FileCaptureObservation/FileTransferObservation types; file, URL, source, and valid digest descriptors. | No invented transfer outcome, content origin, malware classification, or availability guarantee. |
| keyfingerprints | ClientAttributeObservation, presentedUsername, and ProtocolFingerprint. | No acceptance, ownership, full key, event timestamp, or fingerprint digest algorithm. |
| ip_geo_cache | Independent CountryEnrichmentResult/ASNEnrichmentResult, IP subject, and reported AS descriptor. | Cache time is not lookup time; original source, provider, edition, and field-level history are absent. |
| campaign_events | Excluded from semantic publication and reader access. | Deferred until the analytical vocabulary is stabilized. |

## Curated infrastructure facts

facts.ttl is the versioned metadata template. infra:hasSoftware links the deployment to UCO observable:Software resources for Cowrie, PostgreSQL and Ontop; core:hasFacet links each component to its SoftwareFacet with observable:version. The known base versions are 3.1.2, 17 (major series only) and 5.5.0. These facts describe configured components and must follow manifest updates.

infra:presentsEnvironment identifies an infra:PresentedEnvironment named db-prod-02, taken from the capture configuration. This describes the advertised persona, independently of the real host or installed OpenSSH. No service/port assertion is invented.

The four infrastructure UUID markers derive from the deployment UUID and explicit canonical names in identity.py. They do not depend on the SQL source lifecycle, need no new .env values, and do not reuse old sensor-record identities. Software resources use /software/{uuid}; the environment uses /environments/{uuid}. Software facets are inline blank nodes without UUID markers.

## Shared mapping and identity rules

The mapping reuses these imported vocabulary prefixes:

```turtle
@prefix core: <https://ontology.unifiedcyberontology.org/uco/core/> .
@prefix observable: <https://ontology.unifiedcyberontology.org/uco/observable/> .
@prefix types: <https://ontology.unifiedcyberontology.org/uco/types/> .
@prefix enrich: <https://example.org/honeypot/enrichment/> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
```

Each query exports `record_uuid`, `local_id`, and `locator`. Publish a SourceRecord with the existing dataset constant, localIdentifier, and recordLocator. Reuse the existing session SourceRecord maps rather than changing those identities.

Observation maps use `observation_uuid`, constant `evidence:observedAtDeployment deployment:`, and `evidence:supportedByRecord` to the record. Where exported, `session_uuid` supplies `evidence:inSession`; `observed_at` supplies `evidence:observedAtTime` (`xsd:dateTime`). Do not manufacture timestamps for queries without that column.

Resource template suffixes used by the mapping:

| Resource column | Template suffix |
|---|---|
| record_uuid, client_record_uuid | /records/{column} |
| observation_uuid | /observations/{observation_uuid} |
| session_uuid | /sessions/{session_uuid} |
| connection_uuid, address_uuid, fingerprint_uuid, url_uuid, autonomous_system_uuid | /objects/{column} |
| artifact_uuid | /artifacts/{artifact_uuid} |
| hash_uuid | /hashes/{hash_uuid} |
| country_result_uuid, asn_result_uuid | /results/{column} |

Each suffix is prefixed with `https://__PUBLIC_HOST__/data/deployments/__DEPLOYMENT_UUID__`; `{column}` denotes the actual UUID column placeholder. A NULL UUID suppresses the corresponding R2RML term; do not concatenate NULL UUIDs into partial IRIs.

Named resources reuse the existing UUIDv8 algorithm and namespace marker. Exact canonical inputs are explicit `*_name` columns, with `*_hash` and `*_uuid` inspection columns. Use final UUIDs for IRIs. Existing record/session names are preserved; additional reports have separate versioned rules. Startup uses the same markers and identity.py renderer.

Internal facets use `rr:column "column" ; rr:termType rr:BlankNode`, where `column` is the appropriate canonical `*_facet_name`. Each value starts with `__SOURCE_NAMESPACE_UUID__:` followed by the documented facet rule and key. Their subject/object column maps match, including address facets described by both sessions and the GeoIP cache. NULL canonical names suppress both links and descriptors. They require no facet hash/UUID calculations. Column-valued blank nodes avoid the template-hashing dependency on pgcrypto observed in Ontop 5.5.0 for mixed facet queries. Turtle facts use inline blank nodes for SoftwareFacet.

The former /facets/{uuid} instance IRIs are no longer emitted. Retrieve characteristics through the unchanged parent IRI and complete property path in one source request or SERVICE block; blank-node labels are not stable references between responses. Do not share a facet across distinct parents merely because values match: UCO core:hasFacet is inverse-functional. Facet classes/properties remain unchanged. Independently referenced facets may use IRIs, but none currently require them. This provisional profile differs from the original UCO 1.5.0 validation shapes' IRI requirement; no SHACL is implemented or executed.

Address descriptions share identity only for the exact stored address string within this source namespace; this does not merge actors or connections. No IP normalization is applied. Connections are session-scoped. AS descriptors are scoped to the cache row and AS number; the composite encoding length-prefixes the UTF-8 IP key. Capture/recording identities remain separate even when paths or digests match.

## Logical-table contracts

### map:extensionClientsSQL

Publish the SourceRecord and a ClientAttributeObservation. Map `client_banner` to `evidence:clientBanner` (`xsd:string`). This catalog report has no per-session observation time or session link.

`row_created_at` can characterize the SourceRecord with UCO `core:objectCreatedTime` (`xsd:dateTime`): it is the source catalog-record creation time. It is neither the banner's observation time in each session nor semantic serialization time. Session context comes from extensionSessionClientSQL.

### map:extensionSessionNetworkSQL

Publish a new SessionObservation with `evidence:describes` and `evidence:inSession` pointing to the existing session. Map `protocol_name` to `evidence:protocolName` as the exact stored source label, including documented legacy/default labels; it does not independently verify negotiation.

Link `connection_uuid` using `evidence:networkConnection` from the report and `inter:sessionConnection` from the session. Type the connection as observable:NetworkConnection and attach its `connection_facet_name` blank node through core:hasFacet. Type that facet as NetworkConnectionFacet; its observable:src points to `address_uuid`.

Use `address_class` as the address's type IRI, link `address_facet_name` blank node through core:hasFacet, use `address_facet_class` as the facet's type IRI, and map `address_value` to observable:addressValue (`xsd:string`). Invalid IP/CIDR strings produce no address or connection resources. No destination, ports, or captured network timestamps are invented.

Dynamic classes use `rr:predicate rdf:type` and an object map with `rr:column` plus `rr:termType rr:IRI`; `rr:class` itself takes a fixed IRI.

### map:extensionSessionClientSQL

Publish a ClientAttributeObservation with session/deployment links and supporting records `record_uuid` (session) and available `client_record_uuid` (catalog). Its identity explicitly represents current client state for that session, including the selected catalog record.

| Column | Property | Datatype |
|---|---|---|
| client_banner | evidence:clientBanner | xsd:string |
| terminal_columns | evidence:terminalColumns | xsd:nonNegativeInteger |
| terminal_rows | evidence:terminalRows | xsd:nonNegativeInteger |

No timestamp is reconstructed from session start or catalog insertion. Both producers truncate terminal size to seven characters. Only valid dimensions shorter than seven characters are decoded; seven-character values could have been truncated. `terminal_size_raw` remains an inspection column, not a new ontology property.

### map:extensionKeyFingerprintsSQL

Publish a ClientAttributeObservation; map `presented_username` to evidence:presentedUsername. Link `fingerprint_uuid` via evidence:hasFingerprint, type it as inter:ProtocolFingerprint, and map `fingerprint_kind`/`fingerprint_value` to inter:fingerprintKind/inter:fingerprintValue (`xsd:string`).

The kind `ssh-public-key` follows the inspected producer's fingerprint event. Do not infer a digest algorithm, missing key material, ownership, or authentication acceptance. Empty/missing values create no fingerprint resource.

### map:extensionTerminalRecordingsSQL

Publish a TerminalRecordingObservation. Link `artifact_uuid` through evidence:describesObject and evidence:hasSupportingArtifact. Type the reported artifact as both evidence:TerminalRecording and evidence:CapturedFile. Attach `file_facet_name` blank node through core:hasFacet, type it as observable:FileFacet, and map `file_path` to observable:filePath (`xsd:string`).

Missing/empty paths create no artifacts. Paths describe source-reported storage, not continued availability, public access, or complete session coverage.

### map:extensionDownloadsSQL

Publish an EventObservation with the shared time/session/record/deployment fields. Independently add `capture_class` and `transfer_class` as rdf:type IRIs when present.

| Column | Observation property | Value |
|---|---|---|
| reported_capture_source | evidence:reportedCaptureSource | xsd:string |
| capture_method | evidence:captureMethod | xsd:string |
| target_path | evidence:targetPath | xsd:string |
| artifact_uuid | evidence:describesObject; evidence:hasSupportingArtifact | CapturedFile |
| url_uuid | evidence:requestedURL | observable:URL |

Artifact: attach `file_facet_name` blank node as a FileFacet and map `file_path` to observable:filePath. For a valid digest, also attach `content_facet_name` blank node as ContentDataFacet, link observable:hash to `hash_uuid`, type that resource as types:Hash, and map `hash_method` to types:hashMethod (`xsd:string`) and `hash_value` to types:hashValue (`xsd:hexBinary`).

URL: attach `url_facet_name` blank node as URLFacet and map `url_value` to observable:fullValue (`xsd:string`). All facet links use core:hasFacet. Keep the URL separate from the captured file.

SHA256 follows the inspected Cowrie 3.1.2 producer, which computes hashlib.sha256 for captured contents; length alone would not establish the algorithm. Invalid digests or digests without a reported stored file create no typed hash resources. `raw_shasum` is for inspection.

The documented source prefixes justify redirection/stdin/scp/sftp mechanisms and explicit redirection/SCP target paths. Do not infer a target path from a generic SFTP filename or an execution/transfer outcome from NULL fields.

### map:extensionGeoCacheSQL

Publish the cache SourceRecord and available address/facet using the network-query address recipe. Publish independent result resources:

| Result | Type | Properties |
|---|---|---|
| country_result_uuid | enrich:CountryEnrichmentResult | country_code -> enrich:countryCode; country_name -> enrich:countryName |
| asn_result_uuid | enrich:ASNEnrichmentResult | asn_organization_name -> enrich:asnOrganizationName; autonomous_system_uuid -> enrich:autonomousSystem |

Both results link to the available address with enrich:enrichesObject. Map `cache_recorded_at` to enrich:cacheRecordedAtTime (`xsd:dateTime`). Use prov:wasDerivedFrom to the cache record: this SQL-to-RDF description is derived directly from that row, without identifying an external lookup activity, original reference source, or responsible agent.

Type the AS descriptor as observable:AutonomousSystem, attach its AutonomousSystemFacet through core:hasFacet, and map `asn_number` to observable:number (`xsd:integer`). Missing/negative numbers create no AS descriptor; organization-only ASN reports remain possible. Country/organization values use xsd:string.

Do not apply evidence:supportedByRecord or observedAtDeployment to derived results: their domains infer Observation typing. Do not substitute the cache for enrich:lookupSource, use cache time as lookedUpAtTime, or infer supporting capture observations from matching addresses alone.

### map:extensionInputSQL

This is the accepted conservative contract for the current producers:

| Stored success | Report type | Text/outcome treatment |
|---|---|---|
| true | evidence:CommandSubmissionObservation | Map command_text to evidence:commandText. No execution outcome. |
| false or NULL | evidence:EventObservation | No command classification or outcome inferred. |

Publish every row's source record, time, realm, deployment and available session. Map `reported_realm` to evidence:reportedRealm (`xsd:string`) and `observation_class` to rdf:type as an IRI.

The true branch is justified for the inspected producers: the live adapter assigns true to command submission, and the importer only imports command-input events into this table. Reassess the rule if those producers change.

`raw_success` and `raw_input` are inspection columns, not mapped properties. For false/NULL rows, the current vocabulary has no agreed generic input-text property; using commandText would infer CommandObservation typing. Source locators retain access to the SQL rows, without publishing their raw contents as RDF. No producer, default, or table is changed.

## Updating an existing installation

Run from honey after installing the updated files. Keep the existing deployment/source UUIDs and configured reader password:

Verify that TARGET_HOST matches the publication base already used by the resource IRIs. A domain change alters those IRIs even when every UUID remains the same; handle it as an explicit publication migration before using the update commands.

```bash
docker compose --profile semantic-admin run --rm --no-deps semantic-db-init
docker compose run --rm --build --no-deps semantic-render
docker compose up -d --no-deps --force-recreate --wait ontop
```

These update commands assume PostgreSQL is already healthy and avoid recreating dependency services. The administrative command applies the explicit SELECT grants. Rendering replaces identity markers in the static template; recreating Ontop loads the complete mapping. No capture schema migration or producer change is needed. New installations use the normal setup sequence.

## Remaining gaps

- input false/NULL: reliable original event classification, interpreted outcome, and a generic input-text property.
- sessions: raw/truncated/malformed terminal size, overwritten attribute history, and independent provenance for historical protocol defaults.
- clients: per-session banner time, full untruncated banner and historical values.
- sensors: the SQL catalog and sessions.sensor foreign-key trace are intentionally excluded. Software facts are curated from deployment configuration, not inferred from sensor labels.
- downloads: malformed/raw digest representation, reliable original failure labels for heterogeneous history, and omitted capture metadata.
- ip_geo_cache: original source/provider/version, field-level lookup times, cache history, historical validity, and invalid IP/ASN domain values.
- campaign_events: the complete table is intentionally excluded until its analytical interpretation is stabilized.
- All tables: discarded original JSON event IDs/messages/fields cannot be reconstructed from SQL.

## Validation

The isolated endpoint fixture loads the production capture schema and synthetic rows for all ten tables. Its tests cover the actual Ontop endpoint, superclass inference, current-state identity, SQL UUID construction, typed hashes, network/GeoIP joins, conservative input, source-record traceability, curated installation metadata, exclusion of sensor/campaign SQL data and reader privileges. An unrelated fixture table verifies that grants do not extend to every table.

Run the isolated tests using [README.md](README.md#isolated-tests). These checks do not establish production-scale performance, historical provenance recovery or artifact availability.
