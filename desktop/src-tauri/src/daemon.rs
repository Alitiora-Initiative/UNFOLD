use serde::{Deserialize, Serialize};
use std::{
    fs::{self, OpenOptions},
    io::{self, Read, Write},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc as std_mpsc, Mutex,
    },
    thread,
    time::{Duration, Instant},
};
use tauri::Manager;

const IPC_MAGIC: u32 = 0x554E_464C;
const IPC_VERSION: u8 = 1;
const IPC_HEADER_LEN: usize = 15;
const IPC_MAX_CONTROL_PAYLOAD: usize = 4096;
const MSG_PING: u16 = 1;
const MSG_SHUTDOWN: u16 = 14;
const RUNNER_CONFIGURATION_ENV: &[&str] = &[
    "UNFOLD_SANDBOX_ROOTFS",
    "UNFOLD_SANDBOX_ROOTFS_DEFAULT",
    "UNFOLD_SANDBOX_ROOTFS_NATIVE",
    "UNFOLD_SANDBOX_ROOTFS_GO",
    "UNFOLD_SANDBOX_ROOTFS_DOTNET",
    "UNFOLD_SANDBOX_ROOTFS_RUST",
    "UNFOLD_SANDBOX_ROOTFS_TYPESCRIPT",
    "UNFOLD_SANDBOX_ROOTFS_SOLIDITY",
    "UNFOLD_CGROUP_ROOT",
    "UNFOLD_REQUIRE_CGROUP_V2",
    "UNFOLD_SANDBOX_UID",
    "UNFOLD_SANDBOX_GID",
];

#[derive(Clone)]
pub(crate) enum CoreEndpoint {
    #[cfg(unix)]
    Unix(PathBuf),
    #[cfg(windows)]
    NamedPipe(String),
}

#[derive(Serialize)]
struct PingRequest<'a> {
    nonce: &'a str,
}

#[derive(Deserialize)]
struct CoreReply {
    result: String,
    #[serde(default)]
    nonce: String,
    #[serde(default)]
    protocol_version: u8,
    #[serde(default)]
    daemon: String,
}

#[derive(Serialize)]
pub struct CoreEngineStatus {
    pub ipc_ready: bool,
    pub process_id: Option<u32>,
    pub protocol_version: Option<u8>,
    pub daemon: Option<String>,
    pub error: Option<String>,
}

pub struct CoreDaemonProcess {
    child: Mutex<Child>,
    endpoint: CoreEndpoint,
    #[cfg(unix)]
    runtime_dir: PathBuf,
    stopped: AtomicBool,
}

impl CoreDaemonProcess {
    pub fn start(app: &tauri::App) -> Result<Self, Box<dyn std::error::Error>> {
        let resources = app.path().resource_dir()?;
        let core_dir = resources.join("unfold-core");
        let daemon_name = if cfg!(windows) {
            "unfold-core-daemon.exe"
        } else {
            "unfold-core-daemon"
        };
        let launcher_name = if cfg!(windows) {
            "unfold-sandbox-exec.exe"
        } else {
            "unfold-sandbox-exec"
        };
        let daemon_path = core_dir.join(daemon_name);
        let launcher_path = core_dir.join(launcher_name);
        require_regular_file(&daemon_path, "UNFOLD core daemon")?;
        require_regular_file(&launcher_path, "UNFOLD sandbox launcher")?;

        let data_dir = app.path().app_data_dir()?.join("core");
        ensure_private_directory(&data_dir)?;
        let database_path = data_dir.join("snapshots.sqlite3");
        let log_path = data_dir.join("daemon.log");
        let log = private_append_file(&log_path)?;
        let stdout = log.try_clone()?;
        let nonce = random_hex(16)?;

        #[cfg(unix)]
        let (endpoint, runtime_dir) = {
            let runtime_dir = std::env::temp_dir().join(format!(
                "unfold-core-{}-{}",
                std::process::id(),
                &nonce[..16]
            ));
            let mut builder = fs::DirBuilder::new();
            #[cfg(unix)]
            {
                use std::os::unix::fs::DirBuilderExt;
                builder.mode(0o700);
            }
            builder.create(&runtime_dir)?;
            set_private_directory_permissions(&runtime_dir)?;
            let endpoint = CoreEndpoint::Unix(runtime_dir.join("s"));
            (endpoint, runtime_dir)
        };

        #[cfg(windows)]
        let endpoint = CoreEndpoint::NamedPipe(format!(
            r"\\.\pipe\unfold-core-{}-{}",
            std::process::id(),
            &nonce[..16]
        ));

        let mut command = Command::new(&daemon_path);
        command
            .env_clear()
            .env("UNFOLD_CORE_DATABASE", &database_path)
            .env("UNFOLD_SANDBOX_EXEC", &launcher_path)
            .env("RUST_LOG", "info")
            .stdin(Stdio::null())
            .stdout(Stdio::from(stdout))
            .stderr(Stdio::from(log));
        for key in RUNNER_CONFIGURATION_ENV {
            if let Some(value) = std::env::var_os(key) {
                command.env(key, value);
            }
        }
        #[cfg(windows)]
        if let Some(system_root) = std::env::var_os("SystemRoot") {
            command.env("SystemRoot", system_root);
        }

        match &endpoint {
            #[cfg(unix)]
            CoreEndpoint::Unix(path) => {
                command.env("UNFOLD_CORE_SOCKET", path);
            }
            #[cfg(windows)]
            CoreEndpoint::NamedPipe(name) => {
                command.env("UNFOLD_CORE_PIPE", name);
            }
        }

        let child_result = command.spawn();
        #[cfg(unix)]
        if child_result.is_err() {
            cleanup_runtime_directory(&runtime_dir);
        }
        let child = child_result?;
        let process = Self {
            child: Mutex::new(child),
            endpoint,
            #[cfg(unix)]
            runtime_dir,
            stopped: AtomicBool::new(false),
        };
        process.wait_until_ready(Duration::from_secs(20))?;
        Ok(process)
    }

    fn wait_until_ready(&self, timeout: Duration) -> io::Result<()> {
        let deadline = Instant::now() + timeout;
        let mut last_error = String::from("daemon has not opened its IPC endpoint");
        loop {
            {
                let mut child = self
                    .child
                    .lock()
                    .map_err(|_| io::Error::other("core daemon process lock is poisoned"))?;
                if let Some(status) = child.try_wait()? {
                    return Err(io::Error::other(format!(
                        "UNFOLD core daemon exited during startup ({status}); see the local daemon log"
                    )));
                }
            }
            match self.ping() {
                Ok(_) => return Ok(()),
                Err(error) => last_error = error.to_string(),
            }
            if Instant::now() >= deadline {
                return Err(io::Error::other(format!(
                    "UNFOLD core daemon did not become ready: {last_error}"
                )));
            }
            thread::sleep(Duration::from_millis(150));
        }
    }

    fn ping(&self) -> io::Result<CoreReply> {
        let nonce = random_hex(12)?;
        let payload = rmp_serde::to_vec_named(&PingRequest { nonce: &nonce })
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
        let (message_type, response) = self.exchange(MSG_PING, &payload)?;
        if message_type != MSG_PING {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "core daemon returned an unexpected IPC message type",
            ));
        }
        let reply: CoreReply = rmp_serde::from_slice(&response)
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
        if reply.result != "pong"
            || reply.nonce != nonce
            || reply.protocol_version != IPC_VERSION
            || reply.daemon != "unfold-core"
        {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "core daemon ping response did not match the request or protocol",
            ));
        }
        Ok(reply)
    }

    fn exchange(&self, message_type: u16, payload: &[u8]) -> io::Result<(u16, Vec<u8>)> {
        exchange_endpoint(&self.endpoint, message_type, payload)
    }

    pub(crate) fn endpoint(&self) -> CoreEndpoint {
        self.endpoint.clone()
    }

    pub fn status(&self) -> CoreEngineStatus {
        let process_id = match self.child.lock() {
            Ok(mut child) => match child.try_wait() {
                Ok(None) => Some(child.id()),
                Ok(Some(_)) => None,
                Err(error) => {
                    return CoreEngineStatus {
                        ipc_ready: false,
                        process_id: None,
                        protocol_version: None,
                        daemon: None,
                        error: Some(format!("could not inspect core daemon process: {error}")),
                    };
                }
            },
            Err(_) => {
                return CoreEngineStatus {
                    ipc_ready: false,
                    process_id: None,
                    protocol_version: None,
                    daemon: None,
                    error: Some("core daemon process state is unavailable".into()),
                };
            }
        };
        if process_id.is_none() {
            return CoreEngineStatus {
                ipc_ready: false,
                process_id: None,
                protocol_version: None,
                daemon: None,
                error: Some("core daemon process is not running".into()),
            };
        }
        match self.ping() {
            Ok(reply) => CoreEngineStatus {
                ipc_ready: true,
                process_id,
                protocol_version: Some(reply.protocol_version),
                daemon: Some(reply.daemon),
                error: None,
            },
            Err(error) => CoreEngineStatus {
                ipc_ready: false,
                process_id,
                protocol_version: None,
                daemon: None,
                error: Some(format!("core daemon IPC health check failed: {error}")),
            },
        }
    }

    pub fn stop(&self) {
        self.stop_inner();
    }

    fn stop_inner(&self) {
        if self.stopped.swap(true, Ordering::AcqRel) {
            return;
        }

        let endpoint = self.endpoint.clone();
        let (sender, receiver) = std_mpsc::sync_channel(1);
        let shutdown_payload = vec![0x80];
        thread::spawn(move || {
            let result = exchange_endpoint(&endpoint, MSG_SHUTDOWN, &shutdown_payload);
            let _ = sender.send(result);
        });
        if let Ok(Ok((message_type, response))) = receiver.recv_timeout(Duration::from_secs(2)) {
            if message_type == MSG_SHUTDOWN {
                let _ = rmp_serde::from_slice::<CoreReply>(&response);
            }
        }

        if let Ok(mut child) = self.child.lock() {
            let deadline = Instant::now() + Duration::from_secs(12);
            loop {
                match child.try_wait() {
                    Ok(Some(_)) => break,
                    Ok(None) if Instant::now() < deadline => {
                        thread::sleep(Duration::from_millis(100))
                    }
                    _ => {
                        let _ = child.kill();
                        let _ = child.wait();
                        break;
                    }
                }
            }
        }

        #[cfg(unix)]
        cleanup_runtime_directory(&self.runtime_dir);
    }
}

impl Drop for CoreDaemonProcess {
    fn drop(&mut self) {
        self.stop_inner();
    }
}

fn require_regular_file(path: &Path, label: &str) -> io::Result<()> {
    let metadata = fs::symlink_metadata(path).map_err(|_| {
        io::Error::new(
            io::ErrorKind::NotFound,
            format!("{label} is missing from the desktop bundle"),
        )
    })?;
    if !metadata.file_type().is_file() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("{label} must be a regular, non-symlink file"),
        ));
    }
    Ok(())
}

fn ensure_private_directory(path: &Path) -> io::Result<()> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_dir() => {}
        Ok(_) => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "core data path is not a real directory",
            ))
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {
            if let Some(parent) = path.parent() {
                fs::create_dir_all(parent)?;
            }
            let mut builder = fs::DirBuilder::new();
            #[cfg(unix)]
            {
                use std::os::unix::fs::DirBuilderExt;
                builder.mode(0o700);
            }
            builder.create(path)?;
        }
        Err(error) => return Err(error),
    }
    set_private_directory_permissions(path)
}

fn set_private_directory_permissions(path: &Path) -> io::Result<()> {
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o700))?;
    }
    #[cfg(not(unix))]
    let _ = path;
    Ok(())
}

fn private_append_file(path: &Path) -> io::Result<std::fs::File> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_file() => {}
        Ok(_) => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "core daemon log must be a regular file",
            ))
        }
        Err(error) if error.kind() == io::ErrorKind::NotFound => {}
        Err(error) => return Err(error),
    }
    let mut options = OpenOptions::new();
    options.create(true).append(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let file = options.open(path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mut permissions = file.metadata()?.permissions();
        permissions.set_mode(0o600);
        file.set_permissions(permissions)?;
    }
    Ok(file)
}

fn random_hex(bytes: usize) -> io::Result<String> {
    let mut random = vec![0u8; bytes];
    getrandom::getrandom(&mut random).map_err(|error| io::Error::other(error.to_string()))?;
    Ok(random.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn exchange_endpoint(
    endpoint: &CoreEndpoint,
    message_type: u16,
    payload: &[u8],
) -> io::Result<(u16, Vec<u8>)> {
    let request = encode_frame(message_type, payload)?;
    match endpoint {
        #[cfg(unix)]
        CoreEndpoint::Unix(path) => {
            use std::os::unix::net::UnixStream;
            let mut stream = UnixStream::connect(path)?;
            stream.set_read_timeout(Some(Duration::from_secs(2)))?;
            stream.set_write_timeout(Some(Duration::from_secs(2)))?;
            exchange_stream(&mut stream, &request)
        }
        #[cfg(windows)]
        CoreEndpoint::NamedPipe(name) => {
            let mut stream = OpenOptions::new().read(true).write(true).open(name)?;
            exchange_stream(&mut stream, &request)
        }
    }
}

fn encode_frame(message_type: u16, payload: &[u8]) -> io::Result<Vec<u8>> {
    if payload.len() > IPC_MAX_CONTROL_PAYLOAD {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "control IPC payload exceeds 4 KiB",
        ));
    }
    let payload_len = u32::try_from(payload.len())
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "IPC payload length overflow"))?;
    let mut frame = Vec::with_capacity(IPC_HEADER_LEN + payload.len());
    frame.extend_from_slice(&IPC_MAGIC.to_be_bytes());
    frame.push(IPC_VERSION);
    frame.extend_from_slice(&message_type.to_be_bytes());
    frame.extend_from_slice(&payload_len.to_be_bytes());
    frame.extend_from_slice(&crc32_ieee(payload).to_be_bytes());
    frame.extend_from_slice(payload);
    Ok(frame)
}

fn exchange_stream<S: Read + Write>(stream: &mut S, request: &[u8]) -> io::Result<(u16, Vec<u8>)> {
    stream.write_all(request)?;
    stream.flush()?;
    let mut header = [0u8; IPC_HEADER_LEN];
    stream.read_exact(&mut header)?;
    let magic = u32::from_be_bytes(header[0..4].try_into().expect("fixed IPC header"));
    if magic != IPC_MAGIC || header[4] != IPC_VERSION {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "core daemon returned an invalid IPC header",
        ));
    }
    let message_type = u16::from_be_bytes([header[5], header[6]]);
    let payload_len =
        u32::from_be_bytes(header[7..11].try_into().expect("fixed IPC header")) as usize;
    if payload_len > IPC_MAX_CONTROL_PAYLOAD {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "core daemon control response exceeded 4 KiB",
        ));
    }
    let expected_crc = u32::from_be_bytes(header[11..15].try_into().expect("fixed IPC header"));
    let mut payload = vec![0u8; payload_len];
    stream.read_exact(&mut payload)?;
    if crc32_ieee(&payload) != expected_crc {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "core daemon IPC response CRC-32 mismatch",
        ));
    }
    Ok((message_type, payload))
}

fn crc32_ieee(bytes: &[u8]) -> u32 {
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

#[cfg(unix)]
fn cleanup_runtime_directory(directory: &Path) {
    use std::os::unix::fs::FileTypeExt;
    let socket = directory.join("s");
    if let Ok(metadata) = fs::symlink_metadata(&socket) {
        if metadata.file_type().is_socket() {
            let _ = fs::remove_file(socket);
        }
    }
    let _ = fs::remove_dir(directory);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn control_frames_match_the_shared_ipc_contract() {
        let encoded = encode_frame(MSG_PING, &[0x80]).expect("valid frame");
        assert_eq!(&encoded[0..4], &IPC_MAGIC.to_be_bytes());
        assert_eq!(encoded[4], IPC_VERSION);
        assert_eq!(&encoded[5..7], &MSG_PING.to_be_bytes());
        assert_eq!(
            u32::from_be_bytes(encoded[11..15].try_into().expect("crc")),
            crc32_ieee(&[0x80])
        );
    }

    #[test]
    fn crc32_matches_the_ieee_reference_vector() {
        assert_eq!(crc32_ieee(b"123456789"), 0xCBF4_3926);
    }

    #[test]
    fn ping_payload_is_a_named_messagepack_map() {
        let payload = rmp_serde::to_vec_named(&PingRequest {
            nonce: "fresh-nonce",
        })
        .expect("MessagePack request");
        assert_eq!(payload[0], 0x81);
        let decoded: PingRequestOwned = rmp_serde::from_slice(&payload).expect("decode ping");
        assert_eq!(decoded.nonce, "fresh-nonce");
    }

    #[derive(Deserialize)]
    struct PingRequestOwned {
        nonce: String,
    }
}
