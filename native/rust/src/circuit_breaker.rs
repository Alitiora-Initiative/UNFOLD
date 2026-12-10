use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::OnceLock;
use std::time::Instant;

const TIME_MASK: u64 = (1 << 40) - 1;
const OPEN: u64 = 1 << 23;
const HALF_OPEN: u64 = 1 << 22;
const FAILURE_MASK: u64 = (1 << 16) - 1;

fn monotonic_ms() -> u64 {
    static EPOCH: OnceLock<Instant> = OnceLock::new();
    EPOCH.get_or_init(Instant::now).elapsed().as_millis() as u64 & TIME_MASK
}

pub struct CircuitBreaker { state: AtomicU64, threshold: u64, open_ms: u64 }

impl CircuitBreaker {
    pub fn new(threshold: u64, open_ms: u64) -> Result<Self, String> {
        if threshold == 0 || threshold > FAILURE_MASK || open_ms == 0 || open_ms >= (1 << 39) {
            return Err("circuit breaker threshold or open duration is outside its packed state bounds".into());
        }
        Ok(Self { state: AtomicU64::new(0), threshold, open_ms })
    }

    pub fn allow_request(&self) -> bool {
        let now = monotonic_ms();
        let mut current = self.state.load(Ordering::Acquire);
        loop {
            let mode = current & (OPEN | HALF_OPEN);
            if mode == 0 { return true; }
            if mode == HALF_OPEN { return false; }
            let deadline = current >> 24;
            if now < deadline { return false; }
            let next = (now << 24) | HALF_OPEN | (current & FAILURE_MASK);
            match self.state.compare_exchange_weak(current, next, Ordering::AcqRel, Ordering::Acquire) {
                Ok(_) => return true,
                Err(observed) => current = observed,
            }
        }
    }

    pub fn record_success(&self) {
        let mut current = self.state.load(Ordering::Acquire);
        loop {
            if current & OPEN != 0 { return; }
            if current == 0 { return; }
            match self.state.compare_exchange_weak(current, 0, Ordering::AcqRel, Ordering::Acquire) {
                Ok(_) => return,
                Err(observed) => current = observed,
            }
        }
    }

    pub fn record_failure(&self) {
        let now = monotonic_ms();
        let mut current = self.state.load(Ordering::Acquire);
        loop {
            if current & OPEN != 0 { return; }
            let was_probe = current & HALF_OPEN != 0;
            let failures = ((current & FAILURE_MASK).saturating_add(1)).min(FAILURE_MASK);
            let next = if was_probe || failures >= self.threshold {
                (((now.saturating_add(self.open_ms)) & TIME_MASK) << 24) | OPEN | failures
            } else { failures };
            match self.state.compare_exchange_weak(current, next, Ordering::AcqRel, Ordering::Acquire) {
                Ok(_) => return,
                Err(observed) => current = observed,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn opens_after_threshold_and_allows_only_one_half_open_probe() {
        let breaker = CircuitBreaker::new(2, 10_000).expect("valid breaker");
        assert!(breaker.allow_request());
        breaker.record_failure();
        assert!(breaker.allow_request());
        breaker.record_failure();
        assert!(!breaker.allow_request());
        let expired_state = OPEN | (monotonic_ms().saturating_sub(1) << 24) | 2;
        breaker.state.store(expired_state, Ordering::Release);
        assert!(breaker.allow_request());
        assert!(!breaker.allow_request());
        breaker.record_success();
        assert!(breaker.allow_request());
    }

    #[test]
    fn reopens_after_a_failed_probe() {
        let breaker = CircuitBreaker::new(1, 10_000).expect("valid breaker");
        breaker.record_failure();
        let expired_state = OPEN | (monotonic_ms().saturating_sub(1) << 24) | 1;
        breaker.state.store(expired_state, Ordering::Release);
        assert!(breaker.allow_request());
        breaker.record_failure();
        assert!(!breaker.allow_request());
    }
}
