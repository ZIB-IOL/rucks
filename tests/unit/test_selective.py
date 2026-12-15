"""Unit tests: edge cases and selective loop/func tracking."""

import textwrap

import pytest

from rucks import LANGUAGES, process_source

from tests.conftest import count, instrument


class TestEdgeCases:
    def test_empty_file_c(self):
        assert count('', 'c') == 0

    def test_empty_file_python(self):
        assert count('', 'python') == 0

    def test_empty_file_rust(self):
        assert count('', 'rust') == 0

    def test_empty_file_julia(self):
        assert count('', 'julia') == 0

    def test_empty_file_fortran(self):
        assert count('', 'fortran') == 0

    def test_comment_only_c(self):
        assert count('/* no code */', 'c') == 0

    def test_comment_only_python(self):
        assert count('# no code\n', 'python') == 0

    def test_deeply_nested_c(self):
        src = 'void f() { for (;;) { for (;;) { for (;;) { x++; } } } }'
        assert count(src, 'c') == 4  # 1 func + 3 loops

    def test_deeply_nested_python(self):
        src = textwrap.dedent("""\
            for a in xs:
                for b in ys:
                    for c in zs:
                        print(a, b, c)
        """)
        assert count(src, 'python') == 3  # 3 loops, no func


class TestSelectiveTracking:
    def test_no_loops_c(self):
        src = 'void f() { for (int i=0; i<10; i++) { x++; } }'
        result = instrument(src, 'c', track_loops=False)
        assert 'RUCKS_LOOP_INC' not in result
        assert 'RUCKS_FUNC_INC' in result

    def test_no_funcs_c(self):
        src = 'void f() { for (int i=0; i<10; i++) { x++; } }'
        result = instrument(src, 'c', track_funcs=False)
        # f() neither reports nor is an entry point, so its loop defers
        # into the function-scoped accumulator.
        assert 'RUCKS_LOOP_ACC' in result
        assert 'RUCKS_ACC_DECL' in result
        assert 'RUCKS_FUNC_INC' not in result

    def test_no_loops_python(self):
        src = textwrap.dedent("""\
            def f():
                for x in xs:
                    print(x)
        """)
        result = instrument(src, 'python', track_loops=False)
        assert 'loop_inc' not in result
        assert 'func_inc' in result

    def test_no_funcs_python(self):
        src = textwrap.dedent("""\
            def f():
                for x in xs:
                    print(x)
        """)
        result = instrument(src, 'python', track_funcs=False)
        assert 'loop_inc' in result
        assert 'func_inc' not in result

    def test_no_loops_rust(self):
        src = 'fn f() { for x in xs { foo(); } }'
        result = instrument(src, 'rust', track_loops=False)
        assert 'loop_inc' not in result
        assert 'func_inc' in result

    def test_no_funcs_rust(self):
        src = 'fn f() { for x in xs { foo(); } }'
        result = instrument(src, 'rust', track_funcs=False)
        # f() neither reports nor is an entry point, so its loop defers
        # into the function-scoped accumulator guard.
        assert '_rucks_acc.add();' in result
        assert 'RucksAcc::new();' in result
        assert 'func_inc' not in result

    def test_no_loops_skips_comprehensions(self):
        src = 'xs = [x*2 for x in range(10)]\n'
        result = instrument(src, 'python', track_loops=False)
        assert 'loop_inc' not in result

    def test_no_loops_count_c(self):
        src = 'void f() { for (int i=0; i<10; i++) { x++; } }'
        assert count(src, 'c', track_loops=False) == 1  # func only
        assert count(src, 'c', track_funcs=False) == 2  # loop + entry RUCKS_ENSURE
        assert count(src, 'c') == 2  # both

    def test_selective_python_import(self):
        """--no-funcs should only import loop_inc."""
        src = textwrap.dedent("""\
            for x in xs:
                print(x)
        """)
        result = instrument(src, 'python', track_funcs=False)
        assert 'from rucks_rt import loop_inc' in result
        assert 'func_inc' not in result

    def test_selective_julia_import(self):
        src = textwrap.dedent("""\
            for i in 1:10
                println(i)
            end
        """)
        result = instrument(src, 'julia', track_funcs=False)
        assert 'using RucksRT: loop_inc' in result
        assert 'func_inc' not in result



class TestDeferGuard:
    """setjmp/longjmp discards frames without running the cleanup that
    flushes a deferred loop count, so instrumenting such code with the
    accumulator on must fail rather than silently under-report."""

    def _run(self, tmp_path, monkeypatch, *extra):
        import sys
        from rucks.cli import main
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(
            sys, 'argv',
            ['rucks', 'inst', 'a.c', '-l', 'c', '-o', 'out', *extra])
        return main()

    SETJMP_SRC = ('#include <setjmp.h>\n'
                  'static jmp_buf e;\n'
                  'void g(void);\n'
                  'void f(int n) { for (int i=0;i<n;i++) g(); }\n'
                  'void bail(void) { longjmp(e, 1); }\n')
    CLEAN_SRC = ('void g(void);\n'
                 'void f(int n) { for (int i=0;i<n;i++) g(); }\n')

    def test_setjmp_is_rejected_by_default(self, tmp_path, monkeypatch, capsys):
        (tmp_path / 'a.c').write_text(self.SETJMP_SRC)
        rc = self._run(tmp_path, monkeypatch)
        err = capsys.readouterr().err
        assert rc == 1
        assert 'setjmp/longjmp' in err
        assert '--no-defer' in err
        assert not (tmp_path / 'out').exists()

    def test_no_defer_allows_setjmp_and_counts_directly(self, tmp_path,
                                                        monkeypatch, capsys):
        (tmp_path / 'a.c').write_text(self.SETJMP_SRC)
        rc = self._run(tmp_path, monkeypatch, '--no-defer')
        assert rc in (0, None), capsys.readouterr().err
        out = (tmp_path / 'out' / 'a.c').read_text()
        assert 'RUCKS_LOOP_INC;' in out
        assert 'RUCKS_LOOP_ACC' not in out

    def test_clean_code_still_defers(self, tmp_path, monkeypatch, capsys):
        (tmp_path / 'a.c').write_text(self.CLEAN_SRC)
        rc = self._run(tmp_path, monkeypatch)
        assert rc in (0, None), capsys.readouterr().err
        out = (tmp_path / 'out' / 'a.c').read_text()
        assert 'RUCKS_LOOP_ACC' in out
        assert 'RUCKS_ACC_DECL' in out
