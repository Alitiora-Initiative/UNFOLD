pub const HEADER_SIZE: usize = 15;
pub const MAX_PAYLOAD: usize = 4 * 1024 * 1024;
const MAGIC: &[u8; 4] = b"UNFL";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Frame<'a> {
    pub service_id: u16,
    pub payload: &'a [u8],
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum FrameError { InvalidHeader, UnsupportedVersion, PayloadTooLarge, ChecksumMismatch }

pub fn crc32(payload: &[u8]) -> u32 {
    let mut crc = 0xffff_ffff_u32;
    for byte in payload {
        crc ^= u32::from(*byte);
        for _ in 0..8 {
            let mask = 0_u32.wrapping_sub(crc & 1);
            crc = (crc >> 1) ^ (0xedb8_8320 & mask);
        }
    }
    crc ^ 0xffff_ffff
}

pub fn encode(service_id: u16, payload: &[u8]) -> Result<Vec<u8>, FrameError> {
    if payload.len() > MAX_PAYLOAD { return Err(FrameError::PayloadTooLarge); }
    let length = u32::try_from(payload.len()).map_err(|_| FrameError::PayloadTooLarge)?;
    let mut output = Vec::with_capacity(HEADER_SIZE + payload.len());
    output.extend_from_slice(MAGIC);
    output.push(1);
    output.extend_from_slice(&service_id.to_be_bytes());
    output.extend_from_slice(&length.to_be_bytes());
    output.extend_from_slice(&crc32(payload).to_be_bytes());
    output.extend_from_slice(payload);
    Ok(output)
}

pub fn decode(input: &[u8]) -> Result<Option<(Frame<'_>, usize)>, FrameError> {
    if input.len() < HEADER_SIZE { return Ok(None); }
    if &input[0..4] != MAGIC { return Err(FrameError::InvalidHeader); }
    if input[4] != 1 { return Err(FrameError::UnsupportedVersion); }
    let service_id = u16::from_be_bytes([input[5], input[6]]);
    let length = u32::from_be_bytes(input[7..11].try_into().map_err(|_| FrameError::InvalidHeader)?) as usize;
    if length > MAX_PAYLOAD { return Err(FrameError::PayloadTooLarge); }
    let total = HEADER_SIZE.checked_add(length).ok_or(FrameError::PayloadTooLarge)?;
    if input.len() < total { return Ok(None); }
    let expected = u32::from_be_bytes(input[11..15].try_into().map_err(|_| FrameError::InvalidHeader)?);
    let payload = &input[HEADER_SIZE..total];
    if crc32(payload) != expected { return Err(FrameError::ChecksumMismatch); }
    Ok(Some((Frame { service_id, payload }, total)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wire_format_round_trips_and_preserves_partial_streams() {
        let first = encode(2, b"job-payload").unwrap();
        let mut stream = first[..8].to_vec();
        assert_eq!(decode(&stream).unwrap(), None);
        stream.extend_from_slice(&first[8..]);
        let (frame, consumed) = decode(&stream).unwrap().unwrap();
        assert_eq!(frame.service_id, 2);
        assert_eq!(frame.payload, b"job-payload");
        assert_eq!(consumed, first.len());
    }

    #[test]
    fn crc_mismatch_is_rejected() {
        let mut frame = encode(5, b"snapshot").unwrap();
        *frame.last_mut().unwrap() ^= 1;
        assert_eq!(decode(&frame), Err(FrameError::ChecksumMismatch));
    }
}
