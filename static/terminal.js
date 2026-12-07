(() => {
  const $ = (id) => document.getElementById(id);
  const startButton = $("terminal-start");
  const stopButton = $("terminal-stop");
  const status = $("terminal-state");
  const notice = $("terminal-notice");
  const output = $("terminal-output");
  const tauri = window.__TAURI__;
  const invoke = tauri?.core?.invoke;
  const listen = tauri?.event?.listen;
  let terminal = null;
  let running = false;
  let unlistenOutput = null;
  let unlistenExit = null;
  let unlistenOutputLimit = null;
  let resizeObserver = null;
  let inputQueue = Promise.resolve();

  function showNotice(title, message, state = "ready") {
    notice.dataset.state = state;
    notice.replaceChildren();
    const heading = document.createElement("strong");
    const detail = document.createElement("span");
    heading.textContent = title;
    detail.textContent = message;
    notice.append(heading, detail);
  }

  function updateState(next) {
    running = next === "running";
    status.textContent = running ? "RUNNING · UBUNTU" : "NOT RUNNING";
    status.dataset.state = running ? "running" : "stopped";
    startButton.disabled = running;
    stopButton.disabled = !running;
  }

  function measureTerminal() {
    if (!terminal) return { cols: 110, rows: 28 };
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d");
    if (!context) return { cols: 110, rows: 28 };
    const fontSize = 13;
    context.font = fontSize + "px 'DM Mono', monospace";
    const cellWidth = Math.max(7, context.measureText("W").width);
    const cellHeight = 19;
    const width = Math.max(320, output.clientWidth - 24);
    const height = Math.max(200, output.clientHeight - 16);
    return {
      cols: Math.max(40, Math.min(240, Math.floor(width / cellWidth))),
      rows: Math.max(10, Math.min(80, Math.floor(height / cellHeight))),
    };
  }

  function fitTerminal() {
    if (!terminal) return;
    const size = measureTerminal();
    terminal.resize(size.cols, size.rows);
    if (running && invoke) {
      invoke("unfl_terminal_resize", size).catch(() => {});
    }
  }

  async function setupTerminal() {
    if (!window.Terminal) {
      showNotice(
        "Terminal renderer unavailable",
        "The xterm display component could not load. Check your connection and reopen UNFL Terminal.",
        "error",
      );
      startButton.disabled = true;
      return;
    }

    terminal = new window.Terminal({
      cursorBlink: true,
      cursorStyle: "bar",
      convertEol: true,
      scrollback: 5000,
      fontSize: 13,
      lineHeight: 1.35,
      fontFamily: "'DM Mono', 'Cascadia Mono', Consolas, monospace",
      theme: {
        background: "#060912",
        foreground: "#e8ebf7",
        cursor: "#91e6d4",
        cursorAccent: "#060912",
        selectionBackground: "#343b5e",
        black: "#111522",
        red: "#f08c9b",
        green: "#91e6d4",
        yellow: "#e7cb8d",
        blue: "#9cb5ff",
        magenta: "#c5a6ff",
        cyan: "#8dd7df",
        white: "#e8ebf7",
        brightBlack: "#6c748d",
        brightRed: "#ffadb8",
        brightGreen: "#b0f6e7",
        brightYellow: "#f4dda9",
        brightBlue: "#b7c8ff",
        brightMagenta: "#d8c1ff",
        brightCyan: "#abeaf1",
        brightWhite: "#ffffff",
      },
    });
    terminal.open(output);
    fitTerminal();
    terminal.writeln("\x1b[38;2;145;230;212mUNFL TERMINAL\x1b[0m  |  isolated Ubuntu development workspace");
    terminal.writeln("Start a session to open your shell. Your /workspace volume persists between sessions.");
    terminal.writeln("");

    terminal.onData((data) => {
      if (!running || !invoke) return;
      inputQueue = inputQueue
        .then(() => invoke("unfl_terminal_input", { input: data }))
        .catch((error) => showNotice("Input stream error", String(error), "error"));
    });

    if (listen) {
      unlistenOutput = await listen("unfl-terminal-output", (event) => {
        if (terminal && typeof event.payload === "string") terminal.write(event.payload);
      });
      unlistenExit = await listen("unfl-terminal-exited", () => {
        updateState("stopped");
        showNotice("Shell exited", "The Ubuntu shell session has closed. Start a new session to continue.", "ready");
      });
      unlistenOutputLimit = await listen("unfl-terminal-output-limit", (event) => {
        updateState("stopped");
        showNotice(
          "Terminal output limit reached",
          "This session exceeded the 16 MiB output limit and was stopped to protect the desktop app. Your workspace files remain available.",
          "error",
        );
      });
    }

    if (typeof ResizeObserver !== "undefined") {
      resizeObserver = new ResizeObserver(() => fitTerminal());
      resizeObserver.observe(output);
    } else {
      window.addEventListener("resize", fitTerminal);
    }
  }

  startButton.addEventListener("click", async () => {
    if (!invoke) {
      showNotice(
        "Desktop runtime required",
        "UNFL Terminal is a built-in feature of the installed UNFOLD desktop application. It does not launch a host terminal from this website.",
        "error",
      );
      return;
    }
    startButton.disabled = true;
    showNotice("Starting Ubuntu", "Connecting to the local Docker engine and creating your isolated UNFL workspace…");
    const size = measureTerminal();
    try {
      const message = await invoke("unfl_terminal_start", size);
      updateState("running");
      showNotice("Session started", message + " Package and internet access are disabled in this first release.", "running");
      terminal?.focus();
      fitTerminal();
    } catch (error) {
      updateState("stopped");
      showNotice("Could not start terminal", String(error), "error");
    }
  });

  stopButton.addEventListener("click", async () => {
    if (!invoke) return;
    stopButton.disabled = true;
    try {
      await invoke("unfl_terminal_stop");
      updateState("stopped");
      showNotice("Session stopped", "The Ubuntu container has been stopped. Files in /workspace remain in your local Docker volume.");
    } catch (error) {
      showNotice("Could not stop terminal", String(error), "error");
    }
  });

  window.addEventListener("beforeunload", () => {
    if (running && invoke) invoke("unfl_terminal_stop").catch(() => {});
    if (unlistenOutput) unlistenOutput();
    if (unlistenExit) unlistenExit();
    if (unlistenOutputLimit) unlistenOutputLimit();
    if (resizeObserver) resizeObserver.disconnect();
  });

  updateState("stopped");
  if (!invoke) {
    showNotice(
      "Desktop runtime required",
      "This terminal page is part of UNFOLD Desktop. Open it from the installed application to start an isolated Ubuntu shell.",
    );
    startButton.disabled = true;
  }
  setupTerminal().catch((error) => showNotice("Terminal setup failed", String(error), "error"));
})();
