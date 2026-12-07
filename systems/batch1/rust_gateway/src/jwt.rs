use crate::crypto::verify_signature;
use crate::json::{self, Json};
use std::time::{SystemTime, UNIX_EPOCH};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Claims {
    pub subject: String,
    pub issuer: String,
    pub expires_at: i64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum JwtVerifyError {
    Malformed,
    UnsupportedAlgorithm,
    InvalidSignature,
    InvalidIssuer,
    InvalidAudience,
    MissingSubject,
    Expired,
    NotYetValid,
    InvalidTime,
    KeyConfiguration,
}

impl std::fmt::Display for JwtVerifyError {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        formatter.write_str(match self {
            Self::Malformed => "malformed JWT",
            Self::UnsupportedAlgorithm => "unsupported JWT algorithm",
            Self::InvalidSignature => "JWT signature rejected",
            Self::InvalidIssuer => "JWT issuer rejected",
            Self::InvalidAudience => "JWT audience rejected",
            Self::MissingSubject => "JWT subject missing",
            Self::Expired => "JWT expired",
            Self::NotYetValid => "JWT is not yet valid",
            Self::InvalidTime => "JWT time claim invalid",
            Self::KeyConfiguration => "JWT public-key configuration invalid",
        })
    }
}

impl std::error::Error for JwtVerifyError {}

pub struct JwtVerifier {
    public_key_pem: Vec<u8>,
    issuer: String,
    audience: String,
    clock_skew_seconds: i64,
}

impl JwtVerifier {
    pub fn new(public_key_pem: Vec<u8>, issuer: String, audience: String) -> Result<Self, JwtVerifyError> {
        if public_key_pem.is_empty() || public_key_pem.len() > 16_384
            || issuer.is_empty() || issuer.len() > 1024
            || audience.is_empty() || audience.len() > 256
        {
            return Err(JwtVerifyError::KeyConfiguration);
        }
        Ok(Self { public_key_pem, issuer, audience, clock_skew_seconds: 60 })
    }

    pub fn verify(&self, token: &str) -> Result<Claims, JwtVerifyError> {
        let mut parts = token.split('.');
        let header_part = parts.next().ok_or(JwtVerifyError::Malformed)?;
        let payload_part = parts.next().ok_or(JwtVerifyError::Malformed)?;
        let signature_part = parts.next().ok_or(JwtVerifyError::Malformed)?;
        if parts.next().is_some() || header_part.is_empty()
            || payload_part.is_empty() || signature_part.is_empty()
            || token.len() > 24_000
        {
            return Err(JwtVerifyError::Malformed);
        }
        let header_bytes = decode_base64url(header_part).map_err(|_| JwtVerifyError::Malformed)?;
        let payload_bytes = decode_base64url(payload_part).map_err(|_| JwtVerifyError::Malformed)?;
        let signature = decode_base64url(signature_part).map_err(|_| JwtVerifyError::Malformed)?;
        let header = json::parse(&header_bytes).map_err(|_| JwtVerifyError::Malformed)?;
        let payload = json::parse(&payload_bytes).map_err(|_| JwtVerifyError::Malformed)?;
        let algorithm = header.get("alg").and_then(Json::as_str)
            .ok_or(JwtVerifyError::Malformed)?;
        if !matches!(algorithm, "RS256" | "ES256") {
            return Err(JwtVerifyError::UnsupportedAlgorithm);
        }
        if header.get("typ").and_then(Json::as_str).is_some_and(|value| value != "JWT")
            || header.get("crit").is_some()
            || header.get("jku").is_some()
            || header.get("x5u").is_some()
            || header.get("b64").is_some()
            || header.get("kid").is_some()
        {
            return Err(JwtVerifyError::Malformed);
        }
        if let Json::Object(fields) = &header {
            if fields.keys().any(|key| key != "alg" && key != "typ") {
                return Err(JwtVerifyError::Malformed);
            }
        }
        let signing_input = format!("{header_part}.{payload_part}");
        verify_signature(algorithm, signing_input.as_bytes(), &signature, &self.public_key_pem)
            .map_err(|_| JwtVerifyError::InvalidSignature)?;

        let issuer = payload.get("iss").and_then(Json::as_str)
            .ok_or(JwtVerifyError::InvalidIssuer)?;
        if issuer != self.issuer { return Err(JwtVerifyError::InvalidIssuer); }
        let aud = payload.get("aud").ok_or(JwtVerifyError::InvalidAudience)?;
        if !aud.contains_string(&self.audience) {
            return Err(JwtVerifyError::InvalidAudience);
        }
        let subject = payload.get("sub").and_then(Json::as_str)
            .filter(|value| !value.is_empty() && value.len() <= 255)
            .ok_or(JwtVerifyError::MissingSubject)?;
        let now = SystemTime::now().duration_since(UNIX_EPOCH)
            .map_err(|_| JwtVerifyError::InvalidTime)?.as_secs() as i64;
        self.verify_time_claims(&payload, now)?;
        let expires_at = payload.get("exp").and_then(Json::as_i64)
            .ok_or(JwtVerifyError::InvalidTime)?;
        Ok(Claims { subject: subject.to_string(), issuer: issuer.to_string(), expires_at })
    }

    fn verify_time_claims(&self, payload: &Json, now: i64) -> Result<(), JwtVerifyError> {
        let exp = payload.get("exp").and_then(Json::as_i64)
            .ok_or(JwtVerifyError::InvalidTime)?;
        if exp <= now - self.clock_skew_seconds { return Err(JwtVerifyError::Expired); }
        if let Some(nbf) = payload.get("nbf") {
            let value = nbf.as_i64().ok_or(JwtVerifyError::InvalidTime)?;
            if value > now + self.clock_skew_seconds { return Err(JwtVerifyError::NotYetValid); }
        }
        if let Some(iat) = payload.get("iat") {
            let value = iat.as_i64().ok_or(JwtVerifyError::InvalidTime)?;
            if value > now + self.clock_skew_seconds { return Err(JwtVerifyError::InvalidTime); }
        }
        Ok(())
    }
}

pub fn decode_base64url(input: &str) -> Result<Vec<u8>, String> {
    if input.len() > 32_768 || input.contains('=') { return Err("invalid base64url".into()); }
    let mut output = Vec::with_capacity(input.len() * 3 / 4);
    let mut accumulator = 0u32;
    let mut bits = 0u8;
    for byte in input.bytes() {
        let value = match byte {
            b'A'..=b'Z' => byte - b'A',
            b'a'..=b'z' => byte - b'a' + 26,
            b'0'..=b'9' => byte - b'0' + 52,
            b'-' => 62,
            b'_' => 63,
            _ => return Err("invalid base64url alphabet".into()),
        };
        accumulator = (accumulator << 6) | value as u32;
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            output.push((accumulator >> bits) as u8);
        }
    }
    if bits == 6 || (bits != 0 && (accumulator & ((1u32 << bits) - 1)) != 0) {
        return Err("non-zero trailing base64url bits".into());
    }
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::decode_base64url;

    #[test]
    fn decodes_base64url_without_padding() {
        assert_eq!(decode_base64url("SGVsbG8").unwrap(), b"Hello");
    }

    #[test]
    fn rejects_padding_and_non_alphabet_input() {
        assert!(decode_base64url("SGVsbG8=").is_err());
        assert!(decode_base64url("A").is_err());
        assert!(decode_base64url("SGV sbG8").is_err());
    }
}
