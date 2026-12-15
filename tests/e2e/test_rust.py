"""End-to-end: Rust instrument, compile, run."""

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


@pytest.mark.skipif(not _has_rustc, reason='rustc not found')
class TestRustEndToEnd:
    def _compile_and_run(self, src, tmp_path):
        instrumented = _instrument(src, 'rust')
        (tmp_path / 'main.rs').write_text(instrumented)
        (tmp_path / 'rucks_rt.rs').write_text(RUNTIMES['rust']['content'])
        _run(['rustc', '-o', 'test', 'main.rs'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn main() {
                let mut sum = 0;
                for i in 0..100 {
                    sum += i;
                }
                println!("sum={}", sum);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=4950' in stdout
        assert _extract_loops(stderr) == 100
        assert _extract_funcs(stderr) == 1

    def test_per_thread_getters(self, tmp_path):
        """The *_thread getters read only the calling thread's own block."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn main() {
                let mut sum = 0;
                for i in 0..100 {
                    sum += i;
                }
                println!("loops={}", rucks_rt::loop_count_thread());
                println!("funcs={}", rucks_rt::func_count_thread());
                println!("total={}", rucks_rt::total_count_thread());
            }
        """)
        stdout, _ = self._compile_and_run(src, tmp_path)
        assert 'loops=100' in stdout
        assert 'funcs=1' in stdout
        assert 'total=101' in stdout

    def test_per_thread_getters_are_thread_local(self, tmp_path):
        """A spawned thread's *_thread getter reports its own work, not the
        aggregate. The aggregate is read from within the worker while main is
        parked in join, so it deterministically includes both threads' work.
        """
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn worker() {
                let mut sum = 0;
                for i in 0..40 { sum += i; }
                println!("w_loops={}", rucks_rt::loop_count_thread());
                println!("w_funcs={}", rucks_rt::func_count_thread());
                println!("w_total={}", rucks_rt::total_count_thread());
                println!("w_global={}", rucks_rt::loop_count());
            }
            fn main() {
                let mut sum = 0;
                for i in 0..10 { sum += i; }
                let h = std::thread::spawn(worker);
                h.join().unwrap();
                println!("m_loops={}", rucks_rt::loop_count_thread());
                println!("m_funcs={}", rucks_rt::func_count_thread());
                println!("m_total={}", rucks_rt::total_count_thread());
            }
        """)
        stdout, _ = self._compile_and_run(src, tmp_path)
        assert 'w_loops=40' in stdout
        assert 'w_funcs=1' in stdout
        assert 'w_total=41' in stdout
        # aggregate read from the worker while main is alive: 10 + 40
        assert 'w_global=50' in stdout
        # main's own thread view is unaffected by the worker
        assert 'm_loops=10' in stdout
        assert 'm_funcs=1' in stdout
        assert 'm_total=11' in stdout

    def test_while_let(self, tmp_path):
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn main() {
                let values = vec![1, 2, 3, 4, 5];
                let mut iter = values.into_iter();
                let mut sum = 0;
                while let Some(v) = iter.next() {
                    sum += v;
                }
                println!("sum={}", sum);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=15' in stdout
        assert _extract_loops(stderr) == 5

    def test_exclude_funcs(self, tmp_path):
        """--exclude-funcs drops a function's entry counter and its loops."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn helper(n: i32) -> i32 {
                let mut sum = 0;
                for i in 0..n { sum += i; }
                sum
            }
            fn main() {
                println!("sum={}", helper(10));
                rucks_rt::report();
            }
        """)
        result, _, _ = process_source(src.encode(), LANGUAGES['rust'],
                                      exclude_funcs=['helper'])
        (tmp_path / 'main.rs').write_text(result.decode())
        (tmp_path / 'rucks_rt.rs').write_text(RUNTIMES['rust']['content'])
        _run(['rustc', '-o', 'test', 'main.rs'], cwd=tmp_path)
        stdout, stderr = _run(['./test'], cwd=tmp_path)
        assert 'sum=45' in stdout
        # helper excluded entirely: only main counted as a function entry
        assert _extract_funcs(stderr) == 1
        # helper's loop is skipped too
        assert _extract_loops(stderr) == 0

    def test_recursive_function(self, tmp_path):
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn fib(n: i32) -> i32 {
                if n <= 1 { return n; }
                fib(n-1) + fib(n-2)
            }
            fn main() {
                let result = fib(10);
                println!("fib={}", result);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'fib=55' in stdout
        assert _extract_funcs(stderr) == 1 + 177
        assert _extract_loops(stderr) == 0

    def test_deferred_early_return_flushes(self, tmp_path):
        """A deferring function's count survives an early return: the guard's
        drop flushes on every exit path, not just the tail."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn early(n: u64) -> u64 {
                let mut s = 0;
                for i in 0..n { s += i; }
                if s > 10 { return s; }
                s
            }
            fn main() {
                let a = early(10);
                println!("a={}", a);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'a=45' in stdout
        assert _extract_loops(stderr) == 10
        assert _extract_funcs(stderr) == 2

    def test_deferred_panic_unwinding_flushes(self, tmp_path):
        """A panic unwinds the stack, but the guard's drop still flushes the
        pending count before the frame is torn down."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn panics(n: u64) {
                let mut s = 0;
                for i in 0..n { s += i; }
                if s > 10 { panic!("boom"); }
            }
            fn main() {
                let _ = std::panic::catch_unwind(|| panics(10));
                rucks_rt::report();
            }
        """)
        _, stderr = self._compile_and_run(src, tmp_path)
        assert _extract_loops(stderr) == 10
        assert _extract_funcs(stderr) == 2

    def test_deferred_thread_workers_flush_on_exit(self, tmp_path):
        """Workers defer (no report/query in them); the guard flushes when
        each worker returns, so the joined totals are exact. main reports, so
        its own loops count direct."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            use std::thread;
            fn worker(n: u64) -> u64 {
                let mut s = 0;
                for i in 0..n { s += i; }
                s
            }
            fn main() {
                let mut handles = Vec::new();
                for _ in 0..4 {
                    handles.push(thread::spawn(|| worker(1000)));
                }
                let mut total = 0;
                for h in handles { total += h.join().unwrap(); }
                println!("total={}", total);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'total=1998000' in stdout
        # 4 workers x 1000 (deferred, flushed on return), plus main's two
        # 4-iteration loops (direct — main reports).
        assert _extract_loops(stderr) == 4 * 1000 + 8
        assert _extract_funcs(stderr) == 5
        assert _extract(stderr, 'RUCKS_THREADS') == 5

    def test_deferred_recursive_with_loops(self, tmp_path):
        """Recursion with loops: every frame owns its own accumulator, so
        each call's loops land in that frame's guard and flush on its return."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn recur(depth: u64) -> u64 {
                let mut s = 0;
                for i in 0..2 { s += i; }
                if depth > 0 { s += recur(depth - 1); }
                s
            }
            fn main() {
                let b = recur(4);
                println!("b={}", b);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'b=5' in stdout
        # recur(4) makes 5 calls, each with a 2-iteration loop.
        assert _extract_loops(stderr) == 5 * 2
        assert _extract_funcs(stderr) == 6


@pytest.mark.skipif(not _has_rustc, reason='rustc not found')
class TestRustExternEndToEnd:
    """Correctness tests for the Rust runtime."""

    def _compile_and_run(self, src, tmp_path):
        instrumented = _instrument(src, 'rust')
        (tmp_path / 'main.rs').write_text(instrumented)
        (tmp_path / 'rucks_rt.rs').write_text(
            DEFAULT_RUNTIMES['rust']['content'])
        _run(['rustc', '-o', 'test', 'main.rs'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn main() {
                let mut sum = 0;
                for i in 0..100 {
                    sum += i;
                }
                println!("sum={}", sum);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=4950' in stdout
        assert _extract_loops(stderr) == 100
        assert _extract_funcs(stderr) == 1

    def test_recursive_function(self, tmp_path):
        src = textwrap.dedent("""\
            mod rucks_rt;
            fn fib(n: i32) -> i32 {
                if n <= 1 { return n; }
                fib(n-1) + fib(n-2)
            }
            fn main() {
                let result = fib(10);
                println!("fib={}", result);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'fib=55' in stdout
        assert _extract_funcs(stderr) == 178  # fib(10) = 177 calls + main



@pytest.mark.skipif(not _has_rustc, reason='rustc not found')
class TestRustThreads:
    """The runtime shards counters per thread, so threaded programs must
    still report an exact total — that is the whole point of a work
    counter. (The predecessor used two process-wide atomics: correct, but
    every increment contended one cache line.)"""

    def _compile_and_run(self, src, tmp_path):
        instrumented = _instrument(src, 'rust')
        (tmp_path / 'main.rs').write_text(instrumented)
        (tmp_path / 'rucks_rt.rs').write_text(RUNTIMES['rust']['content'])
        _run(['rustc', '-O', '-o', 'test', 'main.rs'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_exited_threads_are_summed(self, tmp_path):
        """Workers are joined — i.e. exited — before the report. Their
        counts survive because the block is kept alive by the registry
        and folded into the accumulator by the thread-exit hook."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            use std::thread;
            fn worker(n: u64) -> u64 {
                let mut s = 0;
                for i in 0..n { s += i; }
                s
            }
            fn main() {
                let mut handles = Vec::new();
                for _ in 0..4 {
                    handles.push(thread::spawn(|| worker(1000)));
                }
                let mut total = 0;
                for h in handles { total += h.join().unwrap(); }
                println!("total={}", total);
                rucks_rt::report();
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'total=1998000' in stdout
        # 4 workers x 1000 iterations, plus main's two 4-iteration loops.
        assert _extract_loops(stderr) == 4 * 1000 + 8
        assert _extract_funcs(stderr) == 5      # main + 4 worker calls
        assert _extract(stderr, 'RUCKS_THREADS') == 5

    def test_live_threads_are_summed(self, tmp_path):
        """Report while the workers are still parked, the way a rayon pool
        keeps its threads after par_iter returns. A design that only
        flushed on thread exit would report zero here."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            use std::sync::atomic::{AtomicUsize, Ordering};
            use std::sync::Arc;
            use std::thread;
            fn worker(n: u64, done: &AtomicUsize) -> u64 {
                let mut s = 0;
                for i in 0..n { s += i; }
                done.fetch_add(1, Ordering::SeqCst);
                s
            }
            fn main() {
                let done = Arc::new(AtomicUsize::new(0));
                let go = Arc::new(AtomicUsize::new(0));
                let mut handles = Vec::new();
                for _ in 0..4 {
                    let d = Arc::clone(&done);
                    let g = Arc::clone(&go);
                    handles.push(thread::spawn(move || {
                        let s = worker(1000, &d);
                        while g.load(Ordering::SeqCst) == 0 {
                            thread::yield_now();
                        }
                        s
                    }));
                }
                while done.load(Ordering::SeqCst) < 4 {
                    thread::yield_now();
                }
                rucks_rt::report();
                go.store(1, Ordering::SeqCst);
                for h in handles { let _ = h.join(); }
            }
        """)
        _, stderr = self._compile_and_run(src, tmp_path)
        # Only the finished work is deterministic: the four 1000-iteration
        # worker loops (done == 4 says they are through) plus main's
        # 4-iteration spawn loop. The two spin loops may have counted any
        # number of iterations by the time the report reads the counters.
        assert _extract_loops(stderr) >= 4 * 1000 + 4
        assert _extract_funcs(stderr) == 5

    def test_no_lost_updates_under_contention(self, tmp_path):
        """Heavy concurrent counting must still be exact — a shared
        non-atomic counter would drop increments here."""
        src = textwrap.dedent("""\
            mod rucks_rt;
            use std::thread;
            fn worker(n: u64) -> u64 {
                let mut s = 0;
                for i in 0..n { s += i; }
                s
            }
            fn main() {
                let mut handles = Vec::new();
                for _ in 0..8 {
                    handles.push(thread::spawn(|| worker(200000)));
                }
                for h in handles { let _ = h.join(); }
                rucks_rt::report();
            }
        """)
        _, stderr = self._compile_and_run(src, tmp_path)
        assert _extract_loops(stderr) == 8 * 200000 + 16
        assert _extract_funcs(stderr) == 9
