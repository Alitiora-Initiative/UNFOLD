import test from "node:test";
import assert from "node:assert/strict";
import {
  TERMINAL_RECOVERY_KEY,
  clearLiveSession,
  clearTranscript,
  isNewOutputSequence,
  loadTerminalRecovery,
  persistTerminalRecovery,
} from "../../static/terminal-state.js";

function memoryStorage() {
  const values = new Map();
  return {
    getItem(key) { return values.get(key) ?? null; },
    setItem(key, value) { values.set(key, String(value)); },
    removeItem(key) { values.delete(key); },
  };
}

test("terminal recovery stores a validated session cursor and serialized screen", () => {
  const storage = memoryStorage();
  assert.equal(persistTerminalRecovery(storage, {
    sessionId: "0123456789abcdef0123456789abcdef",
    sequence: 17,
    snapshot: "\u001b[31mready\u001b[0m",
  }), true);
  assert.deepEqual(loadTerminalRecovery(storage), {
    sessionId: "0123456789abcdef0123456789abcdef",
    sequence: 17,
    snapshot: "\u001b[31mready\u001b[0m",
  });
});

test("invalid or corrupted recovery data never creates an attach target", () => {
  const storage = memoryStorage();
  storage.setItem(TERMINAL_RECOVERY_KEY, JSON.stringify({
    sessionId: "../../untrusted",
    sequence: -4,
    snapshot: "saved",
  }));
  assert.deepEqual(loadTerminalRecovery(storage), {
    sessionId: null,
    sequence: 0,
    snapshot: "saved",
  });
  storage.setItem(TERMINAL_RECOVERY_KEY, "{broken");
  assert.deepEqual(loadTerminalRecovery(storage), {
    sessionId: null,
    sequence: 0,
    snapshot: "",
  });
});

test("clear-live preserves the transcript and output sequence", () => {
  const storage = memoryStorage();
  persistTerminalRecovery(storage, {
    sessionId: "0123456789abcdef0123456789abcdef",
    sequence: 9,
    snapshot: "screen",
  });
  assert.equal(clearLiveSession(storage), true);
  assert.deepEqual(loadTerminalRecovery(storage), {
    sessionId: null,
    sequence: 9,
    snapshot: "screen",
  });
});

test("clear-transcript preserves an active session cursor", () => {
  const storage = memoryStorage();
  persistTerminalRecovery(storage, {
    sessionId: "0123456789abcdef0123456789abcdef",
    sequence: 11,
    snapshot: "screen",
  });
  assert.equal(clearTranscript(storage), true);
  assert.deepEqual(loadTerminalRecovery(storage), {
    sessionId: "0123456789abcdef0123456789abcdef",
    sequence: 11,
    snapshot: "",
  });
});

test("output cursor accepts only strictly increasing safe sequences", () => {
  assert.equal(isNewOutputSequence(10, 11), true);
  assert.equal(isNewOutputSequence(10, 10), false);
  assert.equal(isNewOutputSequence(10, 9), false);
  assert.equal(isNewOutputSequence(0, Number.MAX_SAFE_INTEGER + 1), false);
});
