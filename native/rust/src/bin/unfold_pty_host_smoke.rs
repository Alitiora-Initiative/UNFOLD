use std::{env, io, path::PathBuf, sync::Arc, time::Duration};
use tokio::sync::mpsc;
use unfold_core::{
    pty_engine::{PtyLaunchRequest, PtySession},
    sandbox_runner::ResourceLimits,
};

const MAX_OUTPUT_BYTES: usize = 1024 * 1024;
const READY: &[u8] = b"UNFOLD_PTY_READY";
const COMPLETE: &[u8] = b"UNFOLD_PTY_OK";

fn contains_bytes(haystack: &[u8], needle: &[u8]) -> bool {
    !needle.is_empty() && haystack.windows(needle.len()).any(|window| window == needle)
}

async fn receive_until(
    receiver: &mut mpsc::Receiver<Vec<u8>>,
    output: &mut Vec<u8>,
    marker: &[u8],
    limit: Duration,
) -> io::Result<()> {
    tokio::time::timeout(limit, async {
        while !contains_bytes(output, marker) {
            let chunk = receiver.recv().await.ok_or_else(|| {
                let transcript = String::from_utf8_lossy(output);
                let diagnostic = transcript.chars().take(4096).collect::<String>();
                io::Error::new(
                    io::ErrorKind::BrokenPipe,
                    format!("PTY closed before the expected marker; transcript: {diagnostic:?}"),
                )
            })?;
            if output.len().saturating_add(chunk.len()) > MAX_OUTPUT_BYTES {
                return Err(io::Error::new(io::ErrorKind::InvalidData, "PTY smoke output exceeded its bound"));
            }
            output.extend_from_slice(&chunk);
        }
        Ok(())
    }).await.map_err(|_| {
        let transcript = String::from_utf8_lossy(output);
        let diagnostic = transcript.chars().take(4096).collect::<String>();
        io::Error::new(
            io::ErrorKind::TimedOut,
            format!(
                "PTY smoke timed out waiting for marker {:?}; transcript so far: {diagnostic:?}",
                String::from_utf8_lossy(marker)
            ),
        )
    })?
}

async fn terminate_and_drain(
    session: &PtySession,
    stream_task: tokio::task::JoinHandle<io::Result<()>>,
) {
    eprintln!("PTY smoke: terminating child and closing ConPTY endpoints");
    if let Err(error) = session.terminate() {
        eprintln!("PTY smoke cleanup: child termination/master close returned: {error}");
    }
    match tokio::time::timeout(Duration::from_secs(5), stream_task).await {
        Ok(Ok(Ok(()))) => {}
        Ok(Ok(Err(error))) => eprintln!("PTY smoke cleanup: output stream ended with: {error}"),
        Ok(Err(error)) => eprintln!("PTY smoke cleanup: output task failed: {error}"),
        Err(_) => eprintln!("PTY smoke cleanup: output reader did not stop after closing the PTY master"),
    }
}

#[cfg(windows)]
fn shell_command(workspace: &std::path::Path) -> io::Result<(PathBuf, Vec<String>, Vec<u8>)> {
    let root = env::var_os("SystemRoot").unwrap_or_else(|| r"C:\Windows".into());
    let shell = PathBuf::from(root).join("System32").join("cmd.exe");
    // Run a real batch file instead of a compound /c command. cmd.exe parses
    // an entire "&"-joined command line before delayed expansion can observe
    // the value read by SET /P; line-by-line batch execution avoids that
    // parse-time expansion trap and tests actual terminal stdin handling.
    let script_path = workspace.join("unfold-pty-smoke.cmd");
    let script = concat!(
        "@echo off\r\n",
        "setlocal EnableDelayedExpansion\r\n",
        "echo UNFOLD_PTY_READY\r\n",
        "set /p \"response=\"\r\n",
        "echo UNFOLD_PTY_RESPONSE=[!response!]\r\n",
        "if /I \"!response!\"==\"UNFOLD_PTY_INPUT_OK\" goto :success\r\n",
        "echo UNFOLD_PTY_BAD_INPUT\r\n",
        "exit /b 24\r\n",
        ":success\r\n",
        "echo UNFOLD_PTY_OK\r\n",
        "exit /b 0\r\n"
    );
    std::fs::write(&script_path, script)?;
    Ok((
        shell,
        vec![
            "/d".into(),
            "/v:on".into(),
            "/q".into(),
            "/c".into(),
            // The Windows AppContainer runner copies the input workspace
            // into its package-owned AC directory before launching cmd.exe.
            // A relative batch-file name resolves inside that staged current
            // directory; the original absolute temp path is not accessible to
            // the AppContainer child.
            r".\unfold-pty-smoke.cmd".into(),
        ],
        b"UNFOLD_PTY_INPUT_OK\r\n".to_vec(),
    ))
}
#[cfg(not(windows))]
fn shell_command() -> (PathBuf, Vec<String>, Vec<u8>) {
    let shell = PathBuf::from("/bin/sh");
    let script = r#"for fd in 0 1 2; do if test -t "$fd"; then printf 'tty%s=yes ' "$fd"; else printf 'tty%s=no ' "$fd"; fi; done; if test -c /dev/tty; then printf 'devtty=yes '; else printf 'devtty=no '; fi; if test -c /dev/ptmx; then printf 'ptmx=yes\n'; else printf 'ptmx=no\n'; fi; test -t 0 && test -t 1 && test -t 2 && test -c /dev/tty && test -c /dev/ptmx || exit 23; printf 'UNFOLD_PTY_READY\n'; IFS= read -r response; [ "$response" = "UNFOLD_PTY_INPUT_OK" ] || exit 24; printf 'UNFOLD_PTY_OK\n'"#;
    (shell, vec!["-c".into(), script.into()], b"UNFOLD_PTY_INPUT_OK\n".to_vec())
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut args = env::args_os().skip(1);
    let launcher = PathBuf::from(args.next().ok_or("missing sandbox launcher")?).canonicalize()?;
    let workspace = PathBuf::from(args.next().ok_or("missing workspace")?).canonicalize()?;
    #[cfg(windows)]
    let (executable, arguments, input) = shell_command(&workspace)?;
    #[cfg(not(windows))]
    let (executable, arguments, input) = shell_command();
    let mut limits = ResourceLimits::default();
    limits.timeout_ms = 25_000;
    limits.max_output_bytes = MAX_OUTPUT_BYTES;
    eprintln!("PTY smoke: opening native ConPTY and sandboxed child");
    let session = Arc::new(PtySession::spawn_sandboxed(PtyLaunchRequest {
        sandbox_launcher: launcher,
        workspace,
        executable,
        arguments,
        rows: 24,
        columns: 80,
        limits,
    })?);
    eprintln!("PTY smoke: sandboxed child launched; starting output reader");
    let (sender, mut receiver) = mpsc::channel(64);
    let reader = Arc::clone(&session);
    let stream_task = tokio::spawn(async move { reader.stream_output(sender).await });
    let mut output = Vec::new();

    eprintln!("PTY smoke: waiting for child READY marker");
    if let Err(error) = receive_until(&mut receiver, &mut output, READY, Duration::from_secs(10)).await {
        terminate_and_drain(&session, stream_task).await;
        return Err(error.into());
    }
    eprintln!("PTY smoke: READY received; sending terminal input");
    if let Err(error) = session.write_input(input).await {
        terminate_and_drain(&session, stream_task).await;
        return Err(error.into());
    }
    eprintln!("PTY smoke: input sent; waiting for child completion marker");
    if let Err(error) = receive_until(&mut receiver, &mut output, COMPLETE, Duration::from_secs(10)).await {
        terminate_and_drain(&session, stream_task).await;
        return Err(error.into());
    }

    eprintln!("PTY smoke: completion marker received; waiting for child exit");
    let waiter = Arc::clone(&session);
    let status = tokio::task::spawn_blocking(move || waiter.wait()).await??;
    eprintln!("PTY smoke: child exited; draining terminal output");
    while let Some(chunk) = receiver.recv().await {
        if output.len().saturating_add(chunk.len()) > MAX_OUTPUT_BYTES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "PTY output exceeded its bound").into());
        }
        output.extend_from_slice(&chunk);
    }
    stream_task.await??;
    if !status.success() {
        return Err(io::Error::other("PTY shell exited unsuccessfully").into());
    }
    let transcript = String::from_utf8_lossy(&output);
    if !transcript.contains("UNFOLD_PTY_READY") || !transcript.contains("UNFOLD_PTY_OK") {
        return Err(io::Error::other("PTY did not complete input/output handshake").into());
    }
    println!("PASS: native PTY controlling terminal, input and output handshake succeeded.");
    Ok(())
}
