use serde::{Deserialize, Serialize};
use std::{
    collections::BTreeMap,
    fs,
    io::{self, Read},
    path::{Path, PathBuf},
    process::{Command, ExitStatus, Stdio},
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU64, Ordering},
    },
    thread,
    time::{Duration, Instant},
};
use wait_timeout::ChildExt;

static RUN_SEQUENCE: AtomicU64 = AtomicU64::new(1);
const DEFAULT_OUTPUT_LIMIT: usize = 2 * 1024 * 1024;
const MAX_ARGUMENTS: usize = 4096;
const MAX_ARGUMENT_BYTES: usize = 1024 * 1024;
const MAX_TIMEOUT_MS: u64 = 15 * 60 * 1000;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ResourceLimits {
    pub timeout_ms: u64,
    pub cpu_seconds: u64,
    pub memory_bytes: u64,
    pub max_processes: u32,
    pub max_open_files: u64,
    pub max_output_bytes: usize,
}

impl Default for ResourceLimits {
    fn default() -> Self {
        Self {
            timeout_ms: 90_000,
            cpu_seconds: 60,
            memory_bytes: 1024 * 1024 * 1024,
            max_processes: 64,
            max_open_files: 256,
            max_output_bytes: DEFAULT_OUTPUT_LIMIT,
        }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SandboxExecRequest {
    #[serde(default)]
    pub request_id: Option<String>,
    #[serde(default)]
    pub runner_profile: Option<String>,
    pub workspace: PathBuf,
    pub executable: PathBuf,
    #[serde(default)]
    pub arguments: Vec<String>,
    #[serde(default)]
    pub environment: BTreeMap<String, String>,
    #[serde(default)]
    pub limits: ResourceLimits,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SandboxExecResult {
    pub exit_code: Option<i32>,
    pub signal: Option<i32>,
    pub timed_out: bool,
    #[serde(default)]
    pub cancelled: bool,
    pub duration_ms: u64,
    pub stdout: String,
    pub stderr: String,
    pub output_truncated: bool,
}

#[derive(Clone, Debug)]
pub struct SandboxPolicy {
    pub require_cgroup_v2: bool,
    pub cgroup_root: Option<PathBuf>,
    pub require_rootfs: bool,
    pub rootfs: Option<PathBuf>,
    pub rootfs_profiles: BTreeMap<String, PathBuf>,
    pub sandbox_uid: u32,
    pub sandbox_gid: u32,
}

impl Default for SandboxPolicy {
    fn default() -> Self {
        #[cfg(target_os = "linux")]
        {
            let uid = std::env::var("UNFOLD_SANDBOX_UID").ok()
                .and_then(|value| value.parse::<u32>().ok())
                .unwrap_or_else(|| unsafe { if libc::geteuid() == 0 { 65534 } else { libc::geteuid() } });
            let gid = std::env::var("UNFOLD_SANDBOX_GID").ok()
                .and_then(|value| value.parse::<u32>().ok())
                .unwrap_or_else(|| unsafe { if libc::getegid() == 0 { 65534 } else { libc::getegid() } });
            Self {
                require_cgroup_v2: true,
                cgroup_root: Some(
                    std::env::var_os("UNFOLD_CGROUP_ROOT")
                        .map(PathBuf::from)
                        .unwrap_or_else(|| PathBuf::from("/sys/fs/cgroup/unfold-core")),
                ),
                require_rootfs: true,
                rootfs: std::env::var_os("UNFOLD_SANDBOX_ROOTFS").map(PathBuf::from),
                rootfs_profiles: configured_rootfs_profiles(),
                sandbox_uid: uid,
                sandbox_gid: gid,
            }
        }
        #[cfg(not(target_os = "linux"))]
        {
            Self {
                require_cgroup_v2: false,
                cgroup_root: None,
                require_rootfs: false,
                rootfs: None,
                rootfs_profiles: BTreeMap::new(),
                sandbox_uid: 0,
                sandbox_gid: 0,
            }
        }
    }
}

const ALLOWED_RUNNER_PROFILES: [&str; 7] = ["default", "native", "go", "dotnet", "rust", "typescript", "solidity"];

fn configured_rootfs_profiles() -> BTreeMap<String, PathBuf> {
    ALLOWED_RUNNER_PROFILES.iter().filter_map(|profile| {
        let variable = format!("UNFOLD_SANDBOX_ROOTFS_{}", profile.to_ascii_uppercase());
        std::env::var_os(variable).map(|path| ((*profile).to_owned(), PathBuf::from(path)))
    }).collect()
}

#[derive(Clone)]
pub struct SandboxRunner {
    policy: SandboxPolicy,
}

impl SandboxRunner {
    pub fn new(policy: SandboxPolicy) -> Self {
        Self { policy }
    }

    pub fn execute(&self, request: SandboxExecRequest) -> io::Result<SandboxExecResult> {
        self.execute_with_cancellation(request, Arc::new(AtomicBool::new(false)))
    }

    pub fn execute_with_cancellation(
        &self,
        request: SandboxExecRequest,
        cancellation: Arc<AtomicBool>,
    ) -> io::Result<SandboxExecResult> {
        validate_request(&request)?;
        #[cfg(target_os = "linux")]
        { run_linux(&self.policy, request, OutputMode::Capture, cancellation) }
        #[cfg(target_os = "macos")]
        { run_macos(request, OutputMode::Capture, cancellation) }
        #[cfg(windows)]
        { run_windows(request, OutputMode::Capture, cancellation) }
        #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
        { Err(io::Error::new(io::ErrorKind::Unsupported, "UNFOLD sandbox runner does not support this operating system")) }
    }

    pub fn execute_inherited(&self, request: SandboxExecRequest) -> io::Result<i32> {
        let result = self.execute_inherited_with_cancellation(
            request,
            Arc::new(AtomicBool::new(false)),
        )?;
        Ok(result.exit_code.unwrap_or(125))
    }

    pub fn execute_inherited_with_cancellation(
        &self,
        request: SandboxExecRequest,
        cancellation: Arc<AtomicBool>,
    ) -> io::Result<SandboxExecResult> {
        validate_request(&request)?;
        #[cfg(target_os = "linux")]
        { run_linux(&self.policy, request, OutputMode::Inherit, cancellation) }
        #[cfg(target_os = "macos")]
        { run_macos(request, OutputMode::Inherit, cancellation) }
        #[cfg(windows)]
        { run_windows(request, OutputMode::Inherit, cancellation) }
        #[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
        { Err(io::Error::new(io::ErrorKind::Unsupported, "UNFOLD sandbox runner does not support this operating system")) }
    }
}

#[derive(Clone, Copy)]
enum OutputMode {
    Capture,
    Inherit,
}

fn validate_request(request: &SandboxExecRequest) -> io::Result<()> {
    if request.arguments.len() > MAX_ARGUMENTS {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox command has too many arguments"));
    }
    let argument_bytes = request.arguments.iter().try_fold(0usize, |total, value| {
        if value.contains('\0') {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox argument contains a NUL byte"));
        }
        total.checked_add(value.len())
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "sandbox argument size overflow"))
    })?;
    if argument_bytes > MAX_ARGUMENT_BYTES {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox command arguments exceed 1 MiB"));
    }
    if !request.executable.is_absolute() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox executable must be an absolute path"));
    }
    if let Some(request_id) = request.request_id.as_deref() {
        if request_id.is_empty() || request_id.len() > 128
            || !request_id.bytes().all(|byte| byte.is_ascii_alphanumeric() || matches!(byte, b'-' | b'_' | b'.'))
        {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox request ID is invalid"));
        }
    }
    if let Some(profile) = request.runner_profile.as_deref() {
        if !ALLOWED_RUNNER_PROFILES.contains(&profile) {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox runner profile is not registered"));
        }
    }
    if request.limits.timeout_ms == 0 || request.limits.timeout_ms > MAX_TIMEOUT_MS
        || request.limits.cpu_seconds == 0
        || request.limits.memory_bytes < 16 * 1024 * 1024
        || request.limits.max_processes == 0
        || request.limits.max_open_files < 16
        || request.limits.max_output_bytes == 0
        || request.limits.max_output_bytes > 64 * 1024 * 1024
    {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox resource limits are outside supported bounds"));
    }
    for (key, value) in &request.environment {
        if !valid_environment_key(key) || value.contains('\0') || value.len() > 32_768 {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox environment contains an invalid entry"));
        }
    }
    let workspace = fs::symlink_metadata(&request.workspace)?;
    if workspace.file_type().is_symlink() || !workspace.is_dir() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox workspace must be a real directory"));
    }
    let canonical_workspace = fs::canonicalize(&request.workspace)?;
    if canonical_workspace != request.workspace.canonicalize()? {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox workspace canonicalization changed"));
    }
    #[cfg(not(target_os = "linux"))]
    {
        let executable = fs::metadata(&request.executable)?;
        if !executable.is_file() {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox executable is not a regular file"));
        }
    }
    Ok(())
}

fn valid_environment_key(key: &str) -> bool {
    matches!(
        key,
        "PATH" | "HOME" | "TMPDIR" | "TEMP" | "TMP" | "LANG" | "LC_ALL" | "TZ"
            | "CARGO_HOME" | "CARGO_NET_OFFLINE" | "CARGO_TARGET_DIR" | "CARGO_INCREMENTAL"
            | "GOPROXY" | "GOSUMDB" | "GOTOOLCHAIN" | "GOWORK" | "GOFLAGS" | "GOCACHE"
            | "GOMODCACHE" | "NPM_CONFIG_OFFLINE" | "FOUNDRY_OFFLINE"
            | "DOTNET_CLI_HOME" | "DOTNET_NOLOGO" | "DOTNET_CLI_TELEMETRY_OPTOUT"
            | "DOTNET_SKIP_FIRST_TIME_EXPERIENCE" | "NUGET_PACKAGES" | "NUGET_XMLDOC_MODE"
            | "PYTHONDONTWRITEBYTECODE" | "PYTHONUNBUFFERED" | "NODE_OPTIONS"
            | "UNFOLD_RUNNER_PROFILE" | "FOUNDRY_SOLC" | "RUSTUP_HOME" | "RUSTUP_TOOLCHAIN"
    )
}

fn bounded_reader<R: Read + Send + 'static>(
    mut reader: R,
    maximum: usize,
) -> thread::JoinHandle<io::Result<(Vec<u8>, bool)>> {
    thread::spawn(move || {
        let mut output = Vec::with_capacity(maximum.min(64 * 1024));
        let mut truncated = false;
        let mut buffer = [0u8; 16 * 1024];
        loop {
            let count = reader.read(&mut buffer)?;
            if count == 0 {
                break;
            }
            let remaining = maximum.saturating_sub(output.len());
            let captured = count.min(remaining);
            output.extend_from_slice(&buffer[..captured]);
            if captured < count {
                truncated = true;
            }
        }
        Ok((output, truncated))
    })
}

#[cfg(unix)]
fn finish_result(
    status: ExitStatus,
    start: Instant,
    stdout: Vec<u8>,
    stderr: Vec<u8>,
    timed_out: bool,
    cancelled: bool,
    truncated: bool,
) -> SandboxExecResult {
    use std::os::unix::process::ExitStatusExt;
    SandboxExecResult {
        exit_code: status.code(),
        signal: status.signal(),
        timed_out,
        cancelled,
        duration_ms: start.elapsed().as_millis().min(u64::MAX as u128) as u64,
        stdout: String::from_utf8_lossy(&stdout).into_owned(),
        stderr: String::from_utf8_lossy(&stderr).into_owned(),
        output_truncated: truncated,
    }
}

#[cfg(target_os = "linux")]
const LINUX_CHILD_CONFIG_FD_ENV: &str = "UNFOLD_INTERNAL_CONFIG_FD";
#[cfg(target_os = "linux")]
const LINUX_CHILD_MAX_CONFIG_BYTES: usize = 2 * 1024 * 1024;
#[cfg(target_os = "linux")]
const LINUX_CHILD_ARGUMENT: &str = "--unfold-internal-linux-child";

#[cfg(target_os = "linux")]
#[derive(Serialize, Deserialize)]
struct LinuxSandboxChildConfig {
    request: SandboxExecRequest,
    rootfs: PathBuf,
    sandbox_uid: u32,
    sandbox_gid: u32,
    attach_terminal: bool,
}

#[cfg(target_os = "linux")]
fn linux_sandbox_helper_path() -> io::Result<PathBuf> {
    let current = std::env::current_exe()?;
    let directory = current.parent().ok_or_else(|| {
        io::Error::new(io::ErrorKind::NotFound, "current executable has no parent directory")
    })?;
    let name = if cfg!(windows) { "unfold-sandbox-exec.exe" } else { "unfold-sandbox-exec" };
    let candidate = if current.file_name().is_some_and(|value| value == name) {
        current
    } else {
        directory.join(name)
    };
    if !candidate.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::NotFound,
            format!("trusted Linux sandbox helper is missing beside the native host: {}", candidate.display()),
        ));
    }
    Ok(candidate)
}

#[cfg(target_os = "linux")]
fn create_inheritable_config_pipe() -> io::Result<(libc::c_int, libc::c_int)> {
    // pipe(2) intentionally leaves the read descriptor inheritable. The
    // helper's pre_exec hook marks every other non-stdio descriptor CLOEXEC.
    let mut descriptors = [-1; 2];
    if unsafe { libc::pipe(descriptors.as_mut_ptr()) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok((descriptors[0], descriptors[1]))
}

#[cfg(target_os = "linux")]
fn close_fd(fd: libc::c_int) {
    if fd >= 0 {
        unsafe { libc::close(fd); }
    }
}

#[cfg(target_os = "linux")]
fn terminate_unreleased_helper(child: &mut std::process::Child, cgroup: Option<&Cgroup>) {
    if let Some(group) = cgroup {
        group.kill_all();
    }
    let _ = child.kill();
    let _ = child.wait();
}

#[cfg(target_os = "linux")]
fn run_linux(
    policy: &SandboxPolicy,
    request: SandboxExecRequest,
    output_mode: OutputMode,
    cancellation: Arc<AtomicBool>,
) -> io::Result<SandboxExecResult> {
    use std::os::unix::process::{CommandExt, ExitStatusExt};
    let start = Instant::now();
    let configured_rootfs = request.runner_profile.as_deref()
        .and_then(|profile| policy.rootfs_profiles.get(profile))
        .or(policy.rootfs.as_ref());
    let rootfs = match (configured_rootfs, policy.require_rootfs) {
        (Some(path), _) => Some(validate_rootfs(path, &request.workspace, &request.executable)
            .map_err(|error| sandbox_stage_error("validate registered runner rootfs", error))?),
        (None, true) => return Err(io::Error::new(io::ErrorKind::PermissionDenied, "a registered UNFOLD runner rootfs must be configured for filesystem-isolated Linux execution")),
        (None, false) => return Err(io::Error::new(io::ErrorKind::PermissionDenied, "Linux sandbox execution requires an isolated runner rootfs; host execution is not permitted")),
    };
    let rootfs = rootfs.expect("rootfs is required by the fail-closed Linux policy");
    let cgroup = match (&policy.cgroup_root, policy.require_cgroup_v2) {
        (Some(root), _) => Some(Cgroup::create(root, &request.limits)
            .map_err(|error| sandbox_stage_error("create and configure cgroup-v2 job", error))?),
        (None, true) => return Err(io::Error::new(io::ErrorKind::PermissionDenied, "cgroup v2 is required but no delegated cgroup root is configured")),
        (None, false) => return Err(io::Error::new(io::ErrorKind::PermissionDenied, "Linux sandbox execution requires cgroup v2; host execution is not permitted")),
    };
    let limits = request.limits.clone();
    let helper = linux_sandbox_helper_path()
        .map_err(|error| sandbox_stage_error("locate trusted sandbox child helper", error))?;
    let payload = rmp_serde::to_vec_named(&LinuxSandboxChildConfig {
        request,
        rootfs,
        sandbox_uid: policy.sandbox_uid,
        sandbox_gid: policy.sandbox_gid,
        attach_terminal: matches!(&output_mode, &OutputMode::Inherit),
    }).map_err(|error| io::Error::new(io::ErrorKind::InvalidData, format!("serialize trusted sandbox launch configuration: {error}")))?;
    if payload.is_empty() || payload.len() > LINUX_CHILD_MAX_CONFIG_BYTES {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "trusted sandbox launch configuration exceeds its 2 MiB bound"));
    }

    let (config_read, config_write) = create_inheritable_config_pipe()
        .map_err(|error| sandbox_stage_error("create sandbox configuration pipe", error))?;
    let mut command = Command::new(helper);
    command.arg(LINUX_CHILD_ARGUMENT)
        .env_clear()
        .env(LINUX_CHILD_CONFIG_FD_ENV, config_read.to_string())
        .stdin(match output_mode { OutputMode::Capture => Stdio::null(), OutputMode::Inherit => Stdio::inherit() })
        .stdout(match output_mode { OutputMode::Capture => Stdio::piped(), OutputMode::Inherit => Stdio::inherit() })
        .stderr(match output_mode { OutputMode::Capture => Stdio::piped(), OutputMode::Inherit => Stdio::inherit() });

    // The helper's pre_exec does not perform sandbox setup or wait for a
    // release signal. It only keeps the private config read FD open and marks
    // every other inherited descriptor close-on-exec. Once exec succeeds,
    // the helper blocks reading the config pipe until this parent has placed
    // it in the cgroup. This avoids deadlocking Command::spawn on a barrier
    // inside pre_exec and ensures untrusted code never runs before cgroup
    // attachment.
    unsafe {
        command.pre_exec(move || {
            libc::close(config_write);
            mark_inherited_fds_close_on_exec(config_read)
                .map_err(|error| sandbox_stage_error("secure inherited sandbox helper descriptors", error))
        });
    }

    let mut child = match command.spawn() {
        Ok(child) => child,
        Err(error) => {
            close_fd(config_read);
            close_fd(config_write);
            return Err(sandbox_stage_error("spawn trusted sandbox child helper", error));
        }
    };
    close_fd(config_read);

    if let Some(group) = &cgroup {
        if let Err(error) = group.attach(child.id()) {
            close_fd(config_write);
            terminate_unreleased_helper(&mut child, cgroup.as_ref());
            return Err(sandbox_stage_error("attach blocked sandbox helper to cgroup-v2 job", error));
        }
    }

    // The helper is already exec'd and blocked on this pipe. Only now that its
    // PID belongs to the job cgroup do we deliver the untrusted launch request.
    let write_result = (|| -> io::Result<()> {
        use std::{io::Write, os::fd::FromRawFd};
        let mut writer = unsafe { std::fs::File::from_raw_fd(config_write) };
        writer.write_all(&payload)
            .map_err(|error| sandbox_stage_error("send sandbox configuration to cgroup-attached helper", error))?;
        Ok(())
    })();
    if let Err(error) = write_result {
        // File::from_raw_fd owns and closes config_write on both success and
        // failure, so the helper observes EOF before it is terminated.
        terminate_unreleased_helper(&mut child, cgroup.as_ref());
        return Err(error);
    }

    if matches!(output_mode, OutputMode::Inherit) {
        let (status, timed_out, cancelled) = wait_linux_child(
            &mut child,
            cgroup.as_ref(),
            &cancellation,
            limits.timeout_ms,
        ).map_err(|error| sandbox_stage_error("wait for interactive sandbox child", error))?;
        if let Some(group) = &cgroup { group.kill_all(); }
        drop(cgroup);
        return Ok(SandboxExecResult {
            exit_code: status.code(),
            signal: status.signal(),
            timed_out,
            cancelled,
            duration_ms: start.elapsed().as_millis().min(u64::MAX as u128) as u64,
            stdout: String::new(),
            stderr: String::new(),
            output_truncated: false,
        });
    }

    let stdout = child.stdout.take().ok_or_else(|| sandbox_stage_error("take sandbox stdout pipe", io::Error::other("stdout pipe was not created")))?;
    let stderr = child.stderr.take().ok_or_else(|| sandbox_stage_error("take sandbox stderr pipe", io::Error::other("stderr pipe was not created")))?;
    let out_reader = bounded_reader(stdout, limits.max_output_bytes);
    let err_reader = bounded_reader(stderr, limits.max_output_bytes);
    let (status, timed_out, cancelled) = wait_linux_child(
        &mut child,
        cgroup.as_ref(),
        &cancellation,
        limits.timeout_ms,
    ).map_err(|error| sandbox_stage_error("wait for captured sandbox child", error))?;
    if let Some(group) = &cgroup { group.kill_all(); }
    let (stdout_bytes, stdout_truncated) = join_reader(out_reader)
        .map_err(|error| sandbox_stage_error("collect sandbox stdout", error))?;
    let (stderr_bytes, stderr_truncated) = join_reader(err_reader)
        .map_err(|error| sandbox_stage_error("collect sandbox stderr", error))?;
    drop(cgroup);
    Ok(finish_result(status, start, stdout_bytes, stderr_bytes, timed_out, cancelled, stdout_truncated || stderr_truncated))
}

#[cfg(target_os = "linux")]
pub fn linux_sandbox_child_entrypoint() -> ! {
    let result = (|| -> io::Result<()> {
        use std::os::fd::FromRawFd;
        let raw_fd = std::env::var(LINUX_CHILD_CONFIG_FD_ENV)
            .map_err(|_| io::Error::new(io::ErrorKind::PermissionDenied, "sandbox child config descriptor is missing"))?
            .parse::<libc::c_int>()
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "sandbox child config descriptor is invalid"))?;
        if raw_fd < 3 {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox child config descriptor must be >= 3"));
        }
        let reader = unsafe { std::fs::File::from_raw_fd(raw_fd) };
        let mut payload = Vec::new();
        reader.take((LINUX_CHILD_MAX_CONFIG_BYTES + 1) as u64).read_to_end(&mut payload)?;
        if payload.is_empty() || payload.len() > LINUX_CHILD_MAX_CONFIG_BYTES {
            return Err(io::Error::new(io::ErrorKind::InvalidData, "sandbox child configuration is empty or exceeds 2 MiB"));
        }
        let config: LinuxSandboxChildConfig = rmp_serde::from_slice(&payload)
            .map_err(|error| io::Error::new(io::ErrorKind::InvalidData, format!("decode sandbox child configuration: {error}")))?;
        execute_linux_sandbox_child(config)
    })();
    match result {
        Ok(()) => std::process::exit(125),
        Err(error) => {
            eprintln!("unfold-sandbox-exec: sandbox child setup refused execution: {error}");
            std::process::exit(125);
        }
    }
}

#[cfg(target_os = "linux")]
fn execute_linux_sandbox_child(config: LinuxSandboxChildConfig) -> io::Result<()> {
    use std::os::unix::process::CommandExt;
    let request = config.request;
    let workspace = fs::canonicalize(&request.workspace)
        .map_err(|error| sandbox_stage_error("canonicalize sandbox workspace in child", error))?;
    unsafe {
        if config.attach_terminal {
            // portable-pty already started the outer unfold-sandbox-exec
            // process as the PTY session leader and assigned the slave as its
            // controlling terminal. This helper inherits that session and
            // foreground process group. Calling setsid/TIOCSCTTY again would
            // try to steal a terminal still owned by the live parent and fail
            // with EPERM. Verify the inherited terminal instead.
            for descriptor in [libc::STDIN_FILENO, libc::STDOUT_FILENO, libc::STDERR_FILENO] {
                if libc::isatty(descriptor) != 1 {
                    return Err(sandbox_stage_error(
                        "verify inherited PTY descriptor",
                        io::Error::new(io::ErrorKind::NotConnected, format!("file descriptor {descriptor} is not a terminal")),
                    ));
                }
            }
            let foreground_group = libc::tcgetpgrp(libc::STDIN_FILENO);
            if foreground_group < 0 {
                return Err(sandbox_stage_error("read inherited PTY foreground process group", io::Error::last_os_error()));
            }
            if foreground_group != libc::getpgrp() {
                return Err(sandbox_stage_error(
                    "verify inherited PTY foreground process group",
                    io::Error::new(io::ErrorKind::PermissionDenied, "sandbox helper is not in the inherited terminal's foreground process group"),
                ));
            }
        } else {
            create_process_session().map_err(|error| sandbox_stage_error("create non-interactive sandbox session", error))?;
        }
        if libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL, 0, 0, 0) != 0 {
            return Err(sandbox_stage_error("set parent-death signal", io::Error::last_os_error()));
        }
        let namespaces = libc::CLONE_NEWNS | libc::CLONE_NEWNET | libc::CLONE_NEWIPC | libc::CLONE_NEWUTS;
        if libc::unshare(namespaces) != 0 {
            return Err(sandbox_stage_error("create Linux namespaces", io::Error::last_os_error()));
        }
        if libc::mount(std::ptr::null(), b"/\0".as_ptr() as *const libc::c_char, std::ptr::null(),
            (libc::MS_REC | libc::MS_PRIVATE) as libc::c_ulong, std::ptr::null()) != 0 {
            return Err(sandbox_stage_error("make sandbox mount propagation private", io::Error::last_os_error()));
        }
    }
    setup_linux_rootfs(&config.rootfs, &workspace, config.sandbox_uid, config.sandbox_gid, config.attach_terminal)
        .map_err(|error| sandbox_stage_error("prepare isolated runner rootfs", error))?;
    if set_linux_limits(&request.limits) != 0 {
        return Err(sandbox_stage_error("apply Linux resource limits", io::Error::last_os_error()));
    }
    set_linux_identity(config.sandbox_uid, config.sandbox_gid)
        .map_err(|error| sandbox_stage_error("drop sandbox UID/GID", error))?;
    unsafe {
        if libc::prctl(libc::PR_SET_DUMPABLE, 0, 0, 0, 0) != 0 {
            return Err(sandbox_stage_error("disable sandbox process dumpability", io::Error::last_os_error()));
        }
        if libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 {
            return Err(sandbox_stage_error("set no-new-privileges", io::Error::last_os_error()));
        }
        if install_network_seccomp() != 0 {
            return Err(sandbox_stage_error("install network seccomp policy", io::Error::last_os_error()));
        }
    }
    let mut command = Command::new(&request.executable);
    command.args(&request.arguments);
    command.stdin(Stdio::inherit()).stdout(Stdio::inherit()).stderr(Stdio::inherit());
    apply_environment(&mut command, &request, Path::new("/build-tmp"));
    // setup_linux_rootfs leaves cwd at /workspace. exec(2) replaces this
    // already cgroup-contained helper process; target code never runs in the
    // host namespace and inherits all restrictions and the same process PID.
    let error = unsafe { command.exec() };
    Err(sandbox_stage_error("exec requested sandbox command", error))
}

#[cfg(target_os = "linux")]
fn wait_linux_child(
    child: &mut std::process::Child,
    cgroup: Option<&Cgroup>,
    cancellation: &AtomicBool,
    timeout_ms: u64,
) -> io::Result<(ExitStatus, bool, bool)> {
    let deadline = Instant::now() + Duration::from_millis(timeout_ms);
    loop {
        if cancellation.load(Ordering::Acquire) {
            if let Some(group) = cgroup { group.kill_all(); }
            unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL); }
            let _ = child.kill();
            return Ok((child.wait()?, false, true));
        }
        let now = Instant::now();
        if now >= deadline {
            if let Some(group) = cgroup { group.kill_all(); }
            unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL); }
            let _ = child.kill();
            return Ok((child.wait()?, true, false));
        }
        let remaining = deadline.saturating_duration_since(now);
        let interval = remaining.min(Duration::from_millis(100));
        if let Some(status) = child.wait_timeout(interval)? {
            return Ok((status, false, false));
        }
    }
}

#[cfg(target_os = "linux")]
fn validate_rootfs(rootfs: &Path, workspace: &Path, executable: &Path) -> io::Result<PathBuf> {
    if !rootfs.is_absolute() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox rootfs path must be absolute"));
    }
    let metadata = fs::symlink_metadata(rootfs)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox rootfs must be a real directory"));
    }
    let canonical_rootfs = fs::canonicalize(rootfs)?;
    let canonical_workspace = fs::canonicalize(workspace)?;
    if canonical_workspace.starts_with(&canonical_rootfs) || canonical_rootfs.starts_with(&canonical_workspace) {
        return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox rootfs and workspace must not contain one another"));
    }
    for mountpoint in ["workspace", "tmp", "build-tmp", "sandbox-tmp", ".oldroot", "dev"] {
        let path = canonical_rootfs.join(mountpoint);
        let metadata = fs::symlink_metadata(&path).map_err(|error| {
            io::Error::new(error.kind(), format!("sandbox rootfs is missing /{mountpoint} mountpoint: {error}"))
        })?;
        if metadata.file_type().is_symlink() || !metadata.is_dir() {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, format!("sandbox rootfs /{mountpoint} must be a real directory")));
        }
        if mountpoint == ".oldroot" {
            let mut entries = fs::read_dir(&path)?;
            if entries.next().transpose()?.is_some() {
                return Err(io::Error::new(io::ErrorKind::InvalidInput, "sandbox rootfs /.oldroot mountpoint must be empty"));
            }
        }
    }
    let executable_relative = executable.strip_prefix("/").map_err(|_| {
        io::Error::new(io::ErrorKind::InvalidInput, "sandbox executable must be an absolute path inside the rootfs")
    })?;
    let rootfs_executable = fs::canonicalize(canonical_rootfs.join(executable_relative))?;
    if !rootfs_executable.starts_with(&canonical_rootfs) || !rootfs_executable.is_file() {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied, "sandbox executable resolves outside the rootfs or is not a file"));
    }
    Ok(canonical_rootfs)
}

#[cfg(target_os = "linux")]
/// Mark inherited descriptors close-on-exec without closing them in the
/// pre-exec child. The trusted sandbox helper keeps exactly its private
/// configuration-pipe read descriptor open across execve; Rust's own
/// private exec-error pipe remains CLOEXEC so spawn errors stay observable.
fn mark_inherited_fds_close_on_exec(keep_fd: libc::c_int) -> io::Result<()> {
    if keep_fd < 3 {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "sandbox release pipe descriptor is invalid",
        ));
    }

    // Linux close_range flag: set FD_CLOEXEC instead of closing descriptors.
    // The release pipe remains usable until the parent releases the child.
    const CLOSE_RANGE_CLOEXEC: u32 = 1 << 2;
    let first_result = if keep_fd > 3 {
        unsafe {
            libc::syscall(
                libc::SYS_close_range,
                3u32,
                (keep_fd - 1) as u32,
                CLOSE_RANGE_CLOEXEC,
            )
        }
    } else {
        0
    };
    let second_result = unsafe {
        libc::syscall(
            libc::SYS_close_range,
            (keep_fd + 1) as u32,
            u32::MAX,
            CLOSE_RANGE_CLOEXEC,
        )
    };
    if first_result == 0 && second_result == 0 {
        return Ok(());
    }

    // Older kernels may not implement close_range(CLOSE_RANGE_CLOEXEC).
    // Fall back to fcntl(FD_CLOEXEC); do not close any descriptor before exec.
    let mut descriptor_limit = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    if unsafe { libc::getrlimit(libc::RLIMIT_NOFILE, &mut descriptor_limit) } != 0 {
        return Err(io::Error::last_os_error());
    }
    let maximum = if descriptor_limit.rlim_cur == libc::RLIM_INFINITY {
        1_048_576u64
    } else {
        descriptor_limit.rlim_cur as u64
    };
    if maximum > 1_048_576 {
        return Err(io::Error::new(
            io::ErrorKind::Unsupported,
            "file descriptor limit is too high for the safe close-on-exec fallback",
        ));
    }
    for descriptor in 3..maximum {
        let descriptor = descriptor as libc::c_int;
        if descriptor == keep_fd {
            continue;
        }
        let flags = unsafe { libc::fcntl(descriptor, libc::F_GETFD) };
        if flags < 0 {
            let error = io::Error::last_os_error();
            if error.raw_os_error() == Some(libc::EBADF) {
                continue;
            }
            return Err(error);
        }
        if unsafe { libc::fcntl(descriptor, libc::F_SETFD, flags | libc::FD_CLOEXEC) } < 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

#[cfg(unix)]
fn create_process_session() -> io::Result<()> {
    // POSIX setsid() returns the new session ID (the caller's positive PID)
    // on success. Only -1 means failure.
    if unsafe { libc::setsid() } < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

#[cfg(target_os = "linux")]
fn sandbox_stage_error(stage: &str, error: io::Error) -> io::Error {
    io::Error::new(error.kind(), format!("{stage}: {error}"))
}

#[cfg(target_os = "linux")]
fn setup_linux_rootfs(rootfs: &Path, workspace: &Path, sandbox_uid: u32, sandbox_gid: u32, attach_terminal: bool) -> io::Result<()> {
    use std::ffi::CString;
    fn path_string(path: &Path) -> io::Result<CString> {
        CString::new(path.as_os_str().as_encoded_bytes())
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "sandbox mount path contains NUL"))
    }
    let root = path_string(rootfs)?;
    let workspace_source = path_string(workspace)?;
    let workspace_target = path_string(&rootfs.join("workspace"))?;
    let tmp_target = path_string(&rootfs.join("tmp"))?;
    let build_tmp_target = path_string(&rootfs.join("build-tmp"))?;
    let sandbox_tmp_target = path_string(&rootfs.join("sandbox-tmp"))?;
    let dev_null_target = path_string(&rootfs.join("dev/null"))?;
    let dev_zero_target = path_string(&rootfs.join("dev/zero"))?;
    let dev_random_target = path_string(&rootfs.join("dev/random"))?;
    let dev_urandom_target = path_string(&rootfs.join("dev/urandom"))?;
    let dev_pts_target = path_string(&rootfs.join("dev/pts"))?;
    let dev_null_source = CString::new("/dev/null").expect("static device path");
    let dev_zero_source = CString::new("/dev/zero").expect("static device path");
    let dev_random_source = CString::new("/dev/random").expect("static device path");
    let dev_urandom_source = CString::new("/dev/urandom").expect("static device path");
    let devpts_fs = CString::new("devpts").expect("static filesystem name");
    let devpts_options = CString::new(format!("newinstance,ptmxmode=0666,mode=0600,uid={sandbox_uid},gid={sandbox_gid},max=64"))
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "invalid devpts mount options"))?;
    let old_root = path_string(&rootfs.join(".oldroot"))?;
    let filesystem = CString::new("tmpfs").expect("static string");
    // tmpfs data options contain filesystem-specific settings only. VFS flags
    // such as nosuid, nodev and noexec belong in mount(2) flags, not in the
    // tmpfs data string (kernels reject those tokens with EINVAL).
    let tmp_options = CString::new("size=134217728,mode=1777").expect("static string");
    let build_tmp_options = CString::new("size=536870912,mode=1777").expect("static string");
    let sandbox_tmp_options = CString::new("size=67108864,mode=1777").expect("static string");
    // Supplying the filesystem name as both source and type keeps tmpfs
    // and devpts mount requests valid on the Linux mount API (a NULL source
    // is not accepted by every kernel/filesystem combination).

    if unsafe { libc::mount(root.as_ptr(), root.as_ptr(), std::ptr::null(), (libc::MS_BIND | libc::MS_REC) as libc::c_ulong, std::ptr::null()) } != 0 {
        return Err(sandbox_stage_error("bind-mount runner rootfs", io::Error::last_os_error()));
    }
    if unsafe { libc::mount(std::ptr::null(), root.as_ptr(), std::ptr::null(), (libc::MS_BIND | libc::MS_REMOUNT | libc::MS_RDONLY | libc::MS_REC) as libc::c_ulong, std::ptr::null()) } != 0 {
        return Err(sandbox_stage_error("remount runner rootfs read-only", io::Error::last_os_error()));
    }
    for (source, target) in [
        (&dev_null_source, &dev_null_target),
        (&dev_zero_source, &dev_zero_target),
        (&dev_random_source, &dev_random_target),
        (&dev_urandom_source, &dev_urandom_target),
    ] {
        if unsafe { libc::mount(source.as_ptr(), target.as_ptr(), std::ptr::null(), libc::MS_BIND as libc::c_ulong, std::ptr::null()) } != 0 {
            return Err(sandbox_stage_error("bind-mount runner device", io::Error::last_os_error()));
        }
    }
    if attach_terminal {
        if unsafe { libc::mount(devpts_fs.as_ptr(), dev_pts_target.as_ptr(), devpts_fs.as_ptr(),
            (libc::MS_NOSUID | libc::MS_NOEXEC) as libc::c_ulong,
            devpts_options.as_ptr() as *const libc::c_void) } != 0 {
            return Err(sandbox_stage_error("mount private devpts", io::Error::last_os_error()));
        }
    }
    if unsafe { libc::mount(workspace_source.as_ptr(), workspace_target.as_ptr(), std::ptr::null(), (libc::MS_BIND | libc::MS_REC) as libc::c_ulong, std::ptr::null()) } != 0 {
        return Err(sandbox_stage_error("bind-mount project workspace", io::Error::last_os_error()));
    }
    if unsafe { libc::mount(std::ptr::null(), workspace_target.as_ptr(), std::ptr::null(), (libc::MS_BIND | libc::MS_REMOUNT | libc::MS_NOSUID | libc::MS_NODEV) as libc::c_ulong, std::ptr::null()) } != 0 {
        return Err(sandbox_stage_error("remount project workspace", io::Error::last_os_error()));
    }
    if unsafe { libc::mount(filesystem.as_ptr(), tmp_target.as_ptr(), filesystem.as_ptr(), (libc::MS_NOSUID | libc::MS_NODEV) as libc::c_ulong, tmp_options.as_ptr() as *const libc::c_void) } != 0 {
        return Err(sandbox_stage_error("mount private /tmp", io::Error::last_os_error()));
    }
    if unsafe { libc::mount(filesystem.as_ptr(), build_tmp_target.as_ptr(), filesystem.as_ptr(), (libc::MS_NOSUID | libc::MS_NODEV) as libc::c_ulong, build_tmp_options.as_ptr() as *const libc::c_void) } != 0 {
        return Err(sandbox_stage_error("mount private /build-tmp", io::Error::last_os_error()));
    }
    if unsafe { libc::mount(filesystem.as_ptr(), sandbox_tmp_target.as_ptr(), filesystem.as_ptr(), (libc::MS_NOSUID | libc::MS_NODEV | libc::MS_NOEXEC) as libc::c_ulong, sandbox_tmp_options.as_ptr() as *const libc::c_void) } != 0 {
        return Err(sandbox_stage_error("mount private /sandbox-tmp", io::Error::last_os_error()));
    }
    if unsafe { libc::chdir(root.as_ptr()) } != 0 {
        return Err(sandbox_stage_error("change directory to runner rootfs", io::Error::last_os_error()));
    }
    if unsafe { libc::syscall(libc::SYS_pivot_root, root.as_ptr(), old_root.as_ptr()) } != 0 {
        return Err(sandbox_stage_error("pivot_root into runner filesystem", io::Error::last_os_error()));
    }
    if unsafe { libc::chdir(b"/\0".as_ptr() as *const libc::c_char) } != 0 {
        return Err(sandbox_stage_error("change directory to new root", io::Error::last_os_error()));
    }
    if unsafe { libc::umount2(b"/.oldroot\0".as_ptr() as *const libc::c_char, libc::MNT_DETACH) } != 0 {
        return Err(sandbox_stage_error("detach old root mount", io::Error::last_os_error()));
    }
    // The rootfs was remounted read-only before pivot_root. Once the old
    // root mount is detached, its prevalidated empty /.oldroot directory is
    // harmless and must remain: removing it would require writing to the
    // intentionally immutable runner rootfs.
    if unsafe { libc::chdir(b"/workspace\0".as_ptr() as *const libc::c_char) } != 0 {
        return Err(sandbox_stage_error("change directory to project workspace", io::Error::last_os_error()));
    }
    Ok(())
}

#[cfg(target_os = "linux")]
fn set_linux_identity(uid: u32, gid: u32) -> io::Result<()> {
    let effective_uid = unsafe { libc::geteuid() };
    let effective_gid = unsafe { libc::getegid() };
    if effective_uid == 0 {
        if unsafe { libc::setgroups(0, std::ptr::null()) } != 0
            || unsafe { libc::setresgid(gid, gid, gid) } != 0
            || unsafe { libc::setresuid(uid, uid, uid) } != 0
        {
            return Err(io::Error::last_os_error());
        }
        return Ok(());
    }
    if effective_uid != uid || effective_gid != gid {
        return Err(io::Error::new(io::ErrorKind::PermissionDenied, "sandbox uid/gid differ from unprivileged daemon identity"));
    }
    Ok(())
}

#[cfg(target_os = "linux")]
struct Cgroup {
    path: PathBuf,
}

#[cfg(target_os = "linux")]
impl Cgroup {
    fn create(root: &Path, limits: &ResourceLimits) -> io::Result<Self> {
        if !root.is_absolute() {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "delegated cgroup root must be an absolute path",
            ));
        }
        if !Path::new("/sys/fs/cgroup/cgroup.controllers").is_file() {
            return Err(io::Error::new(io::ErrorKind::Unsupported, "host does not expose cgroup v2"));
        }
        fs::create_dir_all(root)?;
        let root_metadata = fs::symlink_metadata(root)?;
        if root_metadata.file_type().is_symlink() || !root_metadata.is_dir() {
            return Err(io::Error::new(io::ErrorKind::PermissionDenied, "cgroup root must be a real delegated directory"));
        }
        let required = ["cpu", "memory", "pids"];
        let available = fs::read_to_string(root.join("cgroup.controllers"))
            .map_err(|error| io::Error::new(error.kind(), format!("delegated cgroup root is unavailable: {error}")))?;
        for controller in required {
            if !available.split_whitespace().any(|item| item == controller) {
                return Err(io::Error::new(io::ErrorKind::Unsupported, format!("delegated cgroup root does not provide the {controller} controller")));
            }
        }
        let subtree_control = root.join("cgroup.subtree_control");
        let enabled = fs::read_to_string(&subtree_control).map_err(|error| sandbox_stage_error("read delegated cgroup subtree controllers", error))?;
        let missing = required
            .into_iter()
            .filter(|controller| !enabled.split_whitespace().any(|item| item == *controller))
            .map(|controller| format!("+{controller}"))
            .collect::<Vec<_>>();
        if !missing.is_empty() {
            let update = format!("{}\n", missing.join(" "));
            write_control(&subtree_control, update.as_bytes()).map_err(|error| sandbox_stage_error("enable delegated cgroup controllers", error))?;
        }
        let enabled = fs::read_to_string(&subtree_control).map_err(|error| sandbox_stage_error("verify delegated cgroup controllers", error))?;
        for controller in required {
            if !enabled.split_whitespace().any(|item| item == controller) {
                return Err(io::Error::new(io::ErrorKind::Unsupported, format!("delegated cgroup root did not enable the {controller} controller")));
            }
        }
        let id = RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed);
        let path = root.join(format!("job-{}-{id}", std::process::id()));
        fs::create_dir(&path)?;
        let setup: io::Result<()> = (|| {
            if !path.join("cgroup.kill").is_file() {
                return Err(io::Error::new(io::ErrorKind::Unsupported, "kernel cgroup v2 cgroup.kill support is required for process-tree cancellation"));
            }
            write_control(&path.join("memory.max"), limits.memory_bytes.to_string().as_bytes())?;
            write_control(&path.join("pids.max"), limits.max_processes.to_string().as_bytes())?;
            write_control(&path.join("cpu.max"), b"100000 100000")?;
            Ok(())
        })();
        if let Err(error) = setup {
            let _ = fs::remove_dir(&path);
            return Err(io::Error::new(error.kind(), format!("cannot configure cgroup v2 limits: {error}")));
        }
        Ok(Self { path })
    }

    fn attach(&self, pid: u32) -> io::Result<()> {
        write_control(&self.path.join("cgroup.procs"), pid.to_string().as_bytes())
    }

    fn kill_all(&self) {
        let _ = write_control(&self.path.join("cgroup.kill"), b"1");
    }
}

#[cfg(target_os = "linux")]
impl Drop for Cgroup {
    fn drop(&mut self) {
        let _ = fs::remove_dir(&self.path);
    }
}

#[cfg(target_os = "linux")]
fn write_control(path: &Path, value: &[u8]) -> io::Result<()> {
    use std::io::Write;
    let mut file = fs::OpenOptions::new().write(true).open(path).map_err(|error| {
        io::Error::new(error.kind(), format!("open cgroup control {}: {error}", path.display()))
    })?;
    file.write_all(value).map_err(|error| {
        io::Error::new(error.kind(), format!("write cgroup control {}: {error}", path.display()))
    })
}

#[cfg(target_os = "linux")]
fn set_linux_limits(limits: &ResourceLimits) -> i32 {
    fn apply(resource: libc::__rlimit_resource_t, soft: u64) -> i32 {
        let value = libc::rlimit { rlim_cur: soft as libc::rlim_t, rlim_max: soft as libc::rlim_t };
        unsafe { libc::setrlimit(resource, &value) }
    }
    if apply(libc::RLIMIT_CPU, limits.cpu_seconds) != 0 { return -1; }
    if apply(libc::RLIMIT_AS, limits.memory_bytes) != 0 { return -1; }
    if apply(libc::RLIMIT_FSIZE, limits.memory_bytes.saturating_mul(2)) != 0 { return -1; }
    if apply(libc::RLIMIT_NOFILE, limits.max_open_files) != 0 { return -1; }
    0
}

#[cfg(target_os = "linux")]
fn install_network_seccomp() -> i32 {
    use libc::{sock_filter, sock_fprog};
    const BPF_LD_W_ABS: u16 = 0x20;
    const BPF_JMP_JEQ_K: u16 = 0x15;
    const BPF_RET_K: u16 = 0x06;
    const SECCOMP_RET_KILL_PROCESS: u32 = 0x8000_0000;
    const SECCOMP_RET_ERRNO: u32 = 0x0005_0000;
    const SECCOMP_RET_ALLOW: u32 = 0x7fff_0000;
    #[cfg(target_arch = "x86_64")]
    const AUDIT_ARCH: u32 = 0xC000_003E;
    #[cfg(target_arch = "aarch64")]
    const AUDIT_ARCH: u32 = 0xC000_00B7;
    #[cfg(not(any(target_arch = "x86_64", target_arch = "aarch64")))]
    compile_error!("UNFOLD Linux seccomp filter requires x86-64 or AArch64");

    let mut filters = Vec::<sock_filter>::new();
    filters.push(sock_filter { code: BPF_LD_W_ABS, jt: 0, jf: 0, k: 4 });
    filters.push(sock_filter { code: BPF_JMP_JEQ_K, jt: 1, jf: 0, k: AUDIT_ARCH });
    filters.push(sock_filter { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_KILL_PROCESS });
    filters.push(sock_filter { code: BPF_LD_W_ABS, jt: 0, jf: 0, k: 0 });
    let denied = [
        libc::SYS_socket,
        libc::SYS_socketpair,
        libc::SYS_connect,
        libc::SYS_accept,
        libc::SYS_accept4,
        libc::SYS_bind,
        libc::SYS_listen,
        libc::SYS_sendto,
        libc::SYS_recvfrom,
        libc::SYS_sendmsg,
        libc::SYS_recvmsg,
        libc::SYS_setsockopt,
        libc::SYS_getsockopt,
        libc::SYS_io_uring_setup,
        libc::SYS_setns,
        libc::SYS_unshare,
        libc::SYS_mount,
        libc::SYS_umount2,
        libc::SYS_pivot_root,
        libc::SYS_ptrace,
        libc::SYS_bpf,
        libc::SYS_open_by_handle_at,
        libc::SYS_name_to_handle_at,
        libc::SYS_reboot,
        libc::SYS_swapon,
        libc::SYS_swapoff,
        libc::SYS_kexec_load,
        libc::SYS_perf_event_open,
        libc::SYS_keyctl,
        libc::SYS_add_key,
        libc::SYS_request_key,
    ];
    for syscall_number in denied {
        filters.push(sock_filter { code: BPF_JMP_JEQ_K, jt: 0, jf: 1, k: syscall_number as u32 });
        filters.push(sock_filter { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_ERRNO | libc::EPERM as u32 });
    }
    filters.push(sock_filter { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_ALLOW });
    let mut program = sock_fprog {
        len: filters.len() as u16,
        filter: filters.as_mut_ptr(),
    };
    unsafe {
        libc::prctl(
            libc::PR_SET_SECCOMP,
            libc::SECCOMP_MODE_FILTER,
            &mut program as *mut sock_fprog,
        )
    }
}

#[cfg(target_os = "macos")]
fn run_macos(
    request: SandboxExecRequest,
    output_mode: OutputMode,
    cancellation: Arc<AtomicBool>,
) -> io::Result<SandboxExecResult> {
    use std::os::unix::process::CommandExt;
    let start = Instant::now();
    let workspace = fs::canonicalize(&request.workspace)?;
    let temp = workspace.join(".unfold-tmp");
    fs::create_dir_all(&temp)?;
    // Keep the compiled Seatbelt policy inside the sandbox's readable
    // temporary directory. Placing it in the host-wide temp directory means
    // the deny-by-default policy can block sandbox-exec from opening the very
    // profile it must load, which terminates the child before user code starts.
    let profile_path = temp.join(format!(
        "unfold-seatbelt-{}-{}.sb", std::process::id(), RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed)
    ));
    let profile = seatbelt_profile(&workspace, &temp);
    let mut profile_file = fs::OpenOptions::new().write(true).create_new(true).open(&profile_path)?;
    use std::io::Write;
    profile_file.write_all(profile.as_bytes())?;
    profile_file.sync_all()?;
    drop(profile_file);

    let mut command = Command::new("/usr/bin/sandbox-exec");
    command.arg("-f").arg(&profile_path)
        .arg(&request.executable).args(&request.arguments)
        .current_dir(&workspace);
    apply_environment(&mut command, &request, &temp);
    match output_mode {
        OutputMode::Capture => { command.stdout(Stdio::piped()).stderr(Stdio::piped()).stdin(Stdio::null()); }
        OutputMode::Inherit => { command.stdout(Stdio::inherit()).stderr(Stdio::inherit()).stdin(Stdio::inherit()); }
    }
    let posix_limits = request.limits.clone();
    let attach_terminal = matches!(&output_mode, &OutputMode::Inherit);
    // Captured build/test commands need a private process group for bounded
    // descendant cleanup, but do not need a controlling terminal. On Darwin,
    // use CommandExt's spawn attribute for this non-interactive case instead
    // of calling setsid from pre_exec. Interactive PTY children still become
    // session leaders before claiming the inherited terminal.
    if !attach_terminal {
        command.process_group(0);
    }
    unsafe {
        command.pre_exec(move || {
            if attach_terminal {
                // portable-pty creates the session leader and assigns the slave
                // PTY as its controlling terminal before sandbox-exec starts.
                // Calling setsid/TIOCSCTTY here would try to steal a terminal
                // already owned by this session and fails with EPERM on Darwin.
                for descriptor in [libc::STDIN_FILENO, libc::STDOUT_FILENO, libc::STDERR_FILENO] {
                    if libc::isatty(descriptor) != 1 {
                        return Err(io::Error::new(
                            io::ErrorKind::NotConnected,
                            format!("inherited PTY descriptor {descriptor} is not a terminal"),
                        ));
                    }
                }
                let foreground_group = libc::tcgetpgrp(libc::STDIN_FILENO);
                if foreground_group < 0 {
                    return Err(io::Error::new(
                        io::Error::last_os_error().kind(),
                        format!("read inherited PTY foreground process group: {}", io::Error::last_os_error()),
                    ));
                }
                if foreground_group != libc::getpgrp() {
                    return Err(io::Error::new(
                        io::ErrorKind::PermissionDenied,
                        "sandbox launcher is not in the inherited PTY foreground process group",
                    ));
                }
            }
            set_posix_limits(&posix_limits)
        });
    }
    let result = run_child_with_timeout(command, request.limits.clone(), output_mode, start, cancellation);
    let _ = fs::remove_file(&profile_path);
    result
}

#[cfg(target_os = "macos")]
fn seatbelt_profile(workspace: &Path, temp: &Path) -> String {
    fn quote(path: &Path) -> String {
        path.to_string_lossy().replace('\\', "\\\\").replace('"', "\\\"")
    }

    let workspace = quote(workspace);
    let temp = quote(temp);
    // Keep the policy deny-by-default. These are separate Seatbelt operations:
    // allowing file-read* alone does not grant executable image mapping or
    // metadata lookup needed by dyld and normal process startup.
    format!(
        r#"(version 1)
(deny default)
(allow process-exec)
(allow process-fork)
(allow process-info* (target same-sandbox))
(allow signal (target same-sandbox))
; getcwd() and path traversal require access to the root directory node, not
; read access to the filesystem below it. Keep this a literal match.
(allow file-read* (literal "/"))
(allow file-read-metadata (literal "/"))
(allow file-read* (subpath "/System") (subpath "/System/Volumes/Preboot") (subpath "/usr") (subpath "/bin") (subpath "/sbin") (subpath "/private/etc") (subpath "/private/var/select") (subpath "/private/var/db/dyld") (subpath "/Library/Developer") (subpath "/Library/Apple/System/Library") (subpath "/Applications/Xcode.app") (subpath "{workspace}") (subpath "{temp}"))
(allow file-read-metadata (subpath "/System") (subpath "/usr") (subpath "/bin") (subpath "/sbin") (subpath "/private/etc") (subpath "/private/var/select") (subpath "/private/var/db/dyld") (subpath "/Library/Developer") (subpath "/Library/Apple/System/Library") (subpath "/Applications/Xcode.app") (subpath "{workspace}") (subpath "{temp}"))
(allow file-map-executable (subpath "/System") (subpath "/System/Volumes/Preboot") (subpath "/usr") (subpath "/bin") (subpath "/sbin") (subpath "/private/var/db/dyld") (subpath "/Library/Developer") (subpath "/Library/Apple/System/Library") (subpath "/Applications/Xcode.app") (subpath "{workspace}"))
(allow mach-lookup (global-name "com.apple.system.opendirectoryd.libinfo"))
(allow mach-lookup (global-name "com.apple.bsd.dirhelper"))
(allow mach-lookup (global-name "com.apple.PowerManagement.control"))
(allow iokit-open (iokit-registry-entry-class "RootDomainUserClient"))
(allow ipc-posix-sem)
(allow file-read* (literal "/dev/null"))
(allow file-write* (subpath "{workspace}") (subpath "{temp}"))
(allow file-write-data (require-all (path "/dev/null") (vnode-type CHARACTER-DEVICE)))
(allow file-read* file-write* file-ioctl (literal "/dev/ptmx"))
; PTY slaves created before sandbox entry can carry the kernel-assigned
; com.apple.sandbox.pty extension. Permit only those slave character devices.
(allow file-read* file-write* (require-all (regex #"^/dev/ttys[0-9]+") (extension "com.apple.sandbox.pty")))
; The inherited slave may not carry the extension, but terminal ioctl remains
; required for TIOCSCTTY and shell terminal detection.
(allow file-ioctl (regex #"^/dev/ttys[0-9]+"))
(allow file-read* file-write* (literal "/dev/tty"))
(allow pseudo-tty)
(deny network*)
(allow sysctl-read)
"#
    )
}

#[cfg(any(target_os = "macos"))]
#[cfg(target_os = "macos")]
fn bounded_posix_limit(requested: u64, current: libc::rlimit) -> libc::rlimit {
    // Lower the child's soft limit without attempting to raise the inherited
    // hard limit. Darwin rejects setrlimit requests above that hard limit.
    libc::rlimit {
        rlim_cur: (requested as libc::rlim_t).min(current.rlim_cur).min(current.rlim_max),
        rlim_max: current.rlim_max,
    }
}

#[cfg(target_os = "macos")]
fn set_posix_limit(name: &'static str, resource: libc::c_int, requested: u64) -> io::Result<()> {
    let mut current = std::mem::MaybeUninit::<libc::rlimit>::uninit();
    if unsafe { libc::getrlimit(resource, current.as_mut_ptr()) } != 0 {
        let error = io::Error::last_os_error();
        return Err(io::Error::new(error.kind(), format!("read inherited {name}: {error}")));
    }
    let limit = bounded_posix_limit(requested, unsafe { current.assume_init() });
    if unsafe { libc::setrlimit(resource, &limit) } != 0 {
        let error = io::Error::last_os_error();
        return Err(io::Error::new(error.kind(), format!("set {name} soft limit to {}: {error}", limit.rlim_cur)));
    }
    Ok(())
}

#[cfg(target_os = "macos")]
fn set_posix_limits(limits: &ResourceLimits) -> io::Result<()> {
    // RLIMIT_DATA cannot currently be used as a reliable per-process ceiling
    // in this launch path: Darwin rejects lowering it when the process's
    // existing data usage already exceeds the requested cap (EINVAL).
    // RLIMIT_RSS aliases RLIMIT_AS in Darwin headers; it is not an enforced
    // memory ceiling. RLIMIT_NPROC is per-real-UID and would affect unrelated
    // processes. Keep the limits that Darwin accepts and do not claim a
    // memory or per-job process-count quota on this platform.
    // Preserve inherited hard limits and lower only the child soft limits.
    let entries = [
        ("RLIMIT_CPU", libc::RLIMIT_CPU, limits.cpu_seconds),
        ("RLIMIT_FSIZE", libc::RLIMIT_FSIZE, limits.memory_bytes.saturating_mul(2)),
        ("RLIMIT_NOFILE", libc::RLIMIT_NOFILE, limits.max_open_files),
    ];
    for (name, resource, value) in entries {
        set_posix_limit(name, resource, value)?;
    }
    Ok(())
}

fn base_command(request: &SandboxExecRequest) -> Command {
    let mut command = Command::new(&request.executable);
    command.args(&request.arguments);
    #[cfg(target_os = "linux")]
    command.current_dir("/");
    #[cfg(not(target_os = "linux"))]
    command.current_dir(&request.workspace);
    apply_environment(&mut command, request, &request.workspace.join(".unfold-tmp"));
    command
}

fn trusted_runner_path(profile: Option<&str>) -> &'static str {
    match profile {
        Some("go") => "/usr/local/go/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        Some("rust") => "/usr/local/cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        _ => "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    }
}

fn apply_environment(command: &mut Command, request: &SandboxExecRequest, temp: &Path) {
    command.env_clear();
    command.env("PATH", if cfg!(windows) { "C:\\Windows\\System32;C:\\Windows" } else { "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" });
    if cfg!(target_os = "linux") {
        command.env("HOME", "/sandbox-tmp");
        command.env("TMPDIR", "/build-tmp");
        command.env("TEMP", "/build-tmp");
    } else {
        command.env("HOME", request.workspace.join(".unfold-home"));
        command.env("TMPDIR", temp);
        command.env("TEMP", temp);
    }
    for (key, value) in &request.environment {
        command.env(key, value);
    }
}

fn join_reader(
    reader: thread::JoinHandle<io::Result<(Vec<u8>, bool)>>,
) -> io::Result<(Vec<u8>, bool)> {
    reader.join().map_err(|_| io::Error::other("sandbox output reader panicked"))?
}


#[cfg(target_os = "macos")]
fn wait_unix_child(
    child: &mut std::process::Child,
    cancellation: &AtomicBool,
    timeout_ms: u64,
) -> io::Result<(ExitStatus, bool, bool)> {
    let deadline = Instant::now() + Duration::from_millis(timeout_ms);
    loop {
        if cancellation.load(Ordering::Acquire) {
            unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL); }
            let _ = child.kill();
            return Ok((child.wait()?, false, true));
        }
        let now = Instant::now();
        if now >= deadline {
            unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL); }
            let _ = child.kill();
            return Ok((child.wait()?, true, false));
        }
        if let Some(status) = child.wait_timeout(deadline.saturating_duration_since(now).min(Duration::from_millis(100)))? {
            return Ok((status, false, false));
        }
    }
}

#[cfg(target_os = "macos")]
fn run_child_with_timeout(
    mut command: Command,
    limits: ResourceLimits,
    output_mode: OutputMode,
    start: Instant,
    cancellation: Arc<AtomicBool>,
) -> io::Result<SandboxExecResult> {
    let mut child = command.spawn()?;
    if matches!(output_mode, OutputMode::Inherit) {
        use std::os::unix::process::ExitStatusExt;
        let (status, timed_out, cancelled) = wait_unix_child(&mut child, &cancellation, limits.timeout_ms)?;
        unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL); }
        return Ok(SandboxExecResult {
            exit_code: status.code(),
            signal: status.signal(),
            timed_out,
            cancelled,
            duration_ms: start.elapsed().as_millis().min(u64::MAX as u128) as u64,
            stdout: String::new(),
            stderr: String::new(),
            output_truncated: false,
        });
    }
    let stdout = child.stdout.take().ok_or_else(|| io::Error::other("stdout pipe was not created"))?;
    let stderr = child.stderr.take().ok_or_else(|| io::Error::other("stderr pipe was not created"))?;
    let out_reader = bounded_reader(stdout, limits.max_output_bytes);
    let err_reader = bounded_reader(stderr, limits.max_output_bytes);
    let (status, timed_out, cancelled) = wait_unix_child(&mut child, &cancellation, limits.timeout_ms)?;
    unsafe { libc::kill(-(child.id() as i32), libc::SIGKILL); }
    let (stdout_bytes, stdout_truncated) = join_reader(out_reader)?;
    let (stderr_bytes, stderr_truncated) = join_reader(err_reader)?;
    #[cfg(unix)]
    {
        Ok(finish_result(status, start, stdout_bytes, stderr_bytes, timed_out, cancelled, stdout_truncated || stderr_truncated))
    }
    #[cfg(not(unix))]
    {
        Ok(SandboxExecResult {
            exit_code: status.code(), signal: None, timed_out, cancelled,
            duration_ms: start.elapsed().as_millis().min(u64::MAX as u128) as u64,
            stdout: String::from_utf8_lossy(&stdout_bytes).into_owned(),
            stderr: String::from_utf8_lossy(&stderr_bytes).into_owned(),
            output_truncated: stdout_truncated || stderr_truncated,
        })
    }
}

#[cfg(windows)]
unsafe fn appcontainer_local_data_folder(
    app_sid: windows_sys::Win32::Security::PSID,
) -> io::Result<PathBuf> {
    use std::{
        ffi::{c_void, OsString},
        os::windows::ffi::OsStringExt,
    };
    use windows_sys::Win32::Foundation::{HLOCAL, LocalFree};

    #[link(name = "Advapi32")]
    extern "system" {
        fn ConvertSidToStringSidW(
            sid: windows_sys::Win32::Security::PSID,
            string_sid: *mut *mut u16,
        ) -> i32;
    }
    #[link(name = "Userenv")]
    extern "system" {
        fn GetAppContainerFolderPath(
            app_container_sid: *const u16,
            path: *mut *mut u16,
        ) -> i32;
    }
    #[link(name = "Ole32")]
    extern "system" {
        fn CoTaskMemFree(memory: *mut c_void);
    }

    let mut sid_text = std::ptr::null_mut();
    if ConvertSidToStringSidW(app_sid, &mut sid_text) == 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("convert AppContainer package SID to text: {}", io::Error::last_os_error()),
        ));
    }

    let mut folder_text = std::ptr::null_mut();
    let status = GetAppContainerFolderPath(sid_text, &mut folder_text);
    LocalFree(sid_text as HLOCAL);
    if status < 0 {
        if !folder_text.is_null() {
            CoTaskMemFree(folder_text as *mut c_void);
        }
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("resolve AppContainer LocalAppData folder (HRESULT 0x{:08X})", status as u32),
        ));
    }
    if folder_text.is_null() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "GetAppContainerFolderPath returned a null path",
        ));
    }

    let mut length = 0usize;
    while *folder_text.add(length) != 0 {
        length += 1;
        if length > 32_768 {
            CoTaskMemFree(folder_text as *mut c_void);
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "AppContainer LocalAppData path exceeds the Win32 path limit",
            ));
        }
    }
    let path = PathBuf::from(OsString::from_wide(std::slice::from_raw_parts(
        folder_text,
        length,
    )));
    CoTaskMemFree(folder_text as *mut c_void);

    if !path.is_absolute() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "AppContainer LocalAppData path is not absolute",
        ));
    }
    let metadata = fs::symlink_metadata(&path)?;
    check_copy_entry(&path, &metadata)?;
    let ends_in_ac = path
        .file_name()
        .map(|name| name.to_string_lossy().eq_ignore_ascii_case("AC"))
        .unwrap_or(false);
    let under_packages = path.components().any(|component| {
        component.as_os_str().to_string_lossy().eq_ignore_ascii_case("Packages")
    });
    if !metadata.is_dir() || !ends_in_ac || !under_packages {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "GetAppContainerFolderPath did not return a real Packages\\...\\AC directory",
        ));
    }
    Ok(path)
}

#[cfg(windows)]
unsafe fn grant_appcontainer_workspace_acl(
    workspace: &Path,
    app_sid: windows_sys::Win32::Security::PSID,
) -> io::Result<()> {
    use std::ptr;
    use windows_sys::Win32::{
        Foundation::{HLOCAL, LocalFree},
        Security::DACL_SECURITY_INFORMATION,
        Security::Authorization::{
            GetNamedSecurityInfoW, SetEntriesInAclW, SetNamedSecurityInfoW,
            EXPLICIT_ACCESS_W, TRUSTEE_W, GRANT_ACCESS, NO_MULTIPLE_TRUSTEE,
            TRUSTEE_IS_SID, TRUSTEE_IS_USER,
        },
    };

    // AppContainer access is the intersection of the normal user DACL and the
    // package-SID DACL. The profile AC directory is private to the package,
    // but nested workspace directories created by the medium-integrity host
    // must carry an inheritable package-SID ACE explicitly.
    const FILE_ALL_ACCESS_MASK: u32 = 0x001F_01FF;
    const OBJECT_AND_CONTAINER_INHERIT: u32 = 0x0000_0003;

    let path = wide(workspace.as_os_str());
    let mut old_acl = ptr::null_mut();
    let mut descriptor = ptr::null_mut();
    let status = GetNamedSecurityInfoW(
        path.as_ptr() as *mut u16,
        1, // SE_FILE_OBJECT
        DACL_SECURITY_INFORMATION,
        ptr::null_mut(),
        ptr::null_mut(),
        &mut old_acl,
        ptr::null_mut(),
        &mut descriptor,
    );
    if status != 0 {
        return Err(io::Error::from_raw_os_error(status as i32));
    }

    let trustee = TRUSTEE_W {
        pMultipleTrustee: ptr::null_mut(),
        MultipleTrusteeOperation: NO_MULTIPLE_TRUSTEE,
        TrusteeForm: TRUSTEE_IS_SID,
        // Microsoft documents package SIDs as SID/user trustees in ACL entries.
        TrusteeType: TRUSTEE_IS_USER,
        ptstrName: app_sid as *mut u16,
    };
    let entry = EXPLICIT_ACCESS_W {
        grfAccessPermissions: FILE_ALL_ACCESS_MASK,
        grfAccessMode: GRANT_ACCESS,
        grfInheritance: OBJECT_AND_CONTAINER_INHERIT,
        Trustee: trustee,
    };
    let mut new_acl = ptr::null_mut();
    let acl_status = SetEntriesInAclW(1, &entry, old_acl, &mut new_acl);
    if acl_status != 0 {
        if !descriptor.is_null() {
            LocalFree(descriptor as HLOCAL);
        }
        return Err(io::Error::from_raw_os_error(acl_status as i32));
    }

    let set_status = SetNamedSecurityInfoW(
        path.as_ptr() as *mut u16,
        1, // SE_FILE_OBJECT
        DACL_SECURITY_INFORMATION,
        ptr::null_mut(),
        ptr::null_mut(),
        new_acl,
        ptr::null_mut(),
    );
    if !new_acl.is_null() {
        LocalFree(new_acl as HLOCAL);
    }
    if !descriptor.is_null() {
        LocalFree(descriptor as HLOCAL);
    }
    if set_status != 0 {
        return Err(io::Error::from_raw_os_error(set_status as i32));
    }
    Ok(())
}

#[cfg(windows)]
#[derive(Default)]
struct WorkspaceCopyBudget {
    entries: usize,
    files: usize,
    bytes: u64,
}

#[cfg(windows)]
fn check_copy_entry(path: &Path, metadata: &fs::Metadata) -> io::Result<()> {
    use std::os::windows::fs::MetadataExt;
    const FILE_ATTRIBUTE_REPARSE_POINT: u32 = 0x0000_0400;

    if metadata.file_type().is_symlink()
        || metadata.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT != 0
    {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("AppContainer workspace sync refuses reparse points: {}", path.display()),
        ));
    }
    if !metadata.is_dir() && !metadata.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            format!("AppContainer workspace sync refuses special files: {}", path.display()),
        ));
    }
    Ok(())
}

#[cfg(windows)]
fn copy_workspace_tree(
    source: &Path,
    destination: &Path,
    skip_private_dirs: bool,
    budget: &mut WorkspaceCopyBudget,
) -> io::Result<()> {
    fs::create_dir_all(destination)?;
    copy_workspace_tree_contents(source, destination, skip_private_dirs, budget, 0)
}

#[cfg(windows)]
fn copy_workspace_tree_contents(
    source: &Path,
    destination: &Path,
    skip_private_dirs: bool,
    budget: &mut WorkspaceCopyBudget,
    depth: usize,
) -> io::Result<()> {
    const MAX_ENTRIES: usize = 75_000;
    const MAX_DEPTH: usize = 64;
    const MAX_FILES: usize = 50_000;
    const MAX_BYTES: u64 = 1024 * 1024 * 1024;

    for entry in fs::read_dir(source)? {
        let entry = entry?;
        let name = entry.file_name();
        if skip_private_dirs && (name == ".unfold-home" || name == ".unfold-tmp") {
            continue;
        }
        let source_path = entry.path();
        let destination_path = destination.join(&name);
        let metadata = fs::symlink_metadata(&source_path)?;
        check_copy_entry(&source_path, &metadata)?;

        budget.entries = budget.entries.checked_add(1).ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidInput, "workspace entry count overflow")
        })?;
        if budget.entries > MAX_ENTRIES {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "AppContainer workspace transfer exceeds the 75,000-entry limit",
            ));
        }

        if metadata.is_dir() {
            if depth >= MAX_DEPTH {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "AppContainer workspace transfer exceeds the 64-directory nesting limit",
                ));
            }
            fs::create_dir(&destination_path)?;
            copy_workspace_tree_contents(
                &source_path,
                &destination_path,
                skip_private_dirs,
                budget,
                depth + 1,
            )?;
        } else {
            budget.files = budget.files.checked_add(1).ok_or_else(|| {
                io::Error::new(io::ErrorKind::InvalidInput, "workspace file count overflow")
            })?;
            budget.bytes = budget.bytes.checked_add(metadata.len()).ok_or_else(|| {
                io::Error::new(io::ErrorKind::InvalidInput, "workspace size overflow")
            })?;
            if budget.files > MAX_FILES || budget.bytes > MAX_BYTES {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    "AppContainer workspace transfer exceeds the 50,000-file / 1 GiB limit",
                ));
            }
            fs::copy(&source_path, &destination_path)?;
        }
    }
    Ok(())
}

#[cfg(windows)]
fn clear_workspace_tree(path: &Path) -> io::Result<()> {
    for entry in fs::read_dir(path)? {
        let entry = entry?;
        let name = entry.file_name();
        // These directories are private to the local desktop/workspace
        // runtime, not project output. Keep them outside the AppContainer
        // replacement transaction and do not inspect or follow their contents.
        if name == ".unfold-home" || name == ".unfold-tmp" {
            continue;
        }
        let child = entry.path();
        let metadata = fs::symlink_metadata(&child)?;
        check_copy_entry(&child, &metadata)?;
        if metadata.is_dir() {
            clear_workspace_tree(&child)?;
            fs::remove_dir(&child)?;
        } else {
            fs::remove_file(&child)?;
        }
    }
    Ok(())
}

#[cfg(windows)]
fn sync_appcontainer_workspace_back(
    source: &Path,
    destination: &Path,
) -> io::Result<()> {
    let metadata = fs::symlink_metadata(destination)?;
    check_copy_entry(destination, &metadata)?;
    if !metadata.is_dir() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "original AppContainer workspace stopped being a directory",
        ));
    }
    let parent = destination.parent().ok_or_else(|| {
        io::Error::new(io::ErrorKind::InvalidInput, "workspace has no parent directory")
    })?;
    let sequence = RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let staging = parent.join(format!(".unfold-copyback-stage-{}-{sequence}", std::process::id()));
    let backup = parent.join(format!(".unfold-copyback-backup-{}-{sequence}", std::process::id()));

    // Fully validate and stage both the sandbox output and the original tree
    // before modifying the original workspace. This rejects reparse points
    // and enforces the copy budget before any user files are removed.
    fs::create_dir(&staging)?;
    let output_stage = copy_workspace_tree(
        source,
        &staging,
        true,
        &mut WorkspaceCopyBudget::default(),
    );
    if let Err(error) = output_stage {
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }

    if let Err(error) = fs::create_dir(&backup) {
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }
    let backup_result = copy_workspace_tree(
        destination,
        &backup,
        true,
        &mut WorkspaceCopyBudget::default(),
    );
    if let Err(error) = backup_result {
        let _ = fs::remove_dir_all(&staging);
        let _ = fs::remove_dir_all(&backup);
        return Err(error);
    }

    let apply_result = clear_workspace_tree(destination)
        .and_then(|()| copy_workspace_tree(
            &staging,
            destination,
            true,
            &mut WorkspaceCopyBudget::default(),
        ));
    if let Err(apply_error) = apply_result {
        let rollback_result = clear_workspace_tree(destination)
            .and_then(|()| copy_workspace_tree(
                &backup,
                destination,
                true,
                &mut WorkspaceCopyBudget::default(),
            ));
        let _ = fs::remove_dir_all(&staging);
        let _ = fs::remove_dir_all(&backup);
        return match rollback_result {
            Ok(()) => Err(io::Error::new(
                apply_error.kind(),
                format!("AppContainer workspace copy-back failed; original files were restored: {apply_error}"),
            )),
            Err(rollback_error) => Err(io::Error::other(format!(
                "AppContainer workspace copy-back failed: {apply_error}; restoring the original workspace also failed: {rollback_error}"
            ))),
        };
    }

    fs::remove_dir_all(&staging)?;
    fs::remove_dir_all(&backup)?;
    Ok(())
}

#[cfg(windows)]
fn run_windows(
    request: SandboxExecRequest,
    output_mode: OutputMode,
    cancellation: Arc<AtomicBool>,
) -> io::Result<SandboxExecResult> {
    use std::ptr;
    use windows_sys::Win32::{
        Foundation::{CloseHandle, HANDLE, HANDLE_FLAG_INHERIT, SetHandleInformation, WAIT_OBJECT_0, WAIT_TIMEOUT},
        Security::{FreeSid, SECURITY_ATTRIBUTES, SECURITY_CAPABILITIES},
        Security::Isolation::CreateAppContainerProfile,
        System::{
            Console::{GetStdHandle, STD_ERROR_HANDLE, STD_INPUT_HANDLE, STD_OUTPUT_HANDLE},
            JobObjects::{
                CreateJobObjectW, AssignProcessToJobObject, SetInformationJobObject,
                TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
                JobObjectExtendedLimitInformation, JOB_OBJECT_LIMIT_ACTIVE_PROCESS,
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, JOB_OBJECT_LIMIT_PROCESS_MEMORY,
                JOB_OBJECT_LIMIT_JOB_TIME,
            },
            Threading::{
                CreateProcessW, DeleteProcThreadAttributeList, GetExitCodeProcess,
                InitializeProcThreadAttributeList, ResumeThread, TerminateProcess,
                UpdateProcThreadAttribute, WaitForSingleObject,
                CREATE_SUSPENDED, CREATE_UNICODE_ENVIRONMENT, EXTENDED_STARTUPINFO_PRESENT,
                PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES, PROCESS_INFORMATION,
                STARTF_USESTDHANDLES, STARTUPINFOEXW,
            },
            Pipes::CreatePipe,
        },
    };
    let started = Instant::now();
    let workspace = fs::canonicalize(&request.workspace)?;
    let workspace_meta = fs::symlink_metadata(&workspace)?;
    if workspace_meta.file_type().is_symlink() || !workspace_meta.is_dir() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "AppContainer workspace must be a real directory",
        ));
    }

    let sequence = RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let profile_name = wide(&format!("UNFOLD.Core.{}.{}", std::process::id(), sequence));
    let display_name = wide("UNFOLD isolated execution");
    let description = wide("Temporary network-restricted UNFOLD build and terminal process");
    let mut app_sid = ptr::null_mut();
    let profile_status = unsafe {
        CreateAppContainerProfile(
            profile_name.as_ptr(),
            display_name.as_ptr(),
            description.as_ptr(),
            ptr::null(),
            0,
            &mut app_sid,
        )
    };
    if profile_status < 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("AppContainer profile creation failed: HRESULT 0x{:08X}", profile_status as u32),
        ));
    }

    // AppContainer processes are granted access to their own profile's AC
    // directory by Windows. Run the command there instead of editing ACLs on
    // the contributor's host TEMP ancestry, then copy only ordinary files back
    // after the child and its Job Object have terminated.
    let profile_root = match unsafe { appcontainer_local_data_folder(app_sid) } {
        Ok(path) => path,
        Err(error) => {
            unsafe {
                windows_sys::Win32::Security::Isolation::DeleteAppContainerProfile(profile_name.as_ptr());
                if !app_sid.is_null() { FreeSid(app_sid); }
            }
            return Err(error);
        }
    };
    // Configure the profile's AC root as Chromium's AppContainer launcher does:
    // a package-SID inheritable Full Control ACE, Low Integrity with object and
    // container inheritance, and the profile-owned Temp directory. Granting
    // permissions only on a nested workspace is insufficient when the root
    // itself was created by the medium-integrity host with its default DACL.
    let profile_setup = (|| -> io::Result<AppContainerIntegrityGuard> {
        unsafe { grant_appcontainer_workspace_acl(&profile_root, app_sid)?; }
        let guard = unsafe { apply_appcontainer_low_integrity(&profile_root)? };
        fs::create_dir_all(profile_root.join("Temp"))?;
        Ok(guard)
    })();
    let mut profile_integrity_guard = match profile_setup {
        Ok(guard) => guard,
        Err(error) => {
            unsafe {
                windows_sys::Win32::Security::Isolation::DeleteAppContainerProfile(profile_name.as_ptr());
                if !app_sid.is_null() { FreeSid(app_sid); }
            }
            return Err(io::Error::new(
                error.kind(),
                format!("prepare AppContainer profile AC directory: {error}"),
            ));
        }
    };
    // Put each disposable session directly below the now package-owned AC root.
    // The session and workspace receive their own scoped ACEs as well.
    let session_root = profile_root.join(format!(
        "unfold-session-{}-{}",
        std::process::id(),
        sequence
    ));
    let execution_workspace = session_root.join("workspace");
    let setup_result = (|| -> io::Result<()> {
        fs::create_dir(&session_root)?;
        unsafe { grant_appcontainer_workspace_acl(&session_root, app_sid)?; }
        // Apply the Low-integrity label before materializing project files.
        // Newly copied files/directories inherit it and remain writable to the
        // AppContainer process without weakening the host workspace ACLs.
        fs::create_dir(&execution_workspace)?;
        // The workspace itself also receives a package-SID ACE. Its files,
        // generated outputs, private HOME and TEMP inherit this permission.
        unsafe { grant_appcontainer_workspace_acl(&execution_workspace, app_sid)?; }
        Ok(())
    })();

    let execution = match setup_result {
        Err(error) => Err(io::Error::new(
            error.kind(),
            format!("prepare AppContainer profile workspace: {error}"),
        )),
        Ok(()) => match unsafe { apply_appcontainer_low_integrity(&execution_workspace) } {
            Err(error) => Err(error),
            Ok(mut integrity_guard) => {
                // The workspace label is applied before project materialization,
                // so copied source files, generated files, HOME and TEMP all
                // inherit Low integrity. If staging fails, never sync a partial
                // tree back over the contributor's original workspace.
                let mut copyback_allowed = false;
                let run_result = (|| -> io::Result<SandboxExecResult> {
                    copy_workspace_tree(
                        &workspace,
                        &execution_workspace,
                        true,
                        &mut WorkspaceCopyBudget::default(),
                    )?;
                    let private_home = execution_workspace.join(".unfold-home");
                    create_private_directory(&private_home)?;
                    fs::create_dir_all(private_home.join("AppData").join("Roaming"))?;
                    fs::create_dir_all(private_home.join("AppData").join("Local"))?;
                    create_private_directory(&execution_workspace.join(".unfold-tmp"))?;
                    copyback_allowed = true;

                    let mut staged_request = request.clone();
                    staged_request.workspace = execution_workspace.clone();
                    unsafe {
                        windows_create_process(
                            &staged_request,
                            &execution_workspace,
                            app_sid,
                            started,
                            output_mode,
                            &cancellation,
                        )
                    }
                })();
                let restore_result = integrity_guard.restore();
                let sync_result = if copyback_allowed {
                    sync_appcontainer_workspace_back(&execution_workspace, &workspace)
                } else {
                    Ok(())
                };
                match (run_result, restore_result, sync_result) {
                    (Ok(result), Ok(()), Ok(())) => Ok(result),
                    (Err(run_error), Ok(()), Ok(())) => Err(run_error),
                    (Ok(_), Err(restore_error), _) => Err(io::Error::new(
                        restore_error.kind(),
                        format!("sandbox finished but workspace integrity-label restoration failed: {restore_error}"),
                    )),
                    (Ok(_), Ok(()), Err(sync_error)) => Err(io::Error::new(
                        sync_error.kind(),
                        format!("sandbox finished but AppContainer workspace changes could not be copied back: {sync_error}"),
                    )),
                    (Err(run_error), Err(restore_error), _) => Err(io::Error::new(
                        run_error.kind(),
                        format!("sandbox execution failed: {run_error}; workspace integrity-label restoration also failed: {restore_error}"),
                    )),
                    (Err(run_error), Ok(()), Err(sync_error)) => Err(io::Error::new(
                        run_error.kind(),
                        format!("sandbox execution failed: {run_error}; workspace copy-back also failed: {sync_error}"),
                    )),
                }
            }
        },
    };
    let profile_restore = profile_integrity_guard.restore();
    let execution = match (execution, profile_restore) {
        (Ok(result), Ok(())) => Ok(result),
        (Err(run_error), Ok(())) => Err(run_error),
        (Ok(_), Err(restore_error)) => Err(io::Error::new(
            restore_error.kind(),
            format!("sandbox finished but AppContainer profile integrity-label restoration failed: {restore_error}"),
        )),
        (Err(run_error), Err(restore_error)) => Err(io::Error::new(
            run_error.kind(),
            format!("sandbox execution failed: {run_error}; AppContainer profile integrity-label restoration also failed: {restore_error}"),
        )),
    };

    let cleanup_result = if session_root.exists() {
        fs::remove_dir_all(&session_root)
    } else {
        Ok(())
    };
    let deletion = unsafe {
        windows_sys::Win32::Security::Isolation::DeleteAppContainerProfile(profile_name.as_ptr())
    };
    let profile_data_cleanup = if profile_root.exists() {
        fs::remove_dir_all(&profile_root)
    } else {
        Ok(())
    };
    unsafe { if !app_sid.is_null() { FreeSid(app_sid); } }

    if let Err(error) = cleanup_result {
        return Err(io::Error::new(
            error.kind(),
            format!("AppContainer profile workspace cleanup failed: {error}"),
        ));
    }
    if deletion < 0 {
        return Err(io::Error::other(format!(
            "AppContainer profile cleanup failed: HRESULT 0x{:08X}",
            deletion as u32
        )));
    }
    if let Err(error) = profile_data_cleanup {
        return Err(io::Error::new(
            error.kind(),
            format!("AppContainer profile data cleanup failed: {error}"),
        ));
    }
    execution
}

#[cfg(windows)]
fn windows_process_path(path: &Path) -> PathBuf {
    use std::os::windows::ffi::{OsStrExt, OsStringExt};
    const EXTENDED_UNC_PREFIX: &[u16] = &[92, 92, 63, 92, 85, 78, 67, 92];
    const EXTENDED_PREFIX: &[u16] = &[92, 92, 63, 92];
    let encoded = path.as_os_str().encode_wide().collect::<Vec<_>>();
    if encoded.starts_with(EXTENDED_UNC_PREFIX) {
        let mut normalized = vec![92, 92];
        normalized.extend_from_slice(&encoded[EXTENDED_UNC_PREFIX.len()..]);
        return PathBuf::from(std::ffi::OsString::from_wide(&normalized));
    }
    if encoded.starts_with(EXTENDED_PREFIX) {
        let remainder = &encoded[EXTENDED_PREFIX.len()..];
        if remainder.len() >= 3 && remainder[1] == 58 {
            return PathBuf::from(std::ffi::OsString::from_wide(remainder));
        }
    }
    path.to_path_buf()
}
#[cfg(windows)]
fn create_private_directory(path: &Path) -> io::Result<()> {
    match fs::symlink_metadata(path) {
        Ok(metadata) if metadata.file_type().is_symlink() || !metadata.is_dir() => {
            Err(io::Error::new(io::ErrorKind::PermissionDenied, "sandbox private directory must not be a symlink or non-directory"))
        }
        Ok(_) => Ok(()),
        Err(error) if error.kind() == io::ErrorKind::NotFound => fs::create_dir(path),
        Err(error) => Err(error),
    }
}

#[cfg(windows)]
struct AppContainerIntegrityGuard {
    path: Vec<u16>,
    original_descriptor: *mut std::ffi::c_void,
    original_sacl: *mut windows_sys::Win32::Security::ACL,
}

#[cfg(windows)]
impl AppContainerIntegrityGuard {
    fn restore(&mut self) -> io::Result<()> {
        use windows_sys::Win32::{
            Foundation::{HLOCAL, LocalFree},
            Security::Authorization::SetNamedSecurityInfoW,
            Security::LABEL_SECURITY_INFORMATION,
        };
        if self.original_descriptor.is_null() {
            return Ok(());
        }
        let status = unsafe {
            SetNamedSecurityInfoW(
                self.path.as_mut_ptr(),
                1,
                LABEL_SECURITY_INFORMATION,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                self.original_sacl,
            )
        };
        if status != 0 {
            return Err(io::Error::from_raw_os_error(status as i32));
        }
        unsafe { LocalFree(self.original_descriptor as HLOCAL); }
        self.original_descriptor = std::ptr::null_mut();
        self.original_sacl = std::ptr::null_mut();
        Ok(())
    }
}

#[cfg(windows)]
impl Drop for AppContainerIntegrityGuard {
    fn drop(&mut self) {
        let _ = self.restore();
    }
}

#[cfg(windows)]
unsafe fn apply_appcontainer_low_integrity(path: &Path) -> io::Result<AppContainerIntegrityGuard> {
    use std::ptr;
    use windows_sys::Win32::{
        Foundation::{HLOCAL, LocalFree},
        Security::{
            GetSecurityDescriptorSacl, LABEL_SECURITY_INFORMATION,
            PSECURITY_DESCRIPTOR,
        },
        Security::Authorization::{
            ConvertStringSecurityDescriptorToSecurityDescriptorW,
            GetNamedSecurityInfoW, SetNamedSecurityInfoW,
        },
    };

    let mut path_w = wide(path.as_os_str());
    let mut original_sacl = ptr::null_mut();
    let mut original_descriptor: PSECURITY_DESCRIPTOR = ptr::null_mut();
    let status = GetNamedSecurityInfoW(
        path_w.as_mut_ptr(),
        1,
        LABEL_SECURITY_INFORMATION,
        ptr::null_mut(),
        ptr::null_mut(),
        ptr::null_mut(),
        &mut original_sacl,
        &mut original_descriptor,
    );
    if status != 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("read prior workspace mandatory-integrity label: {}", io::Error::from_raw_os_error(status as i32)),
        ));
    }

    let sddl = wide(std::ffi::OsStr::new("S:(ML;OICI;NW;;;LW)"));
    let mut low_descriptor: PSECURITY_DESCRIPTOR = ptr::null_mut();
    if ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl.as_ptr(),
        1,
        &mut low_descriptor,
        ptr::null_mut(),
    ) == 0 {
        if !original_descriptor.is_null() { LocalFree(original_descriptor as HLOCAL); }
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            format!("construct Low-integrity workspace label: {}", io::Error::last_os_error()),
        ));
    }

    let mut label_present = 0;
    let mut low_sacl = ptr::null_mut();
    let mut label_defaulted = 0;
    if GetSecurityDescriptorSacl(low_descriptor, &mut label_present, &mut low_sacl, &mut label_defaulted) == 0 || label_present == 0 {
        LocalFree(low_descriptor as HLOCAL);
        if !original_descriptor.is_null() { LocalFree(original_descriptor as HLOCAL); }
        return Err(io::Error::new(io::ErrorKind::InvalidData, "constructed Low-integrity security descriptor has no SACL"));
    }

    let set_status = SetNamedSecurityInfoW(
        path_w.as_mut_ptr(),
        1,
        LABEL_SECURITY_INFORMATION,
        ptr::null_mut(),
        ptr::null_mut(),
        ptr::null_mut(),
        low_sacl,
    );
    LocalFree(low_descriptor as HLOCAL);
    if set_status != 0 {
        if !original_descriptor.is_null() { LocalFree(original_descriptor as HLOCAL); }
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("apply temporary Low-integrity workspace label: {}", io::Error::from_raw_os_error(set_status as i32)),
        ));
    }

    Ok(AppContainerIntegrityGuard {
        path: path_w,
        original_descriptor,
        original_sacl,
    })
}

#[cfg(windows)]
#[derive(Default)]
struct WindowsHandleGuard {
    handles: Vec<windows_sys::Win32::Foundation::HANDLE>,
}

#[cfg(windows)]
impl WindowsHandleGuard {
    fn push(&mut self, handle: windows_sys::Win32::Foundation::HANDLE) {
        if !handle.is_null() {
            self.handles.push(handle);
        }
    }

    fn close_now(&mut self, handle: windows_sys::Win32::Foundation::HANDLE) {
        if let Some(index) = self.handles.iter().position(|candidate| *candidate == handle) {
            let owned = self.handles.swap_remove(index);
            unsafe { windows_sys::Win32::Foundation::CloseHandle(owned); }
        }
    }

    fn transfer(&mut self, handle: windows_sys::Win32::Foundation::HANDLE) -> bool {
        if let Some(index) = self.handles.iter().position(|candidate| *candidate == handle) {
            self.handles.swap_remove(index);
            true
        } else {
            false
        }
    }
}

#[cfg(windows)]
impl Drop for WindowsHandleGuard {
    fn drop(&mut self) {
        for handle in self.handles.drain(..) {
            unsafe { windows_sys::Win32::Foundation::CloseHandle(handle); }
        }
    }
}

#[cfg(windows)]
unsafe fn duplicate_inheritable_windows_handle(
    source: windows_sys::Win32::Foundation::HANDLE,
) -> io::Result<windows_sys::Win32::Foundation::HANDLE> {
    #[link(name = "Kernel32")]
    unsafe extern "system" {
        fn DuplicateHandle(
            source_process: windows_sys::Win32::Foundation::HANDLE,
            source_handle: windows_sys::Win32::Foundation::HANDLE,
            target_process: windows_sys::Win32::Foundation::HANDLE,
            target_handle: *mut windows_sys::Win32::Foundation::HANDLE,
            desired_access: u32,
            inherit_handle: i32,
            options: u32,
        ) -> i32;
    }
    const DUPLICATE_SAME_ACCESS: u32 = 0x0000_0002;

    if source.is_null() || source as usize == usize::MAX {
        return Err(io::Error::new(
            io::ErrorKind::NotConnected,
            "a required standard handle is not available for the sandbox child",
        ));
    }
    let process = windows_sys::Win32::System::Threading::GetCurrentProcess();
    let mut duplicate = std::ptr::null_mut();
    if DuplicateHandle(process, source, process, &mut duplicate, 0, 1, DUPLICATE_SAME_ACCESS) == 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("duplicate an allowlisted standard handle: {}", io::Error::last_os_error()),
        ));
    }
    Ok(duplicate)
}

#[cfg(windows)]
unsafe fn verify_appcontainer_process_token(
    process: windows_sys::Win32::Foundation::HANDLE,
    expected_package_sid: windows_sys::Win32::Security::PSID,
) -> io::Result<()> {
    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::Security::PSID;

    #[link(name = "Advapi32")]
    unsafe extern "system" {
        fn OpenProcessToken(process: HANDLE, desired_access: u32, token: *mut HANDLE) -> i32;
        fn GetTokenInformation(
            token: HANDLE,
            information_class: u32,
            information: *mut std::ffi::c_void,
            information_length: u32,
            return_length: *mut u32,
        ) -> i32;
        fn EqualSid(first: PSID, second: PSID) -> i32;
    }

    const TOKEN_QUERY: u32 = 0x0008;
    const TOKEN_IS_APPCONTAINER: u32 = 29;
    const TOKEN_APPCONTAINER_SID: u32 = 31;

    let mut token: HANDLE = std::ptr::null_mut();
    if OpenProcessToken(process, TOKEN_QUERY, &mut token) == 0 {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("open suspended child token: {}", io::Error::last_os_error()),
        ));
    }

    let result = (|| -> io::Result<()> {
        let mut is_appcontainer = 0u32;
        let mut returned = 0u32;
        if GetTokenInformation(
            token,
            TOKEN_IS_APPCONTAINER,
            &mut is_appcontainer as *mut u32 as *mut _,
            std::mem::size_of::<u32>() as u32,
            &mut returned,
        ) == 0
        {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("read TokenIsAppContainer: {}", io::Error::last_os_error()),
            ));
        }
        if is_appcontainer == 0 {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "CreateProcessW did not create an AppContainer token",
            ));
        }

        let mut required = 0u32;
        let _ = GetTokenInformation(
            token,
            TOKEN_APPCONTAINER_SID,
            std::ptr::null_mut(),
            0,
            &mut required,
        );
        if required < std::mem::size_of::<PSID>() as u32 || required > 64 * 1024 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                format!("TokenAppContainerSid returned an invalid buffer size: {required}"),
            ));
        }
        let words = (required as usize + std::mem::size_of::<usize>() - 1)
            / std::mem::size_of::<usize>();
        let mut storage = vec![0usize; words];
        if GetTokenInformation(
            token,
            TOKEN_APPCONTAINER_SID,
            storage.as_mut_ptr() as *mut std::ffi::c_void,
            required,
            &mut returned,
        ) == 0
        {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("read TokenAppContainerSid: {}", io::Error::last_os_error()),
            ));
        }
        let actual_package_sid = *(storage.as_ptr() as *const PSID);
        if actual_package_sid.is_null() || EqualSid(actual_package_sid, expected_package_sid) == 0 {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                "suspended child AppContainer package SID does not match the created profile",
            ));
        }
        Ok(())
    })();

    CloseHandle(token);
    result
}

#[cfg(windows)]
unsafe fn windows_create_process(
    request: &SandboxExecRequest,
    workspace: &Path,
    app_sid: windows_sys::Win32::Security::PSID,
    started: Instant,
    output_mode: OutputMode,
    cancellation: &AtomicBool,
) -> io::Result<SandboxExecResult> {
    use std::{os::windows::io::FromRawHandle, ptr};
    use windows_sys::Win32::{
        Foundation::{CloseHandle, HANDLE, HANDLE_FLAG_INHERIT, SetHandleInformation, WAIT_OBJECT_0, WAIT_TIMEOUT},
        Security::{SECURITY_ATTRIBUTES, SECURITY_CAPABILITIES},
        System::JobObjects::{
            CreateJobObjectW, AssignProcessToJobObject, SetInformationJobObject,
            TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
            JOB_OBJECT_LIMIT_ACTIVE_PROCESS, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
            JOB_OBJECT_LIMIT_PROCESS_MEMORY, JOB_OBJECT_LIMIT_JOB_TIME,
            JobObjectExtendedLimitInformation,
        },
        System::Pipes::CreatePipe,
        System::Threading::{
            CreateProcessW, GetExitCodeProcess, InitializeProcThreadAttributeList,
            DeleteProcThreadAttributeList, ResumeThread, TerminateProcess,
            UpdateProcThreadAttribute, WaitForSingleObject, CREATE_SUSPENDED,
            CREATE_UNICODE_ENVIRONMENT, EXTENDED_STARTUPINFO_PRESENT,
            PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES, PROCESS_INFORMATION,
            STARTF_USESTDHANDLES, STARTUPINFOEXW,
        },
        System::Console::{GetStdHandle, STD_ERROR_HANDLE, STD_INPUT_HANDLE, STD_OUTPUT_HANDLE},
    };

    // The child inherits only its explicitly listed standard streams. This
    // prevents unrelated inheritable daemon handles from crossing the
    // AppContainer boundary.
    const PROC_THREAD_ATTRIBUTE_HANDLE_LIST_VALUE: usize = 0x0002_0002;
    let executable = fs::canonicalize(&request.executable)?;
    let executable_w = wide(executable.as_os_str());
    let process_workspace = windows_process_path(workspace);
    let workspace_w = wide(process_workspace.as_os_str());
    let mut command_w = wide(&quote_windows_command_line(&executable, &request.arguments));
    let mut environment = windows_environment(request)?;
    let mut capabilities = SECURITY_CAPABILITIES {
        AppContainerSid: app_sid,
        Capabilities: ptr::null_mut(),
        CapabilityCount: 0,
        Reserved: 0,
    };

    let mut attribute_bytes = 0usize;
    let attribute_count = 2u32;
    let _ = InitializeProcThreadAttributeList(
        ptr::null_mut(),
        attribute_count,
        0,
        &mut attribute_bytes,
    );
    if attribute_bytes == 0 {
        return Err(io::Error::last_os_error());
    }
    let mut attribute_storage = vec![
        0usize;
        (attribute_bytes + std::mem::size_of::<usize>() - 1)
            / std::mem::size_of::<usize>()
    ];
    let attribute_list = attribute_storage.as_mut_ptr() as *mut _;
    if InitializeProcThreadAttributeList(
        attribute_list,
        attribute_count,
        0,
        &mut attribute_bytes,
    ) == 0
    {
        return Err(io::Error::last_os_error());
    }
    if UpdateProcThreadAttribute(
        attribute_list,
        0,
        PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES as usize,
        &mut capabilities as *mut SECURITY_CAPABILITIES as *mut _,
        std::mem::size_of::<SECURITY_CAPABILITIES>(),
        ptr::null_mut(),
        ptr::null_mut(),
    ) == 0
    {
        DeleteProcThreadAttributeList(attribute_list);
        return Err(io::Error::last_os_error());
    }

    let mut owned_handles = WindowsHandleGuard::default();
    let mut inherited_handles: Vec<HANDLE> = Vec::with_capacity(3);
    let mut read_pipe: HANDLE = ptr::null_mut();
    let mut write_pipe: HANDLE = ptr::null_mut();
    let mut input_read_pipe: HANDLE = ptr::null_mut();
    let mut input_write_pipe: HANDLE = ptr::null_mut();
    let mut startup: STARTUPINFOEXW = std::mem::zeroed();
    startup.StartupInfo.cb = std::mem::size_of::<STARTUPINFOEXW>() as u32;
    startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES;
    let capture_pipe = matches!(output_mode, OutputMode::Capture);

    if capture_pipe {
        let mut security = SECURITY_ATTRIBUTES {
            nLength: std::mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
            lpSecurityDescriptor: ptr::null_mut(),
            bInheritHandle: 1,
        };
        if CreatePipe(&mut read_pipe, &mut write_pipe, &mut security, 0) == 0 {
            DeleteProcThreadAttributeList(attribute_list);
            return Err(io::Error::last_os_error());
        }
        owned_handles.push(read_pipe);
        owned_handles.push(write_pipe);
        if SetHandleInformation(read_pipe, HANDLE_FLAG_INHERIT, 0) == 0 {
            DeleteProcThreadAttributeList(attribute_list);
            return Err(io::Error::last_os_error());
        }
        if CreatePipe(
            &mut input_read_pipe,
            &mut input_write_pipe,
            &mut security,
            0,
        ) == 0
        {
            DeleteProcThreadAttributeList(attribute_list);
            return Err(io::Error::last_os_error());
        }
        owned_handles.push(input_read_pipe);
        owned_handles.push(input_write_pipe);
        if SetHandleInformation(input_write_pipe, HANDLE_FLAG_INHERIT, 0) == 0 {
            DeleteProcThreadAttributeList(attribute_list);
            return Err(io::Error::last_os_error());
        }
        startup.StartupInfo.hStdInput = input_read_pipe;
        startup.StartupInfo.hStdOutput = write_pipe;
        startup.StartupInfo.hStdError = write_pipe;
        inherited_handles.extend([input_read_pipe, write_pipe]);
    } else {
        let source_handles = [
            GetStdHandle(STD_INPUT_HANDLE),
            GetStdHandle(STD_OUTPUT_HANDLE),
            GetStdHandle(STD_ERROR_HANDLE),
        ];
        let mut duplicates = Vec::with_capacity(source_handles.len());
        for source in source_handles {
            match duplicate_inheritable_windows_handle(source) {
                Ok(handle) => {
                    owned_handles.push(handle);
                    duplicates.push(handle);
                }
                Err(error) => {
                    DeleteProcThreadAttributeList(attribute_list);
                    return Err(error);
                }
            }
        }
        startup.StartupInfo.hStdInput = duplicates[0];
        startup.StartupInfo.hStdOutput = duplicates[1];
        startup.StartupInfo.hStdError = duplicates[2];
        inherited_handles.extend(duplicates);
    }

    if UpdateProcThreadAttribute(
        attribute_list,
        0,
        PROC_THREAD_ATTRIBUTE_HANDLE_LIST_VALUE,
        inherited_handles.as_mut_ptr() as *mut _,
        inherited_handles.len() * std::mem::size_of::<HANDLE>(),
        ptr::null_mut(),
        ptr::null_mut(),
    ) == 0
    {
        DeleteProcThreadAttributeList(attribute_list);
        return Err(io::Error::last_os_error());
    }

    startup.lpAttributeList = attribute_list;
    let mut process_info: PROCESS_INFORMATION = std::mem::zeroed();
    let creation = CreateProcessW(
        executable_w.as_ptr(),
        command_w.as_mut_ptr(),
        ptr::null(),
        ptr::null(),
        1,
        CREATE_SUSPENDED | CREATE_UNICODE_ENVIRONMENT | EXTENDED_STARTUPINFO_PRESENT,
        environment.as_mut_ptr() as *mut _,
        workspace_w.as_ptr(),
        &mut startup.StartupInfo,
        &mut process_info,
    );
    DeleteProcThreadAttributeList(attribute_list);
    for handle in inherited_handles.iter().copied() {
        owned_handles.close_now(handle);
    }
    if capture_pipe {
        owned_handles.close_now(input_write_pipe);
    }
    if creation == 0 {
        return Err(io::Error::last_os_error());
    }
    // Validate the actual child token while it is still suspended. A process
    // that merely has a Low Integrity label is not enough: require the exact
    // AppContainer package SID before any project command is allowed to run.
    if let Err(error) = verify_appcontainer_process_token(process_info.hProcess, app_sid) {
        TerminateProcess(process_info.hProcess, 125);
        CloseHandle(process_info.hThread);
        CloseHandle(process_info.hProcess);
        return Err(io::Error::new(
            error.kind(),
            format!("verify isolated AppContainer child token: {error}"),
        ));
    }

    let job_name = wide(&format!(
        "UNFOLD.Core.Job.{}.{}",
        std::process::id(),
        RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed)
    ));
    let job = CreateJobObjectW(ptr::null(), job_name.as_ptr());
    if job.is_null() {
        TerminateProcess(process_info.hProcess, 125);
        CloseHandle(process_info.hThread);
        CloseHandle(process_info.hProcess);
        return Err(io::Error::last_os_error());
    }
    let mut job_limits: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = std::mem::zeroed();
    job_limits.BasicLimitInformation.LimitFlags =
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            | JOB_OBJECT_LIMIT_PROCESS_MEMORY
            | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            | JOB_OBJECT_LIMIT_JOB_TIME;
    job_limits.BasicLimitInformation.ActiveProcessLimit = request.limits.max_processes;
    job_limits.BasicLimitInformation.PerJobUserTimeLimit =
        (request.limits.cpu_seconds.saturating_mul(10_000_000)).min(i64::MAX as u64) as i64;
    job_limits.ProcessMemoryLimit = request.limits.memory_bytes as usize;
    if SetInformationJobObject(
        job,
        JobObjectExtendedLimitInformation,
        &job_limits as *const _ as *const _,
        std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
    ) == 0
        || AssignProcessToJobObject(job, process_info.hProcess) == 0
    {
        TerminateProcess(process_info.hProcess, 125);
        CloseHandle(job);
        CloseHandle(process_info.hThread);
        CloseHandle(process_info.hProcess);
        return Err(io::Error::last_os_error());
    }
    if ResumeThread(process_info.hThread) == u32::MAX {
        TerminateProcess(process_info.hProcess, 125);
        CloseHandle(job);
        CloseHandle(process_info.hThread);
        CloseHandle(process_info.hProcess);
        return Err(io::Error::last_os_error());
    }
    CloseHandle(process_info.hThread);

    let output_reader = if capture_pipe {
        let maximum_output_bytes = request.limits.max_output_bytes;
        if !owned_handles.transfer(read_pipe) {
            TerminateJobObject(job, 125);
            CloseHandle(process_info.hProcess);
            CloseHandle(job);
            return Err(io::Error::other("Windows sandbox output reader lost its owned pipe handle"));
        }
        let read_pipe_handle = read_pipe as usize;
        Some(std::thread::spawn(move || {
            let owned_handle = read_pipe_handle as *mut std::ffi::c_void;
            let mut file = unsafe { std::fs::File::from_raw_handle(owned_handle) };
            let mut bytes = Vec::new();
            let mut truncated = false;
            let mut buffer = [0u8; 16 * 1024];
            loop {
                match file.read(&mut buffer) {
                    Ok(0) => break,
                    Ok(count) => {
                        let remaining = maximum_output_bytes.saturating_sub(bytes.len());
                        let copied = count.min(remaining);
                        bytes.extend_from_slice(&buffer[..copied]);
                        if copied != count { truncated = true; }
                    }
                    Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                    Err(error) => return Err(error),
                }
            }
            Ok((bytes, truncated))
        }))
    } else {
        None
    };

    let deadline = Instant::now() + Duration::from_millis(request.limits.timeout_ms);
    let mut timed_out = false;
    let mut cancelled = false;
    loop {
        if cancellation.load(Ordering::Acquire) {
            cancelled = true;
            TerminateJobObject(job, 125);
            break;
        }
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            timed_out = true;
            TerminateJobObject(job, 124);
            break;
        }
        let wait_ms = remaining.as_millis().clamp(1, 100) as u32;
        let wait = WaitForSingleObject(process_info.hProcess, wait_ms);
        if wait == WAIT_OBJECT_0 {
            break;
        }
        if wait != WAIT_TIMEOUT {
            TerminateJobObject(job, 125);
            let _ = WaitForSingleObject(process_info.hProcess, 10_000);
            CloseHandle(process_info.hProcess);
            CloseHandle(job);
            return Err(io::Error::last_os_error());
        }
    }
    if timed_out || cancelled {
        let wait = WaitForSingleObject(process_info.hProcess, 10_000);
        if wait != WAIT_OBJECT_0 {
            TerminateJobObject(job, 125);
            let _ = WaitForSingleObject(process_info.hProcess, 5_000);
        }
    }
    let mut exit_code = 125u32;
    if GetExitCodeProcess(process_info.hProcess, &mut exit_code) == 0 {
        CloseHandle(process_info.hProcess);
        CloseHandle(job);
        return Err(io::Error::last_os_error());
    }
    CloseHandle(process_info.hProcess);
    CloseHandle(job);

    let (stdout, truncated) = match output_reader {
        Some(reader) => {
            let (bytes, truncated) = reader.join()
                .map_err(|_| io::Error::other("Windows sandbox output reader panicked"))??;
            (String::from_utf8_lossy(&bytes).into_owned(), truncated)
        }
        None => (String::new(), false),
    };
    Ok(SandboxExecResult {
        exit_code: Some(exit_code as i32),
        signal: None,
        timed_out,
        cancelled,
        duration_ms: started.elapsed().as_millis().min(u64::MAX as u128) as u64,
        stdout,
        stderr: String::new(),
        output_truncated: truncated,
    })
}


#[cfg(windows)]
fn wide(value: impl AsRef<std::ffi::OsStr>) -> Vec<u16> {
    use std::os::windows::ffi::OsStrExt;
    value.as_ref().encode_wide().chain(std::iter::once(0)).collect()
}

#[cfg(windows)]
fn quote_windows_command_line(executable: &Path, arguments: &[String]) -> String {
    fn quote(value: &str) -> String {
        if !value.is_empty() && !value.chars().any(|ch| ch.is_whitespace() || ch == '"') {
            return value.to_owned();
        }
        let mut output = String::from("\"");
        let mut slashes = 0usize;
        for character in value.chars() {
            if character == '\\' {
                slashes += 1;
            } else if character == '"' {
                output.push_str(&"\\".repeat(slashes * 2 + 1));
                output.push('"');
                slashes = 0;
            } else {
                output.push_str(&"\\".repeat(slashes));
                output.push(character);
                slashes = 0;
            }
        }
        output.push_str(&"\\".repeat(slashes * 2));
        output.push('"');
        output
    }
    let mut parts = vec![quote(&executable.to_string_lossy())];
    parts.extend(arguments.iter().map(|argument| quote(argument)));
    parts.join(" ")
}

#[cfg(windows)]
fn windows_environment(request: &SandboxExecRequest) -> io::Result<Vec<u16>> {
    let mut values = BTreeMap::<String, String>::new();
    for key in ["SYSTEMROOT", "WINDIR"] {
        if let Some(value) = std::env::var_os(key) {
            values.insert(key.to_owned(), value.to_string_lossy().into_owned());
        }
    }
    for (key, value) in &request.environment {
        values.insert(key.to_ascii_uppercase(), value.clone());
    }
    let workspace = request.workspace.to_string_lossy().into_owned();
    values.insert("PATH".to_owned(), r"C:\Windows\System32;C:\Windows".to_owned());
    values.insert("TEMP".to_owned(), format!("{workspace}\\.unfold-tmp"));
    values.insert("TMP".to_owned(), format!("{workspace}\\.unfold-tmp"));
    values.insert("HOME".to_owned(), format!("{workspace}\\.unfold-home"));
    values.insert("USERPROFILE".to_owned(), format!("{workspace}\\.unfold-home"));
    values.insert("APPDATA".to_owned(), format!("{workspace}\\.unfold-home\\AppData\\Roaming"));
    values.insert("LOCALAPPDATA".to_owned(), format!("{workspace}\\.unfold-home\\AppData\\Local"));
    values.insert("UNFOLD_WORKSPACE".to_owned(), workspace);
    let mut output = Vec::new();
    for (key, value) in values {
        output.extend(key.encode_utf16());
        output.push('=' as u16);
        output.extend(value.encode_utf16());
        output.push(0);
    }
    output.push(0);
    Ok(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(windows)]
    #[test]
    fn appcontainer_workspace_copy_rejects_excessive_directory_depth() {
        let root = std::env::temp_dir().join(format!(
            "unfold-appcontainer-depth-{}-{}",
            std::process::id(),
            RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed)
        ));
        let source = root.join("source");
        let destination = root.join("destination");
        fs::create_dir_all(&source).expect("create source workspace");
        let mut cursor = source.clone();
        for _ in 0..65 {
            cursor.push("d");
            fs::create_dir(&cursor).expect("create nested directory");
        }

        let result = copy_workspace_tree(
            &source,
            &destination,
            true,
            &mut WorkspaceCopyBudget::default(),
        );
        assert!(matches!(
            result,
            Err(ref error)
                if error.kind() == io::ErrorKind::InvalidInput
                    && error.to_string().contains("64-directory nesting limit")
        ));

        fs::remove_dir_all(root).expect("remove excessive-depth fixture");
    }

    #[cfg(windows)]
    #[test]
    fn appcontainer_workspace_copyback_mirrors_safe_files_and_omits_private_dirs() {
        let root = std::env::temp_dir().join(format!(
            "unfold-appcontainer-copyback-{}-{}",
            std::process::id(),
            RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed)
        ));
        let original = root.join("original");
        let staged = root.join("profile").join("workspace");
        fs::create_dir_all(original.join("nested")).expect("create original workspace");
        fs::create_dir_all(original.join(".unfold-home")).expect("create persistent local home");
        fs::create_dir_all(original.join(".unfold-tmp")).expect("create persistent local temp");
        fs::write(original.join("app.txt"), "before").expect("write initial file");
        fs::write(original.join("nested/remove.txt"), "remove me").expect("write removable file");
        fs::write(original.join(".unfold-home/keep.txt"), "local state").expect("write local home state");
        fs::write(original.join(".unfold-tmp/keep.txt"), "local temp").expect("write local temp state");

        copy_workspace_tree(
            &original,
            &staged,
            true,
            &mut WorkspaceCopyBudget::default(),
        )
        .expect("stage original workspace");
        assert_eq!(fs::read_to_string(staged.join("app.txt")).unwrap(), "before");

        fs::write(staged.join("app.txt"), "after").expect("update staged file");
        fs::remove_file(staged.join("nested/remove.txt")).expect("remove staged file");
        fs::write(staged.join("new.txt"), "created").expect("create staged file");
        fs::create_dir(staged.join(".unfold-home")).expect("create private home");
        fs::write(staged.join(".unfold-home/private.txt"), "private").expect("write private home");

        sync_appcontainer_workspace_back(&staged, &original)
            .expect("copy workspace output back safely");

        assert_eq!(fs::read_to_string(original.join("app.txt")).unwrap(), "after");
        assert_eq!(fs::read_to_string(original.join("new.txt")).unwrap(), "created");
        assert!(!original.join("nested/remove.txt").exists());
        assert_eq!(
            fs::read_to_string(original.join(".unfold-home/keep.txt")).unwrap(),
            "local state"
        );
        assert_eq!(
            fs::read_to_string(original.join(".unfold-tmp/keep.txt")).unwrap(),
            "local temp"
        );

        fs::remove_dir_all(root).expect("remove copy-back fixture");
    }

    #[cfg(windows)]
    #[test]
    fn windows_process_working_directory_removes_extended_drive_prefix() {
        use std::os::windows::ffi::OsStringExt;
        let extended = std::ffi::OsString::from_wide(&[92, 92, 63, 92, 67, 58, 92, 85, 115, 101, 114, 115]);
        assert_eq!(windows_process_path(Path::new(&extended)), PathBuf::from(r"C:\Users"));
    }

    #[cfg(windows)]
    #[test]
    fn windows_process_working_directory_converts_extended_unc_prefix() {
        use std::os::windows::ffi::OsStringExt;
        let extended = std::ffi::OsString::from_wide(&[92, 92, 63, 92, 85, 78, 67, 92, 98, 117, 105, 108, 100]);
        assert_eq!(windows_process_path(Path::new(&extended)), PathBuf::from(r"\\build"));
    }
    #[cfg(unix)]
    #[test]
    fn setsid_positive_session_id_is_success() {
        use std::os::unix::process::CommandExt;

        let mut command = std::process::Command::new("/bin/sh");
        unsafe {
            command.pre_exec(create_process_session);
        }
        let status = command.status().expect("child should enter a new session");
        assert!(status.success(), "session child exited with {status}");
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn descriptor_cleanup_preserves_rust_exec_error_reporting_pipe() {
        use std::os::unix::process::CommandExt;

        let mut pipe_fds = [-1; 2];
        assert_eq!(unsafe { libc::pipe(pipe_fds.as_mut_ptr()) }, 0);
        let keep_fd = pipe_fds[0];
        let mut command = std::process::Command::new(
            "/unfold-test-path-that-does-not-exist/sandbox-child",
        );
        unsafe {
            command.pre_exec(move || mark_inherited_fds_close_on_exec(keep_fd));
        }
        let error = command
            .spawn()
            .expect_err("an absent executable must return its real spawn error");
        assert_eq!(error.kind(), io::ErrorKind::NotFound);
        unsafe {
            libc::close(pipe_fds[0]);
            libc::close(pipe_fds[1]);
        }
    }

    #[test]
    fn request_validation_rejects_relative_executables_and_invalid_limits() {
        let mut request = SandboxExecRequest {
            request_id: None,
            runner_profile: None,
            workspace: std::env::current_dir().expect("cwd"),
            executable: PathBuf::from("echo"),
            arguments: Vec::new(),
            environment: BTreeMap::new(),
            limits: ResourceLimits::default(),
        };
        assert!(validate_request(&request).is_err());
        request.executable = std::env::current_exe().expect("current executable");
        request.limits.timeout_ms = 0;
        assert!(validate_request(&request).is_err());
    }

    #[test]
    fn environment_allowlist_rejects_loader_injection() {
        assert!(valid_environment_key("PATH"));
        assert!(valid_environment_key("CARGO_NET_OFFLINE"));
        assert!(!valid_environment_key("LD_PRELOAD"));
        assert!(!valid_environment_key("DYLD_INSERT_LIBRARIES"));
        assert!(!valid_environment_key("HTTP_PROXY"));
    }

    #[test]
    fn request_ids_and_runner_profiles_are_allow_listed() {
        let mut request = SandboxExecRequest {
            request_id: Some("build-01-attempt-1".into()),
            runner_profile: Some("rust".into()),
            workspace: std::env::current_dir().expect("cwd"),
            executable: std::env::current_exe().expect("current executable"),
            arguments: Vec::new(),
            environment: BTreeMap::new(),
            limits: ResourceLimits::default(),
        };
        assert!(validate_request(&request).is_ok());
        request.request_id = Some("../outside".into());
        assert!(validate_request(&request).is_err());
        request.request_id = Some("build-01".into());
        request.runner_profile = Some("unregistered".into());
        assert!(validate_request(&request).is_err());
        assert!(valid_environment_key("FOUNDRY_SOLC"));
        assert!(valid_environment_key("UNFOLD_RUNNER_PROFILE"));
        assert!(!valid_environment_key("LD_PRELOAD"));
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn darwin_limits_never_raise_the_inherited_hard_limit() {
        let inherited = libc::rlimit { rlim_cur: 64, rlim_max: 128 };
        let bounded = bounded_posix_limit(256, inherited);
        assert_eq!(bounded.rlim_cur, 64);
        assert_eq!(bounded.rlim_max, 128);
        let stricter = bounded_posix_limit(32, inherited);
        assert_eq!(stricter.rlim_cur, 32);
        assert_eq!(stricter.rlim_max, 128);
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_seatbelt_runner_executes_a_real_workspace_command() {
        let workspace = std::env::temp_dir().join(format!(
            "unfold-seatbelt-unit-{}-{}",
            std::process::id(),
            RUN_SEQUENCE.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&workspace).expect("create temporary sandbox workspace");
        // The sandbox policy is built from the canonical workspace path. Use
        // that same path in the command instead of the /var alias on macOS.
        let workspace = fs::canonicalize(&workspace).expect("canonicalize sandbox workspace");
        let proof = workspace.join("seatbelt-proof.txt");
        let proof_text = "UNFOLD_MACOS_SEATBELT_UNIT_OK";
        let proof_path = proof.to_string_lossy().into_owned();
        let command = format!(
            "printf '%s' '{}' > '{}'; cat '{}'",
            proof_text, proof_path, proof_path
        );
        let request = SandboxExecRequest {
            request_id: Some("macos-seatbelt-unit".into()),
            runner_profile: Some("default".into()),
            workspace: workspace.clone(),
            executable: PathBuf::from("/bin/sh"),
            arguments: vec!["-c".into(), command],
            environment: BTreeMap::new(),
            limits: ResourceLimits::default(),
        };

        let result = run_macos(
            request,
            OutputMode::Capture,
            Arc::new(AtomicBool::new(false)),
        );
        let cleanup = fs::remove_dir_all(&workspace);
        let execution = result.expect("Seatbelt runner should spawn and collect output");
        assert_eq!(
            execution.exit_code,
            Some(0),
            "Seatbelt command failed: signal={:?}, timed_out={}, stdout={:?}, stderr={:?}",
            execution.signal,
            execution.timed_out,
            execution.stdout,
            execution.stderr
        );
        assert_eq!(execution.stdout, proof_text);
        cleanup.expect("remove temporary sandbox workspace");
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn darwin_resource_limits_are_accepted_by_isolated_children() {
        use std::os::unix::process::CommandExt;

        let limits = ResourceLimits::default();
        let entries = [
            ("RLIMIT_CPU", libc::RLIMIT_CPU, limits.cpu_seconds),
            ("RLIMIT_FSIZE", libc::RLIMIT_FSIZE, limits.memory_bytes.saturating_mul(2)),
            ("RLIMIT_NOFILE", libc::RLIMIT_NOFILE, limits.max_open_files),
        ];
        for (name, resource, requested) in entries {
            let mut command = Command::new("/usr/bin/true");
            unsafe {
                command.pre_exec(move || set_posix_limit(name, resource, requested));
            }
            let status = command.status().unwrap_or_else(|error| {
                panic!("{name} was rejected by the host: {error}");
            });
            assert!(status.success(), "{name} child exited with {status}");
        }

        // RLIMIT_DATA is intentionally not applied in this path. Darwin
        // rejects requests below the current data-segment usage (EINVAL), and
        // the forked daemon/shell launch image already exceeds our job quota.
        // Do not silently treat the requested memory value as enforced.
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn linux_wait_reports_user_cancellation_separately_from_timeout() {
        use std::os::unix::process::CommandExt;

        let mut command = Command::new("/bin/sleep");
        command.arg("30").process_group(0);
        let mut child = command.spawn().expect("start cancellable child");
        let cancellation = AtomicBool::new(true);
        let (status, timed_out, cancelled) =
            wait_linux_child(&mut child, None, &cancellation, 10_000)
                .expect("wait for cancelled child");
        assert!(cancelled);
        assert!(!timed_out);
        assert!(!status.success());
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn linux_wait_reports_deadline_without_marking_user_cancellation() {
        use std::os::unix::process::CommandExt;

        let mut command = Command::new("/bin/sleep");
        command.arg("30").process_group(0);
        let mut child = command.spawn().expect("start bounded child");
        let cancellation = AtomicBool::new(false);
        let (status, timed_out, cancelled) =
            wait_linux_child(&mut child, None, &cancellation, 10)
                .expect("wait for timed-out child");
        assert!(timed_out);
        assert!(!cancelled);
        assert!(!status.success());
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_wait_reports_user_cancellation_separately_from_timeout() {
        use std::os::unix::process::CommandExt;

        let mut command = Command::new("/bin/sleep");
        command.arg("30").process_group(0);
        let mut child = command.spawn().expect("start cancellable child");
        let cancellation = AtomicBool::new(true);
        let (status, timed_out, cancelled) =
            wait_unix_child(&mut child, &cancellation, 10_000)
                .expect("wait for cancelled child");
        assert!(cancelled);
        assert!(!timed_out);
        assert!(!status.success());
    }

    #[cfg(target_os = "macos")]
    #[test]
    fn macos_wait_reports_deadline_without_marking_user_cancellation() {
        use std::os::unix::process::CommandExt;

        let mut command = Command::new("/bin/sleep");
        command.arg("30").process_group(0);
        let mut child = command.spawn().expect("start bounded child");
        let cancellation = AtomicBool::new(false);
        let (status, timed_out, cancelled) =
            wait_unix_child(&mut child, &cancellation, 10)
                .expect("wait for timed-out child");
        assert!(timed_out);
        assert!(!cancelled);
        assert!(!status.success());
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn delegated_cgroup_root_must_be_absolute() {
        let result = Cgroup::create(Path::new("relative/cgroup"), &ResourceLimits::default());
        assert!(matches!(
            result,
            Err(ref error) if error.kind() == io::ErrorKind::InvalidInput
        ));
    }

    #[test]
    fn sandbox_result_preserves_cancellation_and_reads_legacy_payloads() {
        let cancelled = SandboxExecResult {
            exit_code: Some(125),
            signal: Some(9),
            timed_out: false,
            cancelled: true,
            duration_ms: 17,
            stdout: String::new(),
            stderr: String::new(),
            output_truncated: false,
        };
        let encoded = serde_json::to_value(&cancelled).expect("serialize sandbox result");
        assert_eq!(encoded["cancelled"], true);

        let legacy = r#"{
            "exit_code": 0,
            "signal": null,
            "timed_out": false,
            "duration_ms": 3,
            "stdout": "ok",
            "stderr": "",
            "output_truncated": false
        }"#;
        let decoded: SandboxExecResult =
            serde_json::from_str(legacy).expect("decode pre-cancellation result");
        assert!(!decoded.cancelled);
    }

    #[test]
    fn resource_limits_have_bounded_defaults() {
        let limits = ResourceLimits::default();
        assert!(limits.timeout_ms > 0 && limits.timeout_ms <= MAX_TIMEOUT_MS);
        assert!(limits.memory_bytes >= 16 * 1024 * 1024);
        assert!(limits.max_output_bytes <= 64 * 1024 * 1024);
    }
}
