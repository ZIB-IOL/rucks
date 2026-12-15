"""Unit tests: Python emission."""

import textwrap

import pytest

from rucks import LANGUAGES, process_source

from tests.conftest import count, instrument


class TestPython:
    def test_for_loop(self):
        src = textwrap.dedent("""\
            for x in xs:
                print(x)
        """)
        result = instrument(src, 'python')
        assert 'loop_inc()' in result

    def test_while_loop(self):
        src = textwrap.dedent("""\
            while x > 0:
                x -= 1
        """)
        result = instrument(src, 'python')
        assert 'loop_inc()' in result

    def test_nested_loops(self):
        src = textwrap.dedent("""\
            for x in xs:
                for y in ys:
                    print(x, y)
        """)
        result = instrument(src, 'python')
        assert result.count('loop_inc()') == 2

    def test_indentation_preserved(self):
        src = textwrap.dedent("""\
            def f():
                for x in xs:
                    print(x)
        """)
        result = instrument(src, 'python')
        lines = result.split('\n')
        inc_lines = [l for l in lines if 'loop_inc()' in l]
        assert len(inc_lines) == 1
        assert inc_lines[0] == '        loop_inc()'

    def test_list_comprehension(self):
        src = 'xs = [x*2 for x in range(10)]'
        result = instrument(src, 'python')
        assert '(loop_inc(), x*2)[-1]' in result

    def test_set_comprehension(self):
        src = 'xs = {x*2 for x in range(10)}'
        result = instrument(src, 'python')
        assert '(loop_inc(), x*2)[-1]' in result

    def test_generator_expression(self):
        src = 'xs = sum(x*2 for x in range(10))'
        result = instrument(src, 'python')
        assert '(loop_inc(), x*2)[-1]' in result

    def test_dict_comprehension(self):
        src = 'xs = {k: v*2 for k, v in items}'
        result = instrument(src, 'python')
        assert '(loop_inc(), v*2)[-1]' in result
        assert '{k:' in result or '{k :' in result

    def test_nested_comprehension(self):
        src = 'xs = [x+y for x in range(10) for y in range(5)]'
        result = instrument(src, 'python')
        assert result.count('loop_inc()') == 1

    def test_import_added(self):
        src = textwrap.dedent("""\
            import os

            for x in xs:
                print(x)
        """)
        result = instrument(src, 'python')
        assert 'from rucks_rt import loop_inc, func_inc' in result

    def test_import_not_duplicated(self):
        src = textwrap.dedent("""\
            from rucks_rt import loop_inc, func_inc

            for x in xs:
                print(x)
        """)
        result = instrument(src, 'python')
        assert result.count('from rucks_rt import') == 1

    def test_no_loops_or_funcs_no_changes(self):
        src = 'x = 1\ny = 2\n'
        result = instrument(src, 'python')
        assert result == src

    def test_for_else(self):
        src = textwrap.dedent("""\
            for x in xs:
                print(x)
            else:
                print("done")
        """)
        result = instrument(src, 'python')
        assert result.count('loop_inc()') == 1

    def test_while_else(self):
        src = textwrap.dedent("""\
            while x > 0:
                x -= 1
            else:
                print("done")
        """)
        result = instrument(src, 'python')
        assert result.count('loop_inc()') == 1

    def test_comprehension_with_condition(self):
        src = 'xs = [x for x in range(10) if x > 5]'
        result = instrument(src, 'python')
        assert 'loop_inc()' in result

    def test_function_entry(self):
        src = textwrap.dedent("""\
            def f():
                return 1
        """)
        result = instrument(src, 'python')
        assert 'func_inc()' in result

    def test_multiple_functions(self):
        src = textwrap.dedent("""\
            def a():
                pass

            def b():
                pass

            def c():
                pass
        """)
        result = instrument(src, 'python')
        assert result.count('func_inc()') == 3

    def test_function_with_loop(self):
        src = textwrap.dedent("""\
            def f():
                for x in xs:
                    print(x)
        """)
        result = instrument(src, 'python')
        assert 'func_inc()' in result
        assert 'loop_inc()' in result

    def test_nested_function(self):
        src = textwrap.dedent("""\
            def outer():
                def inner():
                    pass
                inner()
        """)
        result = instrument(src, 'python')
        assert result.count('func_inc()') == 2

