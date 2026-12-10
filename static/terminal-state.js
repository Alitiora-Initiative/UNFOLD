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


/**
 * Reconcile a persisted renderer cursor with the native PTY's authoritative
 * retained-history window after a replay-gap notification.
 *
 * If the renderer fell behind, return the sequence immediately before the
 * oldest retained chunk so that chunk is accepted. If the renderer cursor is
 * ahead of the live PTY, clamp it to the PTY's latest sequence so future output
 * is not suppressed indefinitely.
 */
export function reconcileReplayGapCursor(currentSequence, oldestSequence, latestSequence) {
  const current = Number.isSafeInteger(currentSequence) && currentSequence >= 0
    ? currentSequence
    : 0;
  const oldest = Number.isSafeInteger(oldestSequence) && oldestSequence >= 1
    ? oldestSequence
    : 1;
  // A malformed latest-sequence value invalidates the replay window.
  // Keep the sanitized renderer cursor unchanged rather than moving it using
  // an untrusted oldest-sequence value.
  if (!Number.isSafeInteger(latestSequence) || latestSequence < 0) {
    return current;
  }
  const latest = latestSequence;

  if (current > latest) return latest;
  return Math.max(current, oldest - 1);
}
