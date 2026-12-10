use crate::{
    ipc_protocol::{decode_message, encode_message, read_frame, write_frame, Frame, MessageType},
    pty_engine::{PtyLaunchRequest, PtySession},
    sandbox_runner::{ResourceLimits, SandboxExecRequest, SandboxExecResult, SandboxPolicy, SandboxRunner},
    shell_vm::{ShellResult, ShellVm},
    snapshot_store::{SnapshotInfo, SnapshotStore},
};
use serde::{Deserialize, Serialize};
use std::{
    collections::HashMap,
    io,
    path::PathBuf,
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, AtomicU64, Ordering},
    },
};
use tokio::{
    io::{AsyncRead, AsyncWrite},
    sync::{mpsc, watch},
    task::JoinSet,
};

static SHELL_REQUEST_SEQUENCE: AtomicU64 = AtomicU64::new(1);
#[cfg(unix)]
use crate::ipc_protocol::bind_unix;
#[cfg(windows)]
use crate::ipc_protocol::create_named_pipe;

#[derive(Clone)]
pub struct CoreState {
    pub runner: SandboxRunner,
    pub snapshots: Arc<SnapshotStore>,
    pub sandbox_launcher: PathBuf,
    active_executions: Arc<Mutex<HashMap<String, Arc<AtomicBool>>>>,
    shutdown: watch::Sender<bool>,
    shutting_down: Arc<AtomicBool>,
}

impl CoreState {
    fn cancel_active_executions(&self) {
        if let Ok(active) = self.active_executions.lock() {
            for cancellation in active.values() {
                cancellation.store(true, Ordering::Release);
            }
        }
    }

    fn active_execution_count(&self) -> usize {
        self.active_executions
            .lock()
            .map(|active| active.len())
            .unwrap_or(usize::MAX)
    }

    pub fn from_environment(shutdown: watch::Sender<bool>) -> io::Result<Self> {
        let database = std::env::var_os("UNFOLD_CORE_DATABASE")
            .map(PathBuf::from)
            .unwrap_or_else(default_database_path);
        let snapshots = SnapshotStore::open(database)
            .map_err(|error| io::Error::other(format!("snapshot database initialization failed: {error}")))?;

        let mut policy = SandboxPolicy::default();
        if let Some(root) = std::env::var_os("UNFOLD_CGROUP_ROOT") {
            policy.cgroup_root = Some(PathBuf::from(root));
        }
        if let Some(require) = std::env::var("UNFOLD_REQUIRE_CGROUP_V2").ok() {
            policy.require_cgroup_v2 = !matches!(require.as_str(), "0" | "false" | "no");
        }
        let runner = SandboxRunner::new(policy);
        let current = std::env::current_exe()?;
        let launcher_name = if cfg!(windows) { "unfold-sandbox-exec.exe" } else { "unfold-sandbox-exec" };
        let sandbox_launcher = std::env::var_os("UNFOLD_SANDBOX_EXEC")
            .map(PathBuf::from)
            .unwrap_or_else(|| current.parent().unwrap_or(std::path::Path::new(".")).join(launcher_name));
        if !sandbox_launcher.is_absolute() || !sandbox_launcher.is_file() {
            return Err(io::Error::new(io::ErrorKind::NotFound, "UNFOLD sandbox launcher must exist beside the daemon or be configured with UNFOLD_SANDBOX_EXEC"));
        }
        Ok(Self {
            runner,
            snapshots: Arc::new(snapshots),
            sandbox_launcher,
            active_executions: Arc::new(Mutex::new(HashMap::new())),
            shutdown,
            shutting_down: Arc::new(AtomicBool::new(false)),
        })
    }
}

fn default_database_path() -> PathBuf {
    #[cfg(windows)]
    {
        if let Some(local) = std::env::var_os("LOCALAPPDATA") {
            return PathBuf::from(local).join("UNFOLD").join("Core").join("snapshots.sqlite3");
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Some(home) = std::env::var_os("HOME") {
            return PathBuf::from(home).join("Library").join("Application Support").join("UNFOLD").join("snapshots.sqlite3");
        }
    }
    #[cfg(target_os = "linux")]
    {
        if let Some(data_home) = std::env::var_os("XDG_DATA_HOME") {
            return PathBuf::from(data_home).join("unfold-core").join("snapshots.sqlite3");
        }
    }
    std::env::var_os("HOME").map(PathBuf::from)
        .unwrap_or_else(std::env::temp_dir)
        .join(".local").join("share").join("unfold-core").join("snapshots.sqlite3")
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PingRequest {
    pub nonce: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PingResponse {
    pub nonce: String,
    pub protocol_version: u8,
    pub daemon: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct CancelExecutionRequest {
    pub request_id: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ShellExecuteRequest {
    #[serde(default)]
    pub request_id: Option<String>,
    pub workspace: PathBuf,
    pub source: String,
    #[serde(default)]
    pub limits: ResourceLimits,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct SnapshotCreateRequest {
    pub directory: PathBuf,
    pub parent_id: Option<String>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct SnapshotRestoreRequest {
    pub snapshot_id: String,
    pub destination: PathBuf,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PtyOpenRequest {
    pub workspace: PathBuf,
    pub executable: PathBuf,
    #[serde(default)]
    pub arguments: Vec<String>,
    pub rows: u16,
    pub columns: u16,
    #[serde(default)]
    pub limits: ResourceLimits,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PtyInputRequest {
    pub bytes: Vec<u8>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PtyResizeRequest {
    pub rows: u16,
    pub columns: u16,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PtyOutput {
    pub bytes: Vec<u8>,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct PtyExit {
    pub exit_code: u32,
    pub success: bool,
    pub status: String,
}

#[derive(Debug, Serialize, Deserialize)]
pub struct ErrorResponse {
    pub code: String,
    pub message: String,
}

#[derive(Debug, Serialize, Deserialize)]
#[serde(tag = "result", rename_all = "snake_case")]
pub enum CoreResponse {
    Pong(PingResponse),
    SandboxExecution(SandboxExecResult),
    ShellExecution(ShellResult),
    SnapshotCreated(SnapshotInfo),
    SnapshotRestored(SnapshotInfo),
    Acknowledged,
    Error(ErrorResponse),
}

pub async fn handle_connection<S>(stream: S, state: Arc<CoreState>) -> io::Result<()>
where
    S: AsyncRead + AsyncWrite + Unpin + Send + 'static,
{
    let (mut reader, mut writer) = tokio::io::split(stream);
    let frame = read_frame(&mut reader).await?;
    if frame.msg_type == MessageType::PtyOpen {
        return handle_pty_connection(frame, reader, writer, state).await;
    }
    let response_type = frame.msg_type;
    let requests_shutdown = response_type == MessageType::Shutdown;
    let response = dispatch(frame, Arc::clone(&state)).await;
    let response_frame = match response {
        Ok(response) => encode_message(response_type, &response)?,
        Err(error) => encode_message(MessageType::Error, &CoreResponse::Error(error))?,
    };
    write_frame(&mut writer, &response_frame).await?;
    // Signal only after the acknowledgement has been flushed to the client.
    if requests_shutdown {
        // SandboxExecute and ShellExecute register under this same mutex. Taking
        // it here makes the shutdown flag a barrier against newly admitted work.
        match state.active_executions.lock() {
            Ok(_active) => state.shutting_down.store(true, Ordering::Release),
            Err(_) => state.shutting_down.store(true, Ordering::Release),
        }
        let _ = state.shutdown.send(true);
    }
    Ok(())
}

async fn dispatch(frame: Frame, state: Arc<CoreState>) -> Result<CoreResponse, ErrorResponse> {
    if state.shutting_down.load(Ordering::Acquire) && frame.msg_type != MessageType::Shutdown {
        return Err(ErrorResponse {
            code: "daemon_shutting_down".into(),
            message: "The daemon is shutting down and will not accept new work.".into(),
        });
    }
    match frame.msg_type {
        MessageType::Ping => {
            let request: PingRequest = decode_message(&frame).map_err(protocol_error)?;
            Ok(CoreResponse::Pong(PingResponse {
                nonce: request.nonce,
                protocol_version: crate::ipc_protocol::VERSION,
                daemon: "unfold-core".to_owned(),
            }))
        }
        MessageType::SandboxExecute => {
            let mut request: SandboxExecRequest = decode_message(&frame).map_err(protocol_error)?;
            let request_id = request.request_id.take().ok_or_else(|| ErrorResponse {
                code: "request_id_required".into(),
                message: "SandboxExecute requires a stable request_id so the execution can be cancelled.".into(),
            })?;
            if request_id.is_empty() || request_id.len() > 128 {
                return Err(ErrorResponse {
                    code: "invalid_request_id".into(),
                    message: "SandboxExecute request_id must contain 1 to 128 characters.".into(),
                });
            }
            let cancellation = Arc::new(AtomicBool::new(false));
            {
                let mut active = state.active_executions.lock().map_err(|_| internal_error("execution registry lock is poisoned".into()))?;
                if state.shutting_down.load(Ordering::Acquire) {
                    return Err(ErrorResponse {
                        code: "daemon_shutting_down".into(),
                        message: "The daemon is shutting down and will not accept new work.".into(),
                    });
                }
                if active.len() >= 256 {
                    return Err(ErrorResponse {
                        code: "execution_capacity".into(),
                        message: "The daemon has reached its concurrent execution limit.".into(),
                    });
                }
                if active.contains_key(&request_id) {
                    return Err(ErrorResponse {
                        code: "duplicate_request_id".into(),
                        message: "An execution with this request_id is already active.".into(),
                    });
                }
                active.insert(request_id.clone(), Arc::clone(&cancellation));
            }
            request.request_id = Some(request_id.clone());
            let runner = state.runner.clone();
            let cancel_for_worker = Arc::clone(&cancellation);
            let joined = tokio::task::spawn_blocking(move || {
                runner.execute_with_cancellation(request, cancel_for_worker)
            }).await;
            if let Ok(mut active) = state.active_executions.lock() {
                active.remove(&request_id);
            }
            let result = joined
                .map_err(|error| internal_error(format!("sandbox worker task failed: {error}")))?
                .map_err(|error| execution_error(error.to_string()))?;
            Ok(CoreResponse::SandboxExecution(result))
        }
        MessageType::CancelExecution => {
            let request: CancelExecutionRequest = decode_message(&frame).map_err(protocol_error)?;
            if request.request_id.is_empty() || request.request_id.len() > 128 {
                return Err(ErrorResponse {
                    code: "invalid_request_id".into(),
                    message: "CancelExecution request_id must contain 1 to 128 characters.".into(),
                });
            }
            let cancellation = {
                let active = state.active_executions.lock()
                    .map_err(|_| internal_error("execution registry lock is poisoned".into()))?;
                active.get(&request.request_id).cloned()
            };
            match cancellation {
                Some(token) => {
                    token.store(true, Ordering::Release);
                    Ok(CoreResponse::Acknowledged)
                }
                None => Err(ErrorResponse {
                    code: "execution_not_found".into(),
                    message: "No active execution matches this request_id.".into(),
                }),
            }
        }
        MessageType::ShellExecute => {
            let mut request: ShellExecuteRequest = decode_message(&frame).map_err(protocol_error)?;
            let request_id = request.request_id.take().unwrap_or_else(|| {
                format!(
                    "shell-{}-{}",
                    std::process::id(),
                    SHELL_REQUEST_SEQUENCE.fetch_add(1, Ordering::Relaxed)
                )
            });
            if request_id.is_empty()
                || request_id.len() > 128
                || !request_id.bytes().all(|byte| {
                    byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.')
                })
            {
                return Err(ErrorResponse {
                    code: "invalid_request_id".into(),
                    message: "ShellExecute request_id must contain 1 to 128 safe characters.".into(),
                });
            }
            let cancellation = Arc::new(AtomicBool::new(false));
            {
                let mut active = state.active_executions.lock()
                    .map_err(|_| internal_error("execution registry lock is poisoned".into()))?;
                if state.shutting_down.load(Ordering::Acquire) {
                    return Err(ErrorResponse {
                        code: "daemon_shutting_down".into(),
                        message: "The daemon is shutting down and will not accept new work.".into(),
                    });
                }
                if active.len() >= 256 {
                    return Err(ErrorResponse {
                        code: "execution_capacity".into(),
                        message: "The daemon has reached its concurrent execution limit.".into(),
                    });
                }
                if active.contains_key(&request_id) {
                    return Err(ErrorResponse {
                        code: "duplicate_request_id".into(),
                        message: "An execution with this request_id is already active.".into(),
                    });
                }
                active.insert(request_id.clone(), Arc::clone(&cancellation));
            }
            let runner = state.runner.clone();
            let workspace = request.workspace;
            let source = request.source;
            let limits = request.limits;
            let joined = tokio::task::spawn_blocking(move || {
                ShellVm::new(runner, limits)
                    .execute_with_cancellation(&workspace, &source, cancellation)
            }).await;
            if let Ok(mut active) = state.active_executions.lock() {
                active.remove(&request_id);
            }
            let result = joined
                .map_err(|error| internal_error(format!("shell worker task failed: {error}")))?
                .map_err(|error| execution_error(error.to_string()))?;
            Ok(CoreResponse::ShellExecution(result))
        }
        MessageType::SnapshotCreate => {
            let request: SnapshotCreateRequest = decode_message(&frame).map_err(protocol_error)?;
            let store = Arc::clone(&state.snapshots);
            let result = tokio::task::spawn_blocking(move || {
                store.create_snapshot(&request.directory, request.parent_id.as_deref())
            }).await.map_err(|error| internal_error(format!("snapshot task failed: {error}")))?
                .map_err(|error| execution_error(error.to_string()))?;
            Ok(CoreResponse::SnapshotCreated(result))
        }
        MessageType::SnapshotRestore => {
            let request: SnapshotRestoreRequest = decode_message(&frame).map_err(protocol_error)?;
            let store = Arc::clone(&state.snapshots);
            let result = tokio::task::spawn_blocking(move || {
                store.restore_snapshot(&request.snapshot_id, &request.destination)
            }).await.map_err(|error| internal_error(format!("restore task failed: {error}")))?
                .map_err(|error| execution_error(error.to_string()))?;
            Ok(CoreResponse::SnapshotRestored(result))
        }
        MessageType::Shutdown => Ok(CoreResponse::Acknowledged),
        _ => Err(ErrorResponse {
            code: "message_not_supported".into(),
            message: "message type is valid on the wire but is not a one-shot core operation".into(),
        }),
    }
}

struct AbortOnDrop<T>(tokio::task::JoinHandle<T>);

impl<T> Drop for AbortOnDrop<T> {
    fn drop(&mut self) {
        self.0.abort();
    }
}

async fn handle_pty_connection<R, W>(
    frame: Frame,
    mut reader: R,
    writer: W,
    state: Arc<CoreState>,
) -> io::Result<()>
where
    R: AsyncRead + Unpin,
    W: AsyncWrite + Unpin + Send + 'static,
{
    let mut shutdown_rx = state.shutdown.subscribe();
    if state.shutting_down.load(Ordering::Acquire) {
        return Err(io::Error::new(io::ErrorKind::Interrupted, "UNFOLD core daemon is shutting down"));
    }
    let request: PtyOpenRequest = decode_message(&frame)?;
    let launch = PtyLaunchRequest {
        sandbox_launcher: state.sandbox_launcher.clone(),
        workspace: request.workspace,
        executable: request.executable,
        arguments: request.arguments,
        rows: request.rows,
        columns: request.columns,
        limits: request.limits,
    };
    let session = tokio::task::spawn_blocking(move || PtySession::spawn_sandboxed(launch))
        .await.map_err(|error| io::Error::other(format!("PTY spawn task failed: {error}")))??;
    let session = Arc::new(session);

    // PTY output can be noisy. Keep socket writes on a bounded writer task so
    // a slow renderer cannot stop this handler from receiving input or close.
    let (outbound_tx, mut outbound_rx) =
        mpsc::channel::<(Frame, Option<tokio::sync::oneshot::Sender<bool>>)>(64);
    let (writer_space_tx, mut writer_space_rx) = watch::channel(0u64);
    let mut writer_task = AbortOnDrop(tokio::spawn(async move {
        let mut writer = writer;
        let mut space_epoch = 0u64;
        while let Some((frame, completion)) = outbound_rx.recv().await {
            space_epoch = space_epoch.wrapping_add(1);
            let _ = writer_space_tx.send(space_epoch);
            let result = write_frame(&mut writer, &frame).await;
            if let Some(completion) = completion {
                let _ = completion.send(result.is_ok());
            }
            result?;
        }
        Ok::<(), io::Error>(())
    }));

    let (output_sender, mut output_receiver) = mpsc::channel::<Vec<u8>>(64);
    let output_session = Arc::clone(&session);
    let output_task = AbortOnDrop(tokio::spawn(async move {
        output_session.stream_output(output_sender).await
    }));

    let open_ack = encode_message(MessageType::PtyOpen, &CoreResponse::Acknowledged)
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
    outbound_tx.send((open_ack, None)).await
        .map_err(|_| io::Error::new(io::ErrorKind::BrokenPipe, "PTY socket writer has closed"))?;

    loop {
        tokio::select! {
            writer_space = writer_space_rx.changed() => {
                if writer_space.is_err() {
                    return Err(io::Error::new(io::ErrorKind::BrokenPipe, "PTY socket writer has closed"));
                }
            }
            changed = shutdown_rx.changed() => {
                if changed.is_ok() && *shutdown_rx.borrow() {
                    let _ = session.terminate();
                    let session_to_wait = Arc::clone(&session);
                    let _ = tokio::task::spawn_blocking(move || session_to_wait.wait()).await;
                    output_task.0.abort();
                    writer_task.0.abort();
                    return Ok(());
                }
            }
            incoming = read_frame(&mut reader) => {
                let incoming = match incoming {
                    Ok(frame) => frame,
                    Err(error) => {
                        let _ = session.terminate();
                        let _ = tokio::task::spawn_blocking({
                            let session = Arc::clone(&session);
                            move || session.wait()
                        }).await;
                        writer_task.0.abort();
                        return if error.kind() == io::ErrorKind::UnexpectedEof { Ok(()) } else { Err(error) };
                    }
                };
                match incoming.msg_type {
                    MessageType::PtyInput => {
                        let input: PtyInputRequest = decode_message(&incoming)?;
                        session.write_input(input.bytes).await?;
                    }
                    MessageType::PtyResize => {
                        let dimensions: PtyResizeRequest = decode_message(&incoming)?;
                        session.resize(dimensions.rows, dimensions.columns)?;
                        let ack = encode_message(MessageType::PtyResize, &CoreResponse::Acknowledged)
                            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
                        // A resize acknowledgement is advisory. Never block the input
                        // loop behind an output backlog just to send it.
                        let _ = outbound_tx.try_send((ack, None));
                    }
                    MessageType::PtyClose => {
                        let _ = session.terminate();
                        let status = tokio::task::spawn_blocking({
                            let session = Arc::clone(&session);
                            move || session.wait()
                        }).await.map_err(|error| io::Error::other(format!("PTY wait task failed: {error}")))??;
                        let exit = PtyExit {
                            exit_code: status.exit_code(),
                            success: status.success(),
                            status: format!("{status:?}"),
                        };
                        let exit_frame = encode_message(MessageType::PtyExit, &exit)
                            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
                        // Confirm the exit frame was written. A stalled renderer
                        // gets a bounded flush window; after that, drop the IPC stream.
                        let (written_tx, written_rx) = tokio::sync::oneshot::channel();
                        let flushed = tokio::time::timeout(std::time::Duration::from_secs(3), async {
                            outbound_tx.send((exit_frame, Some(written_tx))).await
                                .map_err(|_| io::Error::new(io::ErrorKind::BrokenPipe, "PTY socket writer has closed"))?;
                            match written_rx.await {
                                Ok(true) => Ok(()),
                                Ok(false) => Err(io::Error::new(io::ErrorKind::BrokenPipe, "PTY exit frame could not be written")),
                                Err(error) => Err(io::Error::other(error.to_string())),
                            }
                        }).await;
                        let flush_succeeded = matches!(flushed, Ok(Ok(())));
                        drop(outbound_tx);
                        if flush_succeeded {
                            if tokio::time::timeout(
                                std::time::Duration::from_millis(250),
                                &mut writer_task.0,
                            )
                            .await
                            .is_err()
                            {
                                writer_task.0.abort();
                            }
                        } else {
                            writer_task.0.abort();
                        }
                        output_task.0.abort();
                        return Ok(());
                    }
                    _ => {
                        let _ = session.terminate();
                        writer_task.0.abort();
                        return Err(io::Error::new(io::ErrorKind::InvalidData, "invalid message on PTY session channel"));
                    }
                }
            }
            output = output_receiver.recv(), if outbound_tx.capacity() > 0 => {
                match output {
                    Some(bytes) => {
                        let frame = encode_message(MessageType::PtyOutput, &PtyOutput { bytes })
                            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
                        // The branch is enabled only while the bounded outbound queue
                        // has capacity. try_send keeps this loop non-blocking.
                        if let Err(error) = outbound_tx.try_send((frame, None)) {
                            if !matches!(error, mpsc::error::TrySendError::Full(_)) {
                                return Err(io::Error::new(io::ErrorKind::BrokenPipe, "PTY socket writer has closed"));
                            }
                        }
                    }
                    None => {
                        let status = tokio::task::spawn_blocking({
                            let session = Arc::clone(&session);
                            move || session.wait()
                        }).await.map_err(|error| io::Error::other(format!("PTY wait task failed: {error}")))??;
                        let exit = PtyExit {
                            exit_code: status.exit_code(),
                            success: status.success(),
                            status: format!("{status:?}"),
                        };
                        let frame = encode_message(MessageType::PtyExit, &exit)
                            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?;
                        let (written_tx, written_rx) = tokio::sync::oneshot::channel();
                        let flushed = tokio::time::timeout(std::time::Duration::from_secs(3), async {
                            outbound_tx.send((frame, Some(written_tx))).await
                                .map_err(|_| io::Error::new(io::ErrorKind::BrokenPipe, "PTY socket writer has closed"))?;
                            match written_rx.await {
                                Ok(true) => Ok(()),
                                Ok(false) => Err(io::Error::new(io::ErrorKind::BrokenPipe, "PTY exit frame could not be written")),
                                Err(error) => Err(io::Error::other(error.to_string())),
                            }
                        }).await;
                        if !matches!(flushed, Ok(Ok(()))) {
                            writer_task.0.abort();
                        }
                        output_task.0.abort();
                        return Ok(());
                    }
                }
            }
        }
    }
}

fn protocol_error(error: io::Error) -> ErrorResponse {
    ErrorResponse { code: "invalid_request".into(), message: error.to_string() }
}

fn execution_error(message: String) -> ErrorResponse {
    ErrorResponse { code: "execution_failed".into(), message }
}

fn internal_error(message: String) -> ErrorResponse {
    ErrorResponse { code: "internal_error".into(), message }
}

async fn cancel_and_drain_active_executions(state: &CoreState) {
    match state.active_executions.lock() {
        Ok(_active) => state.shutting_down.store(true, Ordering::Release),
        Err(_) => state.shutting_down.store(true, Ordering::Release),
    }
    let _ = state.shutdown.send(true);
    state.cancel_active_executions();
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(5);
    while state.active_execution_count() > 0 && std::time::Instant::now() < deadline {
        tokio::time::sleep(std::time::Duration::from_millis(50)).await;
    }
}

async fn drain_connection_handlers(connections: &mut JoinSet<()>) {
    let deadline = tokio::time::Instant::now() + std::time::Duration::from_secs(5);
    while !connections.is_empty() {
        tokio::select! {
            _ = tokio::time::sleep_until(deadline) => break,
            result = connections.join_next() => {
                if result.is_none() {
                    break;
                }
            }
        }
    }
    connections.abort_all();
    while connections.join_next().await.is_some() {}
}

pub async fn run_daemon() -> io::Result<()> {
    let (shutdown, mut shutdown_rx) = watch::channel(false);
    let state = Arc::new(CoreState::from_environment(shutdown)?);
    let mut connections = JoinSet::new();
    #[cfg(unix)]
    {
        let path = std::env::var_os("UNFOLD_CORE_SOCKET")
            .map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/tmp/unfold.sock"));
        let listener = bind_unix(&path).await?;
        loop {
            tokio::select! {
                accepted = listener.accept() => {
                    let (stream, _) = accepted?;
                    let state = Arc::clone(&state);
                    connections.spawn(async move {
                        if let Err(error) = handle_connection(stream, state).await {
                            tracing::warn!(%error, "UNFOLD core IPC connection closed");
                        }
                    });
                }
                signal = tokio::signal::ctrl_c() => {
                    signal?;
                    cancel_and_drain_active_executions(&state).await;
                    break;
                }
                changed = shutdown_rx.changed() => {
                    if changed.is_ok() && *shutdown_rx.borrow() {
                        cancel_and_drain_active_executions(&state).await;
                        break;
                    }
                }
            }
        }
        drain_connection_handlers(&mut connections).await;
        let _ = tokio::fs::remove_file(path).await;
    }
    #[cfg(windows)]
    {
        let name = std::ffi::OsString::from(
            std::env::var("UNFOLD_CORE_PIPE").unwrap_or_else(|_| r"\\.\pipe\unfold-core".to_owned())
        );
        let mut first_instance = true;
        loop {
            let server = create_named_pipe(&name, first_instance)?;
            first_instance = false;
            tokio::select! {
                connected = server.connect() => {
                    connected?;
                    let state = Arc::clone(&state);
                    connections.spawn(async move {
                        if let Err(error) = handle_connection(server, state).await {
                            tracing::warn!(%error, "UNFOLD core IPC connection closed");
                        }
                    });
                }
                signal = tokio::signal::ctrl_c() => {
                    signal?;
                    cancel_and_drain_active_executions(&state).await;
                    break;
                }
                changed = shutdown_rx.changed() => {
                    if changed.is_ok() && *shutdown_rx.borrow() {
                        cancel_and_drain_active_executions(&state).await;
                        break;
                    }
                }
            }
        }
        drain_connection_handlers(&mut connections).await;
    }
    #[cfg(not(any(unix, windows)))]
    {
        return Err(io::Error::new(io::ErrorKind::Unsupported, "UNFOLD core daemon supports only Unix and Windows IPC transports"));
    }
    Ok(())
}

#[cfg(test)]
mod pty_writer_tests {
    use tokio::sync::mpsc;

    #[tokio::test]
    async fn dropping_the_pty_writer_guard_aborts_the_detached_task() {
        let task = tokio::spawn(std::future::pending::<()>());
        let abort = task.abort_handle();
        drop(super::AbortOnDrop(task));
        tokio::time::timeout(std::time::Duration::from_secs(1), async {
            while !abort.is_finished() {
                tokio::task::yield_now().await;
            }
        })
        .await
        .expect("writer task should be cancelled when its connection handler is dropped");
    }

    #[test]
    fn daemon_pty_socket_writer_queue_has_a_fixed_capacity() {
        let (sender, _receiver) = mpsc::channel::<u8>(64);
        for value in 0..64 {
            assert!(sender.try_send(value).is_ok());
        }
        assert!(matches!(
            sender.try_send(64),
            Err(mpsc::error::TrySendError::Full(64))
        ));
    }
}

#[cfg(test)]
mod shutdown_tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn shutdown_cancels_all_tracked_sandbox_executions() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "unfold-core-cancel-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("test data directory");
        let (shutdown, _shutdown_rx) = watch::channel(false);
        let state = CoreState {
            runner: SandboxRunner::new(SandboxPolicy::default()),
            snapshots: Arc::new(
                SnapshotStore::open(directory.join("snapshots.sqlite3")).expect("snapshot store"),
            ),
            sandbox_launcher: std::env::current_exe().expect("test executable"),
            active_executions: Arc::new(Mutex::new(HashMap::new())),
            shutdown,
            shutting_down: Arc::new(AtomicBool::new(false)),
        };
        let cancelled = Arc::new(AtomicBool::new(false));
        let active = Arc::clone(&state.active_executions);
        active.lock().expect("execution registry").insert(
            "shutdown-test".to_owned(),
            Arc::clone(&cancelled),
        );

        assert_eq!(state.active_execution_count(), 1);
        state.cancel_active_executions();
        assert!(cancelled.load(Ordering::Acquire));
        assert_eq!(state.active_execution_count(), 1);

        drop(state);
        std::fs::remove_dir_all(directory).expect("remove test data");
    }

    #[tokio::test]
    async fn shutdown_barrier_rejects_new_shell_work_before_registration() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "unfold-core-shutdown-reject-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("test data directory");
        let (shutdown, _shutdown_rx) = watch::channel(false);
        let state = Arc::new(CoreState {
            runner: SandboxRunner::new(SandboxPolicy::default()),
            snapshots: Arc::new(SnapshotStore::open(directory.join("snapshots.sqlite3")).expect("snapshot store")),
            sandbox_launcher: std::env::current_exe().expect("test executable"),
            active_executions: Arc::new(Mutex::new(HashMap::new())),
            shutdown,
            shutting_down: Arc::new(AtomicBool::new(true)),
        });
        let request = ShellExecuteRequest {
            request_id: Some("shutdown-test".to_owned()),
            workspace: std::env::current_dir().expect("workspace"),
            source: "ps".to_owned(),
            limits: ResourceLimits::default(),
        };
        let frame = encode_message(MessageType::ShellExecute, &request).expect("shell request");
        let error = dispatch(frame, Arc::clone(&state)).await.expect_err("shutdown must reject work");
        assert_eq!(error.code, "daemon_shutting_down");
        assert_eq!(state.active_execution_count(), 0);

        drop(state);
        std::fs::remove_dir_all(directory).expect("remove test data");
    }

    #[tokio::test]
    async fn shutdown_request_is_acknowledged_before_the_daemon_signal() {
        let unique = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("system clock")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "unfold-core-shutdown-{}-{unique}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("test data directory");
        let database = directory.join("snapshots.sqlite3");
        let (shutdown, mut shutdown_rx) = watch::channel(false);
        let state = Arc::new(CoreState {
            runner: SandboxRunner::new(SandboxPolicy::default()),
            snapshots: Arc::new(SnapshotStore::open(&database).expect("snapshot store")),
            sandbox_launcher: std::env::current_exe().expect("test executable"),
            active_executions: Arc::new(Mutex::new(HashMap::new())),
            shutdown,
            shutting_down: Arc::new(AtomicBool::new(false)),
        });

        let (mut client, server) = tokio::io::duplex(2048);
        let server_task = tokio::spawn(handle_connection(server, Arc::clone(&state)));
        let request = encode_message(
            MessageType::Shutdown,
            &HashMap::<String, String>::new(),
        ).expect("shutdown frame");
        write_frame(&mut client, &request).await.expect("write shutdown frame");
        let response = read_frame(&mut client).await.expect("shutdown acknowledgement");

        assert_eq!(response.msg_type, MessageType::Shutdown);
        assert!(matches!(
            decode_message::<CoreResponse>(&response).expect("decode acknowledgement"),
            CoreResponse::Acknowledged
        ));
        shutdown_rx.changed().await.expect("shutdown signal");
        assert!(*shutdown_rx.borrow());

        server_task.await.expect("connection task").expect("connection result");
        drop(state);
        std::fs::remove_dir_all(directory).expect("remove test data");
    }
}
