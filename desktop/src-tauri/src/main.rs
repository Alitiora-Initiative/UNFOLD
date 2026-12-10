#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use hmac::{Hmac, Mac};
use serde::Deserialize;
use sha2::Sha256;
use std::{
    io::{BufReader, Read, Write},
    net::{SocketAddr, TcpListener, TcpStream},
    path::Path,
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicBool, Ordering},
        Arc, Mutex,
    },
    thread,
    time::{Duration, Instant},
};
use tauri::{ipc::Channel, Manager, RunEvent, WebviewUrl, WebviewWindowBuilder};

mod daemon;
mod pty_bridge;
mod pty_replay;
use daemon::{CoreDaemonProcess, CoreEngineStatus};
use pty_bridge::{PtyEvent, PtySessionManager};

const DESKTOP_BACKEND_PORT: u16 = 43829;

fn secure_data_directory(path: &Path) -> Result<(), Box<dyn std::error::Error>> {
    std::fs::create_dir_all(path)?;
    let metadata = std::fs::symlink_metadata(path)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(std::io::Error::other(
            "UNFOLD desktop data directory must be a real, non-symlink directory",
        )
        .into());
    }
    if !path.is_absolute() {
        return Err(std::io::Error::other(
            "UNFOLD desktop data directory must be an absolute path",
        )
        .into());
    }

    // The directory lives beneath Tauri's per-user AppData location. Unix
    // builds enforce owner-only access explicitly. Windows currently relies on
    // the inherited per-user profile DACL and rejects reparse-point ancestors;
    // an explicit reviewed DACL policy remains a separate hardening task.
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if path.canonicalize()? != path {
            return Err(std::io::Error::other(
                "UNFOLD desktop data directory cannot traverse symlinked or non-canonical ancestors",
            ).into());
        }
        std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700))?;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0400;
        let mut current = std::path::PathBuf::new();
        for component in path.components() {
            current.push(component.as_os_str());
            let component_metadata = std::fs::symlink_metadata(&current)?;
            if component_metadata.file_type().is_symlink()
                || component_metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
            {
                return Err(std::io::Error::other(
                    "UNFOLD desktop data directory cannot traverse Windows reparse points",
                )
                .into());
            }
        }
        if metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0 {
            return Err(std::io::Error::other(
                "UNFOLD desktop data directory cannot be a Windows reparse point",
            )
            .into());
        }
    }
    Ok(())
}

struct BackendProcess {
    child: Mutex<Child>,
    stop_monitor: Arc<AtomicBool>,
}

#[derive(Deserialize)]
struct DesktopHandshakeResponse {
    proof: String,
}

type HmacSha256 = Hmac<Sha256>;

// Only these optional model settings may cross from the launching desktop
// process into the Python sidecar. Database/auth/cloud credentials are not
// inherited; the local desktop backend owns its SQLite database and launch token.
const MODEL_PROVIDER_ENV: &[&str] = &[
    "LLM_PROVIDER",
    "HF_TOKEN",
    "HF_MODEL",
    "HF_CODE_MODEL",
    "HF_VISION_MODEL",
    "HF_EMBEDDING_MODEL",
    "QWEN4_BASE_URL",
    "QWEN4_API_KEY",
    "QWEN4_MODEL_ALIAS",
    "QWEN4_CONTEXT_SIZE",
    "QWEN4_REASONING_EFFORT",
];

#[tauri::command]
fn core_engine_status(state: tauri::State<'_, CoreDaemonProcess>) -> CoreEngineStatus {
    state.status()
}

#[tauri::command]
async fn pty_open(
    state: tauri::State<'_, PtySessionManager>,
    rows: u16,
    columns: u16,
    on_event: Channel<PtyEvent>,
) -> Result<String, String> {
    state.open(rows, columns, on_event).await
}

#[tauri::command]
fn pty_attach(
    state: tauri::State<'_, PtySessionManager>,
    session_id: String,
    after_sequence: u64,
    on_event: Channel<PtyEvent>,
) -> Result<(), String> {
    state.attach(&session_id, after_sequence, on_event)
}

#[tauri::command]
fn pty_input(
    state: tauri::State<'_, PtySessionManager>,
    session_id: String,
    bytes: Vec<u8>,
) -> Result<(), String> {
    state.input(&session_id, bytes)
}

#[tauri::command]
fn pty_resize(
    state: tauri::State<'_, PtySessionManager>,
    session_id: String,
    rows: u16,
    columns: u16,
) -> Result<(), String> {
    state.resize(&session_id, rows, columns)
}

#[tauri::command]
async fn pty_close(
    state: tauri::State<'_, PtySessionManager>,
    session_id: String,
) -> Result<(), String> {
    state.close(&session_id).await
}

#[tauri::command]
fn pty_ack_output(
    state: tauri::State<'_, PtySessionManager>,
    session_id: String,
    sequence: u64,
) -> Result<(), String> {
    state.acknowledge_output(&session_id, sequence)
}

fn start_core_daemon(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    let data_dir = app.path().app_data_dir()?;
    secure_data_directory(&data_dir)?;
    let daemon = CoreDaemonProcess::start(app)?;
    let terminal = PtySessionManager::new(daemon.endpoint(), &data_dir)?;
    app.manage(terminal);
    app.manage(daemon);
    Ok(())
}

fn stop_pty_sessions(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<PtySessionManager>() {
        state.shutdown();
    }
}

fn stop_core_daemon(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<CoreDaemonProcess>() {
        state.stop();
    }
}

impl Drop for BackendProcess {
    fn drop(&mut self) {
        self.stop_monitor.store(true, Ordering::Release);
        if let Ok(child) = self.child.get_mut() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn service_ready(address: &str, local_token: &str) -> bool {
    let Ok(socket_address) = address.parse::<SocketAddr>() else {
        return false;
    };
    let Ok(mut stream) = TcpStream::connect_timeout(&socket_address, Duration::from_millis(300))
    else {
        return false;
    };
    let _ = stream.set_read_timeout(Some(Duration::from_secs(1)));
    let Ok(challenge) = launch_secret() else {
        return false;
    };
    let request = format!(
        "GET /api/desktop/handshake HTTP/1.1\r\nHost: {address}\r\nX-UNFOLD-Desktop-Challenge: {challenge}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(request.as_bytes()).is_err() {
        return false;
    }
    let mut response_bytes = Vec::new();
    if BufReader::new(stream)
        .read_to_end(&mut response_bytes)
        .is_err()
    {
        return false;
    }
    let response = String::from_utf8_lossy(&response_bytes);
    let Some((headers, body)) = response.split_once("\r\n\r\n") else {
        return false;
    };
    let Some(status) = headers.lines().next() else {
        return false;
    };
    if !status.starts_with("HTTP/1.1 200") && !status.starts_with("HTTP/1.0 200") {
        return false;
    }
    let Ok(payload) = serde_json::from_str::<DesktopHandshakeResponse>(body.trim()) else {
        return false;
    };
    verify_desktop_handshake(local_token, &challenge, &payload.proof)
}

fn verify_desktop_handshake(local_token: &str, challenge: &str, proof: &str) -> bool {
    let Ok(proof) = hex::decode(proof) else {
        return false;
    };
    let Ok(mut mac) = HmacSha256::new_from_slice(local_token.as_bytes()) else {
        return false;
    };
    mac.update(challenge.as_bytes());
    mac.verify_slice(&proof).is_ok()
}

fn desktop_backend_port() -> Result<u16, String> {
    let listener = TcpListener::bind(("127.0.0.1", DESKTOP_BACKEND_PORT))
        .map_err(|_| "The UNFOLD desktop loopback port is already in use.".to_string())?;
    drop(listener);
    Ok(DESKTOP_BACKEND_PORT)
}

fn monitor_backend(handle: tauri::AppHandle, stop_monitor: Arc<AtomicBool>) {
    thread::spawn(move || {
        while !stop_monitor.load(Ordering::Acquire) {
            thread::sleep(Duration::from_millis(250));
            if stop_monitor.load(Ordering::Acquire) {
                break;
            }
            let Some(state) = handle.try_state::<BackendProcess>() else {
                break;
            };
            let exited = match state.child.lock() {
                Ok(mut child) => match child.try_wait() {
                    Ok(Some(_)) | Err(_) => true,
                    Ok(None) => false,
                },
                Err(_) => true,
            };
            if exited {
                stop_monitor.store(true, Ordering::Release);
                handle.exit(1);
                break;
            }
        }
    });
}

fn backend_path(app: &tauri::App) -> Result<std::path::PathBuf, String> {
    let resources = app
        .path()
        .resource_dir()
        .map_err(|_| "Could not locate bundled UNFOLD resources".to_string())?;
    let name = if cfg!(target_os = "windows") {
        "unfold-server.exe"
    } else {
        "unfold-server"
    };
    let path = resources.join("unfold-server").join(name);
    if !path.is_file() {
        return Err(
            "The bundled UNFOLD local service is missing. Reinstall the application.".into(),
        );
    }
    Ok(path)
}

fn launch_secret() -> Result<String, Box<dyn std::error::Error>> {
    let mut bytes = [0u8; 32];
    getrandom::getrandom(&mut bytes).map_err(|error| std::io::Error::other(error.to_string()))?;
    let mut output = String::with_capacity(64);
    for byte in bytes {
        use std::fmt::Write as _;
        write!(&mut output, "{byte:02x}")?;
    }
    Ok(output)
}

fn start_backend(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    let port = desktop_backend_port().map_err(std::io::Error::other)?;
    let local_token = launch_secret()?;
    let executable = backend_path(app).map_err(std::io::Error::other)?;
    let data_dir = app.path().app_data_dir()?;
    secure_data_directory(&data_dir)?;
    let mut command = Command::new(executable);
    command
        .env_clear()
        .env("APP_ENV", "desktop")
        .env("AUTH_REQUIRED", "false")
        .env("UNFOLD_DESKTOP_MODE", "1")
        .env("UNFOLD_DESKTOP_PORT", port.to_string())
        .env("UNFOLD_LOCAL_AUTH_TOKEN", &local_token)
        .env("DATABASE_PATH", data_dir.join("unfold.sqlite3"))
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    for key in MODEL_PROVIDER_ENV {
        if let Some(value) = std::env::var_os(key) {
            command.env(key, value);
        }
    }
    #[cfg(windows)]
    if let Some(system_root) = std::env::var_os("SystemRoot") {
        command.env("SystemRoot", system_root);
    }
    let child = command.spawn()?;
    let stop_monitor = Arc::new(AtomicBool::new(false));
    app.manage(BackendProcess {
        child: Mutex::new(child),
        stop_monitor: Arc::clone(&stop_monitor),
    });
    monitor_backend(app.handle().clone(), stop_monitor);

    let deadline = Instant::now() + Duration::from_secs(30);
    let address = format!("127.0.0.1:{port}");
    loop {
        if service_ready(&address, &local_token) {
            let endpoint = url::Url::parse(&format!("http://{address}/"))?;
            let bootstrap = format!(
                r#"(() => {{
                    const secret = '{local_token}';
                    const originalFetch = window.fetch.bind(window);
                    Object.defineProperty(window, 'fetch', {{
                        configurable: false,
                        writable: false,
                        value: (input, init = {{}}) => {{
                            let target;
                            try {{
                                const source = input instanceof Request ? input.url : input;
                                target = new URL(source, window.location.href);
                            }} catch (_) {{
                                return originalFetch(input, init);
                            }}
                            if (target.origin !== window.location.origin || !target.pathname.startsWith('/api/')) {{
                                return originalFetch(input, init);
                            }}
                            const headers = new Headers(input instanceof Request ? input.headers : undefined);
                            new Headers(init.headers || {{}}).forEach((value, key) => headers.set(key, value));
                            headers.set('X-UNFOLD-Local-Token', secret);
                            return originalFetch(input, {{ ...init, headers }});
                        }}
                    }});
                }})();"#
            );
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(endpoint))
                .initialization_script(&bootstrap)
                .title("UNFOLD")
                .inner_size(1440.0, 920.0)
                .min_inner_size(980.0, 680.0)
                .build()?;
            return Ok(());
        }
        if let Some(state) = app.try_state::<BackendProcess>() {
            if let Ok(mut child) = state.child.lock() {
                if child.try_wait()?.is_some() {
                    return Err("UNFOLD local service exited during startup".into());
                }
            }
        }
        if Instant::now() >= deadline {
            return Err("UNFOLD local service did not become ready within 30 seconds".into());
        }
        thread::sleep(Duration::from_millis(200));
    }
}

fn stop_backend(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<BackendProcess>() {
        state.stop_monitor.store(true, Ordering::Release);
        if let Ok(mut child) = state.child.lock() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::MODEL_PROVIDER_ENV;

    #[test]
    fn desktop_handshake_verifies_nonce_bound_hmac_and_rejects_tampering() {
        use super::{verify_desktop_handshake, HmacSha256};
        use hmac::Mac;

        let token = "a".repeat(64);
        let challenge = "b".repeat(64);
        let mut mac = HmacSha256::new_from_slice(token.as_bytes()).expect("valid HMAC key");
        mac.update(challenge.as_bytes());
        let proof = hex::encode(mac.finalize().into_bytes());

        assert!(verify_desktop_handshake(&token, &challenge, &proof));
        assert!(!verify_desktop_handshake(&token, &"c".repeat(64), &proof));
        assert!(!verify_desktop_handshake(
            &"d".repeat(64),
            &challenge,
            &proof
        ));
        assert!(!verify_desktop_handshake(&token, &challenge, "not-hex"));
    }

    #[cfg(unix)]
    #[test]
    fn desktop_data_directory_is_owner_only_and_rejects_symlinks() {
        use std::os::unix::fs::{symlink, PermissionsExt};

        let unique = format!(
            "unfold-data-permissions-{}-{}",
            std::process::id(),
            super::launch_secret().expect("secret")
        );
        let temp_root = std::env::temp_dir()
            .canonicalize()
            .expect("canonical temp root");
        let root = temp_root.join(unique);
        let directory = root.join("private");
        std::fs::create_dir_all(&root).expect("create test root");
        super::secure_data_directory(&directory).expect("secure data directory");
        assert_eq!(
            std::fs::metadata(&directory)
                .expect("directory metadata")
                .permissions()
                .mode()
                & 0o777,
            0o700,
        );

        let target = root.join("target");
        std::fs::create_dir(&target).expect("create symlink target");
        let link = root.join("link");
        symlink(&target, &link).expect("create symlink");
        assert!(super::secure_data_directory(&link).is_err());

        std::fs::remove_dir_all(root).expect("remove test data");
    }

    #[test]
    fn model_environment_allowlist_excludes_database_and_unrelated_credentials() {
        for key in ["HF_TOKEN", "HF_MODEL", "QWEN4_BASE_URL", "QWEN4_API_KEY"] {
            assert!(MODEL_PROVIDER_ENV.contains(&key));
        }
        for forbidden in [
            "DATABASE_URL",
            "SUPABASE_SERVICE_ROLE_KEY",
            "GITHUB_TOKEN",
            "AWS_SECRET_ACCESS_KEY",
            "AZURE_CLIENT_SECRET",
            "REDIS_URL",
        ] {
            assert!(!MODEL_PROVIDER_ENV.contains(&forbidden));
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| {
            start_core_daemon(app)?;
            start_backend(app)?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            core_engine_status,
            pty_open,
            pty_attach,
            pty_input,
            pty_resize,
            pty_close,
            pty_ack_output
        ])
        .build(tauri::generate_context!())
        .expect("UNFOLD desktop host could not initialize");

    app.run(|handle, event| {
        if matches!(event, RunEvent::Exit) {
            stop_backend(handle);
            stop_pty_sessions(handle);
            stop_core_daemon(handle);
        }
    });
}
