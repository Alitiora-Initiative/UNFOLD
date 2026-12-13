#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::try_from_default_env()
            .unwrap_or_else(|_| "info".into()))
        .init();
    tracing::info!("starting UNFOLD shared core daemon");
    unfold_core::core_service::run_daemon().await?;
    tracing::info!("UNFOLD shared core daemon stopped");
    Ok(())
}
