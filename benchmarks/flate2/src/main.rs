mod rucks_rt;

use miniz_oxide::deflate::compress_to_vec;
use miniz_oxide::inflate::decompress_to_vec;

const DATA_SIZE: usize = 1 << 20; // 1 MB

fn main() {
    // Generate text-like data — same pattern as the C miniz benchmark
    let words: &[&[u8]] = &[
        b"the ", b"quick ", b"brown ", b"fox ", b"jumps ", b"over ",
        b"lazy ", b"dog ", b"and ", b"then ", b"runs ", b"back ",
        b"to ", b"start ", b"again ", b"while ", b"counting ",
    ];
    let mut original = Vec::with_capacity(DATA_SIZE);
    let mut seed: u32 = 42;
    while original.len() < DATA_SIZE {
        seed = seed.wrapping_mul(1103515245).wrapping_add(12345);
        let w = words[((seed >> 16) as usize) % words.len()];
        let remaining = DATA_SIZE - original.len();
        let len = std::cmp::min(w.len(), remaining);
        original.extend_from_slice(&w[..len]);
    }

    // Compress (level 6 = default)
    let compressed = compress_to_vec(&original, 6);
    eprintln!("original:   {} bytes", DATA_SIZE);
    eprintln!("compressed: {} bytes ({:.1}%)",
              compressed.len(), 100.0 * compressed.len() as f64 / DATA_SIZE as f64);

    // Decompress
    let decompressed = decompress_to_vec(&compressed).expect("decompress failed");

    // Verify
    assert_eq!(original, decompressed, "data mismatch!");
    eprintln!("round-trip: OK\n");

    // Report
    eprintln!("=== global counters ===");
    rucks_rt::report();
}
