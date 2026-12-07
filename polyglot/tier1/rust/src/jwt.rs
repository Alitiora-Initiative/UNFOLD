use ed25519_dalek::{Signature, Verifier, VerifyingKey};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::ffi::{c_int, c_void};
use std::ptr;
use std::time::{SystemTime, UNIX_EPOCH};
use zeroize::Zeroizing;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Algorithm { Hs256, Rs256, EdDsa }

pub enum VerificationKey {
    HmacSha256(Zeroizing<Vec<u8>>),
    RsaPublicPem(Zeroizing<Vec<u8>>),
    Ed25519([u8; 32]),
}

pub struct JwtPolicy {
    pub algorithm: Algorithm,
    pub key: VerificationKey,
    pub issuer: String,
    pub audience: String,
    pub key_id: Option<String>,
    pub leeway_seconds: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Principal {
    pub subject: String,
    pub issuer: String,
    pub expires_at: u64,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum JwtError {
    Malformed, UnsupportedAlgorithm, KeyMismatch, InvalidSignature,
    InvalidClaims, WrongIssuer, WrongAudience, Expired, NotYetValid,
}

impl std::fmt::Display for JwtError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{:?}", self)
    }
}
impl std::error::Error for JwtError {}

pub struct JwtVerifier { policy: JwtPolicy }

impl JwtVerifier {
    pub fn new(policy: JwtPolicy) -> Result<Self, JwtError> {
        let matches = matches!(
            (&policy.algorithm, &policy.key),
            (Algorithm::Hs256, VerificationKey::HmacSha256(_)) |
            (Algorithm::Rs256, VerificationKey::RsaPublicPem(_)) |
            (Algorithm::EdDsa, VerificationKey::Ed25519(_))
        );
        if !matches { return Err(JwtError::KeyMismatch); }
        if policy.issuer.is_empty() || policy.audience.is_empty() {
            return Err(JwtError::InvalidClaims);
        }
        Ok(Self { policy })
    }

    pub fn verify(&self, token: &str) -> Result<Principal, JwtError> {
        if token.is_empty() || token.len() > 16_384 { return Err(JwtError::Malformed); }
        let mut parts = token.split('.');
        let head = parts.next().ok_or(JwtError::Malformed)?;
        let payload = parts.next().ok_or(JwtError::Malformed)?;
        let signature = parts.next().ok_or(JwtError::Malformed)?;
        if parts.next().is_some() || head.is_empty() || payload.is_empty() || signature.is_empty() {
            return Err(JwtError::Malformed);
        }

        let header_bytes = base64url_decode(head)?;
        let claims_bytes = base64url_decode(payload)?;
        let signature_bytes = base64url_decode(signature)?;
        let header: Value = serde_json::from_slice(&header_bytes).map_err(|_| JwtError::Malformed)?;
        let claims: Value = serde_json::from_slice(&claims_bytes).map_err(|_| JwtError::Malformed)?;
        let algorithm = header.get("alg").and_then(Value::as_str).ok_or(JwtError::Malformed)?;
        let expected_algorithm = match self.policy.algorithm {
            Algorithm::Hs256 => "HS256",
            Algorithm::Rs256 => "RS256",
            Algorithm::EdDsa => "EdDSA",
        };
        if algorithm != expected_algorithm { return Err(JwtError::UnsupportedAlgorithm); }
        if header.get("crit").is_some_and(|v| !v.as_array().is_some_and(Vec::is_empty)) ||
           header.get("b64").is_some_and(|v| v == false) {
            return Err(JwtError::Malformed);
        }
        if let Some(expected_kid) = &self.policy.key_id {
            if header.get("kid").and_then(Value::as_str) != Some(expected_kid.as_str()) {
                return Err(JwtError::KeyMismatch);
            }
        }

        let signing_input = format!("{head}.{payload}");
        self.verify_signature(signing_input.as_bytes(), &signature_bytes)?;

        let subject = claims.get("sub").and_then(Value::as_str).ok_or(JwtError::InvalidClaims)?;
        if subject.is_empty() || subject.len() > 256 ||
           !subject.bytes().all(|byte| byte.is_ascii_graphic()) {
            return Err(JwtError::InvalidClaims);
        }
        let issuer = claims.get("iss").and_then(Value::as_str).ok_or(JwtError::InvalidClaims)?;
        if issuer != self.policy.issuer { return Err(JwtError::WrongIssuer); }
        let audience_matches = match claims.get("aud") {
            Some(Value::String(value)) => value == &self.policy.audience,
            Some(Value::Array(values)) => values.iter().any(|v| v.as_str() == Some(&self.policy.audience)),
            _ => false,
        };
        if !audience_matches { return Err(JwtError::WrongAudience); }

        let expires_at = claims.get("exp").and_then(Value::as_u64).ok_or(JwtError::InvalidClaims)?;
        let now = SystemTime::now().duration_since(UNIX_EPOCH)
            .map_err(|_| JwtError::InvalidClaims)?.as_secs();
        if expires_at.saturating_add(self.policy.leeway_seconds) <= now {
            return Err(JwtError::Expired);
        }
        if claims.get("nbf").and_then(Value::as_u64)
            .is_some_and(|nbf| nbf > now.saturating_add(self.policy.leeway_seconds)) {
            return Err(JwtError::NotYetValid);
        }
        if claims.get("iat").and_then(Value::as_u64)
            .is_some_and(|iat| iat > now.saturating_add(self.policy.leeway_seconds)) {
            return Err(JwtError::NotYetValid);
        }
        Ok(Principal { subject: subject.to_owned(), issuer: issuer.to_owned(), expires_at })
    }

    fn verify_signature(&self, message: &[u8], signature: &[u8]) -> Result<(), JwtError> {
        match &self.policy.key {
            VerificationKey::HmacSha256(key) => {
                let expected = hmac_sha256(key.as_slice(), message);
                if constant_time_equal(&expected, signature) { Ok(()) }
                else { Err(JwtError::InvalidSignature) }
            }
            VerificationKey::Ed25519(bytes) => {
                let key = VerifyingKey::from_bytes(bytes).map_err(|_| JwtError::KeyMismatch)?;
                let signature = Signature::from_slice(signature).map_err(|_| JwtError::InvalidSignature)?;
                key.verify(message, &signature).map_err(|_| JwtError::InvalidSignature)
            }
            VerificationKey::RsaPublicPem(pem) => verify_rs256(pem, message, signature),
        }
    }
}

fn base64url_decode(input: &str) -> Result<Vec<u8>, JwtError> {
    if input.contains('=') || input.len() % 4 == 1 { return Err(JwtError::Malformed); }
    let mut output = Vec::with_capacity(input.len() * 3 / 4 + 2);
    let mut accumulator: u32 = 0;
    let mut bits = 0_u32;
    for byte in input.bytes() {
        let value = match byte {
            b'A'..=b'Z' => byte - b'A',
            b'a'..=b'z' => byte - b'a' + 26,
            b'0'..=b'9' => byte - b'0' + 52,
            b'-' => 62,
            b'_' => 63,
            _ => return Err(JwtError::Malformed),
        };
        accumulator = (accumulator << 6) | u32::from(value);
        bits += 6;
        if bits >= 8 {
            bits -= 8;
            output.push((accumulator >> bits) as u8);
            accumulator &= (1_u32 << bits).wrapping_sub(1);
        }
    }
    if bits != 0 && accumulator != 0 { return Err(JwtError::Malformed); }
    Ok(output)
}

fn hmac_sha256(key: &[u8], message: &[u8]) -> [u8; 32] {
    let mut normalized = [0_u8; 64];
    if key.len() > 64 { normalized[..32].copy_from_slice(&Sha256::digest(key)); }
    else { normalized[..key.len()].copy_from_slice(key); }
    let mut inner_pad = [0x36_u8; 64];
    let mut outer_pad = [0x5c_u8; 64];
    for index in 0..64 {
        inner_pad[index] ^= normalized[index];
        outer_pad[index] ^= normalized[index];
    }
    let mut inner = Sha256::new();
    inner.update(inner_pad);
    inner.update(message);
    let inner_hash = inner.finalize();
    let mut outer = Sha256::new();
    outer.update(outer_pad);
    outer.update(inner_hash);
    outer.finalize().into()
}

fn constant_time_equal(left: &[u8], right: &[u8]) -> bool {
    if left.len() != right.len() { return false; }
    let mut difference = 0_u8;
    for (&a, &b) in left.iter().zip(right) { difference |= a ^ b; }
    difference == 0
}

type Bio = c_void;
type EvpPkey = c_void;
type EvpPkeyCtx = c_void;
type EvpMdCtx = c_void;
type EvpMd = c_void;

#[link(name = "crypto")]
unsafe extern "C" {
    fn BIO_new_mem_buf(buffer: *const c_void, length: c_int) -> *mut Bio;
    fn BIO_free(bio: *mut Bio) -> c_int;
    fn PEM_read_bio_PUBKEY(bio: *mut Bio, key: *mut *mut EvpPkey,
                           callback: *mut c_void, user: *mut c_void) -> *mut EvpPkey;
    fn EVP_PKEY_get_bits(key: *const EvpPkey) -> c_int;
    fn EVP_PKEY_free(key: *mut EvpPkey);
    fn EVP_MD_CTX_new() -> *mut EvpMdCtx;
    fn EVP_MD_CTX_free(context: *mut EvpMdCtx);
    fn EVP_sha256() -> *const EvpMd;
    fn EVP_DigestVerifyInit(context: *mut EvpMdCtx, key_context: *mut *mut EvpPkeyCtx,
                            digest: *const EvpMd, engine: *mut c_void,
                            key: *mut EvpPkey) -> c_int;
    fn EVP_DigestVerify(context: *mut EvpMdCtx, signature: *const u8, signature_len: usize,
                        message: *const u8, message_len: usize) -> c_int;
}

fn verify_rs256(pem: &[u8], message: &[u8], signature: &[u8]) -> Result<(), JwtError> {
    let length = c_int::try_from(pem.len()).map_err(|_| JwtError::KeyMismatch)?;
    unsafe {
        let bio = BIO_new_mem_buf(pem.as_ptr().cast(), length);
        if bio.is_null() { return Err(JwtError::KeyMismatch); }
        let key = PEM_read_bio_PUBKEY(bio, ptr::null_mut(), ptr::null_mut(), ptr::null_mut());
        BIO_free(bio);
        if key.is_null() { return Err(JwtError::KeyMismatch); }
        if EVP_PKEY_get_bits(key) < 2048 {
            EVP_PKEY_free(key);
            return Err(JwtError::KeyMismatch);
        }
        let context = EVP_MD_CTX_new();
        if context.is_null() {
            EVP_PKEY_free(key);
            return Err(JwtError::KeyMismatch);
        }
        let initialized = EVP_DigestVerifyInit(context, ptr::null_mut(), EVP_sha256(),
                                                ptr::null_mut(), key) == 1;
        let verified = initialized &&
            EVP_DigestVerify(context, signature.as_ptr(), signature.len(),
                             message.as_ptr(), message.len()) == 1;
        EVP_MD_CTX_free(context);
        EVP_PKEY_free(key);
        if verified { Ok(()) } else { Err(JwtError::InvalidSignature) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hmac_is_stable_and_comparison_checks_all_bytes() {
        let digest = hmac_sha256(b"key", b"The quick brown fox jumps over the lazy dog");
        assert_eq!(
            digest.iter().map(|byte| format!("{byte:02x}")).collect::<String>(),
            "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8"
        );
        assert!(constant_time_equal(&digest, &digest));
        let mut altered = digest;
        altered[31] ^= 1;
        assert!(!constant_time_equal(&digest, &altered));
    }

    #[test]
    fn base64url_rejects_padding_and_invalid_length() {
        assert!(base64url_decode("SGVsbG8").is_ok());
        assert!(base64url_decode("SGVsbG8=").is_err());
        assert!(base64url_decode("A").is_err());
    }
}
