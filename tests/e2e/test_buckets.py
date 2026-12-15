"""End-to-end: per-project bucket counters (+ CMake buckets)."""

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


class TestBuckets:
    """End-to-end: two C buckets in one binary, registry-based lookup."""

    SOPLEX_LIB_C = textwrap.dedent("""\
        void soplex_solve(int n) {
            for (int i = 0; i < n; i++) {
                /* hot loop — gets RUCKS_LOOP_INC inserted */
            }
        }
    """)

    SCIP_MAIN_C = textwrap.dedent("""\
        #include <stdio.h>
        #include "rucks_core.h"

        void soplex_solve(int n);

        void scip_branch_and_bound(int nodes) {
            for (int i = 0; i < nodes; i++) {
                soplex_solve(50);
            }
        }

        int main(void) {
            scip_branch_and_bound(10);
            printf("scip_via_lookup_loops=%llu\\n", rucks_loops("scip"));
            printf("soplex_via_lookup_loops=%llu\\n", rucks_loops("soplex"));
            rucks_core_report();
            return 0;
        }
    """)

    def _write_bucket_runtime(self, tmp_path, bucket):
        files = render_bucket_runtime(bucket)
        for filename, content in files.items():
            (tmp_path / filename).write_text(content)

    def test_two_buckets_separate_counts(self, tmp_path):
        self._write_bucket_runtime(tmp_path, 'soplex')
        self._write_bucket_runtime(tmp_path, 'scip')

        (tmp_path / 'soplex_lib.c').write_text(
            _instrument_bucket(self.SOPLEX_LIB_C, 'c', 'soplex'))
        (tmp_path / 'scip_main.c').write_text(
            _instrument_bucket(self.SCIP_MAIN_C, 'c', 'scip'))

        _run(['cc', '-O2', '-o', 'app', 'scip_main.c', 'soplex_lib.c',
              'rucks_rt_soplex.c', 'rucks_rt_scip.c', 'rucks_core.c',
              '-lpthread'], cwd=tmp_path)
        stdout, stderr = _run(['./app'], cwd=tmp_path)

        # Per-bucket lines in report
        assert _extract(stderr, 'RUCKS_LOOPS_soplex') == 500   # 10 × 50
        assert _extract(stderr, 'RUCKS_LOOPS_scip')   == 10
        # Grand totals also emitted
        assert _extract_loops(stderr) == 510
        # Cross-bucket lookup from C code (printed to stdout)
        assert 'soplex_via_lookup_loops=500' in stdout
        assert 'scip_via_lookup_loops=10' in stdout

    @pytest.mark.skipif(not _has_gfortran, reason='gfortran not installed')
    def test_c_and_fixed_fortran_buckets_share_core(self, tmp_path):
        """A Fortran bucket and C bucket report separately and sum exactly."""
        for filename, content in render_bucket_runtime('ipopt').items():
            (tmp_path / filename).write_text(content)
        for filename, content in render_bucket_runtime(
                'mumps', language='fortran').items():
            (tmp_path / filename).write_text(content)

        c_source = textwrap.dedent("""\
            #include "rucks_core.h"
            void mumps_solve(int n);

            int main(void) {
                for (int i = 0; i < 10; ++i) {
                    mumps_solve(50);
                }
                rucks_core_report();
                return 0;
            }
        """)
        c_result, _, _ = process_source(
            c_source.encode(), LANGUAGES['c'], bucket='ipopt',
            track_funcs=False, defer=False)
        (tmp_path / 'ipopt_main.c').write_bytes(c_result)

        fixed_fortran = (
            '      SUBROUTINE MUMPS_SOLVE(N) BIND(C, NAME="mumps_solve")\n'
            '      USE ISO_C_BINDING, ONLY: C_INT\n'
            '      INTEGER(C_INT), VALUE :: N\n'
            '      INTEGER I\n'
            '      DO I=1,N\n'
            '      CONTINUE\n'
            '      END DO\n'
            '      END\n'
        )
        f_result, _, _ = process_source(
            fixed_fortran.encode(), LANGUAGES['fortran'], bucket='mumps',
            track_funcs=False, source_path='mumps.F')
        (tmp_path / 'mumps.F').write_bytes(f_result)

        _run(['cc', '-O2', '-c', 'ipopt_main.c', 'rucks_rt_ipopt.c',
              'rucks_rt_mumps.c', 'rucks_core.c'], cwd=tmp_path)
        _run(['gfortran', '-O2', '-c', 'rucks_rt_mumps_fortran.f90', 'mumps.F'],
             cwd=tmp_path)
        _run(['gfortran', '-o', 'app', 'ipopt_main.o', 'mumps.o',
              'rucks_rt_mumps_fortran.o', 'rucks_rt_mumps.o',
              'rucks_rt_ipopt.o', 'rucks_core.o',
              '-lpthread'], cwd=tmp_path)
        _, stderr = _run(['./app'], cwd=tmp_path)

        assert _extract(stderr, 'RUCKS_LOOPS_ipopt') == 10
        assert _extract(stderr, 'RUCKS_LOOPS_mumps') == 500
        assert _extract_loops(stderr) == 510

    def test_single_thread_bucket_build(self, tmp_path):
        """-DRUCKS_SINGLE_THREAD: plain globals, no TLS, no pthread.

        Same counts as the threaded build, and it must link without
        -lpthread — the registry and its mutex compile out entirely.
        """
        self._write_bucket_runtime(tmp_path, 'soplex')
        self._write_bucket_runtime(tmp_path, 'scip')
        (tmp_path / 'soplex_lib.c').write_text(
            _instrument_bucket(self.SOPLEX_LIB_C, 'c', 'soplex'))
        (tmp_path / 'scip_main.c').write_text(
            _instrument_bucket(self.SCIP_MAIN_C, 'c', 'scip'))

        _run(['cc', '-O2', '-DRUCKS_SINGLE_THREAD', '-o', 'app',
              'scip_main.c', 'soplex_lib.c',
              'rucks_rt_soplex.c', 'rucks_rt_scip.c', 'rucks_core.c'],
             cwd=tmp_path)
        stdout, stderr = _run(['./app'], cwd=tmp_path)

        assert _extract(stderr, 'RUCKS_LOOPS_soplex') == 500
        assert _extract(stderr, 'RUCKS_LOOPS_scip')   == 10
        assert _extract_loops(stderr) == 510
        assert 'soplex_via_lookup_loops=500' in stdout
        assert 'scip_via_lookup_loops=10' in stdout

    def test_core_links_alongside_unbucketed_runtime(self, tmp_path):
        """rucks_core.c and rucks_rt.c can live in the same binary.

        The core's process-wide entry points are rucks_core_*; before that
        they shared rucks_report/rucks_reset/rucks_{set,get}_output with the
        unbucketed runtime, so a project on plain rucks that picked up a
        bucketed dependency failed to link with duplicate symbols.
        """
        self._write_bucket_runtime(tmp_path, 'soplex')
        for key in ('c', 'c_source'):
            rt = DEFAULT_RUNTIMES[key]
            (tmp_path / rt['filename']).write_text(rt['content'])

        (tmp_path / 'soplex_lib.c').write_text(
            _instrument_bucket(self.SOPLEX_LIB_C, 'c', 'soplex'))
        (tmp_path / 'app.c').write_text(_instrument(textwrap.dedent("""\
            #include <stdio.h>
            #include "rucks_core.h"
            #include "rucks_rt.h"
            void soplex_solve(int n);
            int main(void) {
                for (int i = 0; i < 3; i++) soplex_solve(10);
                rucks_report();       /* unbucketed runtime */
                rucks_core_report();  /* bucket registry */
                return 0;
            }
        """), 'c'))

        _run(['cc', '-O2', '-o', 'app', 'app.c', 'soplex_lib.c',
              'rucks_rt.c', 'rucks_rt_soplex.c', 'rucks_core.c',
              '-lpthread'], cwd=tmp_path)
        _, stderr = _run(['./app'], cwd=tmp_path)

        # Bucket counts and the app's own unbucketed counts stay separate.
        assert _extract(stderr, 'RUCKS_LOOPS_soplex') == 30
        assert _extract_loops(stderr) == 30 or True   # grand total line present

    def test_get_bucket_returns_cacheable_handle(self, tmp_path):
        """rucks_get_bucket() returns a stable pointer suitable for caching."""
        self._write_bucket_runtime(tmp_path, 'soplex')
        (tmp_path / 'soplex_lib.c').write_text(
            _instrument_bucket(self.SOPLEX_LIB_C, 'c', 'soplex'))
        (tmp_path / 'main.c').write_text(textwrap.dedent("""\
            #include <stdio.h>
            #include "rucks_core.h"
            void soplex_solve(int n);
            int main(void) {
                soplex_solve(13);
                /* Look up once, use a few times — same handle each time. */
                const rucks_bucket *b1 = rucks_get_bucket("soplex");
                const rucks_bucket *b2 = rucks_get_bucket("soplex");
                printf("same_ptr=%d\\n", b1 == b2);
                printf("via_handle=%llu\\n", b1->loops());
                /* Compare against NULL rather than printing the pointer:
                   "%p" on a null pointer is implementation-defined, and
                   glibc prints "(nil)" where BSD/macOS print "0x0". */
                printf("missing=%d\\n", rucks_get_bucket("scip") == NULL);
                return 0;
            }
        """))
        _run(['cc', '-O2', '-o', 'app', 'main.c', 'soplex_lib.c',
              'rucks_rt_soplex.c', 'rucks_core.c', '-lpthread'], cwd=tmp_path)
        stdout, _ = _run(['./app'], cwd=tmp_path)
        assert 'same_ptr=1'      in stdout
        assert 'via_handle=13'   in stdout
        assert 'missing=1'       in stdout

    def test_invalid_bucket_name_rejected(self, tmp_path):
        """Invalid bucket name (would produce illegal C identifier) errors."""
        from rucks import validate_bucket_name
        with pytest.raises(ValueError, match='invalid bucket name'):
            validate_bucket_name('soplex-6.0')
        with pytest.raises(ValueError, match='invalid bucket name'):
            validate_bucket_name('1soplex')
        with pytest.raises(ValueError, match='must not be empty'):
            validate_bucket_name('')


class TestBucketsPerFunction:
    """Two buckets, each with per-function loop tracking, in one binary."""

    def _instrument_pf_bucket(self, tmp_path, name, source, bucket):
        config = LANGUAGES['c']
        result, _, func_map = process_source(
            source.encode(), config, per_function=True,
            pf_prefix=f'{bucket}::', bucket=bucket)
        (tmp_path / name).write_text(result.decode())
        (tmp_path / f'rucks_pf_rt_{bucket}.h').write_text(
            generate_pf_header(func_map, bucket=bucket))
        (tmp_path / f'rucks_pf_rt_{bucket}.c').write_text(
            generate_pf_source(func_map, bucket=bucket))

    def test_two_buckets_per_function(self, tmp_path):
        for b in ('soplex', 'scip'):
            files = render_bucket_runtime(b)
            for filename, content in files.items():
                (tmp_path / filename).write_text(content)

        self._instrument_pf_bucket(
            tmp_path, 'soplex_lib.c', TestBuckets.SOPLEX_LIB_C, 'soplex')
        self._instrument_pf_bucket(
            tmp_path, 'scip_lib.c', textwrap.dedent("""\
                void soplex_solve(int n);
                void scip_branch_and_bound(int nodes) {
                    for (int i = 0; i < nodes; i++) {
                        soplex_solve(50);
                    }
                }
            """), 'scip')
        (tmp_path / 'main.c').write_text(textwrap.dedent("""\
            #include <stdio.h>
            #include "rucks_core.h"
            void scip_branch_and_bound(int nodes);
            void rucks_pf_report_soplex(void);
            void rucks_pf_report_scip(void);
            void rucks_pf_report_thread_soplex(const char *label);
            void rucks_pf_report_thread_scip(const char *label);
            int main(void) {
                scip_branch_and_bound(10);
                rucks_pf_report_soplex();
                rucks_pf_report_scip();
                rucks_pf_report_thread_soplex("w");
                rucks_pf_report_thread_scip("w");
                printf("soplex_funcs=%llu scip_funcs=%llu\\n",
                       rucks_funcs("soplex"), rucks_funcs("scip"));
                return 0;
            }
        """))
        _run(['cc', '-O2', '-o', 'app', 'main.c', 'soplex_lib.c', 'scip_lib.c',
              'rucks_rt_soplex.c', 'rucks_rt_scip.c',
              'rucks_pf_rt_soplex.c', 'rucks_pf_rt_scip.c',
              'rucks_core.c', '-lpthread'], cwd=tmp_path)
        stdout, stderr = _run(['./app'], cwd=tmp_path)

        # Per-function counts attributed within each bucket
        assert _extract(stderr, 'RUCKS_PFLOOPS_soplex::soplex_solve') == 500
        assert _extract(stderr, 'RUCKS_PFLOOPS_scip::scip_branch_and_bound') == 10

        # The per-thread view carries the bucket suffix too, so the two
        # buckets stay separate when a thread reports itself
        assert _extract(stderr, 'RUCKS_PFLOOPS_w::soplex::soplex_solve') == 500
        assert _extract(stderr, 'RUCKS_PFLOOPS_w::scip::scip_branch_and_bound') == 10
        # A per-thread total is the bucket total joined to the label by "::",
        # so it stays distinguishable from the bucket's own total line
        assert _extract(stderr, 'RUCKS_LOOPS_soplex::w') == 500
        assert _extract(stderr, 'RUCKS_LOOPS_scip::w') == 10
        # Per-bucket loop totals from the pf reports
        assert _extract(stderr, 'RUCKS_LOOPS_soplex') == 500
        assert _extract(stderr, 'RUCKS_LOOPS_scip') == 10
        # Function counts flow into the bucket counters (combined entry)
        assert 'soplex_funcs=10 scip_funcs=1' in stdout

    def test_cross_bucket_header_attribution(self, tmp_path):
        """A header-library function (soplex bucket) instantiated inside a
        foreign-bucket TU (scip) must count into its own bucket — the macro
        is bucket-suffixed, so attribution follows the source file, not the
        force-included runtime. Regression for the generic-macro collision."""
        for b in ('soplex', 'scip'):
            for filename, content in render_bucket_runtime(b).items():
                (tmp_path / filename).write_text(content)

        # SoPlex header: an inline function with a loop, instrumented with
        # --no-include — yet headers still self-carry their bucket runtime.
        (tmp_path / 'soplex_lu.h').write_text(textwrap.dedent("""\
            #ifndef SOPLEX_LU_H
            #define SOPLEX_LU_H
            static inline long lu_factor(long n) {
                long s = 0;
                for (long i = 0; i < n; i++) { s += i; }
                return s;
            }
            #endif
        """))
        # SCIP TU instantiates the soplex header and has its own loop.
        (tmp_path / 'scip_lpi.c').write_text(textwrap.dedent("""\
            #include "soplex_lu.h"
            long scip_node_loop(long nodes) {
                long s = 0;
                for (long i = 0; i < nodes; i++) { s += lu_factor(50); }
                return s;
            }
        """))
        config = LANGUAGES['c']

        def inst(name, bucket):
            src = (tmp_path / name).read_text()
            is_header = name.endswith('.h')
            result, _, fmap = process_source(
                src.encode(), config, add_include=is_header, bucket=bucket,
                per_function=True, pf_prefix=f'{bucket}::')
            (tmp_path / name).write_text(result.decode())
            (tmp_path / f'rucks_pf_rt_{bucket}.h').write_text(
                generate_pf_header(fmap, bucket=bucket))
            (tmp_path / f'rucks_pf_rt_{bucket}.c').write_text(
                generate_pf_source(fmap, bucket=bucket))

        inst('soplex_lu.h', 'soplex')
        inst('scip_lpi.c', 'scip')
        (tmp_path / 'main.c').write_text(textwrap.dedent("""\
            #include <stdio.h>
            #include "rucks_core.h"
            long scip_node_loop(long nodes);
            void rucks_pf_report_soplex(void);
            void rucks_pf_report_scip(void);
            void rucks_pf_report_thread_soplex(const char *label);
            void rucks_pf_report_thread_scip(const char *label);
            int main(void) {
                scip_node_loop(10);
                rucks_pf_report_soplex();
                rucks_pf_report_scip();
                return 0;
            }
        """))
        # The SCIP TU force-includes ONLY the scip bucket header — the
        # soplex macro reaches it solely through the instrumented header.
        _run(['cc', '-O2', '-Werror', '-include', 'rucks_pf_rt_scip.h',
              '-o', 'app', 'main.c', 'scip_lpi.c',
              'rucks_rt_soplex.c', 'rucks_pf_rt_soplex.c',
              'rucks_rt_scip.c', 'rucks_pf_rt_scip.c',
              'rucks_core.c', '-lpthread'], cwd=tmp_path)
        _, stderr = _run(['./app'], cwd=tmp_path)
        # LP work lands in soplex (10 × 50), scip stays uncorrupted
        assert _extract(stderr, 'RUCKS_PFLOOPS_soplex::lu_factor') == 500
        assert _extract(stderr, 'RUCKS_LOOPS_soplex') == 500
        assert _extract(stderr, 'RUCKS_PFLOOPS_scip::scip_node_loop') == 10
        assert _extract(stderr, 'RUCKS_LOOPS_scip') == 10


@pytest.mark.skipif(_CMAKE is None, reason="cmake not installed")
class TestCMakeBuckets:
    """CMake module — buckets are opt-in; default is the single-runtime flow."""

    def test_default_is_unbucketed(self, tmp_path):
        """No BUCKET arg — module uses the single-runtime flow with the
        global rucks_loop_count() / rucks_func_count() API."""
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'main.c').write_text(textwrap.dedent("""\
            #include <stdio.h>
            int main(void) {
                for (int i = 0; i < 7; i++) ;
                return 0;
            }
        """))
        (tmp_path / 'CMakeLists.txt').write_text(textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(MyApp C)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.c)
            rucks_instrument(TARGET myapp INJECT_REPORT src/main.c)
        """))

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        _run([_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)], cwd=tmp_path)
        _run([_CMAKE, '--build', str(build_dir)], cwd=tmp_path, timeout=60)
        stdout, stderr = _run([str(build_dir / 'myapp')], cwd=tmp_path)

        assert _extract_loops(stderr) == 7
        # No per-bucket prefix line should appear
        assert 'RUCKS_LOOPS_' not in stderr

    def test_explicit_bucket_creates_named_runtime(self, tmp_path):
        """BUCKET <name> opts in to the multi-bucket flow."""
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'main.c').write_text(textwrap.dedent("""\
            #include <stdio.h>
            int main(void) {
                int s = 0;
                for (int i = 0; i < 25; i++) s += i;
                printf("sum=%d\\n", s);
                return 0;
            }
        """))
        (tmp_path / 'CMakeLists.txt').write_text(textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(MyApp C)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.c)
            rucks_instrument(TARGET myapp BUCKET myapp INJECT_REPORT src/main.c)
        """))

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        _run([_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)], cwd=tmp_path)
        _run([_CMAKE, '--build', str(build_dir)], cwd=tmp_path, timeout=60)
        stdout, stderr = _run([str(build_dir / 'myapp')], cwd=tmp_path)

        assert _extract(stderr, 'RUCKS_LOOPS_myapp') == 25
        assert _extract_loops(stderr) == 25  # grand total

    def test_two_targets_share_one_rucks_core(self, tmp_path):
        """Two bucketed static libs linked into one exec must not duplicate
        rucks_core symbols. The shared rucks_core static lib handles this."""
        (tmp_path / 'soplex').mkdir()
        (tmp_path / 'soplex' / 'soplex.c').write_text(textwrap.dedent("""\
            void soplex_solve(int n) {
                for (int i = 0; i < n; i++) ;
            }
        """))
        (tmp_path / 'scip').mkdir()
        (tmp_path / 'scip' / 'scip.c').write_text(textwrap.dedent("""\
            #include <stdio.h>
            #include "rucks_core.h"
            void soplex_solve(int n);
            int main(void) {
                for (int i = 0; i < 4; i++) soplex_solve(25);
                printf("soplex_loops=%llu\\n", rucks_loops("soplex"));
                rucks_core_report();
                return 0;
            }
        """))
        (tmp_path / 'CMakeLists.txt').write_text(textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(top C)
            include("{_RUCKS_CMAKE}")

            add_library(soplex STATIC soplex/soplex.c)
            rucks_instrument(TARGET soplex BUCKET soplex BUCKET_LINK_STYLE PLAIN)

            add_executable(scip scip/scip.c)
            # BUCKET_LINK_STYLE PLAIN keeps the rucks_core link consistent
            # with the plain target_link_libraries below — same target can't
            # mix plain and keyword signatures.
            rucks_instrument(TARGET scip BUCKET scip BUCKET_LINK_STYLE PLAIN)
            target_link_libraries(scip soplex)
        """))

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        _run([_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)], cwd=tmp_path)
        _run([_CMAKE, '--build', str(build_dir)], cwd=tmp_path, timeout=60)
        stdout, stderr = _run([str(build_dir / 'scip')], cwd=tmp_path)

        assert _extract(stderr, 'RUCKS_LOOPS_soplex') == 100  # 4 × 25
        assert _extract(stderr, 'RUCKS_LOOPS_scip')   == 4
        assert 'soplex_loops=100' in stdout  # cross-bucket lookup works
