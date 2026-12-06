#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    net::{TcpListener, TcpStream},
    process::{Child, Command, Stdio},
    sync::Mutex,
    thread,
    time::{Duration, Instant},
};
use tauri::{Manager, RunEvent, WebviewWindowBuilder, WebviewUrl};

struct BackendProcess(Mutex<Child>);

fn free_loopback_port() -> Result<u16, String> {
    let listener = TcpListener::bind(("127.0.0.1", 0))
        .map_err(|_| "Could not reserve a local service port".to_string())?;
    listener.local_addr().map(|address| address.port())
        .map_err(|_| "Could not read the local service port".to_string())
}

fn backend_path(app: &tauri::App) -> Result<std::path::PathBuf, String> {
    let resources = app.path().resource_dir()
        .map_err(|_| "Could not locate bundled UNFOLD resources".to_string())?;
    let name = if cfg!(target_os = "windows") { "unfold-server.exe" } else { "unfold-server" };
    let path = resources.join("unfold-server").join(name);
    if !path.is_file() {
        return Err("The bundled UNFOLD local service is missing. Reinstall the application.".into());
    }
    Ok(path)
}

fn start_backend(app: &mut tauri::App) -> Result<(), Box<dyn std::error::Error>> {
    let port = free_loopback_port().map_err(std::io::Error::other)?;
    let executable = backend_path(app).map_err(std::io::Error::other)?;
    let data_dir = app.path().app_data_dir()?;
    std::fs::create_dir_all(&data_dir)?;
    let child = Command::new(executable)
        .env("APP_ENV", "desktop")
        .env("AUTH_REQUIRED", "false")
        .env("UNFOLD_DESKTOP_MODE", "1")
        .env("UNFOLD_DESKTOP_PORT", port.to_string())
        .env("DATABASE_PATH", data_dir.join("unfold.sqlite3"))
        .env("PYTHONUNBUFFERED", "1")
        .stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null())
        .spawn()?;
    app.manage(BackendProcess(Mutex::new(child)));

    let deadline = Instant::now() + Duration::from_secs(30);
    let address = format!("127.0.0.1:{port}");
    loop {
        if TcpStream::connect(&address).is_ok() {
            let endpoint = url::Url::parse(&format!("http://{address}/"))?;
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(endpoint))
                .title("UNFOLD").inner_size(1440.0, 920.0)
                .min_inner_size(980.0, 680.0).build()?;
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err("UNFOLD local service did not become ready within 30 seconds".into());
        }
        thread::sleep(Duration::from_millis(200));
    }
}

fn stop_backend(handle: &tauri::AppHandle) {
    if let Some(state) = handle.try_state::<BackendProcess>() {
        if let Ok(mut child) = state.0.lock() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

fn main() {
    let app = tauri::Builder::default()
        .setup(|app| { start_backend(app)?; Ok(()) })
        .build(tauri::generate_context!())
        .expect("UNFOLD desktop host could not initialize");
    app.run(|handle, event| {
        if matches!(event, RunEvent::Exit) { stop_backend(handle); }
    });
}
