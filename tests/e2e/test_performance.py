"""End-to-end: per-iteration counter overhead."""

import os
import platform
import shutil
import subprocess
import textwrap

import pytest

from rucks import (DEFAULT_RUNTIMES, LANGUAGES, RUNTIMES,
                   generate_pf_header, generate_pf_source, process_source,
                   render_bucket_runtime)

from tests.conftest import (
    _CMAKE, _PROJECT_ROOT, _RUCKS_CMAKE, _RUCKS_CMAKE_DIR,
    _extract, _extract_funcs, _extract_loops, _extract_total,
    _has_gfortran, _has_rustc, _instrument, _instrument_bucket, _run,
)

_PERF_LOOP_SRC = textwrap.dedent("""\
    #include <stdio.h>
    #include <time.h>
    int main() {
        struct timespec t0, t1;
        volatile long long sum = 0;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        for (int i = 0; i < 100000000; i++) {
            sum += i;
        }
        clock_gettime(CLOCK_MONOTONIC, &t1);
        double elapsed = (t1.tv_sec - t0.tv_sec)
                       + (t1.tv_nsec - t0.tv_nsec) / 1e9;
        printf("sum=%lld\\n", sum);
        fprintf(stderr, "PERF_ELAPSED=%.6f\\n", elapsed);
        rucks_report();
        return 0;
    }
""")

_PERF_BASELINE_SRC = textwrap.dedent("""\
    #include <stdio.h>
    #include <time.h>
    int main() {
        struct timespec t0, t1;
        volatile long long sum = 0;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        for (int i = 0; i < 100000000; i++) {
            sum += i;
        }
        clock_gettime(CLOCK_MONOTONIC, &t1);
        double elapsed = (t1.tv_sec - t0.tv_sec)
                       + (t1.tv_nsec - t0.tv_nsec) / 1e9;
        printf("sum=%lld\\n", sum);
        fprintf(stderr, "PERF_ELAPSED=%.6f\\n", elapsed);
        return 0;
    }
""")


def _extract_perf(stderr: str) -> float:
    for line in stderr.strip().splitlines():
        if line.startswith('PERF_ELAPSED='):
            return float(line.split('=', 1)[1])
    raise ValueError(f"PERF_ELAPSED not found in output:\n{stderr}")


_ITERS = 100_000_000


class TestCPerformance:
    """Performance benchmarks — prints timing and per-loop overhead.

    Run with ``pytest -v -s`` to see the table.  The last test
    (``test_zz_summary``) collects all timings and prints a comparison
    with the per-loop-iteration overhead in nanoseconds.
    """

    # Shared dict survives across tests in the same session because pytest
    # instantiates the class once per test but class attrs persist.
    _timings: dict = {}

    def _record(self, label, elapsed):
        ns_iter = elapsed / _ITERS * 1e9
        self.__class__._timings[label] = elapsed
        print(f"\n  [{label:14s}] {elapsed:.4f}s  ({ns_iter:.2f} ns/iter)")

    def test_loop_overhead_uninstrumented(self, tmp_path):
        """100M iterations with no instrumentation (baseline)."""
        (tmp_path / 'test.c').write_text(_PERF_BASELINE_SRC)
        _run(['cc', '-O2', '-o', 'test', 'test.c'], cwd=tmp_path)
        stdout, stderr = _run(['./test'], cwd=tmp_path, timeout=30)
        assert 'sum=' in stdout
        self._record('uninstrumented', _extract_perf(stderr))

    def test_loop_overhead_default(self, tmp_path):
        """100M iterations with default runtime."""
        instrumented = _instrument(_PERF_LOOP_SRC, 'c')
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c',
              '-lpthread'], cwd=tmp_path)
        stdout, stderr = _run(['./test'], cwd=tmp_path, timeout=30)
        assert _extract_loops(stderr) == _ITERS
        self._record('default', _extract_perf(stderr))

    def test_zz_summary(self):
        """Print per-loop overhead summary (runs last alphabetically)."""
        t = self.__class__._timings
        if not t:
            pytest.skip("no timings collected")
        baseline = t.get('uninstrumented', 0.0)
        print("\n")
        print("  %-16s %8s %10s %10s" % (
            "mode", "total", "overhead", "ns/loop"))
        print("  " + "-" * 48)
        for label in ['uninstrumented', 'default']:
            if label not in t:
                continue
            elapsed = t[label]
            overhead = elapsed - baseline
            ns_loop = overhead / _ITERS * 1e9 if label != 'uninstrumented' \
                else 0.0
            print("  %-16s %7.4fs %9.4fs %8.2f ns" % (
                label, elapsed, overhead, ns_loop))


# Rust: 100M iterations of a volatile-style sink loop (a memory RMW on the
# critical path each iteration, like the C harness above), timed three ways:
# uninstrumented, counting directly with loop_inc(), and counting into a
# function-local RucksAcc accumulator that flushes once on return. The same
# binary also times a plain `sum += i` loop, which deferred counting lets the
# compiler collapse to closed form while direct counting (a per-iteration TLS
# touch) blocks folding entirely.
_RUST_PERF_SRC = textwrap.dedent("""\
    mod rucks_rt;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::Instant;

    const N: u64 = 100_000_000;
    static SINK: AtomicU64 = AtomicU64::new(0);

    #[inline(never)]
    fn baseline(n: u64) -> u64 {
        for i in 0..n {
            SINK.store(SINK.load(Ordering::Relaxed).wrapping_add(i),
                       Ordering::Relaxed);
        }
        SINK.load(Ordering::Relaxed)
    }

    #[inline(never)]
    fn direct(n: u64) -> u64 {
        for i in 0..n {
            SINK.store(SINK.load(Ordering::Relaxed).wrapping_add(i),
                       Ordering::Relaxed);
            crate::rucks_rt::loop_inc();
        }
        SINK.load(Ordering::Relaxed)
    }

    #[inline(never)]
    fn deferred(n: u64) -> u64 {
        let mut acc = crate::rucks_rt::RucksAcc::new();
        for i in 0..n {
            SINK.store(SINK.load(Ordering::Relaxed).wrapping_add(i),
                       Ordering::Relaxed);
            acc.add();
        }
        drop(acc);
        SINK.load(Ordering::Relaxed)
    }

    #[inline(never)]
    fn fold_direct(n: u64) -> u64 {
        let mut s = 0u64;
        for i in 0..n {
            s += i;
            crate::rucks_rt::loop_inc();
        }
        s
    }

    #[inline(never)]
    fn fold_deferred(n: u64) -> u64 {
        let mut acc = crate::rucks_rt::RucksAcc::new();
        let mut s = 0u64;
        for i in 0..n {
            s += i;
            acc.add();
        }
        drop(acc);
        s
    }

    fn time<F: FnMut() -> u64>(mut f: F) -> f64 {
        let t = Instant::now();
        let r = f();
        let e = t.elapsed().as_secs_f64();
        std::hint::black_box(r);
        e
    }

    fn median(mut v: Vec<f64>) -> f64 {
        v.sort_by(|a, b| a.partial_cmp(b).unwrap());
        v[v.len() / 2]
    }

    fn main() {
        baseline(1_000_000);
        direct(1_000_000);
        deferred(1_000_000);
        // Interleave rounds so thermal drift and scheduler noise hit all
        // five modes equally; report the median of each.
        let (mut b, mut d, mut f, mut fd, mut ff) =
            (vec![], vec![], vec![], vec![], vec![]);
        for _ in 0..7 {
            b.push(time(|| baseline(N)));
            d.push(time(|| direct(N)));
            f.push(time(|| deferred(N)));
            fd.push(time(|| fold_direct(N)));
            ff.push(time(|| fold_deferred(N)));
        }
        println!("PERF_BASELINE={:.6}", median(b));
        println!("PERF_DIRECT={:.6}", median(d));
        println!("PERF_DEFERRED={:.6}", median(f));
        println!("PERF_FOLD_DIRECT={:.6}", median(fd));
        println!("PERF_FOLD_DEFERRED={:.6}", median(ff));
        println!("RUCKS_LOOPS={}", rucks_rt::loop_count());
    }
""")


def _extract_perf_val(stdout: str, key: str) -> float:
    for line in stdout.strip().splitlines():
        if line.startswith(f'{key}='):
            return float(line.split('=', 1)[1])
    raise ValueError(f"{key} not found in output:\n{stdout}")


@pytest.mark.skipif(not _has_rustc, reason='rustc not found')
class TestRustPerformance:
    """Per-iteration cost of direct vs deferred loop counting in Rust.

    Run with ``pytest -v -s`` to see the table. Timing is inherently noisy,
    so the only hard assertions are that deferred counting is not a gross
    regression over direct counting and that counts stay exact; the printed
    table is the real output.
    """

    def test_rust_deferred_overhead(self, tmp_path):
        (tmp_path / 'main.rs').write_text(_RUST_PERF_SRC)
        (tmp_path / 'rucks_rt.rs').write_text(RUNTIMES['rust']['content'])
        _run(['rustc', '-O', '-C', 'opt-level=3', '-o', 'test', 'main.rs'],
             cwd=tmp_path)
        stdout, _ = _run(['./test'], cwd=tmp_path, timeout=60)

        base = _extract_perf_val(stdout, 'PERF_BASELINE')
        direct = _extract_perf_val(stdout, 'PERF_DIRECT')
        deferred = _extract_perf_val(stdout, 'PERF_DEFERRED')
        fold_direct = _extract_perf_val(stdout, 'PERF_FOLD_DIRECT')
        fold_deferred = _extract_perf_val(stdout, 'PERF_FOLD_DEFERRED')

        # 7 interleaved rounds x four 100M counting loops, plus the 2x1M
        # warmup loops that count (direct, deferred); baseline counts
        # nothing. Even though LLVM folds fold_deferred's loop to closed
        # form, its accumulator still flushes the full 100M per round — the
        # count must never be lost to optimization.
        assert _extract_perf_val(stdout, 'RUCKS_LOOPS') == 7 * 4 * 100_000_000 + 2_000_000

        ns = lambda s: s / _ITERS * 1e9
        print("\n  Rust loop-counting overhead (100M iterations)")
        print("  %-14s %9s %10s %12s" % (
            "mode", "total", "ns/iter", "overhead"))
        print("  " + "-" * 50)
        print("  %-14s %8.4fs %9.2f %12s" % (
            "baseline", base, ns(base), "—"))
        print("  %-14s %8.4fs %9.2f %10.2f ns (+%.0f%%)" % (
            "direct", direct, ns(direct), ns(direct - base),
            (direct - base) / base * 100.0))
        print("  %-14s %8.4fs %9.2f %10.2f ns (+%.0f%%)" % (
            "deferred", deferred, ns(deferred), ns(deferred - base),
            (deferred - base) / base * 100.0))
        print("  foldable loop: direct %.4fs, deferred %.4fs" % (
            fold_direct, fold_deferred))
        if fold_deferred > 0:
            print("    (deferred folds the loop to closed form: %.0fx faster)" %
                  (fold_direct / fold_deferred))

        # Loose sanity bounds (generous — the point is to catch gross
        # regressions, not to gate on micro-timing).
        assert deferred < direct * 1.5, \
            f"deferred counting regressed vs direct: {deferred:.4f}s vs {direct:.4f}s"
        if fold_deferred > 0:
            assert fold_deferred < fold_direct, \
                f"deferred lost closed-form folding: {fold_deferred:.4f}s vs {fold_direct:.4f}s"

