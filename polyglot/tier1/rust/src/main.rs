use std::env;
use std::fs;
use std::net::ToSocketAddrs;
use std::time::Duration;
use unfold_polyglot_gateway::epoll_proxy::{EpollProxy, ProxyConfig};
use unfold_polyglot_gateway::{Algorithm, CircuitBreaker, JwtPolicy, JwtVerifier, TokenBucket, VerificationKey};
use zeroize::Zeroizing;

fn required(name: &str) -> Result<String, Box<dyn std::error::Error>> {
    env::var(name).map_err(|_| format!("{name} must be configured").into())
}

fn decode_hex(value: &str) -> Result<[u8; 32], Box<dyn std::error::Error>> {
    if value.len() != 64 { return Err("Ed25519 public key must be 64 hexadecimal characters".into()); }
    let mut output = [0_u8; 32];
    for (index, byte) in output.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&value[index * 2..index * 2 + 2], 16)?;
    }
    Ok(output)
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let algorithm = match required("UNFOLD_JWT_ALGORITHM")?.as_str() {
        "HS256" => Algorithm::Hs256,
        "RS256" => Algorithm::Rs256,
        "EdDSA" => Algorithm::EdDsa,
        _ => return Err("UNFOLD_JWT_ALGORITHM must be HS256, RS256 or EdDSA".into()),
    };
    let key = match algorithm {
        Algorithm::Hs256 => VerificationKey::HmacSha256(Zeroizing::new(
            required("UNFOLD_JWT_HS256_SECRET")?.into_bytes()
        )),
        Algorithm::Rs256 => {
            let path = required("UNFOLD_JWT_PUBLIC_KEY_FILE")?;
            VerificationKey::RsaPublicPem(Zeroizing::new(fs::read(path)?))
        }
        Algorithm::EdDsa => VerificationKey::Ed25519(
            decode_hex(&required("UNFOLD_JWT_ED25519_PUBLIC_KEY_HEX")?)?
        ),
    };
    let policy = JwtPolicy {
        algorithm,
        key,
        issuer: required("UNFOLD_JWT_ISSUER")?,
        audience: required("UNFOLD_JWT_AUDIENCE")?,
        key_id: env::var("UNFOLD_JWT_KID").ok(),
        leeway_seconds: 30,
    };
    let verifier = std::sync::Arc::new(JwtVerifier::new(policy)?);
    let burst = env::var("UNFOLD_GATEWAY_BURST").ok().and_then(|v| v.parse().ok()).unwrap_or(60);
    let refill = env::var("UNFOLD_GATEWAY_REFILL_PER_SECOND").ok().and_then(|v| v.parse().ok()).unwrap_or(1);
    let limit = std::sync::Arc::new(TokenBucket::new(burst, refill, 100_000));
    let breaker = std::sync::Arc::new(CircuitBreaker::new(5, Duration::from_secs(15)));

    let listen = env::var("UNFOLD_GATEWAY_LISTEN").unwrap_or_else(|_| "127.0.0.1:8080".to_owned());
    let upstream = required("UNFOLD_FASTAPI_UPSTREAM")?;
    let upstream_addr = upstream.to_socket_addrs()?.next().ok_or("upstream did not resolve")?;
    let config = ProxyConfig { listen_addr: listen.parse()?, upstream_addr, max_connections: 128 };
    let proxy = EpollProxy::new(config, verifier, limit, breaker)?;
    eprintln!("UNFOLD Rust gateway listening on {} -> {}", proxy.listen_addr(), upstream_addr);
    proxy.run()?;
    Ok(())
}
