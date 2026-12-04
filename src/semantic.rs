//! Public resource descriptions backed by the configured SPARQL endpoint.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use axum::Router;
use axum::extract::{Path, State};
use axum::http::{HeaderMap, StatusCode, header};
use axum::middleware::map_response;
use axum::response::{IntoResponse, Response};
use axum::routing::get;
use serde::Deserialize;
use serde_json::json;

const KINDS: [&str; 10] = [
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
];
const FORMATS: [&str; 2] = ["text/turtle", "application/ld+json"];

pub struct Config {
    deployment: String,
    base: String,
    endpoint: reqwest::Url,
    http: reqwest::Client,
}

impl Config {
    pub fn new(host: &str, deployment: &str, endpoint: &str) -> anyhow::Result<Self> {
        let address = reqwest::Url::parse(&format!("https://{host}/"))?;
        anyhow::ensure!(
            !host.is_empty()
                && host
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b".-:".contains(&b))
                && address.host_str().is_some()
                && address.username().is_empty()
                && address.password().is_none()
                && address.path() == "/"
                && address.query().is_none()
                && address.fragment().is_none(),
            "TARGET_HOST must contain only the publication host and optional port"
        );
        anyhow::ensure!(valid_uuid(deployment), "Invalid SEMANTIC_DEPLOYMENT_ID");
        let endpoint = reqwest::Url::parse(endpoint)?;
        anyhow::ensure!(
            matches!(endpoint.scheme(), "http" | "https")
                && endpoint.host_str().is_some()
                && endpoint.username().is_empty()
                && endpoint.password().is_none()
                && endpoint.query().is_none()
                && endpoint.fragment().is_none(),
            "SEMANTIC_SPARQL_URL must be an HTTP(S) endpoint without credentials or query parameters"
        );
        Ok(Self {
            deployment: deployment.into(),
            base: format!("https://{host}/data/deployments/{deployment}"),
            endpoint,
            http: reqwest::Client::builder()
                .timeout(Duration::from_secs(10))
                .redirect(reqwest::redirect::Policy::none())
                .build()?,
        })
    }

    fn resource(&self, params: &HashMap<String, String>) -> Option<String> {
        if params.get("deployment")? != &self.deployment {
            return None;
        }
        match (params.get("kind"), params.get("id")) {
            (None, None) => Some(self.base.clone()),
            (Some(kind), Some(id)) if KINDS.contains(&kind.as_str()) && valid_uuid(id) => {
                Some(format!("{}/{kind}/{id}", self.base))
            }
            _ => None,
        }
    }

    async fn query(&self, query: String, format: &str) -> Result<reqwest::Response, Response> {
        let response = self
            .http
            .post(self.endpoint.clone())
            .header(header::CONTENT_TYPE, "application/sparql-query")
            .header(header::ACCEPT, format)
            .body(query)
            .send()
            .await
            .map_err(|error| upstream_error(&error))?;
        if response.status() != StatusCode::OK {
            eprintln!(
                "SPARQL backend returned {} for a resource description",
                response.status()
            );
            return Err(error(StatusCode::BAD_GATEWAY, "cannot query semantic data"));
        }
        let content_type = response
            .headers()
            .get(header::CONTENT_TYPE)
            .and_then(|h| h.to_str().ok())
            .and_then(|h| h.split(';').next());
        if !content_type.is_some_and(|value| value.eq_ignore_ascii_case(format)) {
            return Err(error(StatusCode::BAD_GATEWAY, "invalid semantic response"));
        }
        Ok(response)
    }

    async fn exists(&self, iri: &str) -> Result<bool, Response> {
        #[derive(Deserialize)]
        struct Answer {
            boolean: bool,
        }
        let response = self
            .query(
                format!("ASK {{ <{iri}> ?p ?o }}"),
                "application/sparql-results+json",
            )
            .await?;
        let answer = response
            .json::<Answer>()
            .await
            .map_err(|error| upstream_error(&error))?;
        Ok(answer.boolean)
    }
}

type Shared = State<Arc<Config>>;

pub fn router(cfg: Config) -> Router {
    let routes = Router::new()
        .route("/deployments/{deployment}", get(resource))
        .route("/deployments/{deployment}/description", get(description))
        .route("/deployments/{deployment}/{kind}/{id}", get(resource))
        .route(
            "/deployments/{deployment}/{kind}/{id}/description",
            get(description),
        )
        .fallback(not_found)
        .layer(map_response(publication_headers))
        .with_state(Arc::new(cfg));
    Router::new().nest("/data", routes).fallback(not_found)
}

fn valid_uuid(value: &str) -> bool {
    value.len() == 36
        && value.bytes().enumerate().all(|(index, byte)| {
            if [8, 13, 18, 23].contains(&index) {
                byte == b'-'
            } else {
                byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)
            }
        })
}

fn error(status: StatusCode, message: &str) -> Response {
    (status, axum::Json(json!({"error": message}))).into_response()
}

async fn not_found() -> Response {
    error(StatusCode::NOT_FOUND, "not found")
}

fn upstream_error(error: &reqwest::Error) -> Response {
    eprintln!("SPARQL resource description failed: {error}");
    if error.is_timeout() {
        self::error(StatusCode::GATEWAY_TIMEOUT, "semantic endpoint timed out")
    } else {
        self::error(StatusCode::BAD_GATEWAY, "cannot query semantic data")
    }
}

async fn publication_headers(mut response: Response) -> Response {
    response
        .headers_mut()
        .insert(header::CACHE_CONTROL, "no-store".parse().unwrap());
    response
        .headers_mut()
        .insert(header::VARY, "Accept".parse().unwrap());
    response
}

async fn resource(State(cfg): Shared, Path(params): Path<HashMap<String, String>>) -> Response {
    let Some(iri) = cfg.resource(&params) else {
        return not_found().await;
    };
    match cfg.exists(&iri).await {
        Ok(true) => (
            StatusCode::SEE_OTHER,
            [(header::LOCATION, format!("{iri}/description"))],
        )
            .into_response(),
        Ok(false) => not_found().await,
        Err(response) => response,
    }
}

async fn description(
    State(cfg): Shared,
    Path(params): Path<HashMap<String, String>>,
    headers: HeaderMap,
) -> Response {
    let Some(iri) = cfg.resource(&params) else {
        return not_found().await;
    };
    let Some(format) = negotiate(&headers) else {
        return error(
            StatusCode::NOT_ACCEPTABLE,
            "supported formats: text/turtle, application/ld+json",
        );
    };
    match cfg.exists(&iri).await {
        Ok(true) => {}
        Ok(false) => return not_found().await,
        Err(response) => return response,
    }

    // Current mappings attach facets directly. Keep the entire blank-node
    // traversal in one query; labels from another response are not references.
    let query = format!(
        "PREFIX core: <https://ontology.unifiedcyberontology.org/uco/core/>\n\
         CONSTRUCT {{ <{iri}> ?p ?o . ?facet ?fp ?fo }}\n\
         WHERE {{ <{iri}> ?p ?o .\n\
           OPTIONAL {{ <{iri}> core:hasFacet ?facet .\n\
             FILTER(isBlank(?facet)) ?facet ?fp ?fo }} }}"
    );
    let response = match cfg.query(query, format).await {
        Ok(response) => response,
        Err(response) => return response,
    };
    match response.bytes().await {
        Ok(body) => ([(header::CONTENT_TYPE, format)], body).into_response(),
        Err(error) => upstream_error(&error),
    }
}

/// Specific media ranges override wildcards, including explicit q=0 exclusions.
fn negotiate(headers: &HeaderMap) -> Option<&'static str> {
    if !headers.contains_key(header::ACCEPT) {
        return Some(FORMATS[0]);
    }
    let mut best = None;
    let mut best_quality = 0;
    for format in FORMATS {
        let mut specificity = None;
        let mut quality = 0;
        for header in headers.get_all(header::ACCEPT) {
            let Ok(header) = header.to_str() else {
                continue;
            };
            for range in header.split(',') {
                let mut parts = range.split(';');
                let media = parts.next().unwrap_or("").trim();
                let matched = if media.eq_ignore_ascii_case(format) {
                    Some(2)
                } else if media
                    .eq_ignore_ascii_case(&format!("{}/*", format.split('/').next().unwrap_or("")))
                {
                    Some(1)
                } else if media == "*/*" {
                    Some(0)
                } else {
                    None
                };
                let Some(matched) = matched else { continue };
                let mut weight = 1000;
                for part in parts {
                    if let Some((key, value)) = part.trim().split_once('=') {
                        if key.trim().eq_ignore_ascii_case("q") {
                            weight = quality_value(value.trim()).unwrap_or(0);
                        }
                    }
                }
                if specificity.is_none_or(|old| matched > old) {
                    specificity = Some(matched);
                    quality = weight;
                } else if specificity == Some(matched) {
                    quality = quality.max(weight);
                }
            }
        }
        if quality > best_quality {
            best = Some(format);
            best_quality = quality;
        }
    }
    best
}

fn quality_value(value: &str) -> Option<u16> {
    let (whole, fraction) = value.split_once('.').unwrap_or((value, ""));
    if fraction.len() > 3 || !fraction.bytes().all(|byte| byte.is_ascii_digit()) {
        return None;
    }
    match whole {
        "0" => format!("{fraction:0<3}").parse().ok(),
        "1" if fraction.bytes().all(|byte| byte == b'0') => Some(1000),
        _ => None,
    }
}
