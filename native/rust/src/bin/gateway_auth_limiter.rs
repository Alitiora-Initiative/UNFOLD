use axum::{
    body::{to_bytes, Body},
    extract::{OriginalUri, State},
    http::{header, HeaderMap, HeaderName, Request, Response, StatusCode},
    routing::any,
    Router,
};
use jsonwebtoken::{decode, decode_header, Algorithm, DecodingKey, Validation};
use serde::Deserialize;
use std::{collections::HashSet, env, net::SocketAddr, sync::Arc, time::Duration};
use tokio::net::TcpListener;
use tracing::{error, info};

mod circuit_breaker;
mod rate_limit;
use circuit_breaker::CircuitBreaker;
use rate_limit::Limiter;

const REQUEST_LIMIT: usize = 16 * 1024 * 1024;
const RESPONSE_LIMIT: usize = 64 * 1024 * 1024;

#[derive(Deserialize)]
#[serde(untagged)]
enum AudienceClaim {
    Single(String),
    Multiple(Vec<String>),
}

#[derive(Deserialize)]
struct Claims {
    sub: String,
    aud: AudienceClaim,
    iss: String,
    exp: u64,
    nbf: Option<u64>,
    role: String,
}

enum VerificationKey {
    Rsa(DecodingKey),
    Hmac(DecodingKey),
}

struct Verifier {
    key: VerificationKey,
    issuer: String,
    audience: String,
}

impl Verifier {
    fn from_env() -> Result<Self, String> {
        let issuer = required("AUTH_JWT_ISSUER")?;
        let audience = env::var("AUTH_JWT_AUDIENCE")
            .unwrap_or_else(|_| "authenticated".to_owned());
        let rsa = env::var("AUTH_JWT_RSA_PUBLIC_KEY").ok();
        let hmac = env::var("AUTH_JWT_HS256_SECRET").ok();

        let key = match (rsa, hmac) {
            (Some(path), None) => {
                let pem = std::fs::read(path)
                    .map_err(|_| "cannot read configured RSA public key")?;
                VerificationKey::Rsa(
                    DecodingKey::from_rsa_pem(&pem)
                        .map_err(|_| "invalid RSA public key PEM")?,
                )
            }
            (None, Some(secret)) if secret.as_bytes().len() >= 32 => {
                VerificationKey::Hmac(DecodingKey::from_secret(secret.as_bytes()))
            }
            (None, Some(_)) => return Err("HS256 secret must be at least 32 bytes".into()),
            (None, None) => {
                return Err("configure one JWT public key or HS256 secret".into())
            }
            (Some(_), Some(_)) => {
                return Err("configure exactly one JWT verification key".into())
            }
        };
        Ok(Self { key, issuer, audience })
    }

    fn verify(&self, token: &str) -> Result<Claims, &'static str> {
        if token.len() > 16_384 || token.bytes().any(|b| b.is_ascii_whitespace()) {
            return Err("invalid bearer token");
        }
        let algorithm = decode_header(token).map_err(|_| "malformed JWT header")?.alg;
        let (key, expected) = match (&self.key, algorithm) {
            (VerificationKey::Rsa(key), Algorithm::RS256) => (key, Algorithm::RS256),
            (VerificationKey::Hmac(key), Algorithm::HS256) => (key, Algorithm::HS256),
            _ => return Err("JWT algorithm does not match configured key"),
        };
        let mut validation = Validation::new(expected);
        validation.set_issuer(&[self.issuer.as_str()]);
        validation.set_audience(&[self.audience.as_str()]);
        validation.leeway = 5;
        validation.validate_nbf = true;
        validation.required_spec_claims = HashSet::from([
            "exp".to_owned(), "iss".to_owned(), "sub".to_owned(), "aud".to_owned(), "role".to_owned(),
        ]);
        let claims = decode::<Claims>(token, key, &validation)
            .map_err(|_| "JWT signature or registered claim validation failed")?
            .claims;
        let _ = (&claims.aud, &claims.iss, claims.exp, &claims.nbf);
        if claims.sub.is_empty()
            || claims.sub.len() > 128
            || !claims.sub.is_ascii()
            || claims.sub.bytes().any(|b| b.is_ascii_control() || b.is_ascii_whitespace())
        {
            return Err("invalid JWT subject");
        }
        if claims.role != "authenticated" {
            return Err("JWT role is not an authenticated user");
        }
        Ok(claims)
    }
}

fn required(name: &str) -> Result<String, String> {
    env::var(name).map_err(|_| format!("required environment variable {name} is missing"))
}

#[derive(Clone)]
struct GatewayState {
    verifier: Arc<Verifier>,
    limiter: Arc<Limiter>,
    breaker: Arc<CircuitBreaker>,
    client: reqwest::Client,
    upstream: String,
}

fn strip_hop_headers(headers: &mut HeaderMap) {
    let nominated = headers.get(header::CONNECTION)
        .and_then(|v| v.to_str().ok()).unwrap_or("").to_owned();
    for name in nominated.split(',').map(str::trim).filter(|s| !s.is_empty()) {
        if let Ok(name) = HeaderName::from_bytes(name.as_bytes()) {
            headers.remove(name);
        }
    }
    for name in [
        "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
        "te", "trailer", "transfer-encoding", "upgrade", "host",
        "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto",
        "x-forwarded-port", "x-forwarded-prefix", "x-real-ip",
    ] {
        headers.remove(name);
    }
}

fn error_response(status: StatusCode, message: &'static str) -> Response<Body> {
    Response::builder()
        .status(status)
        .header(header::CONTENT_TYPE, "text/plain; charset=utf-8")
        .body(Body::from(message))
        .unwrap_or_else(|_| Response::new(Body::empty()))
}

async fn proxy(
    State(state): State<GatewayState>,
    OriginalUri(uri): OriginalUri,
    request: Request<Body>,
) -> Response<Body> {
    let token = match request.headers().get(header::AUTHORIZATION)
        .and_then(|v| v.to_str().ok())
        .and_then(|v| v.strip_prefix("Bearer "))
    {
        Some(value) => value.to_owned(),
        None => return error_response(StatusCode::UNAUTHORIZED, "authentication required"),
    };
    let verifier = Arc::clone(&state.verifier);
    let claims = match tokio::task::spawn_blocking(move || verifier.verify(&token)).await {
        Ok(Ok(claims)) => claims,
        _ => return error_response(StatusCode::UNAUTHORIZED, "authentication failed"),
    };
    if !state.limiter.allow(&claims.sub) {
        return error_response(StatusCode::TOO_MANY_REQUESTS, "tenant rate limit exceeded");
    }
    if !state.breaker.allow_request() {
        return error_response(StatusCode::SERVICE_UNAVAILABLE, "upstream circuit is open");
    }

    let (parts, body) = request.into_parts();
    let body = match to_bytes(body, REQUEST_LIMIT).await {
        Ok(body) => body,
        Err(_) => return error_response(StatusCode::PAYLOAD_TOO_LARGE, "request body exceeds 16 MiB"),
    };
    let path = uri.path_and_query().map(|v| v.as_str()).unwrap_or("/");
    let destination = format!("{}{}", state.upstream, path);
    let mut headers = parts.headers;
    strip_hop_headers(&mut headers);

    let upstream_request = state.client
        .request(parts.method, destination)
        .version(parts.version)
        .headers(headers)
        .body(body);
    let mut upstream_response = match upstream_request.send().await {
        Ok(response) => response,
        Err(_) => {
            state.breaker.record_failure();
            return error_response(StatusCode::BAD_GATEWAY, "upstream request failed");
        }
    };
    if upstream_response.status().is_server_error() {
        state.breaker.record_failure();
    } else {
        state.breaker.record_success();
    }

    let status = StatusCode::from_u16(upstream_response.status().as_u16())
        .unwrap_or(StatusCode::BAD_GATEWAY);
    let mut response_headers = upstream_response.headers().clone();
    strip_hop_headers(&mut response_headers);
    let mut output = Vec::new();
    loop {
        match upstream_response.chunk().await {
            Some(Ok(chunk)) if output.len().saturating_add(chunk.len()) <= RESPONSE_LIMIT => {
                output.extend_from_slice(&chunk);
            }
            Some(Ok(_)) => return error_response(StatusCode::BAD_GATEWAY, "upstream response exceeds 64 MiB"),
            Some(Err(_)) => {
                state.breaker.record_failure();
                return error_response(StatusCode::BAD_GATEWAY, "upstream response stream failed");
            }
            None => break,
        }
    }
    let mut response = Response::builder().status(status);
    for (name, value) in response_headers.iter() {
        response = response.header(name, value);
    }
    response.body(Body::from(output))
        .unwrap_or_else(|_| error_response(StatusCode::BAD_GATEWAY, "invalid upstream response"))
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    tracing_subscriber::fmt()
        .with_env_filter(tracing_subscriber::EnvFilter::try_from_default_env()
            .unwrap_or_else(|_| "info".into()))
        .init();

    let verifier = Arc::new(Verifier::from_env().map_err(std::io::Error::other)?);
    let upstream = required("UNFOLD_UPSTREAM")?;
    let parsed = reqwest::Url::parse(&upstream)?;
    if !matches!(parsed.scheme(), "http" | "https")
        || parsed.host_str().is_none()
        || parsed.path() != "/"
        || parsed.query().is_some()
        || parsed.fragment().is_some()
        || !parsed.username().is_empty()
        || parsed.password().is_some()
    {
        return Err("UNFOLD_UPSTREAM must be an http(s) origin without credentials, path, query or fragment".into());
    }

    let rate = env::var("GATEWAY_RATE_PER_SECOND").unwrap_or_else(|_| "10".into()).parse::<u64>()?;
    let burst = env::var("GATEWAY_BURST").unwrap_or_else(|_| "30".into()).parse::<u64>()?;
    let limiter = Arc::new(Limiter::new(rate, burst).map_err(std::io::Error::other)?);
    let threshold = env::var("GATEWAY_BREAKER_FAILURE_THRESHOLD")
        .unwrap_or_else(|_| "5".into()).parse::<u64>()?;
    let open_ms = env::var("GATEWAY_BREAKER_OPEN_MS")
        .unwrap_or_else(|_| "10000".into()).parse::<u64>()?;
    let breaker = Arc::new(CircuitBreaker::new(threshold, open_ms).map_err(std::io::Error::other)?);
    let client = reqwest::Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(3))
        .timeout(Duration::from_secs(120))
        .no_proxy()
        .build()?;
    let state = GatewayState {
        verifier, limiter, breaker, client,
        upstream: upstream.trim_end_matches('/').to_owned(),
    };
    let app = Router::new()
        .route("/", any(proxy))
        .route("/*path", any(proxy))
        .with_state(state);
    let address: SocketAddr = env::var("GATEWAY_BIND")
        .unwrap_or_else(|_| "127.0.0.1:8080".into()).parse()?;
    let listener = TcpListener::bind(address).await?;
    info!(%address, "UNFOLD gateway listening; Tokio uses epoll on Linux");
    axum::serve(listener, app).await?;
    error!("UNFOLD gateway stopped");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use jsonwebtoken::{encode, EncodingKey, Header};
    use serde::Serialize;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[derive(Serialize)]
    struct TestClaims<'a> {
        sub: &'a str, iss: &'a str, aud: TestAudience<'a>, exp: u64, role: &'a str,
    }

    #[derive(Serialize)]
    #[serde(untagged)]
    enum TestAudience<'a> { Single(&'a str), Multiple(Vec<&'a str>) }

    fn signed(aud: TestAudience<'_>, secret: &[u8], role: &'static str) -> String {
        let exp = SystemTime::now().duration_since(UNIX_EPOCH).expect("clock").as_secs() + 60;
        let claims = TestClaims {
            sub: "tenant-uuid",
            iss: "https://auth.example.invalid",
            aud, exp, role,
        };
        encode(&Header::new(Algorithm::HS256), &claims, &EncodingKey::from_secret(secret))
            .expect("signed test token")
    }

    fn verifier(secret: &[u8]) -> Verifier {
        Verifier {
            key: VerificationKey::Hmac(DecodingKey::from_secret(secret)),
            issuer: "https://auth.example.invalid".into(),
            audience: "authenticated".into(),
        }
    }

    #[test]
    fn verifies_string_audience_and_subject() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let token = signed(TestAudience::Single("authenticated"), secret, "authenticated");
        assert_eq!(verifier(secret).verify(&token).expect("valid token").sub, "tenant-uuid");
    }

    #[test]
    fn verifies_array_audience() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let token = signed(TestAudience::Multiple(vec!["other", "authenticated"]), secret, "authenticated");
        assert_eq!(verifier(secret).verify(&token).expect("valid token").sub, "tenant-uuid");
    }

    #[test]
    fn rejects_service_role_bad_signature_and_algorithm_confusion() {
        let secret = b"0123456789abcdef0123456789abcdef";
        let valid = verifier(secret);
        let privileged = signed(TestAudience::Single("authenticated"), secret, "service_role");
        assert!(valid.verify(&privileged).is_err());
        let forged = signed(TestAudience::Single("authenticated"), b"abcdef0123456789abcdef0123456789", "authenticated");
        assert!(valid.verify(&forged).is_err());
        assert!(valid.verify("eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ4In0.AA").is_err());
    }
}
