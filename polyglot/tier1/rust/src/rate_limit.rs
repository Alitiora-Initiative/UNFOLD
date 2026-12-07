use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

const TOKEN_SCALE: u128 = 1_000_000;
const NANOS_PER_SECOND: u128 = 1_000_000_000;

struct Bucket {
    available: u128,
    updated_at: Instant,
}

pub struct TokenBucket {
    capacity: u128,
    refill_per_second: u128,
    max_owners: usize,
    idle_ttl: Duration,
    buckets: Mutex<HashMap<String, Bucket>>,
}

impl TokenBucket {
    pub fn new(capacity: u64, refill_per_second: u64, max_owners: usize) -> Self {
        assert!(capacity > 0 && refill_per_second > 0 && max_owners > 0);
        Self {
            capacity: u128::from(capacity) * TOKEN_SCALE,
            refill_per_second: u128::from(refill_per_second) * TOKEN_SCALE,
            max_owners,
            idle_ttl: Duration::from_secs(900),
            buckets: Mutex::new(HashMap::new()),
        }
    }

    pub fn consume(&self, owner: &str, cost: u64) -> bool {
        if owner.is_empty() || owner.len() > 256 || cost == 0 { return false; }
        let now = Instant::now();
        let mut buckets = self.buckets.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        if !buckets.contains_key(owner) && buckets.len() >= self.max_owners {
            buckets.retain(|_, bucket| now.duration_since(bucket.updated_at) < self.idle_ttl);
            if buckets.len() >= self.max_owners { return false; }
        }
        let bucket = buckets.entry(owner.to_owned()).or_insert(Bucket {
            available: self.capacity,
            updated_at: now,
        });
        let elapsed = now.duration_since(bucket.updated_at).as_nanos();
        let refill = elapsed.saturating_mul(self.refill_per_second) / NANOS_PER_SECOND;
        bucket.available = self.capacity.min(bucket.available.saturating_add(refill));
        bucket.updated_at = now;
        let required = u128::from(cost).saturating_mul(TOKEN_SCALE);
        if bucket.available < required { return false; }
        bucket.available -= required;
        true
    }

    pub fn owner_count(&self) -> usize {
        self.buckets.lock().unwrap_or_else(|poisoned| poisoned.into_inner()).len()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum BreakerState {
    Closed { failures: u32 },
    Open { until: Instant },
    HalfOpen { probe_in_flight: bool },
}

pub struct CircuitBreaker {
    threshold: u32,
    reset_after: Duration,
    state: Mutex<BreakerState>,
}

impl CircuitBreaker {
    pub fn new(threshold: u32, reset_after: Duration) -> Self {
        assert!(threshold > 0 && !reset_after.is_zero());
        Self {
            threshold,
            reset_after,
            state: Mutex::new(BreakerState::Closed { failures: 0 }),
        }
    }

    pub fn permit(&self) -> bool {
        let mut state = self.state.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        match *state {
            BreakerState::Closed { .. } => true,
            BreakerState::Open { until } if Instant::now() >= until => {
                *state = BreakerState::HalfOpen { probe_in_flight: true };
                true
            }
            BreakerState::Open { .. } => false,
            BreakerState::HalfOpen { probe_in_flight: false } => {
                *state = BreakerState::HalfOpen { probe_in_flight: true };
                true
            }
            BreakerState::HalfOpen { probe_in_flight: true } => false,
        }
    }

    pub fn success(&self) {
        *self.state.lock().unwrap_or_else(|p| p.into_inner()) = BreakerState::Closed { failures: 0 };
    }

    pub fn failure(&self) {
        let mut state = self.state.lock().unwrap_or_else(|p| p.into_inner());
        let failures = match *state {
            BreakerState::Closed { failures } => failures.saturating_add(1),
            BreakerState::HalfOpen { .. } | BreakerState::Open { .. } => self.threshold,
        };
        *state = if failures >= self.threshold {
            BreakerState::Open { until: Instant::now() + self.reset_after }
        } else {
            BreakerState::Closed { failures }
        };
    }

    pub fn abandon_probe(&self) {
        let mut state = self.state.lock().unwrap_or_else(|p| p.into_inner());
        if *state == (BreakerState::HalfOpen { probe_in_flight: true }) {
            *state = BreakerState::HalfOpen { probe_in_flight: false };
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_bucket_is_owner_scoped_and_capacity_bounded() {
        let bucket = TokenBucket::new(2, 1, 4);
        assert!(bucket.consume("tenant-a", 2));
        assert!(!bucket.consume("tenant-a", 1));
        assert!(bucket.consume("tenant-b", 2));
        assert_eq!(bucket.owner_count(), 2);
    }

    #[test]
    fn breaker_requires_a_single_half_open_probe() {
        let breaker = CircuitBreaker::new(1, Duration::from_millis(10));
        assert!(breaker.permit());
        breaker.failure();
        assert!(!breaker.permit());
        std::thread::sleep(Duration::from_millis(12));
        assert!(breaker.permit());
        assert!(!breaker.permit());
        breaker.success();
        assert!(breaker.permit());
    }
}
