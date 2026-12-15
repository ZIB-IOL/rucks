"""End-to-end: RucksInstrument.cmake integration."""

import os
import platform
import shutil
import subprocess
import sys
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


@pytest.mark.skipif(_CMAKE is None, reason="cmake not installed")
class TestCMakeModule:
    """Smoke tests for cmake/RucksInstrument.cmake."""

    MAIN_CPP = textwrap.dedent("""\
        #include <cstdio>
        int compute(int n);
        int main() {
            int s = compute(50);
            std::printf("sum=%d\\n", s);
            return 0;
        }
    """)

    LIB_CPP = textwrap.dedent("""\
        int compute(int n) {
            int s = 0;
            for (int i = 0; i < n; i++) s += i;
            return s;
        }
    """)

    def _build_and_run(self, tmp_path, cmake_lists):
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'main.cpp').write_text(self.MAIN_CPP)
        (tmp_path / 'src' / 'lib.cpp').write_text(self.LIB_CPP)
        (tmp_path / 'CMakeLists.txt').write_text(cmake_lists)

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        _run([_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)], cwd=tmp_path)
        _run([_CMAKE, '--build', str(build_dir)], cwd=tmp_path, timeout=60)

        binary = build_dir / 'myapp'
        return _run([str(binary)], cwd=tmp_path)

    def test_auto_discover_sources(self, tmp_path):
        """SOURCES omitted — module reads them from the target."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                INJECT_REPORT src/main.cpp
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50
        assert _extract_funcs(stderr) == 0  # function entries are opt-in (FUNCS)

    def test_auto_discover_language(self, tmp_path):
        """LANGUAGE omitted — module infers it from the target's source
        extensions when SOURCES is also omitted."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                INJECT_REPORT src/main.cpp
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50
        assert _extract_funcs(stderr) == 0

    def test_explicit_sources_requires_language(self, tmp_path):
        """SOURCES with no LANGUAGE produces a clear error — we can't
        safely infer from a partial source list."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp)
            rucks_instrument(
                TARGET myapp
                SOURCES src/main.cpp src/lib.cpp
            )
        """)
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'main.cpp').write_text(self.MAIN_CPP)
        (tmp_path / 'src' / 'lib.cpp').write_text(self.LIB_CPP)
        (tmp_path / 'CMakeLists.txt').write_text(cmake_lists)

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        result = subprocess.run(
            [_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)],
            capture_output=True, text=True, timeout=30)
        assert result.returncode != 0
        assert 'LANGUAGE is required' in (result.stderr + result.stdout)

    def test_explicit_sources(self, tmp_path):
        """SOURCES given explicitly — original behavior preserved."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                SOURCES src/main.cpp src/lib.cpp
                INJECT_REPORT src/main.cpp
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50
        assert _extract_funcs(stderr) == 0

    def test_auto_discover_picks_up_later_target_sources(self, tmp_path):
        """Files added via target_sources() AFTER rucks_instrument() still
        get instrumented, thanks to the end-of-directory defer."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                INJECT_REPORT src/main.cpp
            )
            target_sources(myapp PRIVATE src/lib.cpp)
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50
        assert _extract_funcs(stderr) == 0

    def test_funcs_opt_in(self, tmp_path):
        """FUNCS turns function-entry counting back on. Without it the
        default is loops-only, covered by the tests above."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                FUNCS
                INJECT_REPORT src/main.cpp
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50
        assert _extract_funcs(stderr) == 2  # main + compute

    def test_exclude_funcs_option(self, tmp_path):
        """EXCLUDE_FUNCS drops a function's entry counter and its loops.

        Uses a wrapper around the dev-checkout rucks, since a stale installed
        binary may predate the --exclude-funcs flag.
        """
        dev_rucks = tmp_path / 'rucks'
        dev_rucks.write_text(textwrap.dedent(f"""\
            #!/bin/sh
            exec "{sys.executable}" -c \
              'import sys; sys.argv[0]="rucks"; from rucks import main; sys.exit(main())' "$@"
        """))
        dev_rucks.chmod(0o755)
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            set(RUCKS_EXECUTABLE "{dev_rucks}")
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                FUNCS
                EXCLUDE_FUNCS compute
                INJECT_REPORT src/main.cpp
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        # compute is excluded entirely: only main is counted as a function entry
        assert _extract_funcs(stderr) == 1
        # compute's loop is skipped too
        assert _extract_loops(stderr) == 0

    def test_no_defer_option(self, tmp_path):
        """NO_DEFER forwards --no-defer, so loops count straight into the
        counter instead of a function-scoped accumulator."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                NO_DEFER
                INJECT_REPORT src/main.cpp
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50      # same count either way

    def test_auto_discover_per_function(self, tmp_path):
        """PER_FUNCTION mode emits per-function loop counters."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                PER_FUNCTION
                INJECT_REPORT src/main.cpp
            )
        """)
        _, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'RUCKS_PFLOOPS_lib::compute=50' in stderr

    def test_report_at_exit(self, tmp_path):
        """REPORT_AT_EXIT registers an atexit hook so no INJECT_REPORT is
        needed. Regression for a missing <stdlib.h> include in the atexit
        snippet that broke C++ builds."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                REPORT_AT_EXIT
            )
        """)
        stdout, stderr = self._build_and_run(tmp_path, cmake_lists)
        assert 'sum=1225' in stdout
        assert _extract_loops(stderr) == 50
        assert _extract_funcs(stderr) == 0

    def test_find_package_resolves_via_install_layout(self, tmp_path):
        """RucksConfig.cmake derives the rucks binary path from its own
        location: <prefix>/share/cmake/Rucks/ → <prefix>/bin/rucks. We
        construct a fake install layout and verify find_package succeeds
        without rucks being on PATH and without any -DRUCKS_EXECUTABLE
        override."""
        real_rucks = shutil.which('rucks')
        if not real_rucks:
            pytest.skip("rucks not on PATH")

        fake_prefix = tmp_path / 'fake_install'
        cmake_dir = fake_prefix / 'share' / 'cmake' / 'Rucks'
        bin_dir = fake_prefix / 'bin'
        cmake_dir.mkdir(parents=True)
        bin_dir.mkdir(parents=True)
        for name in ('RucksConfig.cmake', 'RucksInstrument.cmake'):
            (cmake_dir / name).write_bytes(
                (open(os.path.join(_RUCKS_CMAKE_DIR, name), 'rb').read()))
        os.symlink(real_rucks, bin_dir / 'rucks')

        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            find_package(Rucks REQUIRED)
            if(NOT RUCKS_EXECUTABLE STREQUAL "{bin_dir}/rucks")
                message(FATAL_ERROR
                    "expected RUCKS_EXECUTABLE={bin_dir}/rucks "
                    "but got ${{RUCKS_EXECUTABLE}}")
            endif()
            add_executable(myapp src/main.cpp src/lib.cpp)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
                INJECT_REPORT src/main.cpp
            )
        """)
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'main.cpp').write_text(self.MAIN_CPP)
        (tmp_path / 'src' / 'lib.cpp').write_text(self.LIB_CPP)
        (tmp_path / 'CMakeLists.txt').write_text(cmake_lists)

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        # Strip rucks from PATH to prove RucksConfig doesn't lean on it.
        env = os.environ.copy()
        env['PATH'] = ':'.join(p for p in env.get('PATH', '').split(':')
                               if not os.path.exists(os.path.join(p, 'rucks')))
        subprocess.run(
            [_CMAKE, '-S', str(tmp_path), '-B', str(build_dir),
             f'-DCMAKE_PREFIX_PATH={fake_prefix}'],
            cwd=tmp_path, env=env, capture_output=True, text=True,
            check=True, timeout=30)
        subprocess.run(
            [_CMAKE, '--build', str(build_dir)],
            cwd=tmp_path, env=env, capture_output=True, text=True,
            check=True, timeout=60)
        result = subprocess.run(
            [str(build_dir / 'myapp')], cwd=tmp_path,
            capture_output=True, text=True, check=True, timeout=10)
        assert 'sum=1225' in result.stdout
        assert _extract_loops(result.stderr) == 50
        assert _extract_funcs(result.stderr) == 0

    # ── HEADERS scope warning ──────────────────────────────────────────
    # Instrumented headers are private to the target, so bodies defined in
    # them (templates, inline functions) compile uninstrumented in any
    # consumer — silently, with near-empty counters as the only symptom.

    HDR_BODY = textwrap.dedent("""\
        #ifndef SOLVER_H
        #define SOLVER_H
        static inline int solve(int n) {
            int s = 0;
            for (int i = 0; i < n; i++) s += i;
            return s;
        }
        #endif
    """)

    HDR_MACRO_ONLY = textwrap.dedent("""\
        #ifndef EACH_H
        #define EACH_H
        #define FOR_EACH(i, n) for (int i = 0; i < (n); i++) { }
        #endif
    """)

    def _configure_with_header(self, tmp_path, header_text, target='library',
                               extra_args=''):
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'inc').mkdir()
        (tmp_path / 'src' / 'inc' / 'hdr.h').write_text(header_text)
        (tmp_path / 'src' / 'lib.c').write_text(
            '#include "inc/hdr.h"\nint lib_entry(int n) { return n; }\n')
        if target == 'library':
            decl = ('add_library(mylib STATIC src/lib.c)\n'
                    'rucks_instrument(TARGET mylib LANGUAGE C '
                    'HEADERS src/inc/hdr.h HEADER_BASE src)')
        else:
            (tmp_path / 'src' / 'main.c').write_text(
                '#include "inc/hdr.h"\nint main(void){ return 0; }\n')
            decl = ('add_executable(myapp src/main.c)\n'
                    'rucks_instrument(TARGET myapp LANGUAGE C '
                    'HEADERS src/inc/hdr.h HEADER_BASE src)')
        (tmp_path / 'CMakeLists.txt').write_text(textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(HdrScope C)
            include("{_RUCKS_CMAKE}")
            {decl}
        """))
        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        cmd = [_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)]
        if extra_args:
            cmd.append(extra_args)
        stdout, stderr = _run(cmd, cwd=tmp_path)
        return stdout + stderr

    def test_header_body_warns_for_library(self, tmp_path):
        out = self._configure_with_header(tmp_path, self.HDR_BODY)
        assert 'define function' in out and 'inc/hdr.h' in out

    def test_header_warning_silenced(self, tmp_path):
        out = self._configure_with_header(
            tmp_path, self.HDR_BODY, extra_args='-DRUCKS_QUIET_HEADER_SCOPE=ON')
        assert 'define function' not in out

    def test_macro_only_header_does_not_warn(self, tmp_path):
        # A macro body expands inside the library's own TUs — nothing is
        # shared with consumers, so this legitimate use stays quiet.
        out = self._configure_with_header(tmp_path, self.HDR_MACRO_ONLY)
        assert 'define function' not in out

    def test_executable_header_does_not_warn(self, tmp_path):
        # An executable has no consumers to under-count for.
        out = self._configure_with_header(tmp_path, self.HDR_BODY,
                                          target='executable')
        assert 'define function' not in out

    def test_generator_expression_rejected(self, tmp_path):
        """Generator expressions in target SOURCES produce a clear error."""
        cmake_lists = textwrap.dedent(f"""\
            cmake_minimum_required(VERSION 3.19)
            project(rucks_test CXX)
            include("{_RUCKS_CMAKE}")
            add_executable(myapp src/main.cpp src/lib.cpp)
            target_sources(myapp PRIVATE $<$<CONFIG:Debug>:src/dbg.cpp>)
            rucks_instrument(
                TARGET myapp
                LANGUAGE CXX
            )
        """)
        (tmp_path / 'src').mkdir()
        (tmp_path / 'src' / 'main.cpp').write_text(self.MAIN_CPP)
        (tmp_path / 'src' / 'lib.cpp').write_text(self.LIB_CPP)
        (tmp_path / 'CMakeLists.txt').write_text(cmake_lists)

        build_dir = tmp_path / 'build'
        build_dir.mkdir()
        result = subprocess.run(
            [_CMAKE, '-S', str(tmp_path), '-B', str(build_dir)],
            capture_output=True, text=True, timeout=30)
        assert result.returncode != 0
        assert 'generator expressions' in (result.stderr + result.stdout).lower()

