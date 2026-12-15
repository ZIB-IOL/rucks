"""Unit tests: Julia emission."""

import textwrap

import pytest

from rucks import LANGUAGES, process_source

from tests.conftest import count, instrument


class TestJulia:
    def test_for_loop(self):
        src = textwrap.dedent("""\
            for i in 1:10
                println(i)
            end
        """)
        result = instrument(src, 'julia')
        assert 'loop_inc()' in result

    def test_while_loop(self):
        src = textwrap.dedent("""\
            while x > 0
                x -= 1
            end
        """)
        result = instrument(src, 'julia')
        assert 'loop_inc()' in result

    def test_nested_loops(self):
        src = textwrap.dedent("""\
            for i in 1:10
                for j in 1:20
                    println(i, j)
                end
            end
        """)
        result = instrument(src, 'julia')
        assert result.count('loop_inc()') == 2

    def test_function_entry(self):
        src = textwrap.dedent("""\
            function f(x)
                return x + 1
            end
        """)
        result = instrument(src, 'julia')
        assert 'func_inc()' in result

    def test_multiple_functions(self):
        src = textwrap.dedent("""\
            function a()
                return 1
            end

            function b()
                return 2
            end
        """)
        result = instrument(src, 'julia')
        assert result.count('func_inc()') == 2

    def test_function_with_loop(self):
        src = textwrap.dedent("""\
            function sum_to(n)
                total = 0
                for i in 1:n
                    total += i
                end
                return total
            end
        """)
        result = instrument(src, 'julia')
        assert 'local var"##rucks_acc#" = UInt64(0); func_inc(); try' in result
        assert 'var"##rucks_acc#" += UInt64(1)' in result
        assert 'finally\n        loop_inc(var"##rucks_acc#")\n    end' in result

    def test_loop_free_function_is_not_wrapped(self):
        result = instrument('function f()\n    return 1\nend\n', 'julia')
        assert 'func_inc()' in result
        assert '##rucks_acc#' not in result
        assert 'finally' not in result

    def test_loops_only_uses_accumulator(self):
        src = 'function f(n)\n    for i in 1:n\n    end\nend\n'
        result, _, _ = process_source(src.encode(), LANGUAGES['julia'],
                                      track_funcs=False)
        result = result.decode()
        assert 'local var"##rucks_acc#" = UInt64(0); try' in result
        assert 'var"##rucks_acc#" += UInt64(1)' in result
        assert 'func_inc()' not in result

    def test_no_defer_counts_directly(self):
        src = 'function f(n)\n    for i in 1:n\n    end\nend\n'
        result, _, _ = process_source(src.encode(), LANGUAGES['julia'],
                                      defer=False)
        result = result.decode()
        assert 'loop_inc()' in result
        assert '##rucks_acc#' not in result

    def test_querying_function_does_not_defer(self):
        src = textwrap.dedent("""\
            function f(n)
                for i in 1:n
                end
                return loop_count()
            end
        """)
        result = instrument(src, 'julia')
        assert 'loop_inc()' in result
        assert '##rucks_acc#' not in result

    def test_comprehension(self):
        src = 'xs = [x^2 for x in 1:10]'
        result = instrument(src, 'julia')
        assert 'loop_inc()' in result

    def test_comprehension_in_function_uses_accumulator(self):
        src = 'function f(n)\n    return [x*x for x in 1:n]\nend\n'
        result = instrument(src, 'julia')
        assert '(var"##rucks_acc#" += UInt64(1); x*x)' in result

    def test_escaping_closure_counts_directly(self):
        src = textwrap.dedent("""\
            function make_worker()
                return n -> begin
                    for i in 1:n
                    end
                end
            end
        """)
        result = instrument(src, 'julia')
        assert 'loop_inc()' in result
        assert '##rucks_acc#' not in result

    def test_threaded_macro_counts_directly(self):
        src = textwrap.dedent("""\
            function work(n)
                Threads.@threads for i in 1:n
                    println(i)
                end
            end
        """)
        result = instrument(src, 'julia')
        assert 'loop_inc()' in result
        assert '##rucks_acc#' not in result

    def test_using_added(self):
        src = textwrap.dedent("""\
            function f()
                return 1
            end
        """)
        result = instrument(src, 'julia')
        assert 'using RucksRT: loop_inc, func_inc' in result

    def test_using_not_duplicated(self):
        src = textwrap.dedent("""\
            using RucksRT: loop_inc, func_inc

            function f()
                return 1
            end
        """)
        result = instrument(src, 'julia')
        assert result.count('using RucksRT') == 1

    def test_no_code_no_changes(self):
        src = 'x = 1\n'
        result = instrument(src, 'julia')
        assert result == src

    def test_indentation_preserved(self):
        src = textwrap.dedent("""\
            function outer()
                for i in 1:10
                    println(i)
                end
            end
        """)
        result = instrument(src, 'julia')
        lines = result.split('\n')
        loop_inc_lines = [l for l in lines
                          if 'var"##rucks_acc#" += UInt64(1)' in l]
        assert len(loop_inc_lines) == 1
        assert loop_inc_lines[0] == '        var"##rucks_acc#" += UInt64(1)'
