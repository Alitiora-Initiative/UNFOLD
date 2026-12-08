use serde::{de::DeserializeOwned, Serialize};
use std::io;
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};

pub const MAGIC: u32 = 0x554E_464C;
pub const VERSION: u8 = 1;
pub const HEADER_LEN: usize = 15;
pub const MAX_PAYLOAD_LEN: usize = 16 * 1024 * 1024;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u16)]
pub enum MessageType {
    Ping = 1,
    SandboxExecute = 2,
    ShellExecute = 3,
    SnapshotCreate = 4,
    SnapshotRestore = 5,
    PtyOpen = 6,
    PtyInput = 7,
    PtyResize = 8,
    PtyClose = 9,
    PtyOutput = 10,
    PtyExit = 11,
    Error = 12,
    CancelExecution = 13,
    Shutdown = 14,
}

impl TryFrom<u16> for MessageType {
    type Error = io::Error;

    fn try_from(value: u16) -> Result<Self, io::Error> {
        match value {
            1 => Ok(Self::Ping),
            2 => Ok(Self::SandboxExecute),
            3 => Ok(Self::ShellExecute),
            4 => Ok(Self::SnapshotCreate),
            5 => Ok(Self::SnapshotRestore),
            6 => Ok(Self::PtyOpen),
            7 => Ok(Self::PtyInput),
            8 => Ok(Self::PtyResize),
            9 => Ok(Self::PtyClose),
            10 => Ok(Self::PtyOutput),
            11 => Ok(Self::PtyExit),
            12 => Ok(Self::Error),
            13 => Ok(Self::CancelExecution),
            14 => Ok(Self::Shutdown),
            _ => Err(io::Error::new(io::ErrorKind::InvalidData, "unregistered UNFOLD IPC message type")),
        }
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Frame {
    pub version: u8,
    pub msg_type: MessageType,
    pub payload: Vec<u8>,
}

impl Frame {
    pub fn new(msg_type: MessageType, payload: Vec<u8>) -> io::Result<Self> {
        if payload.len() > MAX_PAYLOAD_LEN {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "IPC payload exceeds 16 MiB"));
        }
        Ok(Self { version: VERSION, msg_type, payload })
    }

    pub fn encode(&self) -> io::Result<Vec<u8>> {
        if self.version != VERSION {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "unsupported IPC protocol version"));
        }
        if self.payload.len() > MAX_PAYLOAD_LEN {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "IPC payload exceeds 16 MiB"));
        }
        let payload_len = u32::try_from(self.payload.len())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "IPC payload length overflows u32"))?;
        let mut frame = Vec::with_capacity(HEADER_LEN + self.payload.len());
        frame.extend_from_slice(&MAGIC.to_be_bytes());
        frame.push(self.version);
        frame.extend_from_slice(&(self.msg_type as u16).to_be_bytes());
        frame.extend_from_slice(&payload_len.to_be_bytes());
        frame.extend_from_slice(&crc32_ieee(&self.payload).to_be_bytes());
        frame.extend_from_slice(&self.payload);
        Ok(frame)
    }

    pub fn decode(bytes: &[u8]) -> io::Result<Self> {
        if bytes.len() < HEADER_LEN {
            return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "truncated IPC frame header"));
        }
        let magic = u32::from_be_bytes(bytes[0..4].try_into().expect("four-byte slice"));
        if magic != MAGIC {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid IPC frame magic"));
        }
        let version = bytes[4];
        if version != VERSION {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "unsupported IPC protocol version"));
        }
        let msg_type = MessageType::try_from(u16::from_be_bytes([bytes[5], bytes[6]]))?;
        let payload_len = u32::from_be_bytes(bytes[7..11].try_into().expect("four-byte slice")) as usize;
        if payload_len > MAX_PAYLOAD_LEN {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "IPC payload exceeds 16 MiB"));
        }
        if bytes.len() != HEADER_LEN + payload_len {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "IPC frame length does not match header"));
        }
        let expected_crc = u32::from_be_bytes(bytes[11..15].try_into().expect("four-byte slice"));
        let payload = bytes[HEADER_LEN..].to_vec();
        if crc32_ieee(&payload) != expected_crc {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "IPC payload CRC-32 mismatch"));
        }
        Ok(Self { version, msg_type, payload })
    }
}

pub fn crc32_ieee(bytes: &[u8]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for byte in bytes {
        crc ^= u32::from(*byte);
        for _ in 0..8 {
            let mask = 0u32.wrapping_sub(crc & 1);
            crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
        }
    }
    crc ^ 0xFFFF_FFFF
}

pub fn encode_message<T: Serialize>(msg_type: MessageType, value: &T) -> io::Result<Frame> {
    let payload = rmp_serde::to_vec_named(value)
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
    Frame::new(msg_type, payload)
}

pub fn decode_message<T: DeserializeOwned>(frame: &Frame) -> io::Result<T> {
    rmp_serde::from_slice(&frame.payload)
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))
}

pub async fn read_frame<R: AsyncRead + Unpin>(reader: &mut R) -> io::Result<Frame> {
    let mut header = [0u8; HEADER_LEN];
    reader.read_exact(&mut header).await?;
    let magic = u32::from_be_bytes(header[0..4].try_into().expect("four-byte slice"));
    if magic != MAGIC {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid IPC frame magic"));
    }
    if header[4] != VERSION {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "unsupported IPC protocol version"));
    }
    let msg_type = MessageType::try_from(u16::from_be_bytes([header[5], header[6]]))?;
    let payload_len = u32::from_be_bytes(header[7..11].try_into().expect("four-byte slice")) as usize;
    if payload_len > MAX_PAYLOAD_LEN {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "IPC payload exceeds 16 MiB"));
    }
    let expected_crc = u32::from_be_bytes(header[11..15].try_into().expect("four-byte slice"));
    let mut payload = vec![0u8; payload_len];
    reader.read_exact(&mut payload).await?;
    if crc32_ieee(&payload) != expected_crc {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "IPC payload CRC-32 mismatch"));
    }
    Ok(Frame { version: VERSION, msg_type, payload })
}

pub async fn write_frame<W: AsyncWrite + Unpin>(writer: &mut W, frame: &Frame) -> io::Result<()> {
    let bytes = frame.encode()?;
    writer.write_all(&bytes).await?;
    writer.flush().await
}

#[cfg(unix)]
pub async fn bind_unix(path: &std::path::Path) -> io::Result<tokio::net::UnixListener> {
    use std::os::unix::fs::{FileTypeExt, MetadataExt, PermissionsExt};
    if let Some(parent) = path.parent() {
        tokio::fs::create_dir_all(parent).await?;
    }
    match tokio::fs::symlink_metadata(path).await {
        Ok(metadata) => {
            if !metadata.file_type().is_socket() {
                return Err(io::Error::new(io::ErrorKind::AlreadyExists, "IPC path exists and is not a socket"));
            }
            if metadata.uid() != unsafe { libc::geteuid() } {
                return Err(io::Error::new(io::ErrorKind::PermissionDenied, "refusing to replace a Unix socket owned by another user"));
            }
            tokio::fs::remove_file(path).await?;
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let listener = tokio::net::UnixListener::bind(path)?;
    tokio::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600)).await?;
    Ok(listener)
}

#[cfg(unix)]
pub async fn connect_unix(path: &std::path::Path) -> io::Result<tokio::net::UnixStream> {
    tokio::net::UnixStream::connect(path).await
}

#[cfg(windows)]
pub fn create_named_pipe(name: &std::ffi::OsStr, first_instance: bool) -> io::Result<tokio::net::windows::named_pipe::NamedPipeServer> {
    tokio::net::windows::named_pipe::ServerOptions::new()
        .first_pipe_instance(first_instance)
        .reject_remote_clients(true)
        .create(name)
}

#[cfg(windows)]
pub fn connect_named_pipe(name: &std::ffi::OsStr) -> io::Result<tokio::net::windows::named_pipe::NamedPipeClient> {
    tokio::net::windows::named_pipe::ClientOptions::new().open(name)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn stream_reader_and_writer_handle_partial_transport_chunks() {
        let (mut left, mut right) = tokio::io::duplex(7);
        let sent = Frame::new(MessageType::ShellExecute, b"structured-pipeline".to_vec()).expect("frame");
        let sender = tokio::spawn(async move {
            write_frame(&mut left, &sent).await.expect("write frame");
        });
        let received = read_frame(&mut right).await.expect("read frame");
        sender.await.expect("sender task");
        assert_eq!(received, Frame::new(MessageType::ShellExecute, b"structured-pipeline".to_vec()).expect("frame"));
    }

    #[test]
    fn crc_matches_ieee_reference_vectors() {
        assert_eq!(crc32_ieee(b""), 0);
        assert_eq!(crc32_ieee(b"123456789"), 0xCBF4_3926);
    }

    #[test]
    fn frame_round_trip_has_exact_big_endian_header() {
        let frame = Frame::new(MessageType::SandboxExecute, b"abc".to_vec()).expect("valid frame");
        let encoded = frame.encode().expect("encoded");
        assert_eq!(encoded.len(), HEADER_LEN + 3);
        assert_eq!(&encoded[0..4], &[0x55, 0x4E, 0x46, 0x4C]);
        assert_eq!(encoded[4], 1);
        assert_eq!(&encoded[5..7], &[0, 2]);
        assert_eq!(&encoded[7..11], &[0, 0, 0, 3]);
        assert_eq!(u32::from_be_bytes(encoded[11..15].try_into().expect("crc")), 0x3524_41C2);
        assert_eq!(Frame::decode(&encoded).expect("decoded"), frame);
    }

    #[test]
    fn decoder_rejects_unknown_message_truncation_and_crc_corruption() {
        let frame = Frame::new(MessageType::Ping, vec![4, 5, 6]).expect("valid");
        let encoded = frame.encode().expect("encoded");
        assert!(Frame::decode(&encoded[..10]).is_err());
        let mut bad_crc = encoded.clone();
        *bad_crc.last_mut().expect("payload") ^= 1;
        assert_eq!(Frame::decode(&bad_crc).unwrap_err().kind(), io::ErrorKind::InvalidData);
        let mut unknown = encoded;
        unknown[6] = 99;
        assert!(Frame::decode(&unknown).is_err());
    }

    #[test]
    fn cancellation_message_is_registered_and_round_trips() {
        let frame = Frame::new(MessageType::CancelExecution, b"request".to_vec()).expect("valid frame");
        let encoded = frame.encode().expect("encoded");
        assert_eq!(Frame::decode(&encoded).expect("decoded").msg_type, MessageType::CancelExecution);
    }

    #[test]
    fn shutdown_message_is_registered_and_round_trips() {
        let frame = Frame::new(MessageType::Shutdown, vec![0x80]).expect("valid frame");
        let encoded = frame.encode().expect("encoded");
        assert_eq!(Frame::decode(&encoded).expect("decoded").msg_type, MessageType::Shutdown);
        assert_eq!(MessageType::try_from(14).expect("registered"), MessageType::Shutdown);
    }

    #[test]
    fn decoder_rejects_declared_oversize_before_payload_allocation() {
        let mut header = [0u8; HEADER_LEN];
        header[0..4].copy_from_slice(&MAGIC.to_be_bytes());
        header[4] = VERSION;
        header[5..7].copy_from_slice(&1u16.to_be_bytes());
        header[7..11].copy_from_slice(&((MAX_PAYLOAD_LEN as u32) + 1).to_be_bytes());
        assert_eq!(Frame::decode(&header).unwrap_err().kind(), io::ErrorKind::InvalidData);
    }
}
