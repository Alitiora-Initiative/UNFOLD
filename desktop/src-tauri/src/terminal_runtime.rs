use std::{
    io::{Read, Write},
    process::{Command, Stdio},
    sync::Mutex,
    thread,
};

use portable_pty::{native_pty_system, Child, CommandBuilder, MasterPty, PtySize};
use tauri::{AppHandle, Emitter, Manager, State};

const TERMINAL_IMAGE: &str = "unfl-terminal:1";
const MAX_TERMINAL_OUTPUT_BYTES: usize = 16 * 1024 * 1024;

struct TerminalSession {
    writer: Box<dyn Write + Send>,
    master: Box<dyn MasterPty + Send>,
    child: Box<dyn Child + Send + Sync>,
    container_name: String,
}

fn stop_container(container_name: &str) {
    let Ok(mut process) = Command::new("docker")
        .args(["stop", "--time", "2", container_name])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    else {
        return;
    };

    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(4);
    loop {
        match process.try_wait() {
            Ok(Some(_)) | Err(_) => break,
            Ok(None) if std::time::Instant::now() < deadline => {
                thread::sleep(std::time::Duration::from_millis(100));
            }
            Ok(None) => {
                let _ = process.kill();
                let _ = process.wait();
                break;
            }
        }
    }
}

impl Drop for TerminalSession {
    fn drop(&mut self) {
        // Stop the container by its generated name before closing the Docker PTY client.
        // This avoids leaving a shell running when the desktop window closes.
        stop_container(&self.container_name);
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[derive(Default)]
pub struct TerminalState(Mutex<Option<TerminalSession>>);

fn terminal_id() -> Result<String, String> {
    let mut bytes = [0u8; 8];
    getrandom::getrandom(&mut bytes)
        .map_err(|_| "Could not create a unique terminal session.".to_string())?;
    Ok(bytes.iter().map(|byte| format!("{byte:02x}")).collect())
}

fn require_terminal_image() -> Result<(), String> {
    let docker = Command::new("docker")
        .args(["image", "inspect", TERMINAL_IMAGE])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map_err(|_| {
            "Docker is not installed or is not available in PATH. Install Docker Desktop or Docker Engine first.".to_string()
        })?;

    if !docker.success() {
        return Err(
            "The UNFL Terminal Ubuntu image is not installed. Build it with bash scripts/build_unfl_terminal_image.sh (Linux/macOS) or scripts/build_unfl_terminal_image.ps1 (Windows PowerShell) from the UNFOLD project folder.".to_string(),
        );
    }
    Ok(())
}

#[tauri::command]
pub fn unfl_terminal_start(
    app: AppHandle,
    state: State<'_, TerminalState>,
    cols: u16,
    rows: u16,
) -> Result<String, String> {
    if !(40..=240).contains(&cols) || !(10..=80).contains(&rows) {
        return Err("Terminal dimensions are outside the supported range.".to_string());
    }

    let mut current = state
        .0
        .lock()
        .map_err(|_| "Terminal state is temporarily unavailable.".to_string())?;
    let clear_finished_session = match current.as_mut() {
        Some(session) => match session.child.try_wait() {
            Ok(None) => return Err("UNFL Terminal is already running.".to_string()),
            Ok(Some(_)) | Err(_) => true,
        },
        None => false,
    };
    if clear_finished_session {
        *current = None;
    }

    require_terminal_image()?;
    let session_name = format!("unfl-terminal-{}", terminal_id()?);
    let pty_system = native_pty_system();
    let pair = pty_system
        .openpty(PtySize {
            rows,
            cols,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|_| "Could not allocate the UNFL Terminal screen.".to_string())?;

    let mut command = CommandBuilder::new("docker");
    command.args([
        "run",
        "--pull=never",
        "--rm",
        "--interactive",
        "--tty",
        "--name",
        &session_name,
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--memory=2g",
        "--memory-swap=2g",
        "--cpus=2",
        "--ulimit",
        "nofile=512:512",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,nodev,size=256m",
        "--tmpfs",
        "/home/unfl:rw,nosuid,nodev,size=512m,uid=1000,gid=1000",
        "--mount",
        "type=volume,source=unfl-terminal-workspace,target=/workspace",
        "--workdir",
        "/workspace",
        "--user",
        "1000:1000",
        "--env",
        "HOME=/home/unfl",
        "--env",
        "TERM=xterm-256color",
        "--env",
        "LANG=C.UTF-8",
        "--env",
        "HISTFILE=/workspace/.bash_history",
        "--env",
        "CARGO_NET_OFFLINE=true",
        "--env",
        "GOPROXY=off",
        "--env",
        "GOSUMDB=off",
        "--env",
        "PIP_NO_INDEX=1",
        "--env",
        "NPM_CONFIG_OFFLINE=true",
        "--env",
        "DOTNET_CLI_TELEMETRY_OPTOUT=1",
        TERMINAL_IMAGE,
        "/usr/bin/bash",
        "--login",
    ]);

    let child = pair
        .slave
        .spawn_command(command)
        .map_err(|_| "Docker could not start the isolated UNFL Terminal session.".to_string())?;
    drop(pair.slave);

    let mut reader = pair
        .master
        .try_clone_reader()
        .map_err(|_| "Could not open the terminal output stream.".to_string())?;
    let writer = pair
        .master
        .take_writer()
        .map_err(|_| "Could not open the terminal input stream.".to_string())?;
    let master = pair.master;

    let output_app = app.clone();
    let output_container_name = session_name.clone();
    let output_reader = thread::Builder::new()
        .name("unfl-terminal-output".to_string())
        .spawn(move || {
            let mut buffer = [0u8; 8192];
            let mut emitted_bytes = 0usize;
            let mut output_limit_reached = false;
            loop {
                match reader.read(&mut buffer) {
                    Ok(0) | Err(_) => break,
                    Ok(count) => {
                        if emitted_bytes.saturating_add(count) > MAX_TERMINAL_OUTPUT_BYTES {
                            output_limit_reached = true;
                            let _ = output_app
                                .emit("unfl-terminal-output-limit", MAX_TERMINAL_OUTPUT_BYTES);
                            stop_container(&output_container_name);
                            break;
                        }
                        emitted_bytes += count;
                        let chunk = String::from_utf8_lossy(&buffer[..count]).into_owned();
                        if output_app.emit("unfl-terminal-output", chunk).is_err() {
                            break;
                        }
                    }
                }
            }
            if !output_limit_reached {
                let _ = output_app.emit("unfl-terminal-exited", ());
            }
        });
    if output_reader.is_err() {
        let mut child = child;
        let _ = child.kill();
        let _ = child.wait();
        return Err("Could not start the terminal output reader.".to_string());
    }

    *current = Some(TerminalSession {
        writer,
        master,
        child,
        container_name: session_name,
    });

    Ok("UNFL Terminal connected to its isolated Ubuntu workspace.".to_string())
}

#[tauri::command]
pub fn unfl_terminal_input(state: State<'_, TerminalState>, input: String) -> Result<(), String> {
    if input.len() > 8192 {
        return Err("Terminal input exceeded the per-message limit.".to_string());
    }
    let mut current = state
        .0
        .lock()
        .map_err(|_| "Terminal state is temporarily unavailable.".to_string())?;
    let session = current
        .as_mut()
        .ok_or_else(|| "Start UNFL Terminal before sending input.".to_string())?;
    session
        .writer
        .write_all(input.as_bytes())
        .and_then(|()| session.writer.flush())
        .map_err(|_| "The terminal input stream has closed.".to_string())
}

#[tauri::command]
pub fn unfl_terminal_resize(
    state: State<'_, TerminalState>,
    cols: u16,
    rows: u16,
) -> Result<(), String> {
    if !(40..=240).contains(&cols) || !(10..=80).contains(&rows) {
        return Err("Terminal dimensions are outside the supported range.".to_string());
    }
    let current = state
        .0
        .lock()
        .map_err(|_| "Terminal state is temporarily unavailable.".to_string())?;
    let session = current
        .as_ref()
        .ok_or_else(|| "The terminal is not running.".to_string())?;
    session
        .master
        .resize(PtySize {
            rows,
            cols,
            pixel_width: 0,
            pixel_height: 0,
        })
        .map_err(|_| "Could not resize the terminal.".to_string())
}

#[tauri::command]
pub fn unfl_terminal_stop(state: State<'_, TerminalState>) -> Result<(), String> {
    let mut current = state
        .0
        .lock()
        .map_err(|_| "Terminal state is temporarily unavailable.".to_string())?;
    current.take();
    Ok(())
}

pub fn stop_on_exit(handle: &AppHandle) {
    if let Some(state) = handle.try_state::<TerminalState>() {
        if let Ok(mut current) = state.0.lock() {
            current.take();
        }
    }
}
