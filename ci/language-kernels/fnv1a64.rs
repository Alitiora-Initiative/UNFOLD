use std::io::{self, Read};

fn fnv1a64(data: &[u8]) -> u64 {
    let mut hash: u64 = 14_695_981_039_346_656_037;
    for byte in data {
        hash ^= u64::from(*byte);
        hash = hash.wrapping_mul(1_099_511_628_211);
    }
    hash
}

fn main() {
    let mut buffer = Vec::new();
    io::stdin().read_to_end(&mut buffer).expect("read");
    println!("{:016x}", fnv1a64(&buffer));
}
