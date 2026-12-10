use serde_json::Value;
use std::{collections::BTreeMap, env, io, path::PathBuf, process::ExitCode};
use unfold_core::{
    core_service::{PingRequest, ShellExecuteRequest, SnapshotCreateRequest, SnapshotRestoreRequest},
    ipc_protocol::{decode_message, encode_message, read_frame, write_frame, Frame, MessageType},
    sandbox_runner::{ResourceLimits, SandboxExecRequest},
};
#[cfg(unix)]
use unfold_core::ipc_protocol::connect_unix;
#[cfg(windows)]
use unfold_core::ipc_protocol::connect_named_pipe;

async fn exchange<S>(stream: &mut S, request: Frame) -> io::Result<(MessageType, Value)>
where
    S: tokio::io::AsyncRead + tokio::io::AsyncWrite + Unpin,
{
    write_frame(stream, &request).await?;
    let response = read_frame(stream).await?;
    let value: Value = decode_message(&response)?;
    if response.msg_type == MessageType::Error {
        return Err(io::Error::other(value.to_string()));
    }
    Ok((response.msg_type, value))
}

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, message)
}

fn absolute_path(value: Option<String>, label: &str) -> io::Result<PathBuf> {
    let path = PathBuf::from(value.ok_or_else(|| invalid(&format!("{label} is required")))?);
    if !path.is_absolute() {
        return Err(invalid(&format!("{label} must be an absolute path")));
    }
    Ok(path)
}

fn new_request_id() -> io::Result<String> {
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?
        .as_nanos();
    Ok(format!("corectl-{}-{nanos}", std::process::id()))
}

async fn run() -> io::Result<i32> {
    let mut args = env::args().skip(1);
    let command = args.next().ok_or_else(|| invalid(
        "usage: unfold-corectl ping | shutdown | snapshot-create DIR [PARENT] | snapshot-restore ID DIR | exec DIR PROFILE ABSOLUTE_EXECUTABLE [ARGS...] | shell DIR COMMAND",
    ))?;
    let (frame, reports_exit): (Frame, bool) = match command.as_str() {
        "ping" => {
            let nonce = new_request_id()?;
            (encode_message(MessageType::Ping, &PingRequest { nonce })?, false)
        }
        "shutdown" => {
            (encode_message(MessageType::Shutdown, &BTreeMap::<String, String>::new())?, false)
        }
        "snapshot-create" => {
            let directory = absolute_path(args.next(), "snapshot directory")?;
            let parent_id = args.next();
            if args.next().is_some() {
                return Err(invalid("snapshot-create accepts a directory and an optional parent snapshot ID"));
            }
            (encode_message(MessageType::SnapshotCreate, &SnapshotCreateRequest { directory, parent_id })?, false)
        }
        "snapshot-restore" => {
            let snapshot_id = args.next().ok_or_else(|| invalid("snapshot ID is required"))?;
            let destination = absolute_path(args.next(), "restore destination")?;
            if args.next().is_some() {
                return Err(invalid("snapshot-restore accepts exactly a snapshot ID and destination directory"));
            }
            (encode_message(MessageType::SnapshotRestore, &SnapshotRestoreRequest { snapshot_id, destination })?, false)
        }
        "exec" => {
            let workspace = absolute_path(args.next(), "workspace path")?;
            let profile = args.next().ok_or_else(|| invalid("runner profile is required"))?;
            if !["default", "native", "go", "dotnet", "rust", "typescript", "solidity"].contains(&profile.as_str()) {
                return Err(invalid("runner profile is not registered"));
            }
            let executable = absolute_path(args.next(), "executable path")?;
            let arguments = args.collect::<Vec<_>>();
            let request = SandboxExecRequest {
                request_id: Some(new_request_id()?),
                runner_profile: Some(profile),
                workspace,
                executable,
                arguments,
                environment: BTreeMap::new(),
                limits: ResourceLimits::default(),
            };
            (encode_message(MessageType::SandboxExecute, &request)?, true)
        }
        "shell" => {
            let workspace = absolute_path(args.next(), "workspace path")?;
            let source = args.collect::<Vec<_>>().join(" ");
            if source.trim().is_empty() {
                return Err(invalid("shell command string is required"));
            }
            (encode_message(MessageType::ShellExecute, &ShellExecuteRequest {
                request_id: Some(new_request_id()?),
                workspace,
                source,
                limits: ResourceLimits::default(),
            })?, true)
        }
        _ => return Err(invalid("unknown unfold-corectl command")),
    };

    #[cfg(unix)]
    let (response_type, response) = {
        let path = env::var_os("UNFOLD_CORE_SOCKET")
            .map(PathBuf::from).unwrap_or_else(|| PathBuf::from("/tmp/unfold.sock"));
        let mut stream = connect_unix(&path).await?;
        exchange(&mut stream, frame).await?
    };

    #[cfg(windows)]
    let (response_type, response) = {
        let name = std::ffi::OsString::from(
            env::var("UNFOLD_CORE_PIPE").unwrap_or_else(|_| r"\\.\pipe\unfold-core".to_owned())
        );
        let mut stream = connect_named_pipe(&name)?;
        exchange(&mut stream, frame).await?
    };

    println!("{}", serde_json::to_string_pretty(&response)
        .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, error))?);
    if reports_exit {
        if let Some(code) = response.get("exit_code").and_then(Value::as_i64) {
            return Ok(code.clamp(0, 255) as i32);
        }
    }
    if response_type == MessageType::Error {
        return Ok(1);
    }
    Ok(0)
}

#[tokio::main]
async fn main() -> ExitCode {
    match run().await {
        Ok(code) => ExitCode::from(code.clamp(0, 255) as u8),
        Err(error) => {
            eprintln!("unfold-corectl: {error}");
            ExitCode::from(1)
        }
    }
}
