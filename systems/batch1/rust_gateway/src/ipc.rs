pub const MAGIC: u32 = 0x554E_464C;
pub const VERSION: u8 = 1;
pub const HEADER_SIZE: usize = 15;
pub const MAX_PAYLOAD: usize = 16_777_216;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Frame {
    pub service_id: u16,
    pub payload: Vec<u8>,
}

pub fn crc32_iso_hdlc(parts: &[&[u8]]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for part in parts {
        for byte in *part {
            crc ^= *byte as u32;
            for _ in 0..8 {
                let mask = 0u32.wrapping_sub(crc & 1);
                crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
            }
        }
    }
    !crc
}

pub fn encode(service_id: u16, payload: &[u8]) -> Result<Vec<u8>, String> {
    if service_id == 0 || payload.len() > MAX_PAYLOAD {
        return Err("invalid IPC service ID or payload length".into());
    }
    let payload_len = u32::try_from(payload.len()).map_err(|_| "IPC payload too large")?;
    let mut frame = vec![0u8; HEADER_SIZE + payload.len()];
    frame[0..4].copy_from_slice(&MAGIC.to_be_bytes());
    frame[4] = VERSION;
    frame[5..7].copy_from_slice(&service_id.to_be_bytes());
    frame[7..11].copy_from_slice(&payload_len.to_be_bytes());
    frame[HEADER_SIZE..].copy_from_slice(payload);
    let checksum = crc32_iso_hdlc(&[&frame[..11], payload]);
    frame[11..15].copy_from_slice(&checksum.to_be_bytes());
    Ok(frame)
}

pub fn decode(frame: &[u8]) -> Result<Frame, String> {
    if frame.len() < HEADER_SIZE || u32::from_be_bytes(frame[0..4].try_into().unwrap()) != MAGIC
        || frame[4] != VERSION
    {
        return Err("invalid IPC magic, version or truncated header".into());
    }
    let service_id = u16::from_be_bytes(frame[5..7].try_into().unwrap());
    let payload_len = u32::from_be_bytes(frame[7..11].try_into().unwrap()) as usize;
    if service_id == 0 || payload_len > MAX_PAYLOAD
        || frame.len() != HEADER_SIZE + payload_len
    {
        return Err("invalid IPC service ID or frame length".into());
    }
    let expected = u32::from_be_bytes(frame[11..15].try_into().unwrap());
    let actual = crc32_iso_hdlc(&[&frame[..11], &frame[HEADER_SIZE..]]);
    if expected != actual { return Err("IPC CRC32 mismatch".into()); }
    Ok(Frame { service_id, payload: frame[HEADER_SIZE..].to_vec() })
}

#[cfg(test)]
mod tests {
    use super::{decode, encode};

    #[test]
    fn round_trips_protocol_fixture() {
        let frame = encode(4, b"job-8a3f").unwrap();
        let decoded = decode(&frame).unwrap();
        assert_eq!(decoded.service_id, 4);
        assert_eq!(decoded.payload, b"job-8a3f");
    }

    #[test]
    fn uses_standard_crc32_iso_hdlc_known_answer() {
        assert_eq!(super::crc32_iso_hdlc(&[b"123456789"]), 0xCBF43926);
    }

    #[test]
    fn rejects_corruption_and_partial_frames() {
        let mut frame = encode(1, b"owner-9").unwrap();
        assert!(decode(&frame[..10]).is_err());
        let final_byte = frame.len() - 1;
        frame[final_byte] ^= 0x80;
        assert!(decode(&frame).is_err());
    }
}
