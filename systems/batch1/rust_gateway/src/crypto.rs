use std::ffi::{c_int, c_char, c_void, CStr};
use std::ptr;

#[repr(C)]
struct Bio { _opaque: [u8; 0] }
#[repr(C)]
struct EvpPkey { _opaque: [u8; 0] }
#[repr(C)]
struct EvpMdCtx { _opaque: [u8; 0] }
#[repr(C)]
struct EvpPkeyCtx { _opaque: [u8; 0] }
#[repr(C)]
struct EvpMd { _opaque: [u8; 0] }

#[link(name = "crypto")]
unsafe extern "C" {
    fn BIO_new_mem_buf(buffer: *const c_void, length: c_int) -> *mut Bio;
    fn BIO_free(bio: *mut Bio) -> c_int;
    fn PEM_read_bio_PUBKEY(
        bio: *mut Bio, key: *mut *mut EvpPkey,
        password_cb: *mut c_void, user_data: *mut c_void,
    ) -> *mut EvpPkey;
    fn EVP_PKEY_free(key: *mut EvpPkey);
    fn EVP_PKEY_is_a(key: *const EvpPkey, key_type: *const c_char) -> c_int;
    fn EVP_PKEY_get_bits(key: *const EvpPkey) -> c_int;
    fn EVP_PKEY_get_utf8_string_param(
        key: *const EvpPkey, name: *const c_char,
        value: *mut c_char, value_size: usize, return_size: *mut usize,
    ) -> c_int;
    fn EVP_MD_CTX_new() -> *mut EvpMdCtx;
    fn EVP_MD_CTX_free(context: *mut EvpMdCtx);
    fn EVP_sha256() -> *const EvpMd;
    fn EVP_DigestVerifyInit(
        context: *mut EvpMdCtx, key_context: *mut *mut EvpPkeyCtx,
        digest: *const EvpMd, engine: *mut c_void, key: *mut EvpPkey,
    ) -> c_int;
    fn EVP_DigestVerify(
        context: *mut EvpMdCtx, signature: *const u8, signature_len: usize,
        message: *const u8, message_len: usize,
    ) -> c_int;
}

struct OpenSslKey(*mut EvpPkey);
impl Drop for OpenSslKey {
    fn drop(&mut self) { unsafe { EVP_PKEY_free(self.0); } }
}
struct OpenSslContext(*mut EvpMdCtx);
impl Drop for OpenSslContext {
    fn drop(&mut self) { unsafe { EVP_MD_CTX_free(self.0); } }
}
struct OpenSslBio(*mut Bio);
impl Drop for OpenSslBio {
    fn drop(&mut self) { unsafe { BIO_free(self.0); } }
}

fn der_integer(raw: &[u8]) -> Result<Vec<u8>, String> {
    if raw.len() != 32 { return Err("ES256 signature integers must be 32 bytes".into()); }
    let first = raw.iter().position(|byte| *byte != 0).unwrap_or(31);
    let significant = &raw[first..];
    let needs_zero = significant[0] & 0x80 != 0;
    let mut encoded = Vec::with_capacity(significant.len() + 3);
    encoded.push(0x02);
    encoded.push((significant.len() + usize::from(needs_zero)) as u8);
    if needs_zero { encoded.push(0); }
    encoded.extend_from_slice(significant);
    Ok(encoded)
}

fn es256_der(signature: &[u8]) -> Result<Vec<u8>, String> {
    if signature.len() != 64 { return Err("ES256 requires a 64-byte JOSE signature".into()); }
    let r = der_integer(&signature[..32])?;
    let s = der_integer(&signature[32..])?;
    let body_len = r.len() + s.len();
    if body_len > 127 { return Err("invalid ES256 signature DER length".into()); }
    let mut result = Vec::with_capacity(body_len + 2);
    result.push(0x30);
    result.push(body_len as u8);
    result.extend_from_slice(&r);
    result.extend_from_slice(&s);
    Ok(result)
}

pub fn verify_signature(
    algorithm: &str,
    signing_input: &[u8],
    signature: &[u8],
    public_key_pem: &[u8],
) -> Result<(), String> {
    if signing_input.is_empty() || signing_input.len() > 32_768
        || public_key_pem.is_empty() || public_key_pem.len() > 16_384
    {
        return Err("JWT verification input exceeds configured bounds".into());
    }
    let encoded_signature = match algorithm {
        "RS256" => signature.to_vec(),
        "ES256" => es256_der(signature)?,
        _ => return Err("JWT algorithm is not allow-listed".into()),
    };
    if encoded_signature.len() > 1024 {
        return Err("JWT signature exceeds configured bounds".into());
    }
    let pem_len = c_int::try_from(public_key_pem.len())
        .map_err(|_| "public key is too large")?;
    let bio_ptr = unsafe {
        BIO_new_mem_buf(public_key_pem.as_ptr().cast::<c_void>(), pem_len)
    };
    if bio_ptr.is_null() { return Err("OpenSSL could not read the public key".into()); }
    let bio = OpenSslBio(bio_ptr);
    let key_ptr = unsafe {
        PEM_read_bio_PUBKEY(bio.0, ptr::null_mut(), ptr::null_mut(), ptr::null_mut())
    };
    if key_ptr.is_null() { return Err("public key PEM is invalid".into()); }
    let key = OpenSslKey(key_ptr);
    let key_is_valid = if algorithm == "RS256" {
        unsafe {
            EVP_PKEY_is_a(key.0, b"RSA\\0".as_ptr().cast()) == 1
                && EVP_PKEY_get_bits(key.0) >= 2048
        }
    } else {
        let is_p256 = unsafe {
            EVP_PKEY_is_a(key.0, b"EC\\0".as_ptr().cast()) == 1
                && EVP_PKEY_get_bits(key.0) == 256
        };
        if !is_p256 { false } else {
            let mut group = [0 as c_char; 64];
            let mut written = 0usize;
            let read_group = unsafe {
                EVP_PKEY_get_utf8_string_param(
                    key.0, b"group\\0".as_ptr().cast(),
                    group.as_mut_ptr(), group.len(), &mut written,
                )
            };
            if read_group != 1 { false } else {
                let name = unsafe { CStr::from_ptr(group.as_ptr()) }.to_bytes();
                name == b"prime256v1" || name == b"P-256"
            }
        }
    };
    if !key_is_valid {
        return Err("JWT public key type or curve does not match the selected algorithm".into());
    }
    let context_ptr = unsafe { EVP_MD_CTX_new() };
    if context_ptr.is_null() { return Err("OpenSSL could not allocate a verifier".into()); }
    let context = OpenSslContext(context_ptr);
    let initialized = unsafe {
        EVP_DigestVerifyInit(
            context.0, ptr::null_mut(), EVP_sha256(), ptr::null_mut(), key.0,
        )
    };
    if initialized != 1 { return Err("public key is incompatible with JWT algorithm".into()); }
    let verified = unsafe {
        EVP_DigestVerify(
            context.0, encoded_signature.as_ptr(), encoded_signature.len(),
            signing_input.as_ptr(), signing_input.len(),
        )
    };
    if verified != 1 { return Err("JWT signature verification failed".into()); }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::{der_integer, es256_der};

    #[test]
    fn converts_jose_ecdsa_signature_to_der_positive_integers() {
        let mut signature = [0u8; 64];
        signature[0] = 0x80;
        signature[32] = 0x81;
        let der = es256_der(&signature).unwrap();
        assert_eq!(der[0], 0x30);
        assert_eq!(der[2], 0x02);
        assert_eq!(der[4], 0);
        assert_eq!(der[37], 0x02);
        assert_eq!(der[39], 0);
    }

    #[test]
    fn strips_only_significant_integer_prefix() {
        let mut raw = [0u8; 32];
        raw[30] = 1;
        raw[31] = 2;
        let encoded = der_integer(&raw).unwrap();
        assert_eq!(encoded, [0x02, 2, 1, 2]);
    }
}
