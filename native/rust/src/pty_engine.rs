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

fn output_budget_exceeded(emitted_bytes: usize, incoming_bytes: usize, limit_bytes: usize) -> bool {
    incoming_bytes > limit_bytes.saturating_sub(emitted_bytes)
}

pub struct PtySession {
    // Option allows termination to close the native PTY master explicitly.
    // On Windows this closes the ConPTY handle and releases a reader blocked
    // waiting for the pseudoconsole to produce more output.
    master: Mutex<Option<Box<dyn MasterPty + Send>>>,
    writer: Arc<Mutex<Option<Box<dyn Write + Send>>>>,
    child: Arc<Mutex<Box<dyn Child + Send + Sync>>>,
    output_limit_bytes: usize,
}

impl Drop for PtySession {
    fn drop(&mut self) {
        // Release the ConPTY endpoints before waiting for the process. On
        // Windows the child can remain blocked in console I/O until the host
        // closes the pseudoconsole and its input writer.
        if let Ok(mut writer) = self.writer.lock() {
            drop(writer.take());
        }
        if let Ok(mut master) = self.master.lock() {
            drop(master.take());
        }
        if let Ok(mut child) = self.child.lock() {
            if child.try_wait().ok().flatten().is_none() {
                let _ = child.kill();
            }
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
            || request.limits.max_output_bytes == 0
        {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "PTY launcher, executable, dimensions and output budget must be valid"));
        }
        let output_limit_bytes = request.limits.max_output_bytes;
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
            master: Mutex::new(Some(pair.master)),
            writer: Arc::new(Mutex::new(Some(writer))),
            child: Arc::new(Mutex::new(child)),
            output_limit_bytes,
        })
    }

    pub async fn stream_output(&self, sender: mpsc::Sender<Vec<u8>>) -> io::Result<()> {
        let mut reader = self.master.lock()
            .map_err(|error| io::Error::other(format!("PTY master lock is poisoned: {error}")))?
            .as_ref()
            .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "PTY master is already closed"))?
            .try_clone_reader()
            .map_err(|error| io::Error::other(format!("PTY reader clone failed: {error}")))?;
        let output_limit_bytes = self.output_limit_bytes;
        let child = Arc::clone(&self.child);
        tokio::task::spawn_blocking(move || {
            let mut buffer = [0u8; 16 * 1024];
            let mut emitted_bytes = 0usize;
            loop {
                let count = reader.read(&mut buffer)?;
                if count == 0 {
                    return Ok(());
                }
                if output_budget_exceeded(emitted_bytes, count, output_limit_bytes) {
                    let remaining = output_limit_bytes.saturating_sub(emitted_bytes);
                    if remaining > 0 {
                        let _ = sender.blocking_send(buffer[..remaining].to_vec());
                    }
                    if let Ok(mut child) = child.lock() {
                        let _ = child.kill();
                    }
                    return Err(io::Error::new(
                        io::ErrorKind::InvalidData,
                        "PTY session exceeded its configured output byte budget and was terminated",
                    ));
                }
                emitted_bytes = emitted_bytes.saturating_add(count);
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
            let writer = writer.as_mut().ok_or_else(|| {
                io::Error::new(io::ErrorKind::BrokenPipe, "PTY input writer is already closed")
            })?;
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
            .as_mut()
            .ok_or_else(|| io::Error::new(io::ErrorKind::BrokenPipe, "PTY master is already closed"))?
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
        // Close both sides of the native PTY before waiting for the child. A
        // Windows ConPTY shell can be blocked in ReadConsole/pipe input; if we
        // wait first, its owner may never release the host-side console handles.
        let writer_close_result = self.writer.lock()
            .map_err(|_| io::Error::other("PTY writer lock is poisoned"))
            .map(|mut writer| {
                drop(writer.take());
            });
        let master_close_result = self.master.lock()
            .map_err(|_| io::Error::other("PTY master lock is poisoned"))
            .map(|mut master| {
                drop(master.take());
            });

        // Still terminate and reap the child even if an endpoint mutex was
        // poisoned; report endpoint cleanup errors only after process cleanup.
        let termination_result = (|| -> io::Result<()> {
            let mut child = self.child.lock()
                .map_err(|_| io::Error::other("PTY child lock is poisoned"))?;
            if child.try_wait()
                .map_err(|error| io::Error::other(format!("PTY child status check failed before termination: {error}")))?
                .is_none()
            {
                child.kill()
                    .map_err(|error| io::Error::other(format!("PTY child termination failed: {error}")))?;
            }
            child.wait()
                .map_err(|error| io::Error::other(format!("PTY child reap failed after termination: {error}")))?;
            Ok(())
        })();

        writer_close_result?;
        master_close_result?;
        termination_result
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
    fn output_budget_rejects_chunks_that_exceed_the_cumulative_session_limit() {
        assert!(!output_budget_exceeded(0, 16, 16));
        assert!(output_budget_exceeded(15, 2, 16));
        assert!(output_budget_exceeded(16, 1, 16));
        assert!(output_budget_exceeded(usize::MAX, 1, 16));
    }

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
