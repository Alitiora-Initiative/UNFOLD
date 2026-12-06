const state = { current: null, apps: [] };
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

function renderSaved() {
  const list = $("saved-list");
  list.replaceChildren();
  $("saved-count").textContent = String(state.apps.length);
  if (!state.apps.length) {
    list.append(make("p", "empty-saved", "Your creations will appear here."));
    return;
  }
  state.apps.forEach((record) => {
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
    const config = await api("/api/config");
    const pill = $("mode-pill");
    pill.classList.toggle("live", config.mode === "huggingface");
    pill.replaceChildren(make("span", "status-dot"), document.createTextNode(
      config.mode === "huggingface" ? "HUGGING FACE · " + config.model : "LOCAL DEMO ENGINE"
    ));
  } catch (_) {
    $("mode-pill").textContent = "ENGINE STATUS UNKNOWN";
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

Promise.all([loadConfig(), loadSaved()]).catch((error) => toast(error.message));
