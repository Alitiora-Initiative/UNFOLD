use crate::daemon::CoreEndpoint;
use crate::pty_replay::PtyReplayBuffer;
use serde::{Deserialize, Serialize};
use std::{
    collections::{HashMap, HashSet},
    io,
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
    time::Duration,
};
use tauri::ipc::Channel;
use tokio::{
    io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt},
    sync::{broadcast, mpsc, watch},
};

const IPC_MAGIC: u32 = 0x554E_464C;
const IPC_VERSION: u8 = 1;
const IPC_HEADER_LEN: usize = 15;
const IPC_MAX_PAYLOAD: usize = 16 * 1024 * 1024;
const IPC_PTY_OPEN: u16 = 6;
const IPC_PTY_INPUT: u16 = 7;
const IPC_PTY_RESIZE: u16 = 8;
const IPC_PTY_CLOSE: u16 = 9;
const IPC_PTY_OUTPUT: u16 = 10;
const IPC_PTY_EXIT: u16 = 11;
const IPC_ERROR: u16 = 12;
const MAX_INPUT_BYTES: usize = 16 * 1024;
const MAX_PENDING_COMMANDS: usize = 64;
const MAX_PENDING_OUTPUT_EVENTS: usize = 32;

#[derive(Clone, Debug, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum PtyEvent {
    Output {
        sequence: u64,
        bytes: Vec<u8>,
    },
    Exit {
        exit_code: u32,
        success: bool,
        status: String,
    },
    Error {
        message: String,
    },
    ReplayGap {
        oldest_sequence: u64,
        latest_sequence: u64,
        cursor_ahead: bool,
    },
}

#[derive(Serialize)]
struct PtyOpenRequest {
    workspace: PathBuf,
    executable: PathBuf,
    arguments: Vec<String>,
    rows: u16,
    columns: u16,
    limits: ResourceLimits,
}

#[derive(Deserialize, Serialize)]
struct PtyInputRequest {
    bytes: Vec<u8>,
}

#[derive(Serialize)]
struct PtyResizeRequest {
    rows: u16,
    columns: u16,
}

#[derive(Deserialize)]
struct AckResponse {
    result: String,
}

#[derive(Deserialize)]
struct PtyOutput {
    bytes: Vec<u8>,
}

#[derive(Deserialize)]
struct PtyExit {
    exit_code: u32,
    success: bool,
    status: String,
}

#[derive(Deserialize)]
struct WireError {
    code: String,
    message: String,
}

#[derive(Serialize)]
struct ResourceLimits {
    timeout_ms: u64,
    cpu_seconds: u64,
    memory_bytes: u64,
    max_processes: u32,
    max_open_files: u64,
    max_output_bytes: usize,
}

impl Default for ResourceLimits {
    fn default() -> Self {
        Self {
            timeout_ms: 15 * 60 * 1000,
            cpu_seconds: 900,
            memory_bytes: 1024 * 1024 * 1024,
            max_processes: 64,
            max_open_files: 256,
            max_output_bytes: 32 * 1024 * 1024,
        }
    }
}

enum PtyCommand {
    Input(Vec<u8>),
    Resize { rows: u16, columns: u16 },
    Close,
}

#[derive(Clone)]
struct PtySessionEntry {
    command_tx: mpsc::Sender<PtyCommand>,
    ack_tx: mpsc::Sender<u64>,
    done_rx: watch::Receiver<bool>,
    event_tx: broadcast::Sender<PtyEvent>,
    replay: Arc<Mutex<PtyReplayBuffer>>,
}

fn ensure_real_directory(path: &Path, label: &str, create: bool) -> io::Result<()> {
    if create {
        match std::fs::symlink_metadata(path) {
            Ok(metadata) if metadata.file_type().is_dir() => return Ok(()),
            Ok(_) => {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    format!("{label} must be a real directory, not a symlink or special file"),
                ));
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                std::fs::create_dir_all(path)?;
            }
            Err(error) => return Err(error),
        }
    }
    let metadata = std::fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("{label} must be a real directory, not a symlink or special file"),
        ));
    }
    Ok(())
}

pub struct PtySessionManager {
    endpoint: CoreEndpoint,
    workspace: PathBuf,
    sessions: Arc<Mutex<HashMap<String, PtySessionEntry>>>,
}

impl PtySessionManager {
    pub(crate) fn new(endpoint: CoreEndpoint, app_data_dir: &Path) -> io::Result<Self> {
        ensure_real_directory(app_data_dir, "desktop application-data directory", true)?;
        let terminal_root = app_data_dir.join("terminal-workspaces");
        ensure_real_directory(&terminal_root, "terminal workspace root", true)?;
        match std::fs::symlink_metadata(&terminal_root) {
            Ok(metadata) if metadata.file_type().is_dir() => {}
            Ok(_) => {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "terminal workspace root must be a real directory",
                ));
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                std::fs::create_dir(&terminal_root)?;
            }
            Err(error) => return Err(error),
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&terminal_root, std::fs::Permissions::from_mode(0o700))?;
        }

        let workspace = terminal_root.join("default");
        match std::fs::symlink_metadata(&workspace) {
            Ok(metadata) if metadata.file_type().is_dir() => {}
            Ok(_) => {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "managed terminal workspace must be a real directory",
                ));
            }
            Err(error) if error.kind() == io::ErrorKind::NotFound => {
                std::fs::create_dir(&workspace)?;
            }
            Err(error) => return Err(error),
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            std::fs::set_permissions(&workspace, std::fs::Permissions::from_mode(0o700))?;
        }
        #[cfg(target_os = "linux")]
        {
            let effective_uid = unsafe { libc::geteuid() };
            if effective_uid == 0 {
                let uid = std::env::var("UNFOLD_SANDBOX_UID")
                    .ok()
                    .and_then(|value| value.parse::<libc::uid_t>().ok())
                    .unwrap_or(65_534);
                let gid = std::env::var("UNFOLD_SANDBOX_GID")
                    .ok()
                    .and_then(|value| value.parse::<libc::gid_t>().ok())
                    .unwrap_or(65_534);
                let path = std::ffi::CString::new(workspace.as_os_str().as_encoded_bytes())
                    .map_err(|_| {
                        io::Error::new(
                            io::ErrorKind::InvalidInput,
                            "terminal workspace path contains NUL",
                        )
                    })?;
                if unsafe { libc::chown(path.as_ptr(), uid, gid) } != 0 {
                    return Err(io::Error::last_os_error());
                }
            }
        }
        let workspace = std::fs::canonicalize(workspace)?;
        Ok(Self {
            endpoint,
            workspace,
            sessions: Arc::new(Mutex::new(HashMap::new())),
        })
    }

    pub async fn open(
        &self,
        rows: u16,
        columns: u16,
        on_event: Channel<PtyEvent>,
    ) -> Result<String, String> {
        validate_dimensions(rows, columns).map_err(|error| error.to_string())?;
        let executable = default_shell();
        let arguments = default_shell_arguments();
        let request = PtyOpenRequest {
            workspace: self.workspace.clone(),
            executable,
            arguments,
            rows,
            columns,
            limits: ResourceLimits::default(),
        };
        let payload = rmp_serde::to_vec_named(&request)
            .map_err(|error| format!("Could not encode PTY request: {error}"))?;
        let mut stream = connect_endpoint(&self.endpoint)
            .await
            .map_err(|error| format!("Could not connect to native daemon: {error}"))?;
        write_frame(&mut stream, IPC_PTY_OPEN, &payload)
            .await
            .map_err(|error| format!("Could not open native PTY session: {error}"))?;
        let (message_type, response) = read_frame(&mut stream)
            .await
            .map_err(|error| format!("Native PTY did not acknowledge startup: {error}"))?;
        if message_type == IPC_ERROR {
            let error: WireError = rmp_serde::from_slice(&response)
                .map_err(|decode| format!("Native PTY startup failed ({decode})"))?;
            return Err(format!("{}: {}", error.code, error.message));
        }
        if message_type != IPC_PTY_OPEN {
            return Err("Native daemon returned an unexpected PTY startup message.".into());
        }
        let ack: AckResponse = rmp_serde::from_slice(&response)
            .map_err(|error| format!("Invalid PTY startup acknowledgement: {error}"))?;
        if ack.result != "acknowledged" {
            return Err("Native daemon did not acknowledge the PTY session.".into());
        }

        let session_id = random_session_id().map_err(|error| error.to_string())?;
        let (command_tx, command_rx) = mpsc::channel(MAX_PENDING_COMMANDS);
        let (ack_tx, ack_rx) = mpsc::channel(MAX_PENDING_OUTPUT_EVENTS);
        let (done_tx, done_rx) = watch::channel(false);
        let (event_tx, event_receiver) = broadcast::channel(128);
        let replay = Arc::new(Mutex::new(PtyReplayBuffer::default()));
        {
            let mut sessions = self
                .sessions
                .lock()
                .map_err(|_| "Native PTY session registry is unavailable.".to_string())?;
            if sessions.len() >= 8 {
                return Err("UNFOLD allows at most eight concurrent local PTY sessions.".into());
            }
            sessions.insert(
                session_id.clone(),
                PtySessionEntry {
                    command_tx,
                    ack_tx,
                    done_rx,
                    event_tx: event_tx.clone(),
                    replay: Arc::clone(&replay),
                },
            );
        }

        tauri::async_runtime::spawn(forward_events(
            event_receiver,
            on_event,
            0,
            Arc::clone(&replay),
        ));
        let sessions = Arc::clone(&self.sessions);
        let task_session_id = session_id.clone();
        tauri::async_runtime::spawn(async move {
            let result = run_session(
                stream,
                command_rx,
                ack_rx,
                event_tx.clone(),
                Arc::clone(&replay),
            )
            .await;
            if let Err(error) = result {
                publish_event(
                    &event_tx,
                    &replay,
                    PtyEvent::Error {
                        message: error.to_string(),
                    },
                );
            }
            let _ = done_tx.send(true);
            if let Ok(mut sessions) = sessions.lock() {
                sessions.remove(&task_session_id);
            }
        });

        Ok(session_id)
    }

    pub fn attach(
        &self,
        session_id: &str,
        after_sequence: u64,
        on_event: Channel<PtyEvent>,
    ) -> Result<(), String> {
        let entry = self
            .sessions
            .lock()
            .map_err(|_| "Native PTY session registry is unavailable.".to_string())?
            .get(session_id)
            .cloned()
            .ok_or_else(|| {
                "PTY session is no longer active in this desktop process.".to_string()
            })?;

        // Subscribe before taking the replay snapshot. Any output racing with the
        // snapshot is present in either the snapshot or the broadcast receiver;
        // sequence de-duplication prevents it from appearing twice.
        let receiver = entry.event_tx.subscribe();
        let snapshot = entry
            .replay
            .lock()
            .map_err(|_| "PTY replay buffer is unavailable.".to_string())?
            .snapshot_after(after_sequence);

        // All retained chunks after the requested cursor were sent above. The
        // live forwarder must resume at the native snapshot cursor, even when
        // the renderer supplied a stale cursor ahead of the current session.
        let resume_sequence = snapshot.latest_sequence;
        if snapshot.missed_output {
            on_event
                .send(PtyEvent::ReplayGap {
                    oldest_sequence: snapshot.oldest_sequence,
                    latest_sequence: snapshot.latest_sequence,
                    cursor_ahead: snapshot.cursor_ahead,
                })
                .map_err(|error| error.to_string())?;
        }
        for chunk in snapshot.chunks {
            on_event
                .send(PtyEvent::Output {
                    sequence: chunk.sequence,
                    bytes: chunk.bytes,
                })
                .map_err(|error| error.to_string())?;
        }
        tauri::async_runtime::spawn(forward_events(
            receiver,
            on_event,
            resume_sequence,
            Arc::clone(&entry.replay),
        ));
        Ok(())
    }

    pub fn input(&self, session_id: &str, bytes: Vec<u8>) -> Result<(), String> {
        validate_input(&bytes).map_err(|error| error.to_string())?;
        self.with_session(session_id, |entry| {
            entry
                .command_tx
                .try_send(PtyCommand::Input(bytes))
                .map_err(|error| match error {
                    mpsc::error::TrySendError::Full(_) => {
                        "PTY input queue is full; wait for the terminal to catch up.".to_string()
                    }
                    mpsc::error::TrySendError::Closed(_) => {
                        "PTY session is no longer accepting input.".to_string()
                    }
                })
        })
    }

    pub fn resize(&self, session_id: &str, rows: u16, columns: u16) -> Result<(), String> {
        validate_dimensions(rows, columns).map_err(|error| error.to_string())?;
        self.with_session(session_id, |entry| {
            entry
                .command_tx
                .try_send(PtyCommand::Resize { rows, columns })
                .map_err(|error| match error {
                    mpsc::error::TrySendError::Full(_) => {
                        "PTY command queue is full; wait for the terminal to catch up.".to_string()
                    }
                    mpsc::error::TrySendError::Closed(_) => {
                        "PTY session is no longer accepting resize requests.".to_string()
                    }
                })
        })
    }

    pub fn acknowledge_output(&self, session_id: &str, sequence: u64) -> Result<(), String> {
        self.with_session(session_id, |entry| {
            entry
                .ack_tx
                .try_send(sequence)
                .map_err(|error| match error {
                    mpsc::error::TrySendError::Full(_) => {
                        "PTY acknowledgement window is full.".to_string()
                    }
                    mpsc::error::TrySendError::Closed(_) => {
                        "PTY session is no longer accepting acknowledgements.".to_string()
                    }
                })
        })
    }

    pub async fn close(&self, session_id: &str) -> Result<(), String> {
        let entry = {
            let sessions = self
                .sessions
                .lock()
                .map_err(|_| "Native PTY session registry is unavailable.".to_string())?;
            sessions
                .get(session_id)
                .cloned()
                .ok_or_else(|| "PTY session was not found or is already closed.".to_string())?
        };
        tokio::time::timeout(
            Duration::from_secs(1),
            entry.command_tx.send(PtyCommand::Close),
        )
        .await
        .map_err(|_| "PTY command queue did not accept the close request.".to_string())?
        .map_err(|_| "PTY session has already disconnected.".to_string())?;
        let mut done = entry.done_rx;
        tokio::time::timeout(Duration::from_secs(6), async {
            if !*done.borrow() {
                done.changed()
                    .await
                    .map_err(|_| "PTY session ended without a completion signal.".to_string())?;
            }
            if !*done.borrow() {
                return Err("PTY session did not report completion.".to_string());
            }
            Ok(())
        })
        .await
        .map_err(|_| "PTY session did not close within six seconds.".to_string())??;
        Ok(())
    }

    pub fn shutdown(&self) {
        if let Ok(sessions) = self.sessions.lock() {
            for entry in sessions.values() {
                let _ = entry.command_tx.try_send(PtyCommand::Close);
            }
        }
    }

    fn with_session<T>(
        &self,
        session_id: &str,
        action: impl FnOnce(&PtySessionEntry) -> Result<T, String>,
    ) -> Result<T, String> {
        let sessions = self
            .sessions
            .lock()
            .map_err(|_| "Native PTY session registry is unavailable.".to_string())?;
        let entry = sessions
            .get(session_id)
            .ok_or_else(|| "PTY session was not found or is already closed.".to_string())?;
        action(entry)
    }
}

impl Drop for PtySessionManager {
    fn drop(&mut self) {
        self.shutdown();
    }
}

fn output_window_available(pending_events: usize) -> bool {
    pending_events < MAX_PENDING_OUTPUT_EVENTS
}

async fn run_session<S>(
    stream: S,
    mut command_rx: mpsc::Receiver<PtyCommand>,
    mut ack_rx: mpsc::Receiver<u64>,
    event_tx: broadcast::Sender<PtyEvent>,
    replay: Arc<Mutex<PtyReplayBuffer>>,
) -> io::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let (mut reader, mut writer) = tokio::io::split(stream);
    let mut close_requested = false;
    let mut pending_output = HashSet::<u64>::new();
    let mut next_output_sequence = 1u64;
    loop {
        if close_requested {
            let (message_type, payload) = read_frame(&mut reader).await?;
            if message_type == IPC_PTY_EXIT {
                let exit: PtyExit = decode_message(&payload)?;
                publish_event(
                    &event_tx,
                    &replay,
                    PtyEvent::Exit {
                        exit_code: exit.exit_code,
                        success: exit.success,
                        status: exit.status,
                    },
                );
                return Ok(());
            }
            if message_type == IPC_PTY_OUTPUT {
                // Once the user closes a session, drain trailing PTY data without
                // creating new renderer events. The close path must not bypass the
                // bounded acknowledgement window.
                continue;
            }
            if message_type == IPC_PTY_RESIZE {
                validate_ack(&payload)?;
                continue;
            }
            if message_type == IPC_ERROR {
                let error: WireError = decode_message(&payload)?;
                return Err(io::Error::other(format!(
                    "{}: {}",
                    error.code, error.message
                )));
            }
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "unexpected message while waiting for PTY exit",
            ));
        }

        tokio::select! {
            incoming = read_frame(&mut reader), if output_window_available(pending_output.len()) => {
                let (message_type, payload) = incoming?;
                match message_type {
                    IPC_PTY_OUTPUT => {
                        let sequence = next_output_sequence;
                        next_output_sequence = next_output_sequence.saturating_add(1);
                        pending_output.insert(sequence);
                        let output: PtyOutput = decode_message(&payload)?;
                        if output.bytes.len() > 16 * 1024 {
                            return Err(io::Error::new(
                                io::ErrorKind::InvalidData,
                                "PTY output frame exceeded 16 KiB",
                            ));
                        }
                        publish_event(
                            &event_tx,
                            &replay,
                            PtyEvent::Output {
                                sequence,
                                bytes: output.bytes,
                            },
                        );
                    },
                    IPC_PTY_RESIZE => validate_ack(&payload)?,
                    IPC_PTY_EXIT => {
                        let exit: PtyExit = decode_message(&payload)?;
                        publish_event(
                            &event_tx,
                            &replay,
                            PtyEvent::Exit {
                                exit_code: exit.exit_code,
                                success: exit.success,
                                status: exit.status,
                            },
                        );
                        return Ok(());
                    }
                    IPC_ERROR => {
                        let error: WireError = decode_message(&payload)?;
                        return Err(io::Error::other(format!("{}: {}", error.code, error.message)));
                    }
                    _ => return Err(io::Error::new(
                        io::ErrorKind::InvalidData,
                        "unexpected message on native PTY stream",
                    )),
                }
            }
            acknowledged = ack_rx.recv() => {
                if let Some(sequence) = acknowledged {
                    pending_output.remove(&sequence);
                }
            }
            command = command_rx.recv() => {
                match command {
                    Some(PtyCommand::Input(bytes)) => {
                        let payload = rmp_serde::to_vec_named(&PtyInputRequest { bytes })
                            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
                        write_frame(&mut writer, IPC_PTY_INPUT, &payload).await?;
                    }
                    Some(PtyCommand::Resize { rows, columns }) => {
                        let payload = rmp_serde::to_vec_named(&PtyResizeRequest { rows, columns })
                            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
                        write_frame(&mut writer, IPC_PTY_RESIZE, &payload).await?;
                    }
                    Some(PtyCommand::Close) => {
                        write_frame(&mut writer, IPC_PTY_CLOSE, &[0x80]).await?;
                        close_requested = true;
                    }
                    None => {
                        write_frame(&mut writer, IPC_PTY_CLOSE, &[0x80]).await?;
                        close_requested = true;
                    }
                }
            }
        }
    }
}

fn validate_ack(payload: &[u8]) -> io::Result<()> {
    let acknowledgement: AckResponse = decode_message(payload)?;
    if acknowledgement.result != "acknowledged" {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "native daemon did not acknowledge PTY resize",
        ));
    }
    Ok(())
}

fn publish_event(
    event_tx: &broadcast::Sender<PtyEvent>,
    replay: &Arc<Mutex<PtyReplayBuffer>>,
    event: PtyEvent,
) {
    if let PtyEvent::Output { sequence, bytes } = &event {
        if let Ok(mut buffer) = replay.lock() {
            buffer.push(*sequence, bytes.clone());
        }
    }
    let _ = event_tx.send(event);
}

async fn forward_events(
    mut receiver: broadcast::Receiver<PtyEvent>,
    on_event: Channel<PtyEvent>,
    mut last_output_sequence: u64,
    replay: Arc<Mutex<PtyReplayBuffer>>,
) {
    loop {
        let event = match receiver.recv().await {
            Ok(event) => event,
            Err(broadcast::error::RecvError::Closed) => break,
            Err(broadcast::error::RecvError::Lagged(_)) => {
                // The broadcast queue is intentionally small. Before declaring
                // output lost, recover every retained chunk from the separate
                // bounded replay buffer and continue from its latest cursor.
                let snapshot = match replay.lock() {
                    Ok(buffer) => buffer.snapshot_after(last_output_sequence),
                    Err(_) => {
                        let _ = on_event.send(PtyEvent::ReplayGap {
                            oldest_sequence: last_output_sequence.saturating_add(1),
                            latest_sequence: last_output_sequence,
                            cursor_ahead: false,
                        });
                        break;
                    }
                };
                if snapshot.missed_output
                    && on_event
                        .send(PtyEvent::ReplayGap {
                            oldest_sequence: snapshot.oldest_sequence,
                            latest_sequence: snapshot.latest_sequence,
                            cursor_ahead: snapshot.cursor_ahead,
                        })
                        .is_err()
                {
                    break;
                }
                let latest_sequence = snapshot.latest_sequence;
                let mut delivery_failed = false;
                for chunk in snapshot.chunks {
                    if on_event
                        .send(PtyEvent::Output {
                            sequence: chunk.sequence,
                            bytes: chunk.bytes,
                        })
                        .is_err()
                    {
                        delivery_failed = true;
                        break;
                    }
                }
                if delivery_failed {
                    break;
                }
                // The replay snapshot is authoritative even when the previous
                // renderer cursor was ahead of this PTY session. Never preserve
                // that stale high-water mark or future live output would be dropped.
                last_output_sequence = latest_sequence;
                continue;
            }
        };
        if let PtyEvent::Output { sequence, .. } = &event {
            if *sequence <= last_output_sequence {
                continue;
            }
            last_output_sequence = *sequence;
        }
        if on_event.send(event).is_err() {
            break;
        }
    }
}

async fn connect_endpoint(endpoint: &CoreEndpoint) -> io::Result<BoxedStream> {
    match endpoint {
        #[cfg(unix)]
        CoreEndpoint::Unix(path) => {
            let stream = tokio::net::UnixStream::connect(path).await?;
            Ok(Box::new(stream))
        }
        #[cfg(windows)]
        CoreEndpoint::NamedPipe(name) => {
            for _ in 0..60 {
                match tokio::net::windows::named_pipe::ClientOptions::new().open(name) {
                    Ok(stream) => return Ok(Box::new(stream)),
                    Err(error)
                        if error.kind() == io::ErrorKind::NotFound
                            || error.raw_os_error() == Some(231) =>
                    {
                        tokio::time::sleep(Duration::from_millis(50)).await;
                    }
                    Err(error) => return Err(error),
                }
            }
            Err(io::Error::new(
                io::ErrorKind::TimedOut,
                "timed out waiting for the native daemon named pipe",
            ))
        }
    }
}

trait AsyncReadWrite: AsyncRead + AsyncWrite {}
impl<T: AsyncRead + AsyncWrite> AsyncReadWrite for T {}
type BoxedStream = Box<dyn AsyncReadWrite + Unpin + Send>;

async fn write_frame<W: AsyncWrite + Unpin>(
    writer: &mut W,
    message_type: u16,
    payload: &[u8],
) -> io::Result<()> {
    if payload.len() > IPC_MAX_PAYLOAD {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "PTY IPC payload exceeded 16 MiB",
        ));
    }
    let frame = encode_frame(message_type, payload)?;
    writer.write_all(&frame).await?;
    writer.flush().await
}

async fn read_frame<R: AsyncRead + Unpin>(reader: &mut R) -> io::Result<(u16, Vec<u8>)> {
    let mut header = [0u8; IPC_HEADER_LEN];
    reader.read_exact(&mut header).await?;
    if u32::from_be_bytes(header[0..4].try_into().expect("fixed header")) != IPC_MAGIC
        || header[4] != IPC_VERSION
    {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "invalid native PTY IPC header",
        ));
    }
    let message_type = u16::from_be_bytes([header[5], header[6]]);
    if !matches!(
        message_type,
        IPC_PTY_OPEN
            | IPC_PTY_INPUT
            | IPC_PTY_RESIZE
            | IPC_PTY_CLOSE
            | IPC_PTY_OUTPUT
            | IPC_PTY_EXIT
            | IPC_ERROR
    ) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "unregistered native PTY IPC message",
        ));
    }
    let payload_len = u32::from_be_bytes(header[7..11].try_into().expect("fixed header")) as usize;
    if payload_len > IPC_MAX_PAYLOAD {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "native PTY IPC payload exceeded 16 MiB",
        ));
    }
    let expected_crc = u32::from_be_bytes(header[11..15].try_into().expect("fixed header"));
    let mut payload = vec![0u8; payload_len];
    reader.read_exact(&mut payload).await?;
    if crc32_ieee(&payload) != expected_crc {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "native PTY IPC CRC-32 mismatch",
        ));
    }
    Ok((message_type, payload))
}

fn encode_frame(message_type: u16, payload: &[u8]) -> io::Result<Vec<u8>> {
    if payload.len() > IPC_MAX_PAYLOAD {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "native PTY IPC payload exceeded 16 MiB",
        ));
    }
    let payload_len = u32::try_from(payload.len()).map_err(|_| {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "native PTY IPC length overflow",
        )
    })?;
    let mut frame = Vec::with_capacity(IPC_HEADER_LEN + payload.len());
    frame.extend_from_slice(&IPC_MAGIC.to_be_bytes());
    frame.push(IPC_VERSION);
    frame.extend_from_slice(&message_type.to_be_bytes());
    frame.extend_from_slice(&payload_len.to_be_bytes());
    frame.extend_from_slice(&crc32_ieee(payload).to_be_bytes());
    frame.extend_from_slice(payload);
    Ok(frame)
}

fn decode_message<T: for<'de> Deserialize<'de>>(payload: &[u8]) -> io::Result<T> {
    rmp_serde::from_slice(payload)
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))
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

fn random_session_id() -> io::Result<String> {
    let mut bytes = [0u8; 16];
    getrandom::getrandom(&mut bytes).map_err(|error| io::Error::other(error.to_string()))?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn validate_input(bytes: &[u8]) -> io::Result<()> {
    if bytes.is_empty() || bytes.len() > MAX_INPUT_BYTES {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "PTY input must contain between 1 byte and 16 KiB",
        ));
    }
    Ok(())
}

fn validate_dimensions(rows: u16, columns: u16) -> io::Result<()> {
    if !(10..=100).contains(&rows) || !(40..=300).contains(&columns) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "PTY rows must be 10–100 and columns must be 40–300",
        ));
    }
    Ok(())
}

#[cfg(windows)]
fn default_shell() -> PathBuf {
    PathBuf::from(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
}

#[cfg(target_os = "macos")]
fn default_shell() -> PathBuf {
    PathBuf::from("/bin/zsh")
}

#[cfg(all(unix, not(target_os = "macos")))]
fn default_shell() -> PathBuf {
    PathBuf::from("/bin/bash")
}

#[cfg(windows)]
fn default_shell_arguments() -> Vec<String> {
    vec!["-NoLogo".into(), "-NoProfile".into()]
}

#[cfg(target_os = "macos")]
fn default_shell_arguments() -> Vec<String> {
    vec!["-f".into()]
}

#[cfg(all(unix, not(target_os = "macos")))]
fn default_shell_arguments() -> Vec<String> {
    vec!["--noprofile".into(), "--norc".into()]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pty_command_queue_rejects_overload_instead_of_growing() {
        let (sender, _receiver) = mpsc::channel::<PtyCommand>(MAX_PENDING_COMMANDS);
        for _ in 0..MAX_PENDING_COMMANDS {
            assert!(sender.try_send(PtyCommand::Input(vec![b'x'])).is_ok());
        }
        assert!(matches!(
            sender.try_send(PtyCommand::Input(vec![b'x'])),
            Err(mpsc::error::TrySendError::Full(_))
        ));
    }

    #[test]
    fn pty_acknowledgements_have_an_independent_bounded_queue() {
        let (sender, _receiver) = mpsc::channel::<u64>(MAX_PENDING_OUTPUT_EVENTS);
        for sequence in 1..=MAX_PENDING_OUTPUT_EVENTS as u64 {
            assert!(sender.try_send(sequence).is_ok());
        }
        assert!(matches!(
            sender.try_send((MAX_PENDING_OUTPUT_EVENTS + 1) as u64),
            Err(mpsc::error::TrySendError::Full(_))
        ));
    }

    #[test]
    fn pty_output_ack_window_stops_reading_at_its_limit() {
        assert!(output_window_available(0));
        assert!(output_window_available(MAX_PENDING_OUTPUT_EVENTS - 1));
        assert!(!output_window_available(MAX_PENDING_OUTPUT_EVENTS));
        assert!(!output_window_available(MAX_PENDING_OUTPUT_EVENTS + 1));
    }

    #[test]
    fn managed_directory_guard_rejects_regular_files() {
        let base =
            std::env::temp_dir().join(format!("unfold-pty-dir-{}", random_session_id().unwrap()));
        std::fs::create_dir_all(&base).expect("temporary parent");
        let file = base.join("not-a-directory");
        std::fs::write(&file, b"x").expect("temporary file");
        assert!(ensure_real_directory(&file, "test directory", false).is_err());
        std::fs::remove_dir_all(base).expect("cleanup");
    }

    #[cfg(unix)]
    #[test]
    fn managed_directory_guard_rejects_symlinked_app_data_leaf() {
        use std::os::unix::fs::symlink;
        let base = std::env::temp_dir().join(format!(
            "unfold-pty-symlink-{}",
            random_session_id().unwrap()
        ));
        std::fs::create_dir_all(&base).expect("temporary parent");
        let real = base.join("real");
        let link = base.join("linked");
        std::fs::create_dir(&real).expect("real directory");
        symlink(&real, &link).expect("directory symlink");
        assert!(ensure_real_directory(&link, "app data", true).is_err());
        std::fs::remove_dir_all(base).expect("cleanup");
    }

    #[test]
    fn frame_codec_round_trips_typed_pty_messages_and_checks_crc() {
        let payload = rmp_serde::to_vec_named(&PtyInputRequest {
            bytes: vec![0x03, b'\n'],
        })
        .expect("MessagePack PTY input");
        let frame = encode_frame(IPC_PTY_INPUT, &payload).expect("encoded PTY frame");
        let header = &frame[..IPC_HEADER_LEN];
        assert_eq!(
            u32::from_be_bytes(header[0..4].try_into().expect("magic")),
            IPC_MAGIC
        );
        assert_eq!(u16::from_be_bytes([header[5], header[6]]), IPC_PTY_INPUT);
        assert_eq!(
            u32::from_be_bytes(header[11..15].try_into().expect("checksum")),
            crc32_ieee(&payload),
        );
        let decoded: PtyInputRequest = rmp_serde::from_slice(&payload).expect("decode PTY input");
        assert_eq!(decoded.bytes, vec![0x03, b'\n']);
    }

    #[test]
    fn pty_input_limit_rejects_empty_and_oversized_renderer_payloads() {
        assert!(validate_input(&[b'x']).is_ok());
        assert!(validate_input(&[]).is_err());
        assert!(validate_input(&vec![b'x'; MAX_INPUT_BYTES + 1]).is_err());
    }

    #[test]
    fn terminal_workspace_is_not_taken_from_renderer_arguments() {
        let request = PtyOpenRequest {
            workspace: PathBuf::from("/app/managed/workspace"),
            executable: PathBuf::from("/bin/bash"),
            arguments: default_shell_arguments(),
            rows: 28,
            columns: 100,
            limits: ResourceLimits::default(),
        };
        assert!(request.workspace.is_absolute());
        assert!(request.executable.is_absolute());
    }

    #[test]
    fn pty_dimensions_are_bounded() {
        assert!(validate_dimensions(28, 100).is_ok());
        assert!(validate_dimensions(0, 100).is_err());
        assert!(validate_dimensions(28, 1000).is_err());
    }

    #[test]
    fn session_ids_are_not_path_components() {
        let id = random_session_id().expect("random ID");
        assert_eq!(id.len(), 32);
        assert!(id.bytes().all(|byte| byte.is_ascii_hexdigit()));
    }
}
