use sha2::{Digest, Sha256};
use sha3::Keccak256;
use zeroize::Zeroizing;

const HEX_DIGITS: &[u8; 16] = b"0123456789abcdef";

fn encode_hex(bytes: &[u8]) -> String {
    let mut output = String::with_capacity(bytes.len() * 2);
    for byte in bytes {
        output.push(HEX_DIGITS[(byte >> 4) as usize] as char);
        output.push(HEX_DIGITS[(byte & 0x0f) as usize] as char);
    }
    output
}

pub fn sha256_hex(input: &[u8]) -> String {
    encode_hex(&Sha256::digest(input))
}

pub fn keccak256_hex(input: &[u8]) -> String {
    encode_hex(&Keccak256::digest(input))
}

pub fn temporary_secret() -> Zeroizing<[u8; 32]> {
    Zeroizing::new([0_u8; 32])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hex_encoder_uses_lowercase_and_preserves_leading_zeroes() {
        assert_eq!(encode_hex(&[0x00, 0x0a, 0xab, 0xff]), "000aabff");
    }
}
