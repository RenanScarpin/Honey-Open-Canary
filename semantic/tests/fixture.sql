-- Synthetic test data only. Deliberately exclude unrelated tables and live capture data.
CREATE TABLE sessions (
    id CHAR(32) PRIMARY KEY,
    starttime TIMESTAMPTZ,
    endtime TIMESTAMPTZ
);
CREATE TABLE auth (
    id SERIAL PRIMARY KEY,
    session CHAR(32) REFERENCES sessions(id),
    success BOOLEAN DEFAULT FALSE,
    username TEXT,
    password TEXT,
    "timestamp" TIMESTAMPTZ
);
INSERT INTO sessions VALUES
    ('00000000000000000000000000000001', '2026-01-01T01:00:00+01:00', NULL),
    ('00000000000000000000000000000002', NULL, NULL);
INSERT INTO auth (session, success, username, password, "timestamp") VALUES
    ('00000000000000000000000000000001', false, 'root', 'wrong', '2026-01-01T00:00:01Z'),
    ('00000000000000000000000000000001', true, 'root', 'synthetic-password', '2026-01-01T00:00:02Z'),
    ('00000000000000000000000000000002', NULL, NULL, '', NULL),
    (NULL, false, 'reader', NULL, '2026-01-01T00:00:03Z');
