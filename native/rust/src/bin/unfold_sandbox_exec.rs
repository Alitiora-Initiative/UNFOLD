use std::{collections::BTreeMap, env, path::PathBuf, process};
use unfold_core::sandbox_runner::{ResourceLimits, SandboxExecRequest, SandboxPolicy, SandboxRunner};

fn parse_arguments() -> Result<SandboxExecRequest, String> {
    let mut args = env::args_os().skip(1);
    let mut workspace = None;
    let mut limits = ResourceLimits::default();
    let mut executable = None;
    let mut runner_profile = String::from("default");
    let mut command_arguments = Vec::new();
    while let Some(argument) = args.next() {
        if argument == "--" {
            executable = args.next().map(PathBuf::from);
            command_arguments = args.map(|value| value.to_string_lossy().into_owned()).collect();
            break;
        }
        let value = args.next().ok_or_else(|| format!("missing value for {}", argument.to_string_lossy()))?;
        let text = value.to_string_lossy();
        match argument.to_string_lossy().as_ref() {
            "--workspace" => workspace = Some(PathBuf::from(value)),
            "--timeout-ms" => limits.timeout_ms = text.parse().map_err(|_| "invalid timeout-ms")?,
            "--cpu-seconds" => limits.cpu_seconds = text.parse().map_err(|_| "invalid cpu-seconds")?,
            "--memory-bytes" => limits.memory_bytes = text.parse().map_err(|_| "invalid memory-bytes")?,
            "--max-processes" => limits.max_processes = text.parse().map_err(|_| "invalid max-processes")?,
            "--max-open-files" => limits.max_open_files = text.parse().map_err(|_| "invalid max-open-files")?,
            "--runner-profile" => {
                runner_profile = text.into_owned();
                if !["default", "native", "go", "dotnet", "rust", "typescript", "solidity"].contains(&runner_profile.as_str()) {
                    return Err("runner profile is not registered".into());
                }
            }
            _ => return Err(format!("unsupported sandbox option: {}", argument.to_string_lossy())),
        }
    }
    let workspace = workspace.ok_or("--workspace is required")?;
    let executable = executable.ok_or("an absolute executable must follow --")?;
    if !executable.is_absolute() {
        return Err("sandbox executable must be absolute".into());
    }
    Ok(SandboxExecRequest {
            request_id: None,
            runner_profile: Some(runner_profile),
        workspace,
        executable,
        arguments: command_arguments,
        environment: BTreeMap::new(),
        limits,
    })
}

fn main() {
    if env::args_os().nth(1).as_deref() == Some(std::ffi::OsStr::new("--unfold-internal-linux-child")) {
        #[cfg(target_os = "linux")]
        unfold_core::sandbox_runner::linux_sandbox_child_entrypoint();
        #[cfg(not(target_os = "linux"))]
        process::exit(125);
    }
    let request = match parse_arguments() {
        Ok(request) => request,
        Err(error) => {
            eprintln!("unfold-sandbox-exec: {error}");
            process::exit(64);
        }
    };
    let mut policy = SandboxPolicy::default();
    if let Some(root) = env::var_os("UNFOLD_CGROUP_ROOT") {
        policy.cgroup_root = Some(PathBuf::from(root));
    }
    let runner = SandboxRunner::new(policy);
    match runner.execute_inherited(request) {
        Ok(code) => process::exit(code),
        Err(error) => {
            eprintln!("unfold-sandbox-exec: sandbox refused execution: {error}");
            process::exit(125);
        }
    }
}
