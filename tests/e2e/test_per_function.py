"""End-to-end: C per-function counters."""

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
    _has_gfortran, _instrument, _instrument_bucket, _run,
)


class TestCPerFunctionEndToEnd:
    def _instrument_pf(self, source: str) -> tuple[str, dict]:
        config = LANGUAGES['c']
        result, _, func_map = process_source(
            source.encode(), config, per_function=True)
        return result.decode(), func_map

    def _compile_and_run(self, src, tmp_path):
        instrumented, func_map = self._instrument_pf(src)
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['c']['content'])
        (tmp_path / 'rucks_rt.c').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'rucks_pf_rt.h').write_text(generate_pf_header(func_map))
        (tmp_path / 'rucks_pf_rt.c').write_text(generate_pf_source(func_map))
        (tmp_path / 'test.c').write_text(instrumented)
        _run(['cc', '-O2', '-o', 'test', 'test.c', 'rucks_rt.c',
              'rucks_pf_rt.c', '-lpthread'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_single_function(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            int main() {
                int sum = 0;
                for (int i = 0; i < 100; i++) {
                    sum += i;
                }
                printf("sum=%d\\n", sum);
                rucks_report();
                rucks_pf_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=4950' in stdout
        assert _extract(stderr, 'RUCKS_PFLOOPS_main') == 100

    def test_multiple_functions(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            void process(int n) {
                int sum = 0;
                for (int i = 0; i < n; i++) {
                    sum += i;
                }
            }
            void work(int n) {
                for (int i = 0; i < n; i++) {
                    for (int j = 0; j < n; j++) {
                        /* nothing */
                    }
                }
            }
            int main() {
                process(50);
                work(10);
                rucks_pf_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert _extract(stderr, 'RUCKS_PFLOOPS_process') == 50
        assert _extract(stderr, 'RUCKS_PFLOOPS_work') == 10 + 100

    def test_braceless_loop(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            void count(int n) {
                int x = 0;
                for (int i = 0; i < n; i++)
                    x += i;
            }
            int main() {
                count(30);
                rucks_pf_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert _extract(stderr, 'RUCKS_PFLOOPS_count') == 30


    def test_per_thread_report_separates_threads(self, tmp_path):
        """Two threads running the same function a different number of times.

        The aggregate report can only show the sum, which is the same whether
        the work split evenly or lopsidedly. The per-thread report is what
        tells them apart.
        """
        src = textwrap.dedent("""\
            #include <stdio.h>
            #include <pthread.h>
            void spin(int n) {
                for (int i = 0; i < n; i++) {
                    /* nothing */
                }
            }
            static void *worker(void *arg) {
                int n = *(int *)arg;
                spin(n);
                rucks_pf_report_thread(n == 100 ? "fast" : "slow");
                return NULL;
            }
            int main() {
                pthread_t t1, t2;
                int a = 100, b = 700;
                /* both in flight before either is joined: the two reports
                   race, and the assertions below are order-independent */
                pthread_create(&t1, NULL, worker, &a);
                pthread_create(&t2, NULL, worker, &b);
                pthread_join(t1, NULL);
                pthread_join(t2, NULL);
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert _extract(stderr, 'RUCKS_PFLOOPS_fast::spin') == 100
        assert _extract(stderr, 'RUCKS_PFLOOPS_slow::spin') == 700
        assert _extract(stderr, 'RUCKS_LOOPS::fast') == 100
        assert _extract(stderr, 'RUCKS_LOOPS::slow') == 700
        # each thread reports itself, so no aggregate is asserted here: the
        # workers have exited by now, and on Darwin an exited thread's counts
        # are gone (TLS is torn down before the key destructor runs)

    def test_per_thread_default_labels_stay_distinct_past_the_registry(self, tmp_path):
        """More threads than the 256-slot registry holds.

        The threads past the ceiling get no registration slot. A default
        label has to name them anyway — sharing one would merge exactly the
        threads this call exists to tell apart, and the lines would still
        look well-formed while doing it.
        """
        src = textwrap.dedent("""\
            #include <stdio.h>
            #include <pthread.h>
            #define N 300
            void spin(int n) {
                for (int i = 0; i < n; i++) {
                    /* nothing */
                }
            }
            static void *worker(void *arg) {
                spin(*(int *)arg);
                rucks_pf_report_thread(NULL);
                return NULL;
            }
            int main() {
                pthread_t t[N];
                int a[N];
                for (int i = 0; i < N; i++) {
                    a[i] = 10;
                    pthread_create(&t[i], NULL, worker, &a[i]);
                }
                for (int i = 0; i < N; i++)
                    pthread_join(t[i], NULL);
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        lines = [l for l in stderr.splitlines() if l.startswith('RUCKS_PFLOOPS_')]
        labels = [l[len('RUCKS_PFLOOPS_'):].split('::')[0] for l in lines]
        assert len(lines) == 300
        assert len(set(labels)) == 300
        # every line intact: one fprintf per line, so 300 concurrent
        # reporters interleave whole lines and never split one
        assert all(l.startswith('RUCKS_') for l in stderr.splitlines() if l)
        assert all(_extract(stderr, l.split('=')[0]) == 10 for l in lines)

    def test_per_thread_label_cannot_forge_a_bucket_total(self, tmp_path):
        """Bucket totals are RUCKS_LOOPS_<bucket>, so the per-thread total
        joins its label with "::" instead — otherwise a thread labelled
        after a bucket would print a line indistinguishable from it."""
        src = textwrap.dedent("""\
            #include <stdio.h>
            void spin(int n) {
                for (int i = 0; i < n; i++) {
                    /* nothing */
                }
            }
            int main() {
                spin(7);
                rucks_pf_report_thread("soplex");
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert _extract(stderr, 'RUCKS_LOOPS::soplex') == 7
        assert 'RUCKS_LOOPS_soplex=' not in stderr

    def test_per_thread_default_label_is_thread_index(self, tmp_path):
        src = textwrap.dedent("""\
            #include <stdio.h>
            void spin(int n) {
                for (int i = 0; i < n; i++) {
                    /* nothing */
                }
            }
            int main() {
                spin(42);
                rucks_pf_report_thread(NULL);
                rucks_pf_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert _extract(stderr, 'RUCKS_PFLOOPS_0::spin') == 42
        # with one live thread the per-thread and aggregate views agree
        assert _extract(stderr, 'RUCKS_PFLOOPS_spin') == 42

    def test_per_thread_counter_pointer_and_names(self, tmp_path):
        """The pointer API samples a thread live, mid-run."""
        src = textwrap.dedent("""\
            #include <stdio.h>
            #include <string.h>
            void spin(int n) {
                for (int i = 0; i < n; i++) {
                    /* nothing */
                }
            }
            int main() {
                unsigned long long *c = rucks_pf_counters_ptr();
                int nfuncs = rucks_pf_num_funcs();
                int idx = -1;
                for (int i = 0; i < nfuncs; i++)
                    if (strcmp(rucks_pf_name(i), "spin") == 0)
                        idx = i;
                spin(10);
                printf("after10=%llu\\n", c[idx]);
                spin(5);
                printf("after15=%llu\\n", c[idx]);
                printf("oob=%d\\n", rucks_pf_name(nfuncs) == NULL);
                printf("total=%llu\\n", rucks_pf_loop_count_thread());
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'after10=10' in stdout
        assert 'after15=15' in stdout
        assert 'oob=1' in stdout
        # 15 in spin, plus the 2 iterations of the lookup loop in main — the
        # thread total covers every counted function, not just the one sampled
        assert 'total=17' in stdout
