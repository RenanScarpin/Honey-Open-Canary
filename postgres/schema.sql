CREATE TABLE IF NOT EXISTS sensors (
    id SERIAL PRIMARY KEY,
    ip VARCHAR(45) UNIQUE
);

-- Pre-seed the sensor row so cowrie's SELECT hits it and avoids the broken INSERT path
INSERT INTO sensors (ip) VALUES ('cowrie') ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS clients (
    id SERIAL PRIMARY KEY,
    version VARCHAR(50),
    "timestamp" TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS sessions (
    id CHAR(32) PRIMARY KEY,
    starttime TIMESTAMP WITH TIME ZONE,
    endtime TIMESTAMP WITH TIME ZONE,
    sensor INTEGER REFERENCES sensors(id),
    ip VARCHAR(45),
    termsize VARCHAR(7) DEFAULT '',
    client INTEGER REFERENCES clients(id),
    protocol VARCHAR(8) DEFAULT 'ssh'
);

-- Existing schemas pre-date the protocol column; backfill assumes legacy SSH-only data.
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS protocol VARCHAR(8) DEFAULT 'ssh';

CREATE TABLE IF NOT EXISTS auth (
    id SERIAL PRIMARY KEY,
    session CHAR(32) REFERENCES sessions(id),
    success BOOLEAN DEFAULT FALSE,
    username TEXT,
    password TEXT,
    "timestamp" TIMESTAMP WITH TIME ZONE
);

CREATE TABLE IF NOT EXISTS input (
    id SERIAL PRIMARY KEY,
    session CHAR(32) REFERENCES sessions(id),
    "timestamp" TIMESTAMP WITH TIME ZONE,
    realm VARCHAR(20),
    input TEXT,
    success BOOLEAN DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS ttylog (
    id SERIAL PRIMARY KEY,
    session CHAR(32) REFERENCES sessions(id),
    ttylog VARCHAR(100)
);

CREATE TABLE IF NOT EXISTS downloads (
    id SERIAL PRIMARY KEY,
    session CHAR(32) REFERENCES sessions(id),
    "timestamp" TIMESTAMP WITH TIME ZONE,
    url TEXT,
    outfile TEXT,
    shasum VARCHAR(64),
    source TEXT
);

-- How a file without a URL arrived: "redir <path>", "stdin", "scp <path>" or "sftp <name>".
ALTER TABLE downloads ADD COLUMN IF NOT EXISTS source TEXT;

CREATE TABLE IF NOT EXISTS keyfingerprints (
    id SERIAL PRIMARY KEY,
    session CHAR(32) REFERENCES sessions(id),
    username TEXT,
    fingerprint VARCHAR(100)
);

DROP TABLE IF EXISTS web_form_submissions;
DROP TABLE IF EXISTS web_visits;

CREATE INDEX IF NOT EXISTS sessions_ip_idx       ON sessions (ip);
CREATE INDEX IF NOT EXISTS sessions_protocol_idx ON sessions (protocol);
