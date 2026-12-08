export const TERMINAL_RECOVERY_KEY = "unfold.terminal.recovery.v1";
export const MAX_TERMINAL_SNAPSHOT_CHARS = 1_000_000;

const SESSION_ID_PATTERN = /^[a-f0-9]{32}$/i;

export function loadTerminalRecovery(storage) {
  try {
    const raw = storage.getItem(TERMINAL_RECOVERY_KEY);
    if (!raw) return { sessionId: null, sequence: 0, snapshot: "" };
    const value = JSON.parse(raw);
    const sessionId = typeof value.sessionId === "string" && SESSION_ID_PATTERN.test(value.sessionId)
      ? value.sessionId
      : null;
    const sequence = Number.isSafeInteger(value.sequence) && value.sequence >= 0
      ? value.sequence
      : 0;
    const snapshot = typeof value.snapshot === "string" && value.snapshot.length <= MAX_TERMINAL_SNAPSHOT_CHARS
      ? value.snapshot
      : "";
    return { sessionId, sequence, snapshot };
  } catch (_) {
    return { sessionId: null, sequence: 0, snapshot: "" };
  }
}

export function persistTerminalRecovery(storage, recovery) {
  if (!recovery || (recovery.sessionId !== null && !SESSION_ID_PATTERN.test(recovery.sessionId))) {
    return false;
  }
  if (!Number.isSafeInteger(recovery.sequence) || recovery.sequence < 0) return false;
  if (typeof recovery.snapshot !== "string" || recovery.snapshot.length > MAX_TERMINAL_SNAPSHOT_CHARS) {
    return false;
  }
  try {
    storage.setItem(TERMINAL_RECOVERY_KEY, JSON.stringify({
      version: 1,
      sessionId: recovery.sessionId,
      sequence: recovery.sequence,
      snapshot: recovery.snapshot,
    }));
    return true;
  } catch (_) {
    return false;
  }
}

export function clearLiveSession(storage) {
  const current = loadTerminalRecovery(storage);
  return persistTerminalRecovery(storage, { ...current, sessionId: null });
}

export function clearTranscript(storage) {
  const current = loadTerminalRecovery(storage);
  return persistTerminalRecovery(storage, { ...current, snapshot: "" });
}

export function isNewOutputSequence(lastSequence, incomingSequence) {
  return Number.isSafeInteger(incomingSequence)
    && incomingSequence > 0
    && incomingSequence > lastSequence;
}
