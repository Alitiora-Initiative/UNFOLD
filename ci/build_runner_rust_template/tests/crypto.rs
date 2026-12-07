use ed25519_dalek::{Signature, VerifyingKey};
use unfold_rust_crypto_template::{keccak256_hex, sha256_hex, temporary_secret};

fn from_hex<const N: usize>(value: &str) -> [u8; N] {
    let mut output = [0_u8; N];
    for (index, byte) in output.iter_mut().enumerate() {
        *byte = u8::from_str_radix(&value[index * 2..index * 2 + 2], 16).unwrap();
    }
    output
}

#[test]
fn known_sha256_and_keccak_vectors() {
    assert_eq!(
        sha256_hex(b"abc"),
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    );
    assert_eq!(
        keccak256_hex(b""),
        "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    );
}

#[test]
fn verifies_rfc8032_ed25519_vector() {
    let public_key = from_hex::<32>(
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
    );
    let signature_bytes = from_hex::<64>(
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    );
    let key = VerifyingKey::from_bytes(&public_key).unwrap();
    let signature = Signature::from_bytes(&signature_bytes);
    key.verify_strict(&[0x72], &signature).unwrap();
}

#[test]
fn zeroizing_secret_wrapper_is_available() {
    let secret = temporary_secret();
    assert_eq!(secret.len(), 32);
}
