//! Bounded PTY output history used to reconnect the desktop terminal renderer.
use std::collections::VecDeque;

const MAX_REPLAY_BYTES: usize = 2 * 1024 * 1024;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ReplayChunk {
    pub sequence: u64,
    pub bytes: Vec<u8>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ReplaySnapshot {
    pub chunks: Vec<ReplayChunk>,
    pub oldest_sequence: u64,
    pub latest_sequence: u64,
    pub missed_output: bool,
    pub cursor_ahead: bool,
}

#[derive(Debug, Default)]
pub struct PtyReplayBuffer {
    chunks: VecDeque<ReplayChunk>,
    bytes: usize,
    latest_sequence: u64,
}

impl PtyReplayBuffer {
    pub fn push(&mut self, sequence: u64, bytes: Vec<u8>) {
        if sequence <= self.latest_sequence {
            return;
        }
        // Even an empty PTY frame consumes an output sequence. Keep the
        // authoritative cursor in sync with the renderer while retaining only
        // non-empty payloads in the bounded replay ring.
        self.latest_sequence = sequence;
        if bytes.is_empty() {
            return;
        }
        if bytes.len() > MAX_REPLAY_BYTES {
            self.chunks.clear();
            self.bytes = 0;
            return;
        }
        while self.bytes + bytes.len() > MAX_REPLAY_BYTES {
            if let Some(oldest) = self.chunks.pop_front() {
                self.bytes = self.bytes.saturating_sub(oldest.bytes.len());
            } else {
                break;
            }
        }
        self.bytes += bytes.len();
        self.chunks.push_back(ReplayChunk { sequence, bytes });
    }

    pub fn snapshot_after(&self, after_sequence: u64) -> ReplaySnapshot {
        let oldest_sequence = self
            .chunks
            .front()
            .map(|chunk| chunk.sequence)
            .unwrap_or_else(|| self.latest_sequence.saturating_add(1));
        let cursor_ahead = after_sequence > self.latest_sequence;
        let missed_output = after_sequence < oldest_sequence.saturating_sub(1)
            || cursor_ahead;
        let chunks = self
            .chunks
            .iter()
            .filter(|chunk| chunk.sequence > after_sequence)
            .cloned()
            .collect();
        ReplaySnapshot {
            chunks,
            oldest_sequence,
            latest_sequence: self.latest_sequence,
            missed_output,
            cursor_ahead,
        }
    }

    pub fn retained_bytes(&self) -> usize {
        self.bytes
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reconnect_replays_only_output_after_the_renderer_cursor() {
        let mut buffer = PtyReplayBuffer::default();
        buffer.push(1, b"first".to_vec());
        buffer.push(2, b"second".to_vec());
        let snapshot = buffer.snapshot_after(1);
        assert!(!snapshot.missed_output);
        assert!(!snapshot.cursor_ahead);
        assert_eq!(snapshot.latest_sequence, 2);
        assert_eq!(
            snapshot.chunks,
            vec![ReplayChunk {
                sequence: 2,
                bytes: b"second".to_vec(),
            }]
        );
    }

    #[test]
    fn bounded_history_reports_when_a_renderer_cursor_fell_behind() {
        let mut buffer = PtyReplayBuffer::default();
        for sequence in 1..=160 {
            buffer.push(sequence, vec![b'x'; 16 * 1024]);
        }
        assert!(buffer.retained_bytes() <= MAX_REPLAY_BYTES);
        let snapshot = buffer.snapshot_after(1);
        assert!(snapshot.missed_output);
        assert!(!snapshot.cursor_ahead);
        assert!(snapshot.oldest_sequence > 1);
        assert_eq!(snapshot.latest_sequence, 160);
        assert_eq!(
            snapshot.chunks.first().unwrap().sequence,
            snapshot.oldest_sequence
        );
    }

    #[test]
    fn duplicate_or_empty_output_does_not_corrupt_replay_order() {
        let mut buffer = PtyReplayBuffer::default();
        buffer.push(2, b"second".to_vec());
        buffer.push(2, b"duplicate".to_vec());
        buffer.push(3, Vec::new());
        assert_eq!(buffer.snapshot_after(0).chunks.len(), 1);
        assert_eq!(buffer.snapshot_after(0).latest_sequence, 3);
        assert!(!buffer.snapshot_after(3).missed_output);
    }

    #[test]
    fn renderer_cursor_ahead_of_native_session_is_reported_as_a_replay_gap() {
        let mut buffer = PtyReplayBuffer::default();
        buffer.push(1, b"one".to_vec());
        buffer.push(2, b"two".to_vec());

        let snapshot = buffer.snapshot_after(99);

        assert!(snapshot.missed_output);
        assert!(snapshot.cursor_ahead);
        assert_eq!(snapshot.oldest_sequence, 1);
        assert_eq!(snapshot.latest_sequence, 2);
        assert!(snapshot.chunks.is_empty());
    }

    #[test]
    fn empty_session_rejects_a_nonzero_recovery_cursor() {
        let buffer = PtyReplayBuffer::default();
        let snapshot = buffer.snapshot_after(1);

        assert!(snapshot.missed_output);
        assert!(snapshot.cursor_ahead);
        assert_eq!(snapshot.oldest_sequence, 1);
        assert_eq!(snapshot.latest_sequence, 0);
        assert!(snapshot.chunks.is_empty());
    }
}
