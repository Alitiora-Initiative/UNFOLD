use std::fs;
use std::net::SocketAddr;
use unfold_rust_gateway::{JwtVerifier, TokenBucketLimiter};
use unfold_rust_gateway::proxy;

fn required(name: &str) -> Result<String, String> {
    std::env::var(name).map_err(|_| format!("required environment variable {name} is missing"))
}

fn main() {
    if let Err(error) = start() {
        eprintln!("UNFOLD Rust gateway failed closed: {error}");
        std::process::exit(1);
    }
}

fn start() -> Result<(), String> {
    let key_path = required("UNFOLD_JWT_PUBLIC_KEY_FILE")?;
    let key = fs::read(&key_path).map_err(|error| format!("cannot read JWT public key file: {error}"))?;
    let issuer = required("UNFOLD_JWT_ISSUER")?;
    let audience = required("UNFOLD_JWT_AUDIENCE")?;
    let listen: SocketAddr = std::env::var("UNFOLD_GATEWAY_LISTEN")
        .unwrap_or_else(|_| "127.0.0.1:8088".into()).parse()
        .map_err(|_| "UNFOLD_GATEWAY_LISTEN must be a socket address")?;
    let upstream: SocketAddr = std::env::var("UNFOLD_API_UPSTREAM")
        .unwrap_or_else(|_| "127.0.0.1:8000".into()).parse()
        .map_err(|_| "UNFOLD_API_UPSTREAM must be a socket address")?;
    let capacity = std::env::var("UNFOLD_GATEWAY_BURST").ok()
        .and_then(|value| value.parse::<u64>().ok()).unwrap_or(120);
    let refill = std::env::var("UNFOLD_GATEWAY_REFILL_PER_SECOND").ok()
        .and_then(|value| value.parse::<u64>().ok()).unwrap_or(30);
    let verifier = JwtVerifier::new(key, issuer, audience)
        .map_err(|error| error.to_string())?;
    let limiter = TokenBucketLimiter::new(capacity, refill, 100_000)?;
    proxy::run(listen, upstream, verifier, limiter)
}
