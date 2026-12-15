"""End-to-end: Fortran instrument, compile, run."""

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


@pytest.mark.skipif(not _has_gfortran, reason='gfortran not found')
class TestFortranEndToEnd:
    def _compile_and_run(self, src, tmp_path):
        instrumented = _instrument(src, 'fortran')
        (tmp_path / 'rucks_rt.f90').write_text(RUNTIMES['fortran']['content'])
        (tmp_path / 'test.f90').write_text(instrumented)
        _run(['gfortran', '-O2', '-o', 'test', 'rucks_rt.f90', 'test.f90'],
             cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_do_loop(self, tmp_path):
        src = textwrap.dedent("""\
            program test
                use rucks_rt
                implicit none
                integer :: i, total
                total = 0
                do i = 1, 100
                    total = total + i
                end do
                print '(A,I0)', 'sum=', total
                call rucks_report()
            end program test
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=5050' in stdout
        assert _extract_loops(stderr) == 100

    def test_nested_loops(self, tmp_path):
        src = textwrap.dedent("""\
            program test
                use rucks_rt
                implicit none
                integer :: i, j, total
                total = 0
                do i = 1, 10
                    do j = 1, 20
                        total = total + 1
                    end do
                end do
                print '(A,I0)', 'sum=', total
                call rucks_report()
            end program test
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=200' in stdout
        assert _extract_loops(stderr) == 10 + 200

    def test_recursive_function(self, tmp_path):
        src = textwrap.dedent("""\
            recursive function fib(n) result(res)
                use rucks_rt
                implicit none
                integer, intent(in) :: n
                integer :: res
                if (n <= 1) then
                    res = n
                else
                    res = fib(n-1) + fib(n-2)
                end if
            end function fib

            program test
                use rucks_rt
                implicit none
                integer :: fib, result
                result = fib(10)
                print '(A,I0)', 'fib=', result
                call rucks_report()
            end program test
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'fib=55' in stdout
        assert _extract_funcs(stderr) == 177  # 177 fib calls
        assert _extract_loops(stderr) == 0

    def test_subroutine_with_loop(self, tmp_path):
        src = textwrap.dedent("""\
            subroutine process(n, total)
                use rucks_rt
                implicit none
                integer, intent(in) :: n
                integer, intent(out) :: total
                integer :: i
                total = 0
                do i = 1, n
                    total = total + i
                end do
            end subroutine process

            program test
                use rucks_rt
                implicit none
                integer :: result
                call process(100, result)
                print '(A,I0)', 'r=', result
                call rucks_report()
            end program test
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'r=5050' in stdout
        assert _extract_funcs(stderr) == 1  # process subroutine
        assert _extract_loops(stderr) == 100
        assert _extract_total(stderr) == 101

    def test_fixed_form_auto_import(self, tmp_path):
        src = (
            "      PROGRAM TEST\n"
            "      IMPLICIT NONE\n"
            "      INTEGER I,TOTAL\n"
            "      TOTAL=0\n"
            "      DO I=1,100\n"
            "      TOTAL=TOTAL+I\n"
            "      END DO\n"
            "      PRINT '(A,I0)', 'sum=', TOTAL\n"
            "      CALL RUCKS_REPORT()\n"
            "      END\n"
        )
        result, _, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            source_path='test.F')
        (tmp_path / 'rucks_rt.f90').write_text(RUNTIMES['fortran']['content'])
        (tmp_path / 'test.F').write_bytes(result)
        _run(['gfortran', '-O2', '-o', 'test', 'rucks_rt.f90', 'test.F'],
             cwd=tmp_path)
        stdout, stderr = _run(['./test'], cwd=tmp_path)
        assert 'sum=5050' in stdout
        assert _extract_loops(stderr) == 100
