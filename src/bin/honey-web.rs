use anyhow::Context;
use honey::env_or;
use honey::semantic;
use tokio::signal::unix::{SignalKind, signal};

async fn shutdown() {
    let mut term = signal(SignalKind::terminate()).expect("install SIGTERM handler");
    tokio::select! {
        _ = term.recv() => {}
        _ = tokio::signal::ctrl_c() => {}
    }
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let host = std::env::var("TARGET_HOST").context("Set TARGET_HOST to the publication host")?;
    let deployment = std::env::var("SEMANTIC_DEPLOYMENT_ID")
        .context("Set SEMANTIC_DEPLOYMENT_ID to the persistent deployment UUID")?;
    anyhow::ensure!(
        std::env::var_os("SEMANTIC_ONTOP_URL").is_none(),
        "Rename SEMANTIC_ONTOP_URL to SEMANTIC_SPARQL_URL"
    );
    let cfg = semantic::Config::new(
        &host,
        &deployment,
        &env_or("SEMANTIC_SPARQL_URL", "http://127.0.0.1:3030/ds/sparql"),
    )
    .context("Invalid resource-description server configuration")?;
    let bind = env_or("BIND", "127.0.0.1:8373");

    let listener = tokio::net::TcpListener::bind(&bind).await?;
    println!("listening on {}", listener.local_addr()?);
    axum::serve(listener, semantic::router(cfg))
        .with_graceful_shutdown(shutdown())
        .await?;
    Ok(())
}
