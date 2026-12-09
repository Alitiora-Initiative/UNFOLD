import { Terminal } from "@xterm/xterm";
import { FitAddon } from "@xterm/addon-fit";
import { SerializeAddon } from "@xterm/addon-serialize";
import {
  clearLiveSession,
  clearTranscript,
  isNewOutputSequence,
  loadTerminalRecovery,
  persistTerminalRecovery,
} from "./terminal-state.js";

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const container = $("terminal-emulator");
  const status = $("terminal-status");
  const statusText = $("terminal-status-text");
  const startButton = $("terminal-start");
  const interruptButton = $("terminal-interrupt");
  const closeButton = $("terminal-close");
  const clearButton = $("terminal-clear");

  const MAX_INPUT_BYTES = 16 * 1024;
  const MAX_PASTE_BYTES = 256 * 1024;
  const MAX_SNAPSHOT_CHARS = 1_000_000;
  const encoder = new TextEncoder();

  const terminal = new Terminal({
    allowProposedApi: false,
    convertEol: false,
    cursorBlink: true,
    cursorStyle: "block",
    fontFamily: '"DM Mono", "Cascadia Mono", "SFMono-Regular", Consolas, monospace',
    fontSize: 13,
    lineHeight: 1.35,
    scrollback: 1000,
    theme: {
      background: "#090b10",
      foreground: "#d7d9e5",
      cursor: "#93e2c4",
      cursorAccent: "#090b10",
      selectionBackground: "#7567a766",
      black: "#11131a",
      red: "#e58a94",
      green: "#83d6ad",
      yellow: "#e3c58d",
      blue: "#8da9ee",
      magenta: "#c29af1",
      cyan: "#83d5df",
      white: "#d7d9e5",
      brightBlack: "#676b7c",
      brightRed: "#f29aa4",
      brightGreen: "#9ee9c3",
      brightYellow: "#f0d49b",
      brightBlue: "#a8bcf5",
      brightMagenta: "#d3b1fa",
      brightCyan: "#a3e9ee",
      brightWhite: "#ffffff",
    },
  });
  const fitAddon = new FitAddon();
  const serializeAddon = new SerializeAddon();
  terminal.loadAddon(fitAddon);
  terminal.loadAddon(serializeAddon);
  terminal.open(container);

  let sessionId = null;
  let streamChannel = null;
  let pendingEvents = [];
  let lastOutputSequence = 0;
  let resizeObserver = null;
  let resizeQueued = false;
  let connecting = false;

  function setStatus(message, kind = "") {
    statusText.textContent = message;
    status.classList.toggle("live", kind === "live");
    status.classList.toggle("error", kind === "error");
  }

  function tauriCore() {
    const core = window.__TAURI__?.core;
    if (!core || typeof core.invoke !== "function" || typeof core.Channel !== "function") {
      throw new Error("The native terminal is available inside the UNFOLD desktop application. Open this page from the desktop host.");
    }
    return core;
  }

  function setConnected(connected) {
    startButton.disabled = connected || connecting;
    interruptButton.disabled = !connected;
    closeButton.disabled = !connected;
    if (connected) terminal.focus();
  }

  function captureSnapshot() {
    let snapshot = serializeAddon.serialize({ scrollback: 1000 });
    if (snapshot.length > MAX_SNAPSHOT_CHARS) {
      snapshot = serializeAddon.serialize({ scrollback: 200 });
    }
    if (snapshot.length > MAX_SNAPSHOT_CHARS) {
      throw new Error("The terminal transcript is too large to save safely.");
    }
    return snapshot;
  }

  function saveRecovery(sequence = lastOutputSequence) {
    if (!sessionId) return true;
    try {
      const snapshot = captureSnapshot();
      const saved = persistTerminalRecovery(localStorage, {
        sessionId,
        sequence,
        snapshot,
      });
      if (!saved) throw new Error("local transcript storage is unavailable");
      lastOutputSequence = sequence;
      return true;
    } catch (error) {
      setStatus("TRANSCRIPT STORAGE FULL", "error");
      return false;
    }
  }

  function acknowledgeOutput(sequence) {
    if (!sessionId || !Number.isSafeInteger(sequence) || sequence < 1) return;
    void tauriCore().invoke("pty_ack_output", { sessionId, sequence }).catch(() => {
      // Session close and renderer recovery may race the final acknowledgement.
    });
  }

  function handleOutput(event) {
    const sequence = Number(event.sequence);
    if (!Number.isSafeInteger(sequence) || sequence < 1) return;
    if (!isNewOutputSequence(lastOutputSequence, sequence)) {
      acknowledgeOutput(sequence);
      return;
    }

    const bytes = new Uint8Array(event.bytes || []);
    terminal.write(bytes, () => {
      // Commit the screen snapshot before acknowledging the native output.
      // If the webview reloads, replay starts after the last durable sequence.
      if (saveRecovery(sequence)) {
        acknowledgeOutput(sequence);
      }
    });
  }

  function finishSession(event) {
    const message = event.kind === "exit"
      ? `\r\n[PTY exited: ${event.status || (event.success ? "success" : "failed")} / code ${event.exit_code}]\r\n`
      : `\r\n[PTY session error: ${event.message || "unknown error"}]\r\n`;
    terminal.write(message, () => {
      saveRecovery(lastOutputSequence);
      clearLiveSession(localStorage);
      sessionId = null;
      streamChannel = null;
      pendingEvents = [];
      connecting = false;
      setConnected(false);
      setStatus(event.kind === "exit" ? "SESSION ENDED" : "SESSION ERROR", event.kind === "error" ? "error" : "");
    });
  }

  function handleEvent(event) {
    if (!event || typeof event.kind !== "string") return;
    if (event.kind === "output") {
      handleOutput(event);
    } else if (event.kind === "replay_gap") {
      const oldest = Number(event.oldest_sequence) || 1;
      const latest = Number(event.latest_sequence);
      if (Number.isSafeInteger(latest) && latest >= 0) {
        // The native session is authoritative. A local cursor can be stale or
        // corrupted; never let a cursor beyond the live session suppress new
        // output. When history fell behind, resume immediately before the
        // oldest retained chunk so the host's replay follows this event.
        lastOutputSequence = lastOutputSequence > latest
          ? latest
          : Math.max(lastOutputSequence, oldest - 1);
      } else {
        lastOutputSequence = Math.max(lastOutputSequence, oldest - 1);
      }
      terminal.write(`\r\n[Recovery note: output before sequence ${oldest} is no longer in the bounded replay buffer.]\r\n`);
      saveRecovery(lastOutputSequence);
    } else if (event.kind === "exit" || event.kind === "error") {
      finishSession(event);
    }
  }

  function createEventChannel() {
    const core = tauriCore();
    const channel = new core.Channel();
    channel.onmessage = (event) => {
      if (!sessionId) {
        if (pendingEvents.length < 32) pendingEvents.push(event);
        return;
      }
      handleEvent(event);
    };
    return channel;
  }

  function drainPendingEvents() {
    const events = pendingEvents;
    pendingEvents = [];
    for (const event of events) handleEvent(event);
  }

  async function sendBytes(bytes) {
    if (!sessionId || !bytes.length) return;
    if (bytes.length > MAX_PASTE_BYTES) {
      terminal.write("\r\n[Paste rejected: input is larger than 256 KiB.]\r\n");
      return;
    }
    try {
      for (let offset = 0; offset < bytes.length; offset += MAX_INPUT_BYTES) {
        const chunk = bytes.slice(offset, offset + MAX_INPUT_BYTES);
        await tauriCore().invoke("pty_input", {
          sessionId,
          bytes: Array.from(chunk),
        });
      }
    } catch (error) {
      terminal.write(`\r\n[Input failed: ${error?.message || String(error)}]\r\n`);
    }
  }

  function fitTerminal() {
    if (resizeQueued) return;
    resizeQueued = true;
    requestAnimationFrame(async () => {
      resizeQueued = false;
      try {
        fitAddon.fit();
        if (sessionId) {
          await tauriCore().invoke("pty_resize", {
            sessionId,
            rows: terminal.rows,
            columns: terminal.cols,
          });
        }
      } catch (_) {
        // The terminal can be hidden or closing during a resize.
      }
    });
  }

  async function startSession() {
    if (sessionId || connecting) return;
    connecting = true;
    lastOutputSequence = 0;
    setConnected(false);
    pendingEvents = [];
    setStatus("STARTING SANDBOXED PTY", "");
    terminal.writeln("");
    terminal.writeln("[Starting a new native PTY session…]");
    try {
      const core = tauriCore();
      streamChannel = createEventChannel();
      fitAddon.fit();
      const opened = await core.invoke("pty_open", {
        rows: terminal.rows,
        columns: terminal.cols,
        onEvent: streamChannel,
      });
      sessionId = opened;
      connecting = false;
      saveRecovery(lastOutputSequence);
      setConnected(true);
      setStatus("PTY SESSION ACTIVE", "live");
      terminal.writeln("[Connected. Input is sent directly to the managed pseudo-terminal.]");
      drainPendingEvents();
      fitTerminal();
    } catch (error) {
      sessionId = null;
      streamChannel = null;
      pendingEvents = [];
      connecting = false;
      setConnected(false);
      setStatus("SESSION UNAVAILABLE", "error");
      terminal.writeln(`\r\n[Could not start a sandboxed PTY: ${error?.message || String(error)}]\r\n`);
    }
  }

  async function restoreSession() {
    const recovery = loadTerminalRecovery(localStorage);
    lastOutputSequence = recovery.sequence;
    if (recovery.snapshot) {
      terminal.write(recovery.snapshot);
    }
    if (!recovery.sessionId) {
      setConnected(false);
      setStatus("NOT CONNECTED", "");
      return;
    }

    connecting = true;
    sessionId = recovery.sessionId;
    setConnected(false);
    setStatus("REATTACHING TO PTY", "");
    try {
      streamChannel = createEventChannel();
      await tauriCore().invoke("pty_attach", {
        sessionId,
        afterSequence: lastOutputSequence,
        onEvent: streamChannel,
      });
      connecting = false;
      setConnected(true);
      setStatus("SESSION RESTORED", "live");
      terminal.writeln("\r\n[Reattached to the existing native PTY session.]");
      drainPendingEvents();
      fitTerminal();
    } catch (error) {
      sessionId = null;
      streamChannel = null;
      connecting = false;
      pendingEvents = [];
      clearLiveSession(localStorage);
      setConnected(false);
      setStatus("PREVIOUS SESSION ENDED", "error");
      terminal.writeln(`\r\n[The previous shell is no longer active. Its saved transcript was restored. ${error?.message || ""}]\r\n`);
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
      terminal.writeln(`\r\n[Close notice: ${error?.message || String(error)}]\r\n`);
      clearLiveSession(localStorage);
    } finally {
      saveRecovery(lastOutputSequence);
      clearLiveSession(localStorage);
      sessionId = null;
      streamChannel = null;
      pendingEvents = [];
      connecting = false;
      setConnected(false);
      setStatus("NOT CONNECTED", "");
    }
  }

  terminal.onData((data) => {
    void sendBytes(encoder.encode(data));
  });
  terminal.onBinary((data) => {
    const bytes = Uint8Array.from(data, (char) => char.charCodeAt(0));
    void sendBytes(bytes);
  });

  startButton.addEventListener("click", () => void startSession());
  interruptButton.addEventListener("click", () => void sendBytes(new Uint8Array([3])));
  closeButton.addEventListener("click", () => void closeSession());
  clearButton.addEventListener("click", () => {
    terminal.clear();
    clearTranscript(localStorage);
    saveRecovery(lastOutputSequence);
    terminal.focus();
  });

  if (typeof ResizeObserver === "function") {
    resizeObserver = new ResizeObserver(fitTerminal);
    resizeObserver.observe(container);
  } else {
    window.addEventListener("resize", fitTerminal);
  }

  window.addEventListener("pagehide", () => {
    // Do not close the PTY on webview navigation/reload. The Tauri host owns
    // the session and can attach a new renderer to it. Application shutdown
    // still closes sessions in the native host lifecycle hook.
    saveRecovery(lastOutputSequence);
    if (resizeObserver) resizeObserver.disconnect();
  });

  setConnected(false);
  if (!window.__TAURI__?.core) {
    setStatus("DESKTOP HOST REQUIRED", "error");
    terminal.writeln("This page is a native desktop capability and cannot open a shell in a normal browser.");
    return;
  }
  void restoreSession();
})();
