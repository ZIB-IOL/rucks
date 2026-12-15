"""Unit tests: Fortran emission."""

import textwrap

import pytest

from rucks import (LANGUAGES, language_for_file, process_source,
                   render_bucket_runtime)
from rucks.runtimes import inject_atexit

from tests.conftest import count, instrument


class TestFortran:
    def test_fixed_form_extensions(self):
        for filename in ('x.f', 'x.F', 'x.for', 'x.FOR', 'x.ftn', 'x.FTN'):
            assert language_for_file(filename) is LANGUAGES['fortran']

    def test_do_loop(self):
        src = textwrap.dedent("""\
            program test
                implicit none
                integer :: i
                do i = 1, 10
                    print *, i
                end do
            end program test
        """)
        result = instrument(src, 'fortran')
        assert 'call rucks_loop_inc()' in result

    def test_do_while(self):
        src = textwrap.dedent("""\
            program test
                implicit none
                integer :: x
                x = 10
                do while (x > 0)
                    x = x - 1
                end do
            end program test
        """)
        result = instrument(src, 'fortran')
        assert 'call rucks_loop_inc()' in result

    def test_nested_loops(self):
        src = textwrap.dedent("""\
            program test
                implicit none
                integer :: i, j
                do i = 1, 10
                    do j = 1, 20
                        print *, i, j
                    end do
                end do
            end program test
        """)
        result = instrument(src, 'fortran')
        assert result.count('call rucks_loop_inc()') == 2

    def test_subroutine_entry(self):
        src = textwrap.dedent("""\
            subroutine foo(x)
                implicit none
                integer, intent(in) :: x
                print *, x
            end subroutine foo
        """)
        result = instrument(src, 'fortran')
        assert 'call rucks_func_inc()' in result

    def test_function_entry(self):
        src = textwrap.dedent("""\
            function add(a, b) result(c)
                implicit none
                integer, intent(in) :: a, b
                integer :: c
                c = a + b
            end function add
        """)
        result = instrument(src, 'fortran')
        assert 'call rucks_func_inc()' in result

    def test_multiple_subroutines(self):
        src = textwrap.dedent("""\
            subroutine a(x)
                integer, intent(in) :: x
                print *, x
            end subroutine a

            subroutine b(y)
                integer, intent(in) :: y
                print *, y
            end subroutine b
        """)
        result = instrument(src, 'fortran')
        assert result.count('call rucks_func_inc()') == 2

    def test_subroutine_with_loop(self):
        src = textwrap.dedent("""\
            subroutine sum_to(n, total)
                implicit none
                integer, intent(in) :: n
                integer, intent(out) :: total
                integer :: i
                total = 0
                do i = 1, n
                    total = total + i
                end do
            end subroutine sum_to
        """)
        result = instrument(src, 'fortran')
        assert 'call rucks_func_inc()' in result
        assert 'call rucks_loop_inc()' in result

    def test_use_added(self):
        src = textwrap.dedent("""\
            subroutine foo(x)
                implicit none
                integer, intent(in) :: x
                print *, x
            end subroutine foo
        """)
        result = instrument(src, 'fortran')
        assert 'use rucks_rt' in result

    def test_use_not_duplicated(self):
        src = textwrap.dedent("""\
            subroutine foo(x)
                use rucks_rt
                implicit none
                integer, intent(in) :: x
                print *, x
            end subroutine foo
        """)
        result = instrument(src, 'fortran')
        assert result.count('use rucks_rt') == 1

    def test_bucket_uses_suffixed_calls_and_module(self):
        src = textwrap.dedent("""\
            subroutine solve(n)
                implicit none
                integer :: n, i
                do i = 1, n
                    n = n + i
                end do
            end subroutine solve
        """)
        result, _, _ = process_source(
            src.encode(), LANGUAGES['fortran'], bucket='mumps')
        text = result.decode()
        assert 'use rucks_rt_mumps' in text
        assert 'call rucks_loop_inc_mumps()' in text
        assert 'call rucks_func_inc_mumps()' in text
        assert 'call rucks_loop_inc()' not in text
        assert 'call rucks_func_inc()' not in text

    def test_bucket_use_not_confused_by_another_runtime(self):
        src = textwrap.dedent("""\
            subroutine solve(n)
                use rucks_rt_other
                implicit none
                integer :: n, i
                do i = 1, n
                    n = n + i
                end do
            end subroutine solve
        """)
        result, _, _ = process_source(
            src.encode(), LANGUAGES['fortran'], bucket='mumps')
        text = result.decode()
        assert text.count('use rucks_rt_mumps') == 1
        assert text.count('use rucks_rt_other') == 1

    def test_fortran_bucket_runtime_has_c_bindings(self):
        files = render_bucket_runtime('mumps', language='fortran')
        module = files['rucks_rt_mumps_fortran.f90']
        assert 'module rucks_rt_mumps' in module
        assert 'bind(C, name="rucks_loop_inc_mumps")' in module
        assert 'bind(C, name="rucks_core_report")' in module
        assert 'void rucks_loop_inc_mumps(void);' in files['rucks_rt_mumps.h']

    def test_bucket_atexit_calls_core_report(self):
        source = render_bucket_runtime('mumps')['rucks_rt_mumps.c']
        result = inject_atexit(
            source, is_source=True, report='rucks_core_report')
        assert 'atexit(rucks_core_report);' in result

    def test_no_code_no_changes(self):
        src = '! just a comment\n'
        result = instrument(src, 'fortran')
        assert result == src

    def test_indentation_preserved(self):
        src = textwrap.dedent("""\
            subroutine outer()
                implicit none
                integer :: i
                do i = 1, 10
                    print *, i
                end do
            end subroutine outer
        """)
        result = instrument(src, 'fortran')
        lines = result.split('\n')
        loop_inc_lines = [l for l in lines if 'call rucks_loop_inc()' in l]
        assert len(loop_inc_lines) == 1
        assert loop_inc_lines[0] == '        call rucks_loop_inc()'

    def test_fixed_form_columns_and_use(self):
        src = textwrap.dedent("""\
                  SUBROUTINE FOO(N)
                  IMPLICIT NONE
                  INTEGER N,I
                  DO I=1,N
            N=N+I
                  END DO
                  END
        """)
        result, count, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            source_path='foo.F')
        text = result.decode()
        assert count == 1
        for line in text.splitlines():
            if 'rucks_' in line.lower():
                assert line.startswith('      ')
        assert text.lower().count('use rucks_rt') == 1

    def test_fixed_form_doxygen_code_is_not_parsed(self):
        src = ("*> SUBROUTINE FAKE( A, N )\n"
               "*> DO I = 1, N\n"
               "*> A(I) = I\n"
               "*> END DO\n"
               "      SUBROUTINE REAL(A,N)\n"
               "      INTEGER N,I\n"
               "      DOUBLE PRECISION A(N)\n"
               "      DO I=1,N\n"
               "      A(I)=I\n"
               "      END DO\n"
               "      END\n")
        result, edits, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            bucket='lapack', source_path='documented.f')
        text = result.decode()
        assert edits == 1
        assert text.startswith('*> SUBROUTINE FAKE')
        assert '*> DO I = 1, N\n*> A(I) = I' in text
        assert ('      SUBROUTINE REAL(A,N)\n'
                '      use rucks_rt_lapack\n') in text
        assert text.count('call rucks_loop_inc_lapack()') == 1

    def test_fixed_form_continued_do_header_stays_contiguous(self):
        src = ("      SUBROUTINE SCALE(C,G,R)\n"
               "      DOUBLE PRECISION C,G,R\n"
               "      DO WHILE( C.LT.G .AND.\n"
               "     $          R.GT.0D0 )\n"
               "         C=C+1D0\n"
               "      END DO\n"
               "      END\n")
        result, edits, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            bucket='lapack', source_path='continued.f')
        text = result.decode()
        assert edits == 1
        assert ("      DO WHILE( C.LT.G .AND.\n"
                "     $          R.GT.0D0 )\n"
                "         call rucks_loop_inc_lapack()\n") in text

    def test_fixed_form_labelled_do(self):
        src = ("      SUBROUTINE SUMTO(N,S)\n"
               "      INTEGER N,I,S\n"
               "      S=0\n"
               "      DO 10 I=1,N\n"
               "      S=S+I\n"
               " 10   CONTINUE\n"
               "      END\n")
        result, edits, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            bucket='lapack', source_path='labelled.f')
        text = result.decode()
        assert edits == 1
        assert ("      DO 10 I=1,N\n"
                "      call rucks_loop_inc_lapack()\n"
                "      S=S+I\n") in text

    def test_fixed_form_function_references_do_not_receive_use(self):
        src = ("      SUBROUTINE WORK(A,N)\n"
               "      INTEGER N,I\n"
               "      DOUBLE PRECISION A(N),TEMP\n"
               "      DO I=1,N\n"
               "         TEMP = MIN(A(I),1D0)\n"
               "      END DO\n"
               "      GO TO 10\n"
               " 10   CONTINUE\n"
               "      END\n")
        result, edits, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            bucket='lapack', source_path='references.f')
        text = result.decode()
        assert edits == 1
        assert text.count('use rucks_rt_lapack') == 1
        assert ('      SUBROUTINE WORK(A,N)\n'
                '      use rucks_rt_lapack\n') in text
        assert 'use rucks_rt_lapack\nTEMP' not in text
        assert 'use rucks_rt_lapack\nGO TO' not in text

    def test_use_added_to_each_instrumented_unit(self):
        src = textwrap.dedent("""\
            subroutine a(n)
                implicit none
                integer n, i
                do i = 1, n
                    n = n + i
                end do
            end subroutine a

            subroutine b(n)
                implicit none
                integer n, i
                do i = 1, n
                    n = n + i
                end do
            end subroutine b
        """)
        result = instrument(src, 'fortran')
        assert result.count('use rucks_rt') == 2

    def test_use_added_inside_module_procedure(self):
        src = textwrap.dedent("""\
            module workers
            contains
                subroutine work(n)
                    implicit none
                    integer n, i
                    do i = 1, n
                        n = n + i
                    end do
                end subroutine work
            end module workers
        """)
        result = instrument(src, 'fortran')
        assert result.count('use rucks_rt') == 1
        assert result.index('use rucks_rt') > result.index('subroutine work')

    def test_use_added_after_continued_header(self):
        # Fixed-form header whose argument list continues on the next line:
        # the USE must land after the continuation, not split the header.
        src = textwrap.dedent("""\
            C comment
            C comment
                      SUBROUTINE CMUMPS_MTRANSB
                 &           (M,N,NE)
                      IMPLICIT NONE
                      INTEGER :: M,N,NUM
                      DO I=1,M
                      CONTINUE
                      END DO
                      END
        """)
        result, count, _ = process_source(
            src.encode(), LANGUAGES['fortran'], track_funcs=False,
            bucket='mumps', source_path='x.F')
        assert count == 1
        lines = result.decode().splitlines()
        use_line = next(i for i, l in enumerate(lines)
                        if 'use rucks_rt' in l)
        # the USE must be after the header continuation and before IMPLICIT
        assert '(M,N,NE' in lines[use_line - 1]
        assert 'IMPLICIT NONE' in lines[use_line + 1]
