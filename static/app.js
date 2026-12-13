const state = { current: null, currentProject: null, currentBuildJob: null, apps: [], projects: [], mode: "workspace", searchTimer: null, buildPollTimer: null, supabase: null, session: null, authRequired: false, authConfigured: false, authClientMissing: false, passwordRecovery: false };
const $ = (id) => document.getElementById(id);

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

async function api(path, options = {}) {
  const { __authRetry = false, ...fetchOptions } = options;
  const headers = new Headers(fetchOptions.headers || {});
  if (state.authRequired && state.session?.access_token) {
    headers.set("Authorization", "Bearer " + state.session.access_token);
  }
  const response = await fetch(path, { ...fetchOptions, headers });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && state.authRequired) {
      // Try one explicit refresh before asking the user to sign in again.
      if (!__authRetry && state.supabase) {
        try {
          const { data, error } = await state.supabase.auth.refreshSession();
          if (!error && data.session) {
            state.session = data.session;
            return api(path, { ...fetchOptions, __authRetry: true });
          }
        } catch (_) {
          // The refresh token may also be expired or revoked.
        }
      }
      state.session = null;
      state.apps = [];
      renderAuthGate();
      renderSaved();
    }
    throw new Error(payload.detail || "Something went wrong. Please try again.");
  }
  return payload;
}

let toastTimer;
function toast(message) {
  const target = $("toast");
  target.textContent = message;
  target.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => target.classList.remove("show"), 3400);
}

function renderBlock(block) {
  const wrapper = make("section", "block");
  if (["heading", "paragraph", "table", "checklist", "callout"].includes(block.kind)) {
    wrapper.classList.add("wide");
  }
  if (block.kind === "heading") {
    wrapper.append(make("h3", "", block.text || block.title));
  } else if (block.kind === "paragraph") {
    if (block.title) wrapper.append(make("div", "block-kicker", block.title));
    wrapper.append(make("p", "", block.text || ""));
  } else if (block.kind === "metric") {
    wrapper.append(make("div", "block-kicker", block.label || "Metric"));
    wrapper.append(make("div", "metric-value", block.value === undefined ? "—" : block.value));
    if (block.detail) wrapper.append(make("div", "metric-detail", block.detail));
  } else if (block.kind === "list") {
    if (block.title) wrapper.append(make("h3", "", block.title));
    const list = make("ul");
    (block.items || []).forEach((item) => list.append(make("li", "", item)));
    wrapper.append(list);
  } else if (block.kind === "checklist") {
    if (block.title) wrapper.append(make("h3", "", block.title));
    (block.items || []).forEach((item) => {
      const label = make("label", "check-row");
      const checkbox = make("input");
      checkbox.type = "checkbox";
      checkbox.addEventListener("change", () => label.classList.toggle("done", checkbox.checked));
      label.append(checkbox, make("span", "", item));
      wrapper.append(label);
    });
  } else if (block.kind === "table") {
    if (block.title) wrapper.append(make("h3", "", block.title));
    const scroll = make("div", "data-table-wrap");
    const table = make("table", "data-table");
    const head = make("thead");
    const headRow = make("tr");
    (block.columns || []).forEach((column) => headRow.append(make("th", "", column)));
    head.append(headRow);
    const body = make("tbody");
    (block.rows || []).forEach((row) => {
      const tr = make("tr");
      (row || []).forEach((cell) => tr.append(make("td", "", cell)));
      body.append(tr);
    });
    table.append(head, body);
    scroll.append(table);
    wrapper.append(scroll);
  } else if (block.kind === "callout") {
    wrapper.classList.add("block-callout");
    if (block.title) wrapper.append(make("h3", "", block.title));
    wrapper.append(make("p", "", block.text || ""));
  } else if (block.kind === "input") {
    const fieldId = "generated-" + Math.random().toString(36).slice(2);
    const label = make("label", "input-label", block.label || "Note");
    const field = make("input", "generated-input");
    field.type = "text";
    field.placeholder = block.placeholder || "Type here...";
    label.htmlFor = fieldId;
    field.id = fieldId;
    wrapper.append(label, field);
  }
  return wrapper;
}

function renderWorkspace(record) {
  state.currentProject = null;
  renderSavedProjects();
  $("workspace-version-label").textContent = "v" + (record.version_number || 1);
  $("workspace-version-panel").classList.remove("hidden");
  loadWorkspaceVersions(record.id).catch((error) => toast(error.message));
  $("code-result").classList.add("hidden");
  state.current = record;
  $("canvas-intro").classList.add("hidden");
  $("result-header").classList.remove("hidden");
  $("app-canvas").classList.remove("hidden");
  $("result-title").textContent = record.document.title;
  $("result-summary").textContent = record.document.summary;
  $("result-category").textContent = record.document.category || "Custom tool";
  $("breadcrumb-title").textContent = record.title;
  $("app-canvas").replaceChildren();
  (record.document.blocks || []).forEach((block) => $("app-canvas").append(renderBlock(block)));
  $("refine-area").classList.add("enabled");
  $("refine-button").disabled = false;
  $("export-button").disabled = false;
  renderSaved();
}

function renderSaved(items = state.apps) {
  const list = $("saved-list");
  list.replaceChildren();
  $("saved-count").textContent = String(items.length);
  if (!items.length) {
    list.append(make("p", "empty-saved", "Your creations will appear here."));
    return;
  }
  items.forEach((record) => {
    const button = make("button", "saved-item" + (state.current && state.current.id === record.id ? " selected" : ""));
    button.type = "button";
    button.append(make("span", "saved-item-mark", "✳"), make("span", "saved-item-name", record.title));
    button.addEventListener("click", () => openWorkspace(record.id));
    list.append(button);
  });
}

function renderSavedProjects(items = state.projects) {
  const list = $("code-project-list");
  list.replaceChildren();
  $("code-project-count").textContent = String(items.length);
  if (!items.length) {
    list.append(make("p", "empty-saved", "Generated projects will appear here."));
    return;
  }
  items.forEach((project) => {
    const selected = state.currentProject && state.currentProject.id === project.id;
    const button = make("button", "saved-item" + (selected ? " selected" : ""));
    button.type = "button";
    const name = project.name + " · v" + (project.version_number || 1);
    button.append(make("span", "saved-item-mark", "⌘"), make("span", "saved-item-name", name));
    button.addEventListener("click", () => openCodeProject(project.id));
    list.append(button);
  });
}


async function refreshUsage() {
  const panel = $("usage-panel");
  if (!panel) return;
  const result = await api("/api/usage/me");
  panel.classList.remove("hidden");
  const requests = result.requests_limit
    ? result.requests_used.toLocaleString() + " / " + result.requests_limit.toLocaleString() + " requests"
    : result.requests_used.toLocaleString() + " requests";
  const tokens = result.tokens_limit
    ? result.tokens_used.toLocaleString() + " / " + result.tokens_limit.toLocaleString() + " tokens"
    : result.tokens_used.toLocaleString() + " tokens";
  $("usage-period").textContent = result.period + " UTC";
  $("usage-summary").textContent = requests;
  $("usage-detail").textContent = tokens + " · " + result.failed_requests + " failed";
  const percent = result.tokens_limit
    ? Math.min(100, Math.max(0, (result.tokens_used / result.tokens_limit) * 100))
    : 0;
  $("usage-progress").style.width = percent + "%";
  $("usage-progress").setAttribute("aria-valuenow", String(Math.round(percent)));
}

async function loadSaved() {
  const [apps, projects] = await Promise.all([
    api("/api/apps"),
    api("/api/projects")
  ]);
  state.apps = apps.items || [];
  state.projects = projects.items || [];
  renderSaved();
  renderSavedProjects();
  refreshUsage().catch(() => {});
}

async function openWorkspace(id) {
  try {
    renderWorkspace(await api("/api/apps/" + encodeURIComponent(id)));
  } catch (error) {
    toast(error.message);
  }
}

async function openCodeProject(id) {
  try {
    const record = await api("/api/projects/" + encodeURIComponent(id));
    renderCodeProject(record);
  } catch (error) {
    toast(error.message);
  }
}


function updateProjectStackStatus() {
  const select = $("project-stack");
  const note = $("project-stack-support");
  if (!select || !note) return;
  const selected = select.options[select.selectedIndex];
  if (!selected) return;
  note.textContent = selected.dataset.description || "Build support information is not available.";
  note.dataset.support = selected.dataset.buildReady === "true" ? "ready" : "limited";
}

function renderProjectStackOptions(stacks) {
  const select = $("project-stack");
  if (!select || !Array.isArray(stacks) || stacks.length === 0) return;
  const previous = select.value;
  select.replaceChildren();
  stacks.forEach((stack) => {
    const option = document.createElement("option");
    option.value = stack.value;
    option.textContent = stack.label;
    option.dataset.runnerProfile = stack.runner_profile || "";
    option.dataset.buildReady = String(Boolean(stack.build_ready));
    option.dataset.description = stack.description || "";
    select.append(option);
  });
  const keep = stacks.find((item) => item.value === previous);
  const initial = keep || stacks.find((item) => item.build_ready) || stacks[0];
  select.value = initial.value;
  updateProjectStackStatus();
}

async function loadConfig() {
  try {
    const config = await api("/api/config");
    state.authRequired = Boolean(config.auth?.required);
    try {
      const capabilities = await api("/api/capabilities");
      renderProjectStackOptions(capabilities.project_stacks || []);
    } catch (_) {
      // Keep the server-rendered fallback options when the capability endpoint is unavailable.
    }
    applyStarterFromQuery();
    state.authConfigured = Boolean(config.auth?.configured);
    if (state.authRequired && state.authConfigured) {
      if (!window.supabase || typeof window.supabase.createClient !== "function") {
        state.authClientMissing = true;
      } else {
        state.supabase = window.supabase.createClient(
          config.auth.supabase_url,
          config.auth.publishable_key,
          { auth: { autoRefreshToken: true, persistSession: true, detectSessionInUrl: true } }
        );
        const sessionResult = await state.supabase.auth.getSession();
        if (sessionResult.error) throw sessionResult.error;
        state.session = sessionResult.data.session || null;
        state.supabase.auth.onAuthStateChange((event, session) => {
          const wasSignedIn = Boolean(state.session);
          state.session = session || null;
          if (event === "PASSWORD_RECOVERY") state.passwordRecovery = true;
          renderAuthGate();
          if (state.session) {
            loadSaved().catch((error) => toast(error.message));
          } else if (wasSignedIn) {
            state.apps = [];
            state.projects = [];
            $("usage-panel").classList.add("hidden");
            resetWorkspace();
            renderSaved();
            renderSavedProjects();
          }
        });
      }
    }
    renderAuthGate();

    const health = await api("/api/models/health");
    const pill = $("mode-pill");
    const labels = {
      ready: "LOCAL QWEN4 · READY",
      configured_not_probed: "QWEN4 · HF TOKEN SET",
      loading_or_offline: "LOCAL QWEN4 · LOADING",
      offline: "LOCAL QWEN4 · OFFLINE",
      not_configured: "MODEL NOT CONFIGURED",
      invalid_provider: "MODEL PROVIDER INVALID"
    };
    pill.classList.toggle("live", health.status === "ready" || health.status === "configured_not_probed");
    pill.replaceChildren(make("span", "status-dot"), document.createTextNode(
      labels[health.status] || "MODEL STATUS UNKNOWN"
    ));
    pill.title = [config.provider_label || config.provider, config.model || "No model configured", health.detail || ""].filter(Boolean).join(" · ");

    if (!state.authRequired || state.session) await loadSaved();
  } catch (error) {
    $("mode-pill").textContent = "ENGINE STATUS UNAVAILABLE";
    toast(error.message);
  }
}

function renderAuthGate() {
  const gate = $("auth-gate");
  const logout = $("auth-logout");
  const chip = $("auth-chip");
  const note = $("auth-note");
  const signIn = $("auth-signin");
  const signUp = $("auth-signup");
  const google = $("auth-google");
  const oauthControls = $("auth-oauth-controls");
  const credentials = $("auth-credentials");
  const forgot = $("auth-forgot");
  const loginControls = $("auth-login-controls");
  const recovery = $("auth-recovery");
  const signedIn = Boolean(state.session);
  const recoveryMode = state.passwordRecovery && signedIn;
  gate.classList.toggle("hidden", !state.authRequired || (signedIn && !recoveryMode));
  loginControls.classList.toggle("hidden", recoveryMode);
  credentials.classList.toggle("hidden", recoveryMode);
  oauthControls.classList.toggle("hidden", recoveryMode);
  forgot.classList.toggle("hidden", recoveryMode);
  recovery.classList.toggle("hidden", !recoveryMode);
  google.classList.toggle("hidden", recoveryMode);
  logout.classList.toggle("hidden", !state.authRequired || !signedIn);
  chip.textContent = !state.authRequired
    ? "LOCAL · SINGLE USER"
    : signedIn
      ? "SIGNED IN · " + (state.session.user?.email || "ACCOUNT")
      : "SIGN IN REQUIRED";
  const ready = state.authConfigured && !state.authClientMissing;
  signIn.disabled = !ready;
  signUp.disabled = !ready;
  google.disabled = !ready;
  forgot.disabled = !ready;
  $("auth-update-password").disabled = !ready;
  if (recoveryMode) {
    note.textContent = "Choose a new password for your UNFOLD account.";
  } else if (!state.authConfigured) {
    note.textContent = "The server requires authentication, but SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY are not configured.";
  } else if (state.authClientMissing) {
    note.textContent = "The Supabase browser library did not load. Check the network or CDN access and reload.";
  } else {
    note.textContent = "Email sign-up may require email confirmation. Google sign-in requires Google to be enabled in Supabase Auth.";
  }
}

async function signInWithEmail() {
  if (!state.supabase) return;
  const email = $("auth-email").value.trim();
  const password = $("auth-password").value;
  if (!email || !password) return toast("Enter your email and password.");
  const button = $("auth-signin");
  button.disabled = true;
  try {
    const { data, error } = await state.supabase.auth.signInWithPassword({ email, password });
    if (error) throw error;
    state.session = data.session;
    renderAuthGate();
    await loadSaved();
    toast("Signed in.");
  } catch (error) {
    toast(error.message || "Sign-in failed.");
  } finally {
    button.disabled = false;
  }
}

async function signUpWithEmail() {
  if (!state.supabase) return;
  const email = $("auth-email").value.trim();
  const password = $("auth-password").value;
  if (!email || !password) return toast("Enter your email and password.");
  if (password.length < 8) return toast("Use a password with at least 8 characters.");
  const button = $("auth-signup");
  button.disabled = true;
  try {
    const { data, error } = await state.supabase.auth.signUp({
      email,
      password,
      options: { emailRedirectTo: window.location.origin }
    });
    if (error) throw error;
    if (data.session) {
      state.session = data.session;
      renderAuthGate();
      await loadSaved();
      toast("Account created and signed in.");
    } else {
      toast("Check your email to confirm the new account, then sign in.");
    }
  } catch (error) {
    toast(error.message || "Account creation failed.");
  } finally {
    button.disabled = false;
  }
}

async function signInWithGoogle() {
  if (!state.supabase) return;
  try {
    const { error } = await state.supabase.auth.signInWithOAuth({
      provider: "google",
      options: { redirectTo: window.location.origin }
    });
    if (error) throw error;
  } catch (error) {
    toast(error.message || "Google sign-in failed.");
  }
}

async function requestPasswordReset() {
  if (!state.supabase) return;
  const email = $("auth-email").value.trim();
  if (!email) return toast("Enter your email address first.");
  try {
    const { error } = await state.supabase.auth.resetPasswordForEmail(email, {
      redirectTo: window.location.origin
    });
    if (error) throw error;
    toast("Password reset email requested. Check your inbox.");
    $("auth-note").textContent = "Use the reset link in your email to choose a new password.";
  } catch (error) {
    toast(error.message || "Password reset request failed.");
  }
}

async function updateRecoveredPassword() {
  if (!state.supabase || !state.passwordRecovery) return;
  const password = $("auth-new-password").value;
  if (password.length < 8) return toast("Use a password with at least 8 characters.");
  try {
    const { error } = await state.supabase.auth.updateUser({ password });
    if (error) throw error;
    state.passwordRecovery = false;
    $("auth-new-password").value = "";
    renderAuthGate();
    toast("Password updated. You are signed in.");
    await loadSaved();
  } catch (error) {
    toast(error.message || "Password update failed.");
  }
}

async function signOut() {
  if (!state.supabase) return;
  try {
    const { error } = await state.supabase.auth.signOut();
    if (error) throw error;
    state.session = null;
    state.passwordRecovery = false;
    state.apps = [];
    state.projects = [];
    resetWorkspace();
    renderSavedProjects();
    renderAuthGate();
    toast("Signed out.");
  } catch (error) {
    toast(error.message || "Sign-out failed.");
  }
}

async function createWorkspace(event) {
  event.preventDefault();
  const prompt = $("prompt-input").value.trim();
  const file = $("file-input").files[0];
  if (!prompt && !file) return toast("Describe an idea or choose a source file first.");
  const form = new FormData();
  form.append("prompt", prompt);
  if (file) form.append("file", file);
  const button = $("create-button");
  button.disabled = true;
  button.firstChild.textContent = "Creating…";
  try {
    const record = await api("/api/materialize", { method: "POST", body: form });
    await loadSaved();
    renderWorkspace(record);
    toast("Your workspace has been materialized and saved.");
    $("file-input").value = "";
    $("file-name").textContent = "Drop a file or browse";
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.firstChild.textContent = "✳";
  }
}

async function loadWorkspaceVersions(appId) {
  const result = await api("/api/apps/" + encodeURIComponent(appId) + "/versions");
  if (state.current?.id !== appId) return;
  const container = $("workspace-versions");
  container.replaceChildren();
  const items = result.items || [];
  if (!items.length) {
    container.append(make("p", "code-version-empty", "No saved versions yet."));
    return;
  }
  items.forEach((version) => {
    const row = make("div", "code-version-row");
    const info = make("div", "code-version-info");
    info.append(
      make("strong", "", "Version " + version.version_number),
      make("span", "", new Date(version.created_at).toLocaleString())
    );
    if (version.restored_from) {
      info.append(make("small", "", "Restored from v" + version.restored_from));
    }
    const restore = make(
      "button",
      "code-version-restore",
      version.version_number === state.current?.version_number ? "Current" : "Restore"
    );
    restore.type = "button";
    restore.disabled = version.version_number === state.current?.version_number;
    restore.addEventListener("click", () => restoreWorkspaceVersion(appId, version.version_number));
    row.append(info, restore);
    container.append(row);
  });
}

async function restoreWorkspaceVersion(appId, versionNumber) {
  try {
    const restored = await api(
      "/api/apps/" + encodeURIComponent(appId) + "/restore/" + versionNumber,
      { method: "POST" }
    );
    await loadSaved();
    renderWorkspace(restored);
    toast("Restored workspace version " + versionNumber + " as new version " + restored.version_number + ".");
  } catch (error) {
    toast(error.message);
  }
}

async function refineWorkspace(event) {
  event.preventDefault();
  if (!state.current) return;
  const prompt = $("refine-input").value.trim();
  if (!prompt) return toast("Write the change you want to make.");
  const button = $("refine-button");
  button.disabled = true;
  button.textContent = "Applying…";
  try {
    const record = await api("/api/apps/" + encodeURIComponent(state.current.id) + "/refine", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt })
    });
    await loadSaved();
    renderWorkspace(record);
    $("refine-input").value = "";
    toast("Workspace updated.");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = !state.current;
    button.textContent = "Apply refinement →";
  }
}

function exportWorkspace() {
  if (!state.current) return;
  const blob = new Blob([JSON.stringify(state.current.document, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const anchor = make("a");
  anchor.href = url;
  anchor.download = (state.current.document.title || "unfold-workspace").toLowerCase().replace(/[^a-z0-9]+/g, "-") + ".json";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  URL.revokeObjectURL(url);
}

function resetWorkspace() {
  state.current = null;
  state.currentProject = null;
  $("workspace-version-panel").classList.add("hidden");
  $("project-preview-frame").srcdoc = "";
  $("project-preview-panel").classList.add("hidden");
  $("code-result").classList.add("hidden");
  $("canvas-intro").classList.remove("hidden");
  $("result-header").classList.add("hidden");
  $("app-canvas").classList.add("hidden");
  $("breadcrumb-title").textContent = "New materialization";
  $("refine-area").classList.remove("enabled");
  $("refine-button").disabled = true;
  $("export-button").disabled = true;
  renderSaved();
}

$("materialize-form").addEventListener("submit", createWorkspace);
$("project-form").addEventListener("submit", createCodeProject);
$("code-refine-form").addEventListener("submit", refineCodeProject);
$("preview-project-button").addEventListener("click", previewCodeProject);
$("delete-project-button").addEventListener("click", deleteCodeProject);
$("build-project-button").addEventListener("click", startProjectBuild);
$("build-cancel-button").addEventListener("click", () => cancelProjectBuild().catch((error) => toast(error.message)));
$("close-project-preview").addEventListener("click", () => {
  $("project-preview-frame").srcdoc = "";
  $("project-preview-panel").classList.add("hidden");
});
$("mode-workspace").addEventListener("click", () => setMode("workspace"));
$("mode-code").addEventListener("click", () => setMode("code"));
$("saved-search").addEventListener("input", () => {
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(searchSaved, 280);
});
$("refine-form").addEventListener("submit", refineWorkspace);
$("export-button").addEventListener("click", exportWorkspace);
$("new-workspace").addEventListener("click", resetWorkspace);
$("prompt-input").addEventListener("input", () => {
  $("prompt-count").textContent = $("prompt-input").value.length + " / 2400";
});
$("file-input").addEventListener("change", () => {
  $("file-name").textContent = $("file-input").files[0] ? $("file-input").files[0].name : "Drop a file or browse";
});
["dragenter", "dragover"].forEach((name) => $("dropzone").addEventListener(name, (event) => {
  event.preventDefault();
  $("dropzone").classList.add("dragging");
}));
["dragleave", "drop"].forEach((name) => $("dropzone").addEventListener(name, (event) => {
  event.preventDefault();
  $("dropzone").classList.remove("dragging");
}));
$("dropzone").addEventListener("drop", (event) => {
  const file = event.dataTransfer.files[0];
  if (!file) return;
  const transfer = new DataTransfer();
  transfer.items.add(file);
  $("file-input").files = transfer.files;
  $("file-name").textContent = file.name;
});
document.querySelectorAll(".example-chip").forEach((button) => {
  button.addEventListener("click", () => {
    $("prompt-input").value = button.dataset.prompt || "";
    $("prompt-count").textContent = $("prompt-input").value.length + " / 2400";
    $("prompt-input").focus();
  });
});

setMode("workspace");
$("auth-signin").addEventListener("click", signInWithEmail);
$("auth-signup").addEventListener("click", signUpWithEmail);
$("auth-google").addEventListener("click", signInWithGoogle);
$("auth-forgot").addEventListener("click", requestPasswordReset);
$("auth-update-password").addEventListener("click", updateRecoveredPassword);
$("auth-logout").addEventListener("click", signOut);
$("auth-password").addEventListener("keydown", (event) => {
  if (event.key === "Enter") signInWithEmail();
});
$("project-stack")?.addEventListener("change", updateProjectStackStatus);
loadConfig();


function setMode(mode) {
  state.mode = mode;
  const workspaceMode = mode === "workspace";
  $("mode-workspace").classList.toggle("active", workspaceMode);
  $("mode-code").classList.toggle("active", !workspaceMode);
  $("mode-workspace").setAttribute("aria-selected", String(workspaceMode));
  $("mode-code").setAttribute("aria-selected", String(!workspaceMode));
  $("materialize-form").classList.toggle("hidden", !workspaceMode);
  $("project-form").classList.toggle("hidden", workspaceMode);
  $("refine-area").classList.toggle("hidden", !workspaceMode);
  $("panel-divider").classList.toggle("hidden", !workspaceMode);
}

function applyStarterFromQuery() {
  const params = new URLSearchParams(window.location.search);
  const prompt = params.get("prompt");
  const stack = params.get("stack");
  if (!prompt || !stack) return false;
  const select = $("project-stack");
  const option = Array.from(select.options).find((item) => item.value === stack || item.textContent === stack);
  if (!option) {
    toast("This starter uses a project type that is not available in this build.");
    return false;
  }
  select.value = option.value;
  $("project-prompt").value = prompt.slice(0, 5000);
  updateProjectStackStatus();
  setMode("code");
  // Remove the brief from the address bar after loading to avoid retaining it in copied URLs.
  params.delete("prompt");
  params.delete("stack");
  params.delete("track");
  const remaining = params.toString();
  window.history.replaceState(null, "", window.location.pathname + (remaining ? "?" + remaining : ""));
  toast("Starter brief loaded. Review it, then create your project.");
  return true;
}


function createSandboxPreview(record) {
  const files = new Map((record.files || []).map((file) => [
    file.path.replace(/^\.\//, ""),
    file.content
  ]));
  const html = files.get("index.html");
  if (!html) throw new Error("This project has no index.html entry point.");
  if (/<script\b[^>]*\btype\s*=\s*["']module["']/i.test(html)) {
    throw new Error("This preview currently supports classic script tags, not module-based Vite/React projects.");
  }

  let output = html;
  output = output.replace(
    /<link\b([^>]*?)href\s*=\s*["']([^"']+)["']([^>]*)>/gi,
    (_match, before, href, after) => {
      const clean = href.split(/[?#]/, 1)[0].replace(/^\.\//, "");
      if (/^(?:https?:)?\/\//i.test(clean) || clean.startsWith("/") || clean.startsWith("data:")) return "";
      return files.has(clean) && clean.toLowerCase().endsWith(".css")
        ? "<style>" + files.get(clean).replace(/<\/style/gi, "<\\/style") + "</style>"
        : "";
    }
  );

  output = output.replace(
    /<script\b([^>]*?)src\s*=\s*["']([^"']+)["']([^>]*)>\s*<\/script>/gi,
    (_match, before, src, after) => {
      const clean = src.split(/[?#]/, 1)[0].replace(/^\.\//, "");
      if (/^(?:https?:)?\/\//i.test(clean) || clean.startsWith("/") || clean.startsWith("data:")) return "";
      if (!files.has(clean) || !/\.(?:js|jsx)$/i.test(clean)) return "";
      if (/\btype\s*=\s*["']module["']/i.test(before + after)) {
        throw new Error("Module-based scripts need a built bundle before they can be previewed here.");
      }
      return "<script>" + files.get(clean).replace(/<\/script/gi, "<\\/script") + "<\/script>";
    }
  );

  const policy = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-src 'none'\">";
  const head = /<head\b[^>]*>/i;
  if (head.test(output)) output = output.replace(head, (tag) => tag + policy);
  else output = policy + output;

  return "<!doctype html>" + output;
}

async function deleteCodeProject() {
  if (!state.currentProject) return;
  const project = state.currentProject;
  if (!window.confirm("Delete " + project.name + " and all of its saved versions? This cannot be undone.")) return;
  const button = $("delete-project-button");
  button.disabled = true;
  button.textContent = "Deleting…";
  try {
    await api("/api/projects/" + encodeURIComponent(project.id), { method: "DELETE" });
    state.projects = state.projects.filter((item) => item.id !== project.id);
    renderSavedProjects();
    resetWorkspace();
    toast("Project and its version history were deleted.");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Delete project";
  }
}

function previewCodeProject() {
  if (!state.currentProject) return;
  try {
    const frame = $("project-preview-frame");
    frame.setAttribute("sandbox", "allow-scripts");
    frame.referrerPolicy = "no-referrer";
    frame.srcdoc = createSandboxPreview(state.currentProject);
    $("project-preview-panel").classList.remove("hidden");
    $("project-preview-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    toast(error.message || "This project cannot be previewed in the browser sandbox.");
  }
}

function renderBuildJob(job) {
  state.currentBuildJob = job;
  const panel = $("build-panel");
  panel.classList.remove("hidden");
  $("build-status").textContent = String(job.status || "unknown").replaceAll("_", " ").toUpperCase();
  const queued = job.queued_at ? new Date(job.queued_at).toLocaleString() : "time unavailable";
  const detail = job.duration_ms == null ? "Duration pending" : (job.duration_ms / 1000).toFixed(1) + "s";
  $("build-job-meta").textContent = "Project v" + job.project_version + " · " + queued + " · " + detail;
  $("build-logs").textContent = job.logs || (
    job.status === "queued" ? "Waiting for an isolated worker…" :
    job.status === "running" ? "The worker is checking this source snapshot…" :
    "No build log was recorded."
  );
  const active = ["queued", "running"].includes(job.status);
  $("build-cancel-button").classList.toggle("hidden", !active);
  $("build-cancel-button").disabled = Boolean(job.cancel_requested);
  $("build-cancel-button").textContent = job.cancel_requested ? "Stopping…" : "Cancel build";
  $("build-project-button").disabled = active;
}

function resetBuildPanel() {
  state.currentBuildJob = null;
  $("build-panel").classList.add("hidden");
  $("build-status").textContent = "NOT RUN";
  $("build-job-meta").textContent = "";
  $("build-logs").textContent = "";
  $("build-cancel-button").classList.add("hidden");
  $("build-project-button").disabled = false;
}

async function pollBuildJob(jobId, projectId) {
  while (state.currentProject?.id === projectId) {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    if (state.currentProject?.id !== projectId) return;
    const job = await api("/api/build-jobs/" + encodeURIComponent(jobId));
    if (state.currentProject?.id !== projectId) return;
    renderBuildJob(job);
    if (!["queued", "running"].includes(job.status)) return;
  }
}

async function loadProjectBuilds(projectId) {
  try {
    const result = await api("/api/projects/" + encodeURIComponent(projectId) + "/builds");
    const latest = (result.items || [])[0];
    if (!latest) {
      resetBuildPanel();
      return;
    }
    renderBuildJob(latest);
    if (["queued", "running"].includes(latest.status)) {
      await pollBuildJob(latest.id, projectId);
    }
  } catch (error) {
    resetBuildPanel();
    if (String(error.message).toLowerCase().includes("requires postgresql")) {
      $("build-panel").classList.remove("hidden");
      $("build-status").textContent = "POSTGRESQL REQUIRED";
      $("build-job-meta").textContent = "Build queue is not enabled in local SQLite mode.";
      $("build-logs").textContent = "Configure DATABASE_URL for PostgreSQL and deploy a separate Build & Verify worker to enable isolated checks.";
      $("build-project-button").disabled = false;
    }
  }
}

async function startProjectBuild() {
  if (!state.currentProject) return;
  const project = state.currentProject;
  const button = $("build-project-button");
  button.disabled = true;
  button.textContent = "Queueing…";
  try {
    const job = await api("/api/projects/" + encodeURIComponent(project.id) + "/build", { method: "POST" });
    renderBuildJob(job);
    toast("Build job queued. It will run only when an isolated worker is available.");
    await pollBuildJob(job.id, project.id);
  } catch (error) {
    if (String(error.message).toLowerCase().includes("requires postgresql")) {
      $("build-panel").classList.remove("hidden");
      $("build-status").textContent = "POSTGRESQL REQUIRED";
      $("build-job-meta").textContent = "Build could not be queued.";
      $("build-logs").textContent = error.message;
    } else {
      toast(error.message);
    }
  } finally {
    button.textContent = "Run isolated checks";
    button.disabled = Boolean(state.currentBuildJob && ["queued", "running"].includes(state.currentBuildJob.status));
  }
}

async function cancelProjectBuild() {
  if (!state.currentBuildJob) return;
  const job = await api("/api/build-jobs/" + encodeURIComponent(state.currentBuildJob.id) + "/cancel", { method: "POST" });
  renderBuildJob(job);
  toast(job.status === "cancelled" ? "Build cancelled." : "Cancellation requested.");
}

function renderCodeProject(record) {
  $("workspace-version-panel").classList.add("hidden");
  $("project-preview-panel").classList.add("hidden");
  $("project-preview-frame").srcdoc = "";
  $("preview-project-button").disabled = !record.files?.some((file) => file.path === "index.html");
  state.current = null;
  state.currentProject = record;
  renderSavedProjects();
  $("canvas-intro").classList.add("hidden");
  $("result-header").classList.add("hidden");
  $("app-canvas").classList.add("hidden");
  $("code-result").classList.remove("hidden");
  $("code-title").textContent = record.name;
  $("code-version-label").textContent = "v" + (record.version_number || 1);
  $("code-summary").textContent = record.summary + " · " + record.stack + " · v" + (record.version_number || 1);
  $("breadcrumb-title").textContent = record.name;
  $("download-project").href = "/api/projects/" + encodeURIComponent(record.id) + "/download";
  const fileList = $("code-files");
  fileList.replaceChildren();
  const preview = $("code-preview");
  const files = record.files || [];
  files.forEach((file, index) => {
    const button = make("button", "code-file" + (index === 0 ? " selected" : ""), file.path);
    button.type = "button";
    button.addEventListener("click", () => {
      fileList.querySelectorAll(".code-file").forEach((item) => item.classList.remove("selected"));
      button.classList.add("selected");
      preview.textContent = file.content;
    });
    fileList.append(button);
  });
  preview.textContent = files.length ? files[0].content : "No files were returned.";
  $("code-refine-input").value = "";
  resetBuildPanel();
  loadCodeProjectVersions(record.id).catch((error) => toast(error.message));
  loadProjectBuilds(record.id);
}

async function loadCodeProjectVersions(projectId) {
  const result = await api("/api/projects/" + encodeURIComponent(projectId) + "/versions");
  const container = $("code-versions");
  container.replaceChildren();
  const items = result.items || [];
  if (!items.length) {
    container.append(make("p", "code-version-empty", "No saved versions yet."));
    return;
  }
  items.forEach((version) => {
    const row = make("div", "code-version-row");
    const info = make("div", "code-version-info");
    info.append(
      make("strong", "", "Version " + version.version_number),
      make("span", "", new Date(version.created_at).toLocaleString())
    );
    if (version.restored_from) {
      info.append(make("small", "", "Restored from v" + version.restored_from));
    }
    const restore = make("button", "code-version-restore", version.version_number === state.currentProject?.version_number ? "Current" : "Restore");
    restore.type = "button";
    restore.disabled = version.version_number === state.currentProject?.version_number;
    restore.addEventListener("click", () => restoreCodeProjectVersion(projectId, version.version_number));
    row.append(info, restore);
    container.append(row);
  });
}

async function refineCodeProject(event) {
  event.preventDefault();
  if (!state.currentProject) return;
  const prompt = $("code-refine-input").value.trim();
  if (!prompt) return toast("Describe the change you want.");
  const button = $("code-refine-button");
  button.disabled = true;
  button.textContent = "Refining…";
  try {
    const updated = await api("/api/projects/" + encodeURIComponent(state.currentProject.id) + "/refine", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt })
    });
    await loadSaved();
    renderCodeProject(updated);
    toast("Project refined and saved as version " + updated.version_number + ".");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "Refine project →";
  }
}

async function restoreCodeProjectVersion(projectId, versionNumber) {
  try {
    const restored = await api(
      "/api/projects/" + encodeURIComponent(projectId) + "/restore/" + versionNumber,
      { method: "POST" }
    );
    await loadSaved();
    renderCodeProject(restored);
    toast("Restored version " + versionNumber + " as new version " + restored.version_number + ".");
  } catch (error) {
    toast(error.message);
  }
}

async function createCodeProject(event) {
  event.preventDefault();
  const prompt = $("project-prompt").value.trim();
  const stack = $("project-stack").value;
  if (prompt.length < 8) return toast("Describe what the software should do in a little more detail.");
  const button = $("generate-code-button");
  button.disabled = true;
  button.firstChild.textContent = "Generating…";
  try {
    const record = await api("/api/projects/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt, stack })
    });
    await loadSaved();
    renderCodeProject(record);
    toast("Code project generated. Review its files before using them.");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.firstChild.textContent = "⌘";
  }
}

async function searchSaved() {
  const query = $("saved-search").value.trim();
  if (!query) {
    renderSaved();
    renderSavedProjects();
    return;
  }
  try {
    const result = await api("/api/search?q=" + encodeURIComponent(query));
    const lowered = query.toLowerCase();
    renderSaved(result.items || []);
    renderSavedProjects(state.projects.filter((project) =>
      [project.name, project.summary, project.stack]
        .some((value) => String(value || "").toLowerCase().includes(lowered))
    ));
    $("saved-search").title = result.mode === "semantic"
      ? "Semantic search for interactive workspaces; projects use keyword matching"
      : "Keyword search (Hugging Face embeddings unavailable)";
  } catch (error) {
    toast(error.message);
  }
}
