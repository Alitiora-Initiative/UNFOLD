use sha2::{Digest, Sha256};
use sha3::Keccak256;
use zeroize::Zeroizing;

fn encode_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        output.push(HEX[(byte >> 4) as usize] as char);
        output.push(HEX[(byte & 0x0f) as usize] as char);
    }
    output
}

pub fn sha256_hex(input: &[u8]) -> String {
    let digest = Sha256::digest(input);
    encode_hex(&digest)
}

pub fn keccak256_hex(input: &[u8]) -> String {
    let digest = Keccak256::digest(input);
    encode_hex(&digest)
}

pub fn temporary_secret() -> Zeroizing<[u8; 32]> {
    Zeroizing::new([0_u8; 32])
}
