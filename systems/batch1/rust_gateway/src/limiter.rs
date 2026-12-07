use std::collections::HashMap;
use std::sync::Mutex;
use std::time::{Duration, Instant};

const MICROTOKENS: u128 = 1_000_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LimitDecision {
    Allowed { remaining_tokens: u64 },
    Denied { retry_after: Duration },
}

struct Bucket {
    available_microtokens: u128,
    refill_remainder: u128,
    last_refill: Instant,
    last_seen: Instant,
}

pub struct TokenBucketLimiter {
    capacity: u64,
    refill_per_second: u64,
    max_identities: usize,
    idle_ttl: Duration,
    buckets: Mutex<HashMap<String, Bucket>>,
}

impl TokenBucketLimiter {
    pub fn new(capacity: u64, refill_per_second: u64, max_identities: usize) -> Result<Self, String> {
        if capacity == 0 || refill_per_second == 0 || max_identities == 0
            || capacity > 1_000_000 || refill_per_second > 1_000_000
        {
            return Err("invalid token-bucket configuration".into());
        }
        Ok(Self {
            capacity,
            refill_per_second,
            max_identities,
            idle_ttl: Duration::from_secs(3600),
            buckets: Mutex::new(HashMap::new()),
        })
    }

    pub fn consume(&self, identity: &str, cost: u64) -> Result<LimitDecision, String> {
        if identity.is_empty() || identity.len() > 255 || cost == 0 || cost > self.capacity {
            return Err("invalid token-bucket identity or cost".into());
        }
        let now = Instant::now();
        let mut buckets = self.buckets.lock().map_err(|_| "token-bucket lock poisoned")?;
        if !buckets.contains_key(identity) {
            if buckets.len() >= self.max_identities {
                buckets.retain(|_, bucket| now.duration_since(bucket.last_seen) < self.idle_ttl);
            }
            if buckets.len() >= self.max_identities {
                return Err("token-bucket identity capacity reached".into());
            }
            buckets.insert(identity.to_string(), Bucket {
                available_microtokens: self.capacity as u128 * MICROTOKENS,
                refill_remainder: 0,
                last_refill: now,
                last_seen: now,
            });
        }
        let bucket = buckets.get_mut(identity).ok_or("token-bucket allocation failed")?;
        let elapsed = now.duration_since(bucket.last_refill).as_nanos();
        let refill_numerator = elapsed
            .saturating_mul(self.refill_per_second as u128)
            .saturating_mul(MICROTOKENS)
            .saturating_add(bucket.refill_remainder);
        let refill = refill_numerator / 1_000_000_000;
        bucket.refill_remainder = refill_numerator % 1_000_000_000;
        let maximum = self.capacity as u128 * MICROTOKENS;
        let refilled = bucket.available_microtokens.saturating_add(refill);
        if refilled >= maximum {
            bucket.available_microtokens = maximum;
            bucket.refill_remainder = 0;
        } else {
            bucket.available_microtokens = refilled;
        }
        bucket.last_refill = now;
        bucket.last_seen = now;

        let cost_microtokens = cost as u128 * MICROTOKENS;
        if bucket.available_microtokens >= cost_microtokens {
            bucket.available_microtokens -= cost_microtokens;
            Ok(LimitDecision::Allowed {
                remaining_tokens: (bucket.available_microtokens / MICROTOKENS) as u64,
            })
        } else {
            let missing = cost_microtokens - bucket.available_microtokens;
            let refill_rate_microtokens = (self.refill_per_second as u128)
                .saturating_mul(MICROTOKENS);
            let nanos = missing.saturating_mul(1_000_000_000)
                .div_ceil(refill_rate_microtokens);
            Ok(LimitDecision::Denied {
                retry_after: Duration::from_nanos(nanos.min(u64::MAX as u128) as u64),
            })
        }
    }

    pub fn identity_count(&self) -> Result<usize, String> {
        self.buckets.lock().map(|buckets| buckets.len())
            .map_err(|_| "token-bucket lock poisoned".into())
    }
}

#[cfg(test)]
mod tests {
    use super::{LimitDecision, TokenBucketLimiter};
    use std::time::Duration;

    #[test]
    fn enforces_capacity_and_reports_retry_time() {
        let limiter = TokenBucketLimiter::new(2, 1, 10).unwrap();
        assert!(matches!(limiter.consume("tenant-1", 1).unwrap(), LimitDecision::Allowed { .. }));
        assert!(matches!(limiter.consume("tenant-1", 1).unwrap(), LimitDecision::Allowed { .. }));
        match limiter.consume("tenant-1", 1).unwrap() {
            LimitDecision::Denied { retry_after } => assert!(retry_after <= Duration::from_secs(1)),
            _ => panic!("third request must be rejected"),
        }
    }

    #[test]
    fn identity_cardinality_is_bounded() {
        let limiter = TokenBucketLimiter::new(1, 1, 1).unwrap();
        limiter.consume("tenant-1", 1).unwrap();
        assert!(limiter.consume("tenant-2", 1).is_err());
    }

    #[test]
    fn rejects_invalid_costs() {
        let limiter = TokenBucketLimiter::new(5, 1, 10).unwrap();
        assert!(limiter.consume("", 1).is_err());
        assert!(limiter.consume("tenant-1", 6).is_err());
    }
}
