use std::collections::VecDeque;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use axum::Router;
use axum::body::{Body, Bytes, to_bytes};
use axum::extract::State;
use axum::http::{HeaderMap, Method, Request, StatusCode, header};
use axum::response::{IntoResponse, Response};
use axum::routing::post;
use honey::live::Live;
use honey::semantic::{Config, router};
use serde_json::json;
use tower::ServiceExt;

const DEPLOYMENT: &str = "5dc6ee46-12a8-421c-b901-1ae2d69aca1f";
const ID: &str = "75cacf34-febe-8c77-8c20-79f003c3add8";
const BASE: &str = "/data/deployments/5dc6ee46-12a8-421c-b901-1ae2d69aca1f";
const ASK: &str = "application/sparql-results+json";
const TURTLE: &str = "@prefix core: <https://ontology.unifiedcyberontology.org/uco/core/> .\n<https://honey.test/resource> core:hasFacet [ core:name \"descriptor\" ] .\n";

struct Reply {
    status: StatusCode,
    mime: &'static str,
    body: String,
    delay: Duration,
}

impl Reply {
    fn new(status: u16, mime: &'static str, body: &str) -> Self {
        Self {
            status: StatusCode::from_u16(status).unwrap(),
            mime,
            body: body.into(),
            delay: Duration::ZERO,
        }
    }
}

fn present() -> Reply {
    Reply::new(200, ASK, r#"{"boolean":true}"#)
}

#[derive(Clone)]
struct Mock {
    replies: Arc<Mutex<VecDeque<Reply>>>,
    requests: Arc<Mutex<Vec<(HeaderMap, String)>>>,
}

struct Backend {
    url: String,
    state: Mock,
    task: tokio::task::JoinHandle<()>,
}

impl Drop for Backend {
    fn drop(&mut self) {
        self.task.abort();
    }
}

async fn answer(State(state): State<Mock>, headers: HeaderMap, body: Bytes) -> Response {
    state
        .requests
        .lock()
        .unwrap()
        .push((headers, String::from_utf8(body.to_vec()).unwrap()));
    let reply = state
        .replies
        .lock()
        .unwrap()
        .pop_front()
        .expect("expected query");
    tokio::time::sleep(reply.delay).await;
    (
        reply.status,
        [(header::CONTENT_TYPE, reply.mime)],
        reply.body,
    )
        .into_response()
}

async fn backend(replies: Vec<Reply>) -> Backend {
    let state = Mock {
        replies: Arc::new(Mutex::new(replies.into())),
        requests: Arc::new(Mutex::new(Vec::new())),
    };
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/sparql", listener.local_addr().unwrap());
    let app = Router::new()
        .route("/sparql", post(answer))
        .with_state(state.clone());
    let task = tokio::spawn(async move { axum::serve(listener, app).await.unwrap() });
    Backend { url, state, task }
}

fn app(backend: &Backend) -> Router {
    router(Config::new("honey.test", DEPLOYMENT, &backend.url).unwrap())
}

async fn send(
    app: Router,
    method: Method,
    path: &str,
    accept: &[&str],
) -> (StatusCode, HeaderMap, Vec<u8>) {
    let mut request = Request::builder()
        .method(method)
        .uri(path)
        .header(header::HOST, "untrusted.test");
    for value in accept {
        request = request.header(header::ACCEPT, *value);
    }
    let response = app
        .oneshot(request.body(Body::empty()).unwrap())
        .await
        .unwrap();
    let (parts, body) = response.into_parts();
    (
        parts.status,
        parts.headers,
        to_bytes(body, usize::MAX).await.unwrap().to_vec(),
    )
}

#[test]
fn configuration_rejects_invalid_identity_and_backend_settings() {
    for host in [
        "",
        "honey.test/path",
        "user@honey.test",
        "honey.test?query=x",
        "honey.test#fragment",
        "honey.test:99999",
    ] {
        assert!(
            Config::new(host, DEPLOYMENT, "http://127.0.0.1:8380/sparql").is_err(),
            "{host}"
        );
    }
    for id in ["not-a-uuid", "5DC6EE46-12A8-421C-B901-1AE2D69ACA1F"] {
        assert!(Config::new("honey.test", id, "http://127.0.0.1:8380/sparql").is_err());
    }
    for endpoint in [
        "file:///tmp/data",
        "http://user:secret@localhost/sparql",
        "http://localhost/sparql?query=ASK",
        "http://localhost/sparql#x",
    ] {
        assert!(Config::new("honey.test", DEPLOYMENT, endpoint).is_err());
    }
    assert!(
        Config::new(
            "honey.test:8443",
            DEPLOYMENT,
            "http://127.0.0.1:8380/sparql"
        )
        .is_ok()
    );
}

#[tokio::test]
async fn all_published_kinds_and_deployment_redirect_to_canonical_descriptions() {
    let backend = backend((0..11).map(|_| present()).collect()).await;
    let mut paths = vec![BASE.to_string()];
    for kind in [
        "datasets",
        "records",
        "observations",
        "sessions",
        "objects",
        "artifacts",
        "hashes",
        "results",
        "software",
        "environments",
    ] {
        paths.push(format!("{BASE}/{kind}/{ID}"));
    }
    for path in paths {
        let (status, headers, body) = send(app(&backend), Method::GET, &path, &[]).await;
        assert_eq!(status, StatusCode::SEE_OTHER, "{path}");
        assert_eq!(
            headers[header::LOCATION],
            format!("https://honey.test{path}/description")
        );
        assert_eq!(headers[header::CACHE_CONTROL], "no-store");
        assert!(body.is_empty());
    }
    let requests = backend.state.requests.lock().unwrap();
    assert_eq!(requests.len(), 11);
    for (headers, query) in requests.iter() {
        assert_eq!(headers[header::CONTENT_TYPE], "application/sparql-query");
        assert_eq!(headers[header::ACCEPT], ASK);
        assert!(query.starts_with("ASK { <https://honey.test/data/deployments/"));
        assert!(!query.contains("untrusted.test"));
    }
}

#[tokio::test]
async fn unknown_resources_are_404_on_both_routes() {
    let backend = backend(vec![
        Reply::new(200, ASK, r#"{"boolean":false}"#),
        Reply::new(200, ASK, r#"{"boolean":false}"#),
    ])
    .await;
    for suffix in ["", "/description"] {
        let (status, headers, body) = send(
            app(&backend),
            Method::GET,
            &format!("{BASE}/objects/{ID}{suffix}"),
            &[],
        )
        .await;
        assert_eq!(status, StatusCode::NOT_FOUND);
        assert!(!headers.contains_key(header::LOCATION));
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&body).unwrap(),
            json!({"error":"not found"})
        );
    }
}

#[tokio::test]
async fn invalid_paths_are_404_without_querying_ontop() {
    let backend = backend(vec![]).await;
    for path in [
        "/data".into(),
        "/data/".into(),
        "/data/unknown".into(),
        format!("{BASE}/facets/{ID}"),
        format!("{BASE}/campaigns/{ID}/description"),
        format!("{BASE}/objects/invalid"),
        format!("{BASE}/objects/{}/description", ID.to_uppercase()),
        format!("{BASE}/objects/%3E%20%7D%20UNION"),
        format!("{BASE}/objects/{ID}/description/extra"),
        format!("/data/deployments/{ID}"),
    ] {
        let (status, _, _) = send(app(&backend), Method::GET, &path, &[]).await;
        assert_eq!(status, StatusCode::NOT_FOUND, "{path}");
    }
    assert!(backend.state.requests.lock().unwrap().is_empty());
}

#[tokio::test]
async fn descriptions_keep_the_rdf_body_and_query_facets_in_the_same_request() {
    let backend = backend(vec![
        present(),
        Reply::new(200, "text/turtle;charset=UTF-8", TURTLE),
    ])
    .await;
    let path = format!("{BASE}/artifacts/{ID}/description?query=ignored");
    let (status, headers, body) = send(app(&backend), Method::GET, &path, &[]).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(headers[header::CONTENT_TYPE], "text/turtle");
    assert_eq!(headers[header::VARY], "Accept");
    assert_eq!(headers[header::CACHE_CONTROL], "no-store");
    assert_eq!(body, TURTLE.as_bytes());
    let requests = backend.state.requests.lock().unwrap();
    assert_eq!(requests.len(), 2);
    assert!(requests[1].1.contains("CONSTRUCT"));
    assert!(requests[1].1.contains("core:hasFacet ?facet"));
    assert!(requests[1].1.contains("isBlank(?facet)"));
    assert!(!requests[1].1.contains("ignored"));
}

#[tokio::test]
async fn negotiation_honors_quality_specificity_wildcards_and_multiple_headers() {
    let cases: Vec<(Vec<&str>, &str)> = vec![
        (vec![], "text/turtle"),
        (vec!["*/*"], "text/turtle"),
        (vec!["application/ld+json"], "application/ld+json"),
        (vec!["application/*"], "application/ld+json"),
        (
            vec!["application/ld+json;q=0.2, text/turtle;q=0.8"],
            "text/turtle",
        ),
        (vec!["text/turtle;q=0, */*;q=0.5"], "application/ld+json"),
        (vec!["application/ld+json;q=0, */*"], "text/turtle"),
        (
            vec!["application/ld+json;q=0.9", "text/turtle;q=0.1"],
            "application/ld+json",
        ),
        (
            vec!["TEXT/TURTLE;Q=1.000, application/ld+json;q=0.999"],
            "text/turtle",
        ),
        (
            vec!["text/html,application/xml;q=0.9,*/*;q=0.8"],
            "text/turtle",
        ),
    ];
    for (accept, expected) in cases {
        let backend = backend(vec![present(), Reply::new(200, expected, "[]")]).await;
        let (status, headers, _) = send(
            app(&backend),
            Method::GET,
            &format!("{BASE}/description"),
            &accept,
        )
        .await;
        assert_eq!(status, StatusCode::OK, "{accept:?}");
        assert_eq!(headers[header::CONTENT_TYPE], expected);
        assert_eq!(
            backend.state.requests.lock().unwrap()[1].0[header::ACCEPT],
            expected
        );
    }
}

#[tokio::test]
async fn unsupported_or_excluded_formats_are_406_without_backend_requests() {
    let backend = backend(vec![]).await;
    for accept in [
        "application/json",
        "application/rdf+xml",
        "text/turtle;q=0, application/ld+json;q=0",
        "application/ld+json;q=0, application/*",
        "*/*;q=garbage",
        "text/turtle;q=1.001",
    ] {
        let (status, headers, _) = send(
            app(&backend),
            Method::GET,
            &format!("{BASE}/description"),
            &[accept],
        )
        .await;
        assert_eq!(status, StatusCode::NOT_ACCEPTABLE, "{accept}");
        assert_eq!(headers[header::VARY], "Accept");
    }
    assert!(backend.state.requests.lock().unwrap().is_empty());
}

#[tokio::test]
async fn upstream_failures_are_not_reported_as_missing_resources() {
    for reply in [
        Reply::new(500, "text/plain", "internal backend error"),
        Reply::new(404, "text/plain", "wrong endpoint"),
        Reply::new(302, "text/plain", "redirect"),
        Reply::new(200, ASK, "invalid JSON"),
        Reply::new(200, ASK, r#"{"boolean":"false"}"#),
        Reply::new(200, ASK, "{}"),
        Reply::new(200, "text/html", r#"{"boolean":false}"#),
    ] {
        let backend = backend(vec![reply]).await;
        let (status, _, body) = send(app(&backend), Method::GET, BASE, &[]).await;
        assert_eq!(status, StatusCode::BAD_GATEWAY);
        assert!(
            !String::from_utf8(body)
                .unwrap()
                .contains("internal backend error")
        );
    }
    let backend = backend(vec![
        present(),
        Reply::new(200, "text/html", "wrong RDF format"),
    ])
    .await;
    let (status, _, _) = send(
        app(&backend),
        Method::GET,
        &format!("{BASE}/description"),
        &[],
    )
    .await;
    assert_eq!(status, StatusCode::BAD_GATEWAY);
}

#[tokio::test]
async fn unavailable_backend_is_502_and_timeout_is_504() {
    let listener = tokio::net::TcpListener::bind("127.0.0.1:0").await.unwrap();
    let url = format!("http://{}/sparql", listener.local_addr().unwrap());
    drop(listener);
    let (status, _, _) = send(
        router(Config::new("honey.test", DEPLOYMENT, &url).unwrap()),
        Method::GET,
        BASE,
        &[],
    )
    .await;
    assert_eq!(status, StatusCode::BAD_GATEWAY);
    let mut slow = present();
    slow.delay = Duration::from_secs(11);
    let backend = backend(vec![slow]).await;
    let (status, _, _) = send(app(&backend), Method::GET, BASE, &[]).await;
    assert_eq!(status, StatusCode::GATEWAY_TIMEOUT);
}

#[tokio::test]
async fn head_and_method_handling_follow_get_routes() {
    let backend = backend(vec![
        present(),
        present(),
        Reply::new(200, "text/turtle", TURTLE),
    ])
    .await;
    let (status, headers, body) = send(app(&backend), Method::HEAD, BASE, &[]).await;
    assert_eq!(status, StatusCode::SEE_OTHER);
    assert!(headers.contains_key(header::LOCATION));
    assert!(body.is_empty());
    let (status, headers, body) = send(
        app(&backend),
        Method::HEAD,
        &format!("{BASE}/description"),
        &[],
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(headers[header::CONTENT_TYPE], "text/turtle");
    assert!(body.is_empty());
    let (status, _, _) = send(app(&backend), Method::POST, BASE, &[]).await;
    assert_eq!(status, StatusCode::METHOD_NOT_ALLOWED);
}

#[tokio::test]
async fn semantic_module_preserves_dashboard_routes_and_fallbacks() {
    let backend = backend(vec![Reply::new(200, ASK, r#"{"boolean":false}"#)]).await;
    let dir = tempfile::tempdir().unwrap();
    let dashboard = honey::web::router(
        honey::web::Config {
            stats_dir: dir.path().join("stats"),
            wordlist_dir: dir.path().join("words"),
            recaptcha_site_key: String::new(),
            recaptcha_secret: String::new(),
            recaptcha_min_score: 0.5,
            recaptcha_verify_url: "http://unused.test".into(),
        },
        Live::new(),
    );
    let combined = dashboard.clone().merge(app(&backend));
    for path in [
        "/",
        "/static/css/style.css",
        "/api/stats",
        "/api/nope",
        "/unrelated",
    ] {
        let before = send(dashboard.clone(), Method::GET, path, &[]).await;
        let after = send(combined.clone(), Method::GET, path, &[]).await;
        assert_eq!(before, after, "{path}");
    }
    let (status, _, _) = send(combined, Method::GET, &format!("{BASE}/description"), &[]).await;
    assert_eq!(status, StatusCode::NOT_FOUND);
}
