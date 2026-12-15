"""Unit tests: C++ emission."""

import textwrap

import pytest

from rucks import LANGUAGES, process_source

from tests.conftest import count, instrument


class TestCpp:
    def test_range_based_for(self):
        src = 'void f() { for (auto& x : vec) { x++; } }'
        result = instrument(src, 'cpp')
        assert 'RUCKS_LOOP_ACC;' in result

    def test_regular_for(self):
        src = 'void f() { for (int i=0; i<n; i++) { x++; } }'
        result = instrument(src, 'cpp')
        assert 'RUCKS_LOOP_ACC;' in result

    def test_braceless_range_for(self):
        src = 'void f() { for (auto& x : vec) foo(x); }'
        result = instrument(src, 'cpp')
        assert 'RUCKS_LOOP_ACC;' in result

    def test_braced_loop_in_macro_instrumented(self):
        src = '#define M for (auto& x : v) { x++; }'
        result = instrument(src, 'cpp')
        assert '{ RUCKS_LOOP_INC_CHK; x++; }' in result

    def test_function_entry(self):
        src = 'int main() { return 0; }'
        result = instrument(src, 'cpp')
        assert 'RUCKS_FUNC_INC;' in result

    def test_tbb_parallel_for_no_spurious_wrap(self):
        """TBB pattern: loop header in #ifdef, body shared with #else for loop.

        The for inside #ifdef has its body in the #else branch (via ERROR node).
        Rucks must NOT wrap it as a braceless loop.
        """
        src = textwrap.dedent("""\
            void f() {
            #ifdef TBB
               tbb::parallel_for(range, [&](auto r) {
                  for(int i = r.begin(); i != r.end(); ++i)
            #else
               for(int i = 0; i < n; ++i)
            #endif
                  {
                     do_work();
                  }
            #ifdef TBB
               });
            #endif
            }
        """)
        result = instrument(src, 'cpp')
        # The shared body { should get the checked counter (inside a lambda)
        assert '{ RUCKS_LOOP_INC_CHK;' in result
        # But there should be NO braceless wrapping of the #else for loop
        assert result.count('RUCKS_LOOP_INC') == 1

