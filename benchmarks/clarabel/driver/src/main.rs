//! Synthetic-LP driver for the Clarabel benchmark.
//!
//! Generates a deterministic box-constrained LP with random sparse coupling
//! rows and solves it with Clarabel's default IPM:
//!
//!     min q'x   s.t.  x in [0,1]^n,  R x <= u
//!
//! (n box rows "x_j <= 1", n rows "x_j >= 0", and `coupling` random sparse
//! rows R x <= u). The random data comes from a fixed-seed xorshift so the
//! problem is bit-for-bit reproducible across builds and machines, which is
//! what lets the three variants of the benchmark (uninstrumented, direct,
//! deferred) be compared on identical work.
//!
//! The problem is a real LP for the IPM — it takes ~30-40 interior-point
//! iterations and a few seconds, i.e. a few hundred million loop iterations,
//! so per-iteration counting overhead is the dominant measured effect.
//!
//! Size is configurable via `CLARABEL_N` (default 3000) and `CLARABEL_COUPLING`
//! (default: n). Print the banner and the iteration log to stderr, and a
//! small machine-parseable report to stdout.
#![allow(non_snake_case)]
use clarabel::algebra::*;
use clarabel::solver::*;
use std::env;
use std::time::Instant;

/// Deterministic xorshift64* PRNG — reproducible problem across builds/runs.
struct Rng(u64);
impl Rng {
    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x >> 12;
        x ^= x << 25;
        x ^= x >> 27;
        self.0 = x;
        x.wrapping_mul(0x2545F4914F6CDD1D)
    }
    fn f64(&mut self) -> f64 {
        (self.next() >> 11) as f64 / (1u64 << 53) as f64
    }
}

fn main() {
    let n: usize = env::var("CLARABEL_N").ok()
        .and_then(|s| s.parse().ok()).unwrap_or(3000);
    let coupling: usize = env::var("CLARABEL_COUPLING").ok()
        .and_then(|s| s.parse().ok()).unwrap_or(n);
    let mut rng = Rng(42);

    // q: random in [-1, 1]
    let q: Vec<f64> = (0..n).map(|_| rng.f64() * 2.0 - 1.0).collect();

    // P = 0 (LP)
    let p = CscMatrix::<f64>::zeros((n, n));

    // A = [I; -I; R]:  m = 2n + coupling rows, n columns, CSC.
    let m = 2 * n + coupling;
    let mut colptr = Vec::with_capacity(n + 1);
    let mut rowval: Vec<usize> = Vec::new();
    let mut nzval: Vec<f64> = Vec::new();
    colptr.push(0);
    for j in 0..n {
        let col_start = rowval.len();
        rowval.push(j);                       // I row: x_j <= 1
        nzval.push(1.0);
        rowval.push(n + j);                   // -I row: x_j >= 0 (a·x <= 0)
        nzval.push(-1.0);
        // a few random coupling rows in the same column (no duplicates)
        let k = 1 + (rng.next() as usize % 6);
        for _ in 0..k {
            let r = 2 * n + (rng.next() as usize % coupling);
            if !rowval[col_start..].contains(&r) {
                rowval.push(r);
                nzval.push(rng.f64() * 2.0 - 1.0);
            }
        }
        colptr.push(rowval.len());
    }
    let a = CscMatrix::new(m, n, colptr, rowval, nzval);

    // b: 1 for the box rows (x_j <= 1 -> x_j + s = 1), 0 for the >= rows,
    // random for the coupling rows.
    let mut b = Vec::with_capacity(m);
    b.extend(std::iter::repeat(1.0).take(n));
    b.extend(std::iter::repeat(0.0).take(n));
    b.extend((0..coupling).map(|_| rng.f64()));

    let cones = [NonnegativeConeT(m)];

    let settings = DefaultSettingsBuilder::default()
        .verbose(false)
        .max_iter(100)
        .build()
        .unwrap();

    let mut solver = DefaultSolver::new(&p, &q, &a, &b, &cones, settings).unwrap();
    let t = Instant::now();
    solver.solve();
    let elapsed = t.elapsed();
    let sol = &solver.solution;

    println!("Clarabel n:          {}", n);
    println!("Clarabel rows:       {}", m);
    println!("Clarabel status:     {:?}", sol.status);
    println!("Clarabel iterations: {}", sol.iterations);
    println!("Clarabel solve time: {:.4}", elapsed.as_secs_f64());
}
