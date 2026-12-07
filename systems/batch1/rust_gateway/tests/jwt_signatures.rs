use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{SystemTime, UNIX_EPOCH};
use unfold_rust_gateway::{JwtVerifier, JwtVerifyError};

fn temporary_directory(name: &str) -> PathBuf {
    let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let directory = std::env::temp_dir().join(format!(
        "unfold-{name}-{}-{nonce}", std::process::id()
    ));
    fs::create_dir(&directory).unwrap();
    directory
}

fn command(args: &[&str]) {
    let status = Command::new("openssl").args(args).status().unwrap();
    assert!(status.success(), "OpenSSL key-generation command failed");
}

fn sign(private_key: &Path, message: &[u8]) -> Vec<u8> {
    let mut child = Command::new("openssl")
        .args(["dgst", "-sha256", "-sign", private_key.to_str().unwrap()])
        .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::piped())
        .spawn().unwrap();
    child.stdin.as_mut().unwrap().write_all(message).unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success(), "OpenSSL signing command failed");
    output.stdout
}

fn der_to_jose(der: &[u8]) -> [u8; 64] {
    assert_eq!(der[0], 0x30);
    let mut cursor = 2usize;
    let mut output = [0u8; 64];
    for half in 0..2 {
        assert_eq!(der[cursor], 0x02);
        cursor += 1;
        let length = der[cursor] as usize;
        cursor += 1;
        let mut integer = &der[cursor..cursor + length];
        cursor += length;
        while integer.len() > 32 && integer[0] == 0 { integer = &integer[1..]; }
        assert!(integer.len() <= 32);
        let offset = half * 32 + 32 - integer.len();
        output[offset..half * 32 + 32].copy_from_slice(integer);
    }
    assert_eq!(cursor, der.len());
    output
}

fn base64url(bytes: &[u8]) -> String {
    const TABLE: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    let mut output = String::with_capacity((bytes.len() * 4).div_ceil(3));
    let mut index = 0;
    while index + 3 <= bytes.len() {
        let value = ((bytes[index] as u32) << 16)
            | ((bytes[index + 1] as u32) << 8) | bytes[index + 2] as u32;
        output.push(TABLE[((value >> 18) & 63) as usize] as char);
        output.push(TABLE[((value >> 12) & 63) as usize] as char);
        output.push(TABLE[((value >> 6) & 63) as usize] as char);
        output.push(TABLE[(value & 63) as usize] as char);
        index += 3;
    }
    let remaining = bytes.len() - index;
    if remaining == 1 {
        let value = (bytes[index] as u32) << 16;
        output.push(TABLE[((value >> 18) & 63) as usize] as char);
        output.push(TABLE[((value >> 12) & 63) as usize] as char);
    } else if remaining == 2 {
        let value = ((bytes[index] as u32) << 16) | ((bytes[index + 1] as u32) << 8);
        output.push(TABLE[((value >> 18) & 63) as usize] as char);
        output.push(TABLE[((value >> 12) & 63) as usize] as char);
        output.push(TABLE[((value >> 6) & 63) as usize] as char);
    }
    output
}

fn verify_algorithm(algorithm: &str) {
    let directory = temporary_directory(algorithm.to_lowercase().as_str());
    let private = directory.join("signing-key.pem");
    let public = directory.join("verification-key.pem");
    if algorithm == "RS256" {
        command(&[
            "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
            "-out", private.to_str().unwrap(),
        ]);
    } else {
        command(&[
            "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-out", private.to_str().unwrap(),
        ]);
    }
    command(&[
        "pkey", "-in", private.to_str().unwrap(), "-pubout",
        "-out", public.to_str().unwrap(),
    ]);
    let public_pem = fs::read(&public).unwrap();
    let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_secs();
    let header = base64url(format!(r#"{{"alg":"{algorithm}","typ":"JWT"}}"#).as_bytes());
    let payload = base64url(format!(
        r#"{{"iss":"https://auth.example.invalid","aud":["authenticated"],"sub":"7e2f9f6a-8d23-4f91-91ab-3c11cba4ed72","iat":{now},"exp":{}}}"#,
        now + 300
    ).as_bytes());
    let signing_input = format!("{header}.{payload}");
    let signature = sign(&private, signing_input.as_bytes());
    let signature = if algorithm == "ES256" { der_to_jose(&signature).to_vec() } else { signature };
    let token = format!("{signing_input}.{}", base64url(&signature));
    let verifier = JwtVerifier::new(
        public_pem, "https://auth.example.invalid".into(), "authenticated".into()
    ).unwrap();
    let claims = verifier.verify(&token).unwrap();
    assert_eq!(claims.subject, "7e2f9f6a-8d23-4f91-91ab-3c11cba4ed72");

    let altered_payload = base64url(format!(
        r#"{{"iss":"https://auth.example.invalid","aud":["authenticated"],"sub":"8e2f9f6a-8d23-4f91-91ab-3c11cba4ed72","iat":{now},"exp":{}}}"#,
        now + 300
    ).as_bytes());
    let changed = format!("{header}.{altered_payload}.{}", base64url(&signature));
    assert_eq!(verifier.verify(&changed), Err(JwtVerifyError::InvalidSignature));
    fs::remove_dir_all(directory).unwrap();
}

#[test]
fn verifies_rs256_signature_and_rejects_payload_tampering() {
    verify_algorithm("RS256");
}

#[test]
fn verifies_es256_jose_raw_signature_and_rejects_payload_tampering() {
    verify_algorithm("ES256");
}
