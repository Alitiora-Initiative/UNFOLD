use std::{collections::HashMap, sync::{atomic::{AtomicU64, Ordering}, Arc, Mutex, OnceLock}, time::Instant};

const SCALE: u64 = 1_000;
const TOKEN_MASK: u64 = (1 << 24) - 1;
const TIME_MASK: u64 = (1 << 40) - 1;

fn monotonic_ms() -> u64 {
    static EPOCH: OnceLock<Instant> = OnceLock::new();
    EPOCH.get_or_init(Instant::now).elapsed().as_millis() as u64 & TIME_MASK
}

struct Bucket { state: AtomicU64 }

pub struct Limiter { buckets: Mutex<HashMap<String, Arc<Bucket>>>, rate_per_second: u64, capacity_milli: u64 }

impl Limiter {
    pub fn new(rate: u64, burst: u64) -> Result<Self, String> {
        let capacity_milli = burst.checked_mul(SCALE).ok_or("burst overflow")?;
        if rate == 0 || capacity_milli == 0 || capacity_milli > TOKEN_MASK { return Err("rate and burst must fit the bounded token bucket".into()); }
        Ok(Self { buckets: Mutex::new(HashMap::new()), rate_per_second: rate, capacity_milli })
    }

    pub fn allow(&self, owner: &str) -> bool {
        let bucket = {
            let mut map = self.buckets.lock().unwrap_or_else(|p| p.into_inner());
            if let Some(found) = map.get(owner) { Arc::clone(found) }
            else if map.len() < 100_000 {
                let created = Arc::new(Bucket { state: AtomicU64::new(self.capacity_milli) });
                map.insert(owner.to_owned(), Arc::clone(&created)); created
            } else { return false; }
        };
        let now = monotonic_ms();
        let mut old = bucket.state.load(Ordering::Relaxed);
        loop {
            let previous_time = old >> 24;
            let previous_tokens = old & TOKEN_MASK;
            let elapsed = now.wrapping_sub(previous_time) & TIME_MASK;
            let available = previous_tokens.saturating_add(elapsed.saturating_mul(self.rate_per_second)).min(self.capacity_milli);
            if available < SCALE { return false; }
            let next = (now << 24) | (available - SCALE);
            match bucket.state.compare_exchange_weak(old, next, Ordering::AcqRel, Ordering::Relaxed) {
                Ok(_) => return true,
                Err(observed) => old = observed,
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn token_bucket_is_atomic_per_subject_and_separate_between_subjects() {
        let limiter = Limiter::new(2, 2).expect("valid bucket");
        assert!(limiter.allow("owner-a"));
        assert!(limiter.allow("owner-a"));
        assert!(!limiter.allow("owner-a"));
        assert!(limiter.allow("owner-b"));
    }

    #[test]
    fn rejects_unbounded_burst() {
        assert!(Limiter::new(1, 20_000).is_err());
    }
}
