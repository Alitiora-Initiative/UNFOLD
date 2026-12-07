use sha2::{Digest, Sha256};
use sha3::Keccak256;
use zeroize::Zeroizing;

pub fn sha256_hex(input: &[u8]) -> String {
    format!("{:x}", Sha256::digest(input))
}

pub fn keccak256_hex(input: &[u8]) -> String {
    format!("{:x}", Keccak256::digest(input))
}

pub fn temporary_secret() -> Zeroizing<[u8; 32]> {
    Zeroizing::new([0_u8; 32])
}
