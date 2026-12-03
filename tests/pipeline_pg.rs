use std::path::Path;
use std::process::Command;

use postgres::config::Host;
use postgres::{Client, Config, NoTls};
use serde_json::json;

const SCHEMA: &str = include_str!("../postgres/schema.sql");

/// The test truncates tables, so it only runs against a database whose name contains "test".
fn test_db() -> Option<(Config, Client)> {
    let url = std::env::var("HONEY_TEST_PG").ok()?;
    let cfg: Config = url.parse().unwrap();
    let db = cfg.get_dbname().unwrap_or_default();
    assert!(
        db.contains("test"),
        "refusing to truncate tables in database {db:?}"
    );
    let client = cfg.connect(NoTls).unwrap();
    Some((cfg, client))
}

fn pg_env(cfg: &Config) -> Vec<(&'static str, String)> {
    let Host::Tcp(host) = &cfg.get_hosts()[0] else {
        panic!("HONEY_TEST_PG needs a TCP host")
    };
    let password = cfg
        .get_password()
        .map(|p| String::from_utf8_lossy(p).into_owned());
    vec![
        ("POSTGRES_HOST", host.clone()),
        (
            "POSTGRES_PORT",
            cfg.get_ports().first().copied().unwrap_or(5432).to_string(),
        ),
        ("POSTGRES_DB", cfg.get_dbname().unwrap().to_string()),
        ("POSTGRES_USER", cfg.get_user().unwrap().to_string()),
        ("POSTGRES_PASSWORD", password.unwrap_or_default()),
    ]
}

fn run_import(cfg: &Config, cwd: &Path, log: &Path) {
    let out = Command::new(env!("CARGO_BIN_EXE_honey-import"))
        .current_dir(cwd)
        .envs(pg_env(cfg))
        .arg(log)
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "honey-import: {}",
        String::from_utf8_lossy(&out.stderr)
    );
}

fn cowrie_log() -> String {
    let t = |min: i64| format!("2024-01-02T03:{:02}:00Z", 30 - min);
    let (s1, s2) = ("a".repeat(32), "b".repeat(32));
    let events = [
        json!({"eventid": "cowrie.session.connect", "session": s1, "src_ip": "198.51.100.1", "timestamp": t(30), "protocol": "ssh"}),
        json!({"eventid": "cowrie.client.version", "session": s1, "version": "SSH-2.0-Go", "timestamp": t(30)}),
        json!({"eventid": "cowrie.client.size", "session": s1, "width": 4_294_967_295_u64, "height": 24, "timestamp": t(30)}),
        json!({"eventid": "cowrie.login.failed", "session": s1, "username": "root", "password": "123456", "timestamp": t(29)}),
        json!({"eventid": "cowrie.login.success", "session": s1, "username": "root", "password": "Zebra2024!", "timestamp": t(29)}),
        json!({"eventid": "cowrie.command.input", "session": s1, "input": "uname -a", "timestamp": t(28)}),
        json!({"eventid": "cowrie.session.file_download", "session": s1, "url": "http://x/b.sh", "outfile": "f", "shasum": "ab", "timestamp": t(28)}),
        json!({"eventid": "cowrie.session.file_download", "session": s1, "destfile": "/tmp/x", "outfile": "g", "shasum": "cd", "timestamp": t(28)}),
        json!({"eventid": "cowrie.session.closed", "session": s1, "timestamp": t(27)}),
        json!({"eventid": "cowrie.session.connect", "session": s2, "src_ip": "198.51.100.2", "timestamp": t(20), "protocol": "telnet"}),
        json!({"eventid": "cowrie.login.failed", "session": s2, "username": "admin", "password": "123456", "timestamp": t(19)}),
    ];
    events.iter().map(|e| e.to_string() + "\n").collect()
}

fn count(db: &mut Client, sql: &str) -> i64 {
    db.query_one(sql, &[]).unwrap().get(0)
}

fn reset(db: &mut Client) {
    db.batch_execute(SCHEMA).unwrap();
    db.batch_execute(
        "TRUNCATE auth, input, ttylog, downloads, keyfingerprints, sessions, clients,
                  ip_geo_cache, campaign_events RESTART IDENTITY CASCADE",
    )
    .unwrap();
}

fn check_import(cfg: &Config, db: &mut Client, cwd: &Path, log: &Path) {
    run_import(cfg, cwd, log);
    assert_eq!(
        count(
            db,
            "SELECT count(*) FROM sessions WHERE protocol = 'telnet'"
        ),
        1
    );
    assert_eq!(
        count(
            db,
            "SELECT count(*) FROM sessions WHERE termsize = '4294967'"
        ),
        1
    );

    run_import(cfg, cwd, log);
    assert_eq!(count(db, "SELECT count(*) FROM sessions"), 2);
    assert_eq!(count(db, "SELECT count(*) FROM clients"), 1);
    assert_eq!(count(db, "SELECT count(*) FROM auth"), 6);
}

#[test]
fn cowrie_import_end_to_end() {
    let Some((cfg, mut db)) = test_db() else {
        eprintln!(
            "Skipping PostgreSQL integration: set HONEY_TEST_PG to an isolated test database."
        );
        return;
    };
    reset(&mut db);

    let tmp = tempfile::tempdir().unwrap();
    let log = tmp.path().join("cowrie.json");
    std::fs::write(&log, cowrie_log()).unwrap();
    check_import(&cfg, &mut db, tmp.path(), &log);

    assert_eq!(
        count(&mut db, "SELECT count(*) FROM auth WHERE success IS TRUE"),
        2
    );
    assert_eq!(
        count(&mut db, "SELECT count(*) FROM auth WHERE success IS FALSE"),
        4
    );
    assert_eq!(
        count(
            &mut db,
            "SELECT count(*) FROM input WHERE input = 'uname -a'"
        ),
        2
    );
    assert_eq!(
        count(
            &mut db,
            "SELECT count(*) FROM downloads WHERE url = 'http://x/b.sh'"
        ),
        2
    );
    assert_eq!(
        count(
            &mut db,
            "SELECT count(*) FROM downloads WHERE source = 'redir /tmp/x'"
        ),
        2
    );
}
