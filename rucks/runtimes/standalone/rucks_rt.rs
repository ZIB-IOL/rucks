//! rucks runtime — per-thread work counters for Rust.
//!
//! Counters are sharded per thread and summed on report, mirroring the C
//! runtime's TLS design. The previous version incremented two process-wide
//! `AtomicU64`s: correct under threads, but every increment from every
//! thread was a read-modify-write on one shared cache line, so instrumented
//! parallel code (rayon, `std::thread`) paid a coherence round trip per loop
//! iteration and got slower as threads were added — the opposite of what a
//! work counter should cost.
//!
//! Why a thread's counter is still an `AtomicU64` and not a `Cell<u64>`:
//! `report()` may run while worker threads are alive — a rayon pool parks
//! its threads after `par_iter` returns rather than exiting them, so
//! "flush on thread exit" would report zero for exactly the work being
//! measured. Reading another thread's `Cell` is a data race (undefined
//! behaviour in Rust, whatever the hardware happens to do), so each counter
//! is an atomic that only its owning thread writes, incremented with a
//! relaxed load/store pair rather than `fetch_add`. That lowers to a plain
//! load-add-store — no `lock` prefix, and no contention, because the line is
//! private to the thread — while a reader is still guaranteed a whole,
//! never-torn value.

#![allow(dead_code)]

use std::sync::atomic::AtomicU64;
use std::sync::atomic::AtomicUsize;
use std::sync::atomic::Ordering::Relaxed;
use std::sync::Arc;
use std::sync::Mutex;
use std::sync::MutexGuard;

/// One thread's counters, padded to its own cache line: the blocks are
/// separate heap allocations, so without the alignment two threads' counters
/// can land on one line and reintroduce the sharing this design exists to
/// avoid. 128 bytes covers the Apple-silicon line size as well as x86's 64.
#[repr(align(128))]
struct ThreadCounters {
    loops: AtomicU64,
    funcs: AtomicU64,
}

impl ThreadCounters {
    const fn new() -> ThreadCounters {
        ThreadCounters { loops: AtomicU64::new(0), funcs: AtomicU64::new(0) }
    }
}

/// Live threads' counter blocks, plus the folded-in totals of threads that
/// have already exited.
struct Registry {
    live: Vec<Arc<ThreadCounters>>,
    acc_loops: u64,
    acc_funcs: u64,
}

static REGISTRY: Mutex<Registry> = Mutex::new(Registry {
    live: Vec::new(),
    acc_loops: 0,
    acc_funcs: 0,
});

/// Threads that have ever registered — reported, not used for indexing, so
/// it keeps counting past a thread's exit exactly like the C runtime's.
static THREADS: AtomicUsize = AtomicUsize::new(0);

/// A poisoned registry only means some thread panicked while holding the
/// lock; the counters themselves are plain integers and stay readable.
fn registry() -> MutexGuard<'static, Registry> {
    REGISTRY.lock().unwrap_or_else(|e| e.into_inner())
}

/// The owning handle: publishes the block on first counter use and
/// unpublishes it when the thread exits.
struct Local(Arc<ThreadCounters>);

impl Local {
    fn register() -> Local {
        let counters = Arc::new(ThreadCounters::new());
        let mut reg = registry();
        reg.live.push(Arc::clone(&counters));
        THREADS.fetch_add(1, Relaxed);
        Local(counters)
    }
}

impl Drop for Local {
    fn drop(&mut self) {
        // Fold the counts into the accumulator before unpublishing, so an
        // exited thread's work still shows up in the report, and a process
        // that spawns many short-lived threads doesn't grow the registry.
        let mut reg = registry();
        reg.acc_loops += self.0.loops.load(Relaxed);
        reg.acc_funcs += self.0.funcs.load(Relaxed);
        if let Some(i) = reg.live.iter().position(|c| Arc::ptr_eq(c, &self.0)) {
            reg.live.swap_remove(i);
        }
    }
}

thread_local! {
    static TLS: Local = Local::register();
}

/// Function-local accumulator for deferred loop counting.
///
/// Instrumented loops inside a function increment `k` — a plain local, so
/// the compiler keeps it in a register (no address is taken, so it cannot
/// be re-entered and never needs reloading after a call) — and the count is
/// flushed into this thread's counter when the guard drops, on every exit
/// path: normal returns, early returns, and unwinding. That is the same
/// RAII trick the C++ runtime uses via a destructor and C via
/// `__attribute__((cleanup))`; Rust's `Drop` is the direct analogue.
///
/// The flush is guarded on a non-zero count so a function whose loops
/// seldom run does not pay a counter write on every call. It also registers
/// the thread: a deferring function reaches the counter only here, so its
/// loops never touch the TLS on the hot path. A function that observes the
/// counters (report, query, reset) must not defer — its own pending count
/// would not have flushed yet — which the instrumentation pass enforces by
/// scanning for `rucks_rt::` query calls.
pub struct RucksAcc {
    k: u64,
}

impl RucksAcc {
    #[inline(always)]
    pub fn new() -> RucksAcc {
        RucksAcc { k: 0 }
    }

    /// Record one loop iteration.
    #[inline(always)]
    pub fn add(&mut self) {
        self.k += 1;
    }
}

impl Drop for RucksAcc {
    #[inline]
    fn drop(&mut self) {
        if self.k != 0 {
            // Same `try_with` rationale as loop_inc: the flush can run during
            // thread teardown (a user `Drop` containing a loop is dropped
            // after our TLS destructor). An increment dropped there is the
            // same handful-of-counts loss the C runtime takes on macOS.
            let _ = TLS.try_with(|l| {
                let c = &l.0.loops;
                c.store(c.load(Relaxed) + self.k, Relaxed);
            });
        }
    }
}

// The increments go through `try_with`, not `with`: instrumented code can run
// during thread teardown — a user `Drop` containing a loop, dropped after our
// TLS destructor — and `with` panics there. Such an increment is dropped
// instead, which is the same handful-of-counts loss the C runtime takes on
// macOS, and infinitely preferable to a panic inside a destructor.

#[inline(always)]
pub fn loop_inc() {
    let _ = TLS.try_with(|l| {
        let c = &l.0.loops;
        c.store(c.load(Relaxed) + 1, Relaxed);
    });
}

#[inline(always)]
pub fn func_inc() {
    let _ = TLS.try_with(|l| {
        let c = &l.0.funcs;
        c.store(c.load(Relaxed) + 1, Relaxed);
    });
}

pub fn loop_count() -> u64 {
    let reg = registry();
    reg.live.iter().map(|c| c.loops.load(Relaxed)).sum::<u64>() + reg.acc_loops
}

pub fn func_count() -> u64 {
    let reg = registry();
    reg.live.iter().map(|c| c.funcs.load(Relaxed)).sum::<u64>() + reg.acc_funcs
}

pub fn total_count() -> u64 {
    loop_count() + func_count()
}

/// This thread's loop count. Reads only the calling thread's own block,
/// so it is lock-free and O(1) — unlike `loop_count()`, which takes the
/// registry lock and walks every live thread. Safe from any thread at any
/// time; a thread that has not registered yet reads 0. Uses `try_with`
/// like the increments, so a read during thread teardown is dropped
/// rather than panicking.
pub fn loop_count_thread() -> u64 {
    TLS.try_with(|l| l.0.loops.load(Relaxed)).unwrap_or(0)
}

pub fn func_count_thread() -> u64 {
    TLS.try_with(|l| l.0.funcs.load(Relaxed)).unwrap_or(0)
}

pub fn total_count_thread() -> u64 {
    loop_count_thread() + func_count_thread()
}

/// Threads that have registered a counter block over the life of the process.
pub fn thread_count() -> usize {
    THREADS.load(Relaxed)
}

pub fn reset() {
    let mut reg = registry();
    reg.acc_loops = 0;
    reg.acc_funcs = 0;
    for c in reg.live.iter() {
        c.loops.store(0, Relaxed);
        c.funcs.store(0, Relaxed);
    }
}

pub fn report() {
    let loops = loop_count();
    let funcs = func_count();
    let threads = thread_count();
    if threads > 1 {
        eprintln!("RUCKS_THREADS={}", threads);
    }
    eprintln!("RUCKS_LOOPS={}", loops);
    eprintln!("RUCKS_FUNCS={}", funcs);
    eprintln!("RUCKS_TOTAL={}", loops + funcs);
}
