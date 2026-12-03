use honey::cowrie::Batch;
use proptest::prelude::*;
use serde_json::{Value, json};

const EVENTS: [&str; 10] = [
    "cowrie.session.connect",
    "cowrie.session.closed",
    "cowrie.client.version",
    "cowrie.client.size",
    "cowrie.login.success",
    "cowrie.login.failed",
    "cowrie.command.input",
    "cowrie.log.closed",
    "cowrie.session.file_download",
    "cowrie.client.fingerprint",
];

fn scalar() -> impl Strategy<Value = Value> {
    prop_oneof![
        Just(Value::Null),
        any::<bool>().prop_map(Value::from),
        any::<i64>().prop_map(Value::from),
        "\\PC{0,12}".prop_map(Value::from),
        "[a\u{0}]{0,4}".prop_map(Value::from),
    ]
}

fn event() -> impl Strategy<Value = Value> {
    let keys = [
        "src_ip",
        "timestamp",
        "sensor",
        "protocol",
        "version",
        "width",
        "height",
        "username",
        "password",
        "input",
        "realm",
        "success",
        "ttylog",
        "filename",
        "url",
        "outfile",
        "shasum",
        "fingerprint",
    ];
    (
        prop::sample::select(EVENTS.to_vec()),
        prop::collection::vec((prop::sample::select(keys.to_vec()), scalar()), 0..8),
        prop::sample::select(vec!["s1", "s2", ""]),
    )
        .prop_map(|(eid, fields, sid)| {
            let mut ev = json!({"eventid": eid, "session": sid});
            for (k, v) in fields {
                ev[k] = v;
            }
            ev
        })
}

proptest! {
    #[test]
    fn cowrie_collect_never_panics_and_strips_nul(events in prop::collection::vec(event(), 0..30)) {
        let n = events.len();
        let b = Batch::collect(events);
        prop_assert!(b.sessions.len() <= 2);
        prop_assert!(b.auth.len() + b.input.len() + b.downloads.len() <= n);
        for a in &b.auth {
            prop_assert!(!a.username.as_deref().unwrap_or("").contains('\0'));
            prop_assert!(!a.password.as_deref().unwrap_or("").contains('\0'));
        }
        for s in &b.sessions {
            prop_assert!(s.termsize.chars().count() <= 7, "termsize column is VARCHAR(7): {}", s.termsize);
        }
    }
}
