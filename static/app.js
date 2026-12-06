const state = { current: null, currentProject: null, apps: [], mode: "workspace", searchTimer: null };
const $ = (id) => document.getElementById(id);

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(payload.detail || "Something went wrong. Please try again.");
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

async function loadSaved() {
  const data = await api("/api/apps");
  state.apps = data.items || [];
  renderSaved();
}

async function openWorkspace(id) {
  try {
    renderWorkspace(await api("/api/apps/" + encodeURIComponent(id)));
  } catch (error) {
    toast(error.message);
  }
}

async function loadConfig() {
  try {
    const [config, health] = await Promise.all([
      api("/api/config"),
      api("/api/models/health")
    ]);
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
  } catch (_) {
    $("mode-pill").textContent = "ENGINE STATUS UNAVAILABLE";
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
Promise.all([loadConfig(), loadSaved()]).catch((error) => toast(error.message));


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

function renderCodeProject(record) {
  state.current = null;
  state.currentProject = record;
  $("canvas-intro").classList.add("hidden");
  $("result-header").classList.add("hidden");
  $("app-canvas").classList.add("hidden");
  $("code-result").classList.remove("hidden");
  $("code-title").textContent = record.name;
  $("code-summary").textContent = record.summary + " · " + record.stack;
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
  if (!query) return renderSaved();
  try {
    const result = await api("/api/search?q=" + encodeURIComponent(query));
    renderSaved(result.items || []);
    $("saved-search").title = result.mode === "semantic"
      ? "Semantic search using " + (result.model || "Hugging Face embeddings")
      : "Keyword search (Hugging Face embeddings unavailable)";
  } catch (error) {
    toast(error.message);
  }
}
