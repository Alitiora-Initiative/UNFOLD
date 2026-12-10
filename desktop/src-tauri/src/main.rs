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
        apply_windows_private_data_dacl(path)?;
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

#[cfg(windows)]
fn apply_windows_private_data_dacl(path: &Path) -> Result<(), Box<dyn std::error::Error>> {
    use std::os::windows::ffi::OsStrExt;
    use std::ptr;

    const SE_FILE_OBJECT: u32 = 1;
    const DACL_SECURITY_INFORMATION: u32 = 0x0000_0004;
    const PROTECTED_DACL_SECURITY_INFORMATION: u32 = 0x8000_0000;
    const SDDL_REVISION_1: u32 = 1;

    #[link(name = "Advapi32")]
    unsafe extern "system" {
        fn ConvertStringSecurityDescriptorToSecurityDescriptorW(
            string_security_descriptor: *const u16,
            string_sd_revision: u32,
            security_descriptor: *mut *mut std::ffi::c_void,
            security_descriptor_size: *mut u32,
        ) -> i32;
        fn GetSecurityDescriptorDacl(
            security_descriptor: *const std::ffi::c_void,
            dacl_present: *mut i32,
            dacl: *mut *mut std::ffi::c_void,
            dacl_defaulted: *mut i32,
        ) -> i32;
        fn SetNamedSecurityInfoW(
            object_name: *mut u16,
            object_type: u32,
            security_info: u32,
            owner: *mut std::ffi::c_void,
            group: *mut std::ffi::c_void,
            dacl: *mut std::ffi::c_void,
            sacl: *mut std::ffi::c_void,
        ) -> u32;
    }

    #[link(name = "Kernel32")]
    unsafe extern "system" {
        fn LocalFree(memory: *mut std::ffi::c_void) -> *mut std::ffi::c_void;
    }

    let mut path_wide = path.as_os_str().encode_wide().collect::<Vec<_>>();
    path_wide.push(0);
    // D:P protects this directory from inheriting a more permissive parent
    // DACL. Owner Rights (OW) applies to the current object owner; the process
    // creates this directory beneath its own per-user AppData profile. OICI
    // propagates the same narrow grants to database/WAL/SHM files and folders.
    let sddl = "D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;OW)";
    let mut sddl_wide = sddl.encode_utf16().collect::<Vec<_>>();
    sddl_wide.push(0);

    let mut descriptor = ptr::null_mut();
    if unsafe {
        ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl_wide.as_ptr(),
            SDDL_REVISION_1,
            &mut descriptor,
            ptr::null_mut(),
        )
    } == 0
    {
        return Err(std::io::Error::other(format!(
            "convert UNFOLD Windows data-directory SDDL: {}",
            std::io::Error::last_os_error()
        ))
        .into());
    }

    let mut dacl_present = 0;
    let mut dacl_defaulted = 0;
    let mut dacl = ptr::null_mut();
    let descriptor_valid = unsafe {
        GetSecurityDescriptorDacl(
            descriptor,
            &mut dacl_present,
            &mut dacl,
            &mut dacl_defaulted,
        )
    } != 0;
    if !descriptor_valid || dacl_present == 0 || dacl.is_null() {
        unsafe {
            LocalFree(descriptor);
        }
        return Err(std::io::Error::other(
            "UNFOLD Windows data-directory security descriptor did not contain an explicit DACL",
        )
        .into());
    }

    let status = unsafe {
        SetNamedSecurityInfoW(
            path_wide.as_mut_ptr(),
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
            ptr::null_mut(),
            ptr::null_mut(),
            dacl,
            ptr::null_mut(),
        )
    };
    unsafe {
        LocalFree(descriptor);
    }
    if status != 0 {
        return Err(std::io::Error::from_raw_os_error(status as i32).into());
    }
    Ok(())
}

#[cfg(windows)]
fn windows_data_directory_dacl_sddl(path: &Path) -> std::io::Result<String> {
    use std::os::windows::ffi::OsStrExt;
    use std::ptr;

    const SE_FILE_OBJECT: u32 = 1;
    const DACL_SECURITY_INFORMATION: u32 = 0x0000_0004;
    const SDDL_REVISION_1: u32 = 1;

    #[link(name = "Advapi32")]
    unsafe extern "system" {
        fn GetNamedSecurityInfoW(
            object_name: *mut u16,
            object_type: u32,
            security_info: u32,
            owner: *mut *mut std::ffi::c_void,
            group: *mut *mut std::ffi::c_void,
            dacl: *mut *mut std::ffi::c_void,
            sacl: *mut *mut std::ffi::c_void,
            security_descriptor: *mut *mut std::ffi::c_void,
        ) -> u32;
        fn ConvertSecurityDescriptorToStringSecurityDescriptorW(
            security_descriptor: *const std::ffi::c_void,
            requested_string_sd_revision: u32,
            security_information: u32,
            string_security_descriptor: *mut *mut u16,
            string_security_descriptor_len: *mut u32,
        ) -> i32;
    }

    #[link(name = "Kernel32")]
    unsafe extern "system" {
        fn LocalFree(memory: *mut std::ffi::c_void) -> *mut std::ffi::c_void;
    }

    let mut path_wide = path.as_os_str().encode_wide().collect::<Vec<_>>();
    path_wide.push(0);
    let mut descriptor = ptr::null_mut();
    let status = unsafe {
        GetNamedSecurityInfoW(
            path_wide.as_mut_ptr(),
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION,
            ptr::null_mut(),
            ptr::null_mut(),
            ptr::null_mut(),
            ptr::null_mut(),
            &mut descriptor,
        )
    };
    if status != 0 {
        return Err(std::io::Error::from_raw_os_error(status as i32));
    }

    let mut sddl = ptr::null_mut();
    let mut length = 0u32;
    let converted = unsafe {
        ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor,
            SDDL_REVISION_1,
            DACL_SECURITY_INFORMATION,
            &mut sddl,
            &mut length,
        )
    };
    unsafe {
        LocalFree(descriptor);
    }
    if converted == 0 {
        return Err(std::io::Error::last_os_error());
    }
    let value =
        unsafe { String::from_utf16_lossy(std::slice::from_raw_parts(sddl, length as usize)) };
    unsafe {
        LocalFree(sddl as *mut std::ffi::c_void);
    }
    Ok(value)
}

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

    #[cfg(windows)]
    #[test]
    fn windows_desktop_data_directory_uses_a_protected_owner_system_admin_dacl() {
        let unique = format!(
            "unfold-data-acl-{}-{}",
            std::process::id(),
            super::launch_secret().expect("secret")
        );
        let root = std::env::temp_dir().join(unique);
        super::secure_data_directory(&root).expect("secure Windows data directory");

        let sddl = super::windows_data_directory_dacl_sddl(&root).expect("read resulting DACL");
        assert!(
            sddl.contains("D:P"),
            "DACL must be protected from parent inheritance: {sddl}"
        );
        assert!(
            sddl.contains("SY"),
            "DACL must retain Local System access: {sddl}"
        );
        assert!(
            sddl.contains("BA"),
            "DACL must retain built-in Administrators access: {sddl}"
        );
        assert!(
            sddl.contains("OW") || sddl.contains("S-1-3-4"),
            "DACL must grant the current directory owner access: {sddl}"
        );
        assert!(
            !sddl.contains(";;;WD"),
            "DACL must not grant Everyone: {sddl}"
        );
        assert!(
            !sddl.contains(";;;BU"),
            "DACL must not grant all local Users: {sddl}"
        );
        assert!(
            !sddl.contains(";;;AU"),
            "DACL must not grant all Authenticated Users: {sddl}"
        );

        let database = root.join("unfold.sqlite3");
        std::fs::write(&database, b"private desktop database").expect("write as current owner");
        let subdirectory = root.join("sidecars");
        std::fs::create_dir(&subdirectory).expect("create inherited private directory");
        std::fs::write(subdirectory.join("wal-probe"), b"sidecar").expect("write inherited child");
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
