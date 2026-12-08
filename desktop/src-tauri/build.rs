fn main() {
    println!("cargo:rerun-if-changed=permissions");
    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "core_engine_status",
                "pty_open",
                "pty_attach",
                "pty_input",
                "pty_resize",
                "pty_close",
                "pty_ack_output",
            ]),
        ),
    )
    .expect("failed to build UNFOLD Tauri permissions");
}
