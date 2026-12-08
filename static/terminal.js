(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const output = $("terminal-output");
  const status = $("terminal-status");
  const statusText = $("terminal-status-text");
  const startButton = $("terminal-start");
  const interruptButton = $("terminal-interrupt");
  const closeButton = $("terminal-close");
  const clearButton = $("terminal-clear");
  const input = $("terminal-input");
  const sendButton = $("terminal-send");
  const form = $("terminal-form");

  let sessionId = null;
  let streamChannel = null;
  let pendingOutputAcks = [];
  let pendingTerminalEvent = null;
  let decoder = new TextDecoder("utf-8");
  let resizeObserver = null;
  let resizeQueued = false;
  const MAX_OUTPUT_CHARS = 250000;

  function setStatus(message, kind = "") {
    statusText.textContent = message;
    status.classList.toggle("live", kind === "live");
    status.classList.toggle("error", kind === "error");
  }

  function appendOutput(value) {
    const clean = String(value)
      .replace(/\u001b\[[0-?]*[ -/]*[@-~]/g, "")
      .replace(/\u001b\][^\u0007]*(?:\u0007|\u001b\\\\)/g, "");
    output.textContent += clean;
    if (output.textContent.length > MAX_OUTPUT_CHARS) {
      output.textContent = output.textContent.slice(-MAX_OUTPUT_CHARS);
    }
    output.scrollTop = output.scrollHeight;
  }

  function acknowledgeOutput(sequence) {
    if (!Number.isSafeInteger(sequence) || sequence < 1) return;
    if (!sessionId) {
      pendingOutputAcks.push(sequence);
      return;
    }
    void tauriCore().invoke("pty_ack_output", { sessionId, sequence }).catch(() => {
      // The session may close between output delivery and its acknowledgement.
    });
  }

  function setConnected(connected) {
    startButton.disabled = connected;
    interruptButton.disabled = !connected;
    closeButton.disabled = !connected;
    input.disabled = !connected;
    sendButton.disabled = !connected;
    if (connected) input.focus();
  }

  function finishSession(event) {
    if (event.kind === "exit") {
      appendOutput(decoder.decode());
      appendOutput("\n[PTY exited: " + (event.status || (event.success ? "success" : "failed")) + "]\n");
      setStatus("SESSION ENDED", "");
    } else {
      appendOutput("\n[PTY error: " + (event.message || "unknown error") + "]\n");
      setStatus("SESSION ERROR", "error");
    }
    sessionId = null;
    streamChannel = null;
    pendingOutputAcks = [];
    pendingTerminalEvent = null;
    setConnected(false);
  }

  function tauriCore() {
    const core = window.__TAURI__?.core;
    if (!core || typeof core.invoke !== "function" || typeof core.Channel !== "function") {
      throw new Error("The native terminal is available inside the UNFOLD desktop application. Open this page from the desktop host.");
    }
    return core;
  }

  function updateSize() {
    if (!sessionId || resizeQueued) return;
    resizeQueued = true;
    requestAnimationFrame(async () => {
      resizeQueued = false;
      const rect = output.getBoundingClientRect();
      const rows = Math.max(10, Math.min(100, Math.floor((rect.height - 28) / 19)));
      const columns = Math.max(40, Math.min(300, Math.floor((rect.width - 40) / 7.8)));
      try {
        await tauriCore().invoke("pty_resize", { sessionId, rows, columns });
      } catch (_) {
        // Session completion can race a final browser resize.
      }
    });
  }

  async function startSession() {
    if (sessionId) return;
    startButton.disabled = true;
    pendingOutputAcks = [];
    pendingTerminalEvent = null;
    decoder = new TextDecoder("utf-8");
    setStatus("CONNECTING TO CORE", "");
    appendOutput("\nConnecting to the UNFOLD native daemon…\n");
    try {
      const core = tauriCore();
      streamChannel = new core.Channel();
      streamChannel.onmessage = (event) => {
        if (!event || typeof event.kind !== "string") return;
        if (event.kind === "output") {
          const bytes = new Uint8Array(event.bytes || []);
          appendOutput(decoder.decode(bytes, { stream: true }));
          acknowledgeOutput(event.sequence);
        } else if (event.kind === "exit" || event.kind === "error") {
          // A very short-lived shell may finish before pty_open returns its ID.
          if (!sessionId) {
            pendingTerminalEvent = event;
            return;
          }
          finishSession(event);
        }
      };
      sessionId = await core.invoke("pty_open", {
        rows: 28,
        columns: 100,
        onEvent: streamChannel
      });
      const acknowledgements = pendingOutputAcks;
      pendingOutputAcks = [];
      acknowledgements.forEach(acknowledgeOutput);
      if (pendingTerminalEvent) {
        finishSession(pendingTerminalEvent);
        return;
      }
      setConnected(true);
      setStatus("PTY SESSION ACTIVE", "live");
      appendOutput("[Connected. Commands run inside the managed sandbox workspace.]\n");
      updateSize();
    } catch (error) {
      sessionId = null;
      streamChannel = null;
      pendingOutputAcks = [];
      pendingTerminalEvent = null;
      setConnected(false);
      setStatus("SESSION UNAVAILABLE", "error");
      appendOutput("\n[Could not start a sandboxed PTY: " + (error?.message || String(error)) + "]\n");
    }
  }

  async function sendBytes(bytes) {
    if (!sessionId) return;
    try {
      await tauriCore().invoke("pty_input", {
        sessionId,
        bytes: Array.from(bytes)
      });
    } catch (error) {
      appendOutput("\n[Input failed: " + (error?.message || String(error)) + "]\n");
    }
  }

  async function closeSession() {
    if (!sessionId) return;
    const closingId = sessionId;
    setStatus("CLOSING SESSION", "");
    closeButton.disabled = true;
    try {
      await tauriCore().invoke("pty_close", { sessionId: closingId });
    } catch (error) {
      appendOutput("\n[Close notice: " + (error?.message || String(error)) + "]\n");
    } finally {
      sessionId = null;
      streamChannel = null;
      pendingOutputAcks = [];
      pendingTerminalEvent = null;
      setConnected(false);
      setStatus("NOT CONNECTED", "");
    }
  }

  startButton.addEventListener("click", startSession);
  interruptButton.addEventListener("click", () => sendBytes(new Uint8Array([3])));
  closeButton.addEventListener("click", closeSession);
  clearButton.addEventListener("click", () => {
    output.textContent = "";
    decoder = new TextDecoder("utf-8");
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!sessionId) return;
    const line = input.value;
    input.value = "";
    if (!line.trim()) {
      await sendBytes(new Uint8Array([13]));
      return;
    }
    await sendBytes(new TextEncoder().encode(line + "\r"));
  });

  input.addEventListener("keydown", (event) => {
    if (event.ctrlKey && event.key.toLowerCase() === "c") {
      event.preventDefault();
      void sendBytes(new Uint8Array([3]));
    }
  });

  if (typeof ResizeObserver === "function") {
    resizeObserver = new ResizeObserver(updateSize);
    resizeObserver.observe(output);
  } else {
    window.addEventListener("resize", updateSize);
  }

  window.addEventListener("pagehide", () => {
    if (sessionId) {
      try {
        void tauriCore().invoke("pty_close", { sessionId });
      } catch (_) {
        // The desktop process shutdown path also closes active daemon sessions.
      }
    }
    if (resizeObserver) resizeObserver.disconnect();
  });

  setConnected(false);
  if (!window.__TAURI__?.core) {
    setStatus("DESKTOP HOST REQUIRED", "error");
    appendOutput("\nThis page is a native desktop capability and cannot open a shell in a normal browser.\n");
  }
})();
