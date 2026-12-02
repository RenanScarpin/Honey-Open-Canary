-- Synthetic data in the isolated database only; schema.sql is loaded first.
-- The unrelated table verifies that explicit reader grants do not cover all tables.
CREATE TABLE private_fixture (id INTEGER PRIMARY KEY);
INSERT INTO private_fixture VALUES (1);
INSERT INTO sensors (id, ip) VALUES (100, 'fixture-sensor');
INSERT INTO clients (id, version, "timestamp") VALUES
    (1, 'SSH-2.0-fixture', '2000-01-01T00:00:00Z'),
    (2, 'SSH-2.0-second', '2001-01-01T00:00:00Z');
INSERT INTO sessions (id, starttime, endtime, sensor, ip, termsize, client, protocol) VALUES
    ('00000000000000000000000000000001', '2026-01-01T01:00:00+01:00', NULL, 100, '203.0.113.10', '80x24', 1, 'ssh'),
    ('00000000000000000000000000000002', NULL, NULL, 100, '2001:db8::1', '120x400', 2, 'telnet'),
    ('00000000000000000000000000000003', NULL, NULL, 100, 'not-an-ip', '80x24', NULL, 'ssh'),
    ('00000000000000000000000000000004', NULL, NULL, NULL, '192.0.2.1/24', '', NULL, NULL);
INSERT INTO auth (session, success, username, password, "timestamp") VALUES
    ('00000000000000000000000000000001', false, 'root', 'wrong', '2026-01-01T00:00:01Z'),
    ('00000000000000000000000000000001', true, 'root', 'synthetic-password', '2026-01-01T00:00:02Z'),
    ('00000000000000000000000000000002', NULL, NULL, '', NULL),
    (NULL, false, 'reader', NULL, '2026-01-01T00:00:03Z');

INSERT INTO input (id, session, "timestamp", realm, input, success) VALUES
    (1, '00000000000000000000000000000001', '2026-01-01T00:01:00Z', NULL, 'whoami', true),
    (2, '00000000000000000000000000000001', '2026-01-01T00:01:01Z', 'shell', 'ambiguous imported submission', false),
    (3, '00000000000000000000000000000002', '2026-01-01T00:01:02Z', 'stdin', 'generic input', false),
    (4, NULL, NULL, NULL, 'unknown input', NULL),
    (5, '00000000000000000000000000000001', NULL, 'shell', '', true);

INSERT INTO keyfingerprints (id, session, username, fingerprint) VALUES
    (1, '00000000000000000000000000000001', 'root', 'SHA256:reported-fixture'),
    (2, '00000000000000000000000000000002', NULL, ''),
    (3, NULL, 'guest', NULL);
INSERT INTO ttylog (id, session, ttylog) VALUES
    (1, '00000000000000000000000000000001', 'var/lib/cowrie/tty/synthetic-recording'),
    (2, NULL, ''),
    (3, '00000000000000000000000000000002', NULL);

INSERT INTO downloads (id, session, "timestamp", url, outfile, shasum, source) VALUES
    (1, '00000000000000000000000000000001', '2026-01-01T00:02:00Z', 'https://example.test/file', 'capture.bin', repeat('a', 64), NULL),
    (2, '00000000000000000000000000000001', '2026-01-01T00:02:01Z', 'https://example.test/missing', NULL, NULL, NULL),
    (3, '00000000000000000000000000000002', NULL, NULL, 'redir.bin', 'not-a-hash', 'redir /tmp/payload'),
    (4, '00000000000000000000000000000002', NULL, NULL, 'scp.bin', NULL, 'scp /tmp/upload'),
    (5, '00000000000000000000000000000002', NULL, NULL, 'capture.bin', repeat('a', 64), 'sftp uploaded-name'),
    (6, NULL, NULL, NULL, NULL, NULL, NULL);

INSERT INTO ip_geo_cache (ip, country_iso, country_name, asn, asn_org, looked_up_at) VALUES
    ('203.0.113.10', 'BR', 'Brazil', 123, 'Example AS', '2026-01-02T00:00:00Z'),
    ('2001:db8::1', NULL, NULL, NULL, 'Only organization', '2026-01-02T00:00:01Z'),
    ('not-an-ip', 'US', 'United States', -1, NULL, '2026-01-02T00:00:02Z'),
    ('192.0.2.1/24', NULL, NULL, NULL, NULL, '2026-01-02T00:00:03Z');

INSERT INTO campaign_events (id, detected_at, onset_time, z_score, spike_ratio,
    new_asn_count, peak_rate_per_hour, baseline_rate_per_hour, new_asns,
    top_pairs, credential_pattern, active) VALUES
    (1, '2026-01-03T00:00:00Z', '2026-01-02T23:00:00Z', 3.14, 0.333,
        3, 42, 10, '[{"asn":123}]', '[{"username":"fixture"}]', 'novel', true);
