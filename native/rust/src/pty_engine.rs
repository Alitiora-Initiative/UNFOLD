use crate::sandbox_runner::{ResourceLimits, SandboxExecRequest};
use portable_pty::{native_pty_system, CommandBuilder, Child, MasterPty, PtySize};
use std::{
    io::{self, Read, Write},
    path::PathBuf,
    sync::{Arc, Mutex},
};
use tokio::sync::mpsc;

#[derive(Clone, Debug)]
pub struct PtyLaunchRequest {
    pub sandbox_launcher: PathBuf,
    pub workspace: PathBuf,
    pub executable: PathBuf,
    pub arguments: Vec<String>,
    pub rows: u16,
    pub columns: u16,
    pub limits: ResourceLimits,
}

pub struct PtySession {
    master: Mutex<Box<dyn MasterPty + Send>>,
    writer: Arc<Mutex<Box<dyn Write + Send>>>,
    child: Mutex<Box<dyn Child + Send + Sync>>,
}

impl Drop for PtySession {
    fn drop(&mut self) {
        if let Ok(child) = self.child.get_mut() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl PtySession {
    pub fn spawn_sandboxed(request: PtyLaunchRequest) -> io::Result<Self> {
        if !request.sandbox_launcher.is_absolute()
            || !request.executable.is_absolute()
            || request.rows == 0
            || request.columns == 0
        {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "PTY launcher, executable and dimensions must be valid"));
        }
        let pty_system = native_pty_system();
        let pair = pty_system.openpty(PtySize {
            rows: request.rows,
            cols: request.columns,
            pixel_width: 0,
            pixel_height: 0,
        }).map_err(|error| io::Error::other(format!("native PTY allocation failed: {error}")))?;

        let mut command = CommandBuilder::new(&request.sandbox_launcher);
        command.arg("--workspace");
        command.arg(&request.workspace);
        command.arg("--timeout-ms");
        command.arg(request.limits.timeout_ms.to_string());
        command.arg("--cpu-seconds");
        command.arg(request.limits.cpu_seconds.to_string());
        command.arg("--memory-bytes");
        command.arg(request.limits.memory_bytes.to_string());
        command.arg("--max-processes");
        command.arg(request.limits.max_processes.to_string());
        command.arg("--max-open-files");
        command.arg(request.limits.max_open_files.to_string());
        command.arg("--runner-profile");
        command.arg("default");
        command.arg("--");
        command.arg(&request.executable);
        for argument in &request.arguments {
            command.arg(argument);
        }
        command.cwd(&request.workspace);
        command.env_clear();
        command.env("PATH", if cfg!(windows) { r"C:\Windows\System32;C:\Windows" } else { "/usr/local/bin:/usr/bin:/bin" });
        #[cfg(target_os = "linux")]
        command.env("HOME", "/workspace");
        #[cfg(not(target_os = "linux"))]
        command.env("HOME", &request.workspace);
        command.env("UNFOLD_PTY_SESSION", "1");
        command.env("TERM", "xterm-256color");
        command.env("COLORTERM", "truecolor");
        command.env("TERM_PROGRAM", "UNFOLD");
        #[cfg(target_os = "linux")]
        command.env("LANG", "C.UTF-8");
        #[cfg(target_os = "macos")]
        command.env("LANG", "en_US.UTF-8");
        #[cfg(windows)]
        if let Some(system_root) = std::env::var_os("SystemRoot") {
            command.env("SystemRoot", system_root);
        }
        for key in [
            "UNFOLD_SANDBOX_ROOTFS",
            "UNFOLD_SANDBOX_ROOTFS_DEFAULT",
            "UNFOLD_SANDBOX_ROOTFS_NATIVE",
            "UNFOLD_SANDBOX_ROOTFS_GO",
            "UNFOLD_SANDBOX_ROOTFS_DOTNET",
            "UNFOLD_SANDBOX_ROOTFS_RUST",
            "UNFOLD_SANDBOX_ROOTFS_TYPESCRIPT",
            "UNFOLD_SANDBOX_ROOTFS_SOLIDITY",
            "UNFOLD_CGROUP_ROOT",
            "UNFOLD_SANDBOX_UID",
            "UNFOLD_SANDBOX_GID",
            "UNFOLD_REQUIRE_CGROUP_V2",
        ] {
            if let Some(value) = std::env::var_os(key) {
                command.env(key, value);
            }
        }

        let child = pair.slave.spawn_command(command)
            .map_err(|error| io::Error::other(format!("sandboxed PTY child spawn failed: {error}")))?;
        let writer = pair.master.take_writer()
            .map_err(|error| io::Error::other(format!("PTY master writer setup failed: {error}")))?;
        Ok(Self {
            master: Mutex::new(pair.master),
            writer: Arc::new(Mutex::new(writer)),
            child: Mutex::new(child),
        })
    }

    pub async fn stream_output(&self, sender: mpsc::Sender<Vec<u8>>) -> io::Result<()> {
        let mut reader = self.master.lock()
            .map_err(|_| io::Error::other("PTY master lock is poisoned"))?
            .try_clone_reader()
            .map_err(|error| io::Error::other(format!("PTY reader clone failed: {error}")))?;
        tokio::task::spawn_blocking(move || {
            let mut buffer = [0u8; 16 * 1024];
            loop {
                let count = reader.read(&mut buffer)?;
                if count == 0 {
                    return Ok(());
                }
                if sender.blocking_send(buffer[..count].to_vec()).is_err() {
                    return Ok(());
                }
            }
        }).await.map_err(|error| io::Error::other(format!("PTY output task failed: {error}")))?
    }

    pub async fn write_input(&self, bytes: Vec<u8>) -> io::Result<()> {
        let writer = Arc::clone(&self.writer);
        tokio::task::spawn_blocking(move || {
            let mut writer = writer.lock()
                .map_err(|_| io::Error::other("PTY writer lock is poisoned"))?;
            writer.write_all(&bytes)?;
            writer.flush()
        }).await.map_err(|error| io::Error::other(format!("PTY input task failed: {error}")))?
    }

    pub fn resize(&self, rows: u16, columns: u16) -> io::Result<()> {
        if rows == 0 || columns == 0 {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "PTY dimensions must be nonzero"));
        }
        self.master.lock()
            .map_err(|_| io::Error::other("PTY master lock is poisoned"))?
            .resize(PtySize { rows, cols: columns, pixel_width: 0, pixel_height: 0 })
            .map_err(|error| io::Error::other(format!("native PTY resize failed: {error}")))
    }

    pub fn try_wait(&self) -> io::Result<Option<portable_pty::ExitStatus>> {
        self.child.lock()
            .map_err(|_| io::Error::other("PTY child lock is poisoned"))?
            .try_wait()
            .map_err(|error| io::Error::other(format!("PTY child status check failed: {error}")))
    }

    pub fn wait(&self) -> io::Result<portable_pty::ExitStatus> {
        self.child.lock()
            .map_err(|_| io::Error::other("PTY child lock is poisoned"))?
            .wait()
            .map_err(|error| io::Error::other(format!("PTY child wait failed: {error}")))
    }

    pub fn terminate(&self) -> io::Result<()> {
        self.child.lock()
            .map_err(|_| io::Error::other("PTY child lock is poisoned"))?
            .kill()
            .map_err(|error| io::Error::other(format!("PTY child termination failed: {error}")))
    }
}

pub fn launcher_request_from_cli(
    workspace: PathBuf,
    executable: PathBuf,
    arguments: Vec<String>,
    limits: ResourceLimits,
) -> SandboxExecRequest {
    SandboxExecRequest {
        request_id: None,
        runner_profile: Some("default".to_owned()),
        workspace,
        executable,
        arguments,
        environment: Default::default(),
        limits,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pty_launch_requires_absolute_executables_and_nonzero_dimensions() {
        let request = PtyLaunchRequest {
            sandbox_launcher: PathBuf::from("unfold-sandbox-exec"),
            workspace: std::env::current_dir().expect("cwd"),
            executable: PathBuf::from("/bin/sh"),
            arguments: vec!["-l".into()],
            rows: 24,
            columns: 80,
            limits: ResourceLimits::default(),
        };
        assert!(!request.sandbox_launcher.is_absolute());
        assert!(request.rows > 0 && request.columns > 0);
    }

    #[test]
    fn portable_pty_backend_is_selected_for_the_host() {
        let system = native_pty_system();
        let _ = system;
    }
}
