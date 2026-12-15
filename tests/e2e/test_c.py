"""End-to-end: C instrument, compile, run, check counts."""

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
    _has_gfortran, _instrument, _instrument_bucket,
    _instrument_loops_only, _run,
)


class TestCEndToEnd:
    def _compile_and_run(self, src, tmp_path, defer=True):
        instrumented, _, _ = process_source(
            src.encode(), LANGUAGES['c'], defer=defer)
        instrumented = instrumented.decode()
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c',
              '-lpthread'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int sum = 0;
                for (int i = 0; i < 100; i++) {
                    sum += i;
                }
                printf("sum=%d\\n", sum);
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=4950' in stdout
        assert _extract_loops(stderr) == 100
        assert _extract_funcs(stderr) == 1  # main
        assert _extract_total(stderr) == 101

    def test_nested_loops(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int sum = 0;
                for (int i = 0; i < 10; i++) {
                    for (int j = 0; j < 20; j++) {
                        sum += 1;
                    }
                }
                printf("sum=%d\\n", sum);
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=200' in stdout
        assert _extract_loops(stderr) == 10 + 200
        assert _extract_funcs(stderr) == 1

    def test_braceless_loop(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int x = 0;
                for (int i = 0; i < 50; i++)
                    x += i;
                printf("x=%d\\n", x);
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'x=1225' in stdout
        assert _extract_loops(stderr) == 50

    def test_do_while(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int x = 0;
                do {
                    x++;
                } while (x < 100);
                printf("x=%d\\n", x);
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'x=100' in stdout
        assert _extract_loops(stderr) == 100
        assert _extract_funcs(stderr) == 1  # main

    def test_recursive_function(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int fib(int n) {
                if (n <= 1) return n;
                return fib(n-1) + fib(n-2);
            }
            int main() {
                int result = fib(10);
                printf("fib=%d\\n", result);
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'fib=55' in stdout
        assert _extract_funcs(stderr) == 1 + 177  # main + 177 fib calls
        assert _extract_loops(stderr) == 0

    def test_multiple_functions(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int add(int a, int b) { return a + b; }
            int mul(int a, int b) { return a * b; }
            int main() {
                printf("r=%d\\n", add(mul(3, 4), 5));
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'r=17' in stdout
        assert _extract_funcs(stderr) == 3

    def test_threads_register_via_function_entry(self, tmp_path):
        # Loop counters are check-free; per-thread registration happens
        # at instrumented function entries. Worker threads must still be
        # counted. Report runs while workers are alive: on macOS,
        # __thread storage is reset before pthread key destructors run,
        # so exit-flushed counts are lost there (pre-existing platform
        # limitation; glibc orders destructors before TLS teardown).
        src = textwrap.dedent("""\
            #include <stdio.h>
            #include <pthread.h>
            volatile int done = 0, go = 0;
            void *worker(void *arg) {
                for (int i = 0; i < 1000; i++) { }
                __sync_fetch_and_add(&done, 1);
                while (!go) { }
                return 0;
            }
            int main() {
                pthread_t t[4];
                for (int i = 0; i < 4; i++) pthread_create(&t[i], 0, worker, 0);
                while (done < 4) { }
                rucks_report();
                go = 1;
                for (int i = 0; i < 4; i++) pthread_join(t[i], 0);
                return 0;
            }
        """)
        _, stderr = self._compile_and_run(src, tmp_path, defer=False)
        # Only the deterministic iterations may be asserted: each worker's
        # 1000-iteration for loop (all four have finished it — that is what
        # `done == 4` means) plus main's 4 thread-creation iterations. The
        # two spin loops, main's `while (done < 4)` and the workers'
        # `while (!go)`, may legitimately have counted zero iterations by
        # the time rucks_report() reads the counters, so counting on them
        # makes this test flaky.
        assert _extract_loops(stderr) >= 4 * 1000 + 4
        assert _extract_funcs(stderr) == 5  # main + 4 worker entries

    @pytest.mark.skipif(
        platform.system() == 'Darwin',
        reason="Darwin tears __thread down before pthread key destructors, so "
               "an exited thread's counts are lost there — in direct mode too, "
               "verified: both report 8 instead of 4008. Pre-existing platform "
               "limitation, not specific to deferred counting.")
    def test_threads_register_via_accumulator_flush(self, tmp_path):
        """Loops-only (the default), so worker threads have no registering
        entry statement at all: their loops accumulate in a local and the
        thread registers when its accumulator flushes. Each worker must
        still reach the report.

        Workers are joined before rucks_report() so every accumulator has
        flushed — with deferred counting a still-running thread's count is
        legitimately not visible yet. Verified on Linux/glibc: 4008.
        """
        src = textwrap.dedent("""\
            #include <stdio.h>
            #include <pthread.h>
            volatile int sink = 0;
            void *worker(void *arg) {
                for (int i = 0; i < 1000; i++) sink += i;
                return 0;
            }
            int main() {
                pthread_t t[4];
                for (int i = 0; i < 4; i++) pthread_create(&t[i], 0, worker, 0);
                for (int i = 0; i < 4; i++) pthread_join(t[i], 0);
                rucks_report();
                return 0;
            }
        """)
        instrumented = _instrument_loops_only(src, 'c')
        # worker() defers; main() reports so it counts directly
        assert 'RUCKS_ACC_DECL' in instrumented
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c', '-lpthread'],
             cwd=tmp_path)
        _, stderr = _run(['./test'], cwd=tmp_path)
        # 4 workers x 1000, plus main's two 4-iteration loops
        assert _extract_loops(stderr) == 4 * 1000 + 8
        assert _extract_funcs(stderr) == 0

    def test_single_thread_build(self, tmp_path):
        # -DRUCKS_SINGLE_THREAD: plain globals, no registration at all.
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int s = 0;
                for (int i = 0; i < 100; i++) {
                    s += i;
                }
                printf("s=%d\\n", s);
                rucks_report();
                return 0;
            }
        """)
        instrumented = _instrument(src, 'c')
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-DRUCKS_SINGLE_THREAD', '-o', 'test',
              'test.c', 'rucks_rt.c'], cwd=tmp_path)
        stdout, stderr = _run(['./test'], cwd=tmp_path)
        assert 's=4950' in stdout
        assert _extract_loops(stderr) == 100
        assert _extract_funcs(stderr) == 1
    def test_per_thread_getters(self, tmp_path):
        """The *_thread getters read only the calling thread's own block."""
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int sum = 0;
                for (int i = 0; i < 100; i++) {
                    sum += i;
                }
                printf("loops=%llu\\n", rucks_loop_count_thread());
                printf("funcs=%llu\\n", rucks_func_count_thread());
                printf("total=%llu\\n", rucks_total_count_thread());
                return 0;
            }
        """)
        stdout, _ = self._compile_and_run(src, tmp_path)
        assert 'loops=100' in stdout
        assert 'funcs=1' in stdout
        assert 'total=101' in stdout

    def test_per_thread_getters_are_thread_local(self, tmp_path):
        """A worker's *_thread getter reports its own work, not the aggregate.

        The aggregate is read from within the worker while both threads are
        alive (main is parked in pthread_join), so it deterministically
        includes both threads' work — on macOS an exited thread's counts are
        dropped, so reading the aggregate after join would be platform-
        dependent and would not prove the point anyway.
        """
        src = textwrap.dedent("""\
            #include <stdio.h>
            #include <pthread.h>
            void *worker(void *arg) {
                int sum = 0;
                for (int i = 0; i < 40; i++) sum += i;
                printf("w_loops=%llu\\n", rucks_loop_count_thread());
                printf("w_funcs=%llu\\n", rucks_func_count_thread());
                printf("w_total=%llu\\n", rucks_total_count_thread());
                printf("w_global=%llu\\n", rucks_loop_count());
                return 0;
            }
            int main() {
                pthread_t t;
                int sum = 0;
                for (int i = 0; i < 10; i++) sum += i;
                pthread_create(&t, 0, worker, 0);
                pthread_join(t, 0);
                printf("m_loops=%llu\\n", rucks_loop_count_thread());
                printf("m_funcs=%llu\\n", rucks_func_count_thread());
                printf("m_total=%llu\\n", rucks_total_count_thread());
                return 0;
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
    def test_exclude_funcs_skips_entry_and_loops(self, tmp_path):
        """--exclude-funcs drops a function's entry counter and its loops."""
        src = textwrap.dedent("""\
            #include <stdio.h>
            int helper(int n) {
                int sum = 0;
                for (int i = 0; i < n; i++) { sum += i; }
                return sum;
            }
            int main() {
                printf("sum=%d\\n", helper(10));
                rucks_report();
                return 0;
            }
        """)
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      exclude_funcs=['helper'])
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(result.decode())
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c', '-lpthread'],
             cwd=tmp_path)
        stdout, stderr = _run(['./test'], cwd=tmp_path)
        assert 'sum=45' in stdout
        # helper is excluded entirely: only main is counted as a function entry
        assert _extract_funcs(stderr) == 1
        # helper's loop is skipped too
        assert _extract_loops(stderr) == 0
        assert _extract_total(stderr) == 1


class TestCDefaultEndToEnd:
    """Correctness tests for the default (extern TLS) runtime."""

    def _compile_and_run(self, src, tmp_path):
        instrumented = _instrument(src, 'c')
        (tmp_path / 'rucks_rt.h').write_text(
            DEFAULT_RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(
            DEFAULT_RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c',
              '-lpthread'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_longjmp_skips_intermediate_deferred_accumulator(self, tmp_path):
        """Disabling deferral only at the setjmp/longjmp call sites is not
        sufficient: the jump skips the otherwise-unrelated middle frame and
        therefore its accumulator cleanup.

        process_source() is used directly here because the CLI correctly
        rejects this source before instrumentation.
        """
        src = textwrap.dedent("""\
            #include <setjmp.h>
            #include "rucks_rt.h"
            static jmp_buf env;

            static void deeper(void) {
                longjmp(env, 1);
            }

            static void middle(void) {
                for (int i = 0; i < 10; ++i) {
                    if (i == 5) deeper();
                }
            }

            static void outer(void) {
                if (setjmp(env) == 0) middle();
            }

            int main(void) {
                outer();
                rucks_report();
                return 0;
            }
        """)
        instrumented = _instrument_loops_only(src, 'c')
        assert 'RUCKS_ACC_DECL' in instrumented
        (tmp_path / 'rucks_rt.h').write_text(
            DEFAULT_RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(
            DEFAULT_RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O0', '-o', 'test', 'test.c', 'rucks_rt.c',
              '-lpthread'], cwd=tmp_path)
        _, stderr = _run(['./test'], cwd=tmp_path)
        assert _extract_loops(stderr) == 0

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            #include "rucks_rt.h"
            int main() {
                int sum = 0;
                for (int i = 0; i < 10; i++) {
                    sum += i;
                }
                rucks_report();
                return 0;
            }
        """)
        _, stderr = self._compile_and_run(src, tmp_path)
        assert _extract_loops(stderr) == 10
        assert _extract_funcs(stderr) == 1

    def test_nested_loops(self, tmp_path):
        src = textwrap.dedent("""\
            #include "rucks_rt.h"
            int main() {
                int sum = 0;
                for (int i = 0; i < 5; i++) {
                    for (int j = 0; j < 3; j++) {
                        sum += i + j;
                    }
                }
                rucks_report();
                return 0;
            }
        """)
        _, stderr = self._compile_and_run(src, tmp_path)
        assert _extract_loops(stderr) == 5 + 15  # 5 outer + 5*3 inner
        assert _extract_funcs(stderr) == 1


class TestCExternEndToEnd:
    """Correctness tests for the extern TLS runtime (default, multi-TU safe)."""

    def _compile_and_run_single(self, src, tmp_path):
        """Single-TU test."""
        instrumented = _instrument(src, 'c')
        (tmp_path / 'rucks_rt.h').write_text(
            DEFAULT_RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(
            DEFAULT_RUNTIMES['c_source']['content'])
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c',
              '-lpthread'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            #include "rucks_rt.h"
            int main() {
                int sum = 0;
                for (int i = 0; i < 10; i++) {
                    sum += i;
                }
                rucks_report();
                return 0;
            }
        """)
        _, stderr = self._compile_and_run_single(src, tmp_path)
        assert _extract_loops(stderr) == 10
        assert _extract_funcs(stderr) == 1

    def test_multi_tu(self, tmp_path):
        """Multi-TU test: counters from two .c files are shared."""
        (tmp_path / 'rucks_rt.h').write_text(
            DEFAULT_RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(
            DEFAULT_RUNTIMES['c_source']['content'])

        # lib.c: a function with a loop (50 iterations + 1 func entry)
        lib_src = textwrap.dedent("""\
            #include "rucks_rt.h"
            void do_work(void) {
                RUCKS_FUNC_INC;
                volatile int sum = 0;
                for (int i = 0; i < 50; i++) {
                    RUCKS_LOOP_INC;
                    sum += i;
                }
            }
        """)
        (tmp_path / 'lib.c').write_text(lib_src)

        # main.c: calls do_work, has its own loop (10 iterations + 1 func entry)
        main_src = textwrap.dedent("""\
            #include "rucks_rt.h"
            void do_work(void);
            int main() {
                RUCKS_FUNC_INC;
                for (int i = 0; i < 10; i++) {
                    RUCKS_LOOP_INC;
                }
                do_work();
                rucks_report();
                return 0;
            }
        """)
        (tmp_path / 'main.c').write_text(main_src)

        _run(['cc', '-O2', '-o', 'test', 'main.c', 'lib.c', 'rucks_rt.c',
              '-lpthread'], cwd=tmp_path)
        _, stderr = _run(['./test'], cwd=tmp_path)

        # Both TUs share the same counters
        assert _extract_loops(stderr) == 60   # 10 + 50
        assert _extract_funcs(stderr) == 2    # main + do_work
        assert _extract_total(stderr) == 62
