use axum::{
    body::{to_bytes, Body},
    extract::{OriginalUri, State},
    http::{header, HeaderMap, Request, Response, StatusCode},
    routing::any,
    Router,
};
use jsonwebtoken::{decode, decode_header, Algorithm, DecodingKey, Validation};
use serde::Deserialize;
use std::{collections::HashSet, env, net::SocketAddr, sync::Arc};
#[path = "../circuit_breaker.rs"]
mod circuit_breaker;
#[path = "../rate_limit.rs"]
mod rate_limit;
use circuit_breaker::CircuitBreaker;
use rate_limit::Limiter;
use tokio::net::TcpListener;
use tracing::{error, info};

const REQUEST_LIMIT: usize = 16 * 1024 * 1024;
const RESPONSE_LIMIT: usize = 64 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(untagged)]
enum AudienceClaim { Single(String), Multiple(Vec<String>) }

#[derive(Deserialize)]
struct Claims { sub: String, iss: String, aud: AudienceClaim, exp: u64, nbf: Option<u64>, role: String }

#[derive(Clone)]
enum Key { Rsa(Arc<DecodingKey>), Hmac(Arc<DecodingKey>) }

struct Verifier { key: Key, issuer: String, audience: String }

impl Verifier {
    fn from_env() -> Result<Self, String> {
        let issuer = required("AUTH_JWT_ISSUER")?;
        let audience = env::var("AUTH_JWT_AUDIENCE").unwrap_or_else(|_| "authenticated".into());
        let rsa = env::var("AUTH_JWT_RSA_PUBLIC_KEY").ok();
        let hmac = env::var("AUTH_JWT_HS256_SECRET").ok();
        let key = match (rsa, hmac) {
            (Some(path), None) => {
                let pem = std::fs::read(path).map_err(|_| "cannot read RSA public key".to_string())?;
                Key::Rsa(Arc::new(DecodingKey::from_rsa_pem(&pem).map_err(|_| "invalid RSA public key PEM".to_string())?))
            }
            (None, Some(secret)) if secret.as_bytes().len() >= 32 => Key::Hmac(Arc::new(DecodingKey::from_secret(secret.as_bytes()))),
            (None, Some(_)) => return Err("HS256 secret must contain at least 32 bytes".into()),
            (None, None) => return Err("configure AUTH_JWT_RSA_PUBLIC_KEY or AUTH_JWT_HS256_SECRET".into()),
            (Some(_), Some(_)) => return Err("configure exactly one JWT verification key".into()),
        };
        Ok(Self { key, issuer, audience })
    }

    fn verify(&self, token: &str) -> Result<Claims, String> {
        if token.len() > 16_384 || token.bytes().any(|b| b.is_ascii_whitespace()) { return Err("invalid bearer token".into()); }
        let alg = decode_header(token).map_err(|_| "malformed JWT header")?.alg;
        let (key, allowed) = match (&self.key, alg) {
            (Key::Rsa(key), Algorithm::RS256) => (key.as_ref(), Algorithm::RS256),
            (Key::Hmac(key), Algorithm::HS256) => (key.as_ref(), Algorithm::HS256),
            _ => return Err("JWT algorithm does not match configured key".into()),
        };
        let mut validation = Validation::new(allowed);
        validation.set_issuer(&[self.issuer.as_str()]);
        validation.set_audience(&[self.audience.as_str()]);
        validation.leeway = 5;
        validation.validate_nbf = true;
        validation.required_spec_claims = HashSet::from(["exp".to_string(), "iss".to_string(), "sub".to_string(), "aud".to_string(), "role".to_string()]);
        let claims = decode::<Claims>(token, key, &validation).map_err(|_| "JWT validation failed")?.claims;
        if claims.sub.is_empty() || claims.sub.len() > 128 || !claims.sub.is_ascii() || claims.sub.bytes().any(|b| b.is_ascii_control() || b.is_ascii_whitespace()) { return Err("invalid subject claim".into()); }
        if claims.role != "authenticated" { return Err("JWT role is not an authenticated user role".into()); }
        Ok(claims)
    }
}

fn required(name: &str) -> Result<String, String> {
    env::var(name).map_err(|_| format!("required environment variable {name} is missing"))
}

#[derive(Clone)]
struct AppState { verifier: Arc<Verifier>, limiter: Arc<Limiter>, breaker: Arc<CircuitBreaker>, client: reqwest::Client, upstream: String }

fn clean_headers(headers: &mut HeaderMap) {
    let connection_tokens = headers.get(header::CONNECTION).and_then(|v| v.to_str().ok()).unwrap_or("").to_owned();
    for name in connection_tokens.split(',').map(str::trim).filter(|s| !s.is_empty()) { headers.remove(name); }
    for name in ["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "host", "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto"] {
        headers.remove(name);
    }
}

async fn proxy(State(state): State<AppState>, OriginalUri(uri): OriginalUri, request: Request<Body>) -> Response<Body> {
    let token = match request.headers().get(header::AUTHORIZATION).and_then(|v| v.to_str().ok()).and_then(|v| v.strip_prefix("Bearer ")) {
        Some(value) => value.to_owned(), None => return simple(StatusCode::UNAUTHORIZED, "authentication required"),
    };
    let verifier = Arc::clone(&state.verifier);
    let claims = match tokio::task::spawn_blocking(move || verifier.verify(&token)).await {
        Ok(Ok(claims)) => claims,
        _ => return simple(StatusCode::UNAUTHORIZED, "authentication failed"),
    };
    if !state.limiter.allow(&claims.sub) { return simple(StatusCode::TOO_MANY_REQUESTS, "rate limit exceeded"); }
    if !state.breaker.allow_request() { return simple(StatusCode::SERVICE_UNAVAILABLE, "upstream circuit is open"); }
    let (parts, body) = request.into_parts();
    let body = match to_bytes(body, REQUEST_LIMIT).await {
        Ok(value) => value,
        Err(_) => return simple(StatusCode::PAYLOAD_TOO_LARGE, "request body too large"),
    };
    let suffix = uri.path_and_query().map(|v| v.as_str()).unwrap_or("/");
    let destination = format!("{}{}", state.upstream, suffix);
    let mut headers = parts.headers;
    clean_headers(&mut headers);
    let upstream = state.client.request(parts.method, destination).version(parts.version).headers(headers).body(body.to_vec());
    let result = match upstream.send().await {
        Ok(value) => value,
        Err(_) => { state.breaker.record_failure(); return simple(StatusCode::BAD_GATEWAY, "upstream unavailable"); }
    };
    if result.status().is_server_error() { state.breaker.record_failure(); } else { state.breaker.record_success(); }
    let status = StatusCode::from_u16(result.status().as_u16()).unwrap_or(StatusCode::BAD_GATEWAY);
    let mut response_headers = result.headers().clone();
    clean_headers(&mut response_headers);
    let mut output = Vec::new();
    let mut stream = result;
    loop {
        match stream.chunk().await {
            Ok(Some(chunk)) if output.len().saturating_add(chunk.len()) <= RESPONSE_LIMIT => output.extend_from_slice(&chunk),
            Ok(Some(_)) => return simple(StatusCode::BAD_GATEWAY, "upstream response exceeded limit"),
            Ok(None) => break,
            Err(_) => { state.breaker.record_failure(); return simple(StatusCode::BAD_GATEWAY, "upstream response failed"); },
        }
    }
    let mut builder = Response::builder().status(status);
    for (name, value) in response_headers.iter() { builder = builder.header(name, value); }
    builder.body(Body::from(output)).unwrap_or_else(|_| simple(StatusCode::BAD_GATEWAY, "invalid upstream response"))
}

fn simple(status: StatusCode, message: &'static str) -> Response<Body> {
    Response::builder().status(status).header(header::CONTENT_TYPE, "text/plain; charset=utf-8").body(Body::from(message)).unwrap_or_else(|_| Response::new(Body::empty()))
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt().with_env_filter(tracing_subscriber::EnvFilter::try_from_default_env().unwrap_or_else(|_| "info".into())).init();
    let verifier = Arc::new(Verifier::from_env().map_err(std::io::Error::other)?);
    let upstream = required("UNFOLD_UPSTREAM")?;
    let parsed = reqwest::Url::parse(&upstream)?;
    if !matches!(parsed.scheme(), "http" | "https") || parsed.host_str().is_none() || parsed.path() != "/" || parsed.query().is_some() || parsed.fragment().is_some() || !parsed.username().is_empty() || parsed.password().is_some() { return Err("UNFOLD_UPSTREAM must be an http(s) origin with no credentials, query or fragment".into()); }
    let rate = env::var("GATEWAY_RATE_PER_SECOND").unwrap_or_else(|_| "10".into()).parse::<u64>()?;
    let burst = env::var("GATEWAY_BURST").unwrap_or_else(|_| "30".into()).parse::<u64>()?;
    let limiter = Arc::new(Limiter::new(rate, burst).map_err(std::io::Error::other)?);
    let threshold = env::var("GATEWAY_BREAKER_FAILURE_THRESHOLD").unwrap_or_else(|_| "5".into()).parse::<u64>()?;
    let open_ms = env::var("GATEWAY_BREAKER_OPEN_MS").unwrap_or_else(|_| "10000".into()).parse::<u64>()?;
    let breaker = Arc::new(CircuitBreaker::new(threshold, open_ms).map_err(std::io::Error::other)?);
    let client = reqwest::Client::builder().redirect(reqwest::redirect::Policy::none()).connect_timeout(std::time::Duration::from_secs(3)).timeout(std::time::Duration::from_secs(120)).no_proxy().build()?;
    let state = AppState { verifier, limiter, breaker, client, upstream: upstream.trim_end_matches('/').to_owned() };
    let app = Router::new().route("/", any(proxy)).route("/*path", any(proxy)).with_state(state);
    let address: SocketAddr = env::var("GATEWAY_BIND").unwrap_or_else(|_| "127.0.0.1:8080".into()).parse()?;
    let listener = TcpListener::bind(address).await?;
    info!(%address, "UNFOLD authenticated gateway listening; Tokio uses epoll on Linux");
    axum::serve(listener, app).await?;
    error!("gateway stopped");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use jsonwebtoken::{encode, EncodingKey, Header};
    use serde::Serialize;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[derive(Serialize)]
    struct TestClaims<'a> { sub: &'a str, iss: &'a str, aud: AudienceForTest<'a>, exp: u64, role: &'a str }

    #[derive(Serialize)]
    #[serde(untagged)]
    enum AudienceForTest<'a> { Single(&'a str), Multiple(Vec<&'a str>) }

    fn signed_token(audience: AudienceForTest<'_>, secret: &[u8]) -> String {
        let exp = SystemTime::now().duration_since(UNIX_EPOCH).expect("system clock").as_secs() + 60;
        encode(&Header::new(Algorithm::HS256), &TestClaims { sub: "tenant-uuid", iss: "https://auth.example.invalid", aud: audience, exp, role: "authenticated" }, &EncodingKey::from_secret(secret)).expect("test token")
    }

    fn hmac_verifier(secret: &[u8]) -> Verifier {
        Verifier { key: Key::Hmac(Arc::new(DecodingKey::from_secret(secret))), issuer: "https://auth.example.invalid".into(), audience: "authenticated".into() }
    }

    #[test]
    fn verifies_hmac_jwt_with_string_audience() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let verifier = hmac_verifier(secret);
        let token = signed_token(AudienceForTest::Single("authenticated"), secret);
        assert_eq!(verifier.verify(&token).expect("valid JWT").sub, "tenant-uuid");
    }

    #[test]
    fn verifies_standard_array_audience_claim() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let verifier = hmac_verifier(secret);
        let token = signed_token(AudienceForTest::Multiple(vec!["other", "authenticated"]), secret);
        assert_eq!(verifier.verify(&token).expect("valid JWT").sub, "tenant-uuid");
    }

    #[test]
    fn rejects_privileged_service_role_tokens() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let exp = SystemTime::now().duration_since(UNIX_EPOCH).expect("system clock").as_secs() + 60;
        let token = encode(&Header::new(Algorithm::HS256), &TestClaims { sub: "tenant-uuid", iss: "https://auth.example.invalid", aud: AudienceForTest::Single("authenticated"), exp, role: "service_role" }, &EncodingKey::from_secret(secret)).expect("test token");
        assert!(hmac_verifier(secret).verify(&token).is_err());
    }

    #[test]
    fn rejects_wrong_signature_and_algorithm_mismatch() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let verifier = hmac_verifier(secret);
        let token = signed_token(AudienceForTest::Single("authenticated"), b"abcdef0123456789abcdef0123456789");
        assert!(verifier.verify(&token).is_err());
        let rsa_header = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9";
        let payload = "eyJzdWIiOiJ0ZW5hbnQtdXVpZCIsImlzcyI6Imh0dHBzOi8vYXV0aC5leGFtcGxlLmludmFsaWQiLCJhdWQiOiJhdXRoZW50aWNhdGVkIiwiZXhwIjo0MDAwMDAwMDAwLCJyb2xlIjoiYXV0aGVudGljYXRlZCJ9";
        assert!(verifier.verify(&format!("{rsa_header}.{payload}.AA")).is_err());
    }
}
