use std::process::Command;

const DEPLOYMENT: &str = "5dc6ee46-12a8-421c-b901-1ae2d69aca1f";

fn startup_error(settings: &[(&str, &str)]) -> String {
    let output = Command::new(env!("CARGO_BIN_EXE_honey-web"))
        .env_clear()
        // Invalid binding ensures even a configuration regression exits promptly.
        .env("BIND", "invalid socket address")
        .envs(settings.iter().copied())
        .output()
        .unwrap();
    assert!(!output.status.success());
    String::from_utf8(output.stderr).unwrap()
}

#[test]
fn startup_requires_publication_identity_before_binding() {
    assert!(startup_error(&[]).contains("Set TARGET_HOST"));
    assert!(startup_error(&[("TARGET_HOST", "honey.test")]).contains("Set SEMANTIC_DEPLOYMENT_ID"));
}

#[test]
fn startup_rejects_invalid_publication_settings_before_binding() {
    for (host, deployment, endpoint) in [
        ("", DEPLOYMENT, "http://127.0.0.1:8380/sparql"),
        ("honey.test", "", "http://127.0.0.1:8380/sparql"),
        ("honey.test", "invalid", "http://127.0.0.1:8380/sparql"),
        ("honey.test", DEPLOYMENT, ""),
        ("honey.test", DEPLOYMENT, "file:///tmp/data"),
    ] {
        let error = startup_error(&[
            ("TARGET_HOST", host),
            ("SEMANTIC_DEPLOYMENT_ID", deployment),
            ("SEMANTIC_SPARQL_URL", endpoint),
        ]);
        assert!(
            error.contains("Invalid resource-description server configuration"),
            "{error}"
        );
    }
}

#[test]
fn startup_rejects_the_renamed_backend_setting() {
    let error = startup_error(&[
        ("TARGET_HOST", "honey.test"),
        ("SEMANTIC_DEPLOYMENT_ID", DEPLOYMENT),
        ("SEMANTIC_ONTOP_URL", "http://127.0.0.1:8380/sparql"),
    ]);
    assert!(error.contains("Rename SEMANTIC_ONTOP_URL to SEMANTIC_SPARQL_URL"));
}
