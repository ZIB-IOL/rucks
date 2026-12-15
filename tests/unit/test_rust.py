"""Unit tests: Rust loops, functions, iterator chains."""

import textwrap

import pytest

from rucks import LANGUAGES, process_source

from tests.conftest import count, instrument


class TestRust:
    def test_for_loop(self):
        src = 'fn f() { for x in xs { println!("{}", x); } }'
        result = instrument(src, 'rust')
        # f defers: a local accumulator guard, flushed on return.
        assert 'let mut _rucks_acc = crate::rucks_rt::RucksAcc::new();' in result
        assert '_rucks_acc.add();' in result
        assert result.count('_rucks_acc.add();') == 1

    def test_while_loop(self):
        src = 'fn f() { while x > 0 { x -= 1; } }'
        result = instrument(src, 'rust')
        assert '_rucks_acc.add();' in result

    def test_infinite_loop(self):
        src = 'fn f() { loop { break; } }'
        result = instrument(src, 'rust')
        assert '_rucks_acc.add();' in result

    def test_while_let(self):
        src = 'fn f() { while let Some(x) = iter.next() { process(x); } }'
        result = instrument(src, 'rust')
        assert '_rucks_acc.add();' in result

    def test_labeled_loop(self):
        src = "fn f() { 'outer: for x in xs { for y in ys { break 'outer; } } }"
        result = instrument(src, 'rust')
        assert result.count('_rucks_acc.add();') == 2

    def test_nested_loops(self):
        src = 'fn f() { for x in xs { while y > 0 { y -= 1; } } }'
        result = instrument(src, 'rust')
        assert result.count('_rucks_acc.add();') == 2

    def test_reporting_function_counts_direct(self):
        """A function that observes the counters must not defer: its own
        pending count has not flushed yet, so it would read a zero."""
        src = 'fn main() { for x in xs { foo(); } rucks_rt::report(); }'
        result = instrument(src, 'rust')
        assert 'RucksAcc' not in result
        assert result.count('crate::rucks_rt::loop_inc();') == 1

    def test_main_never_defers(self):
        """main is excluded by name too, so a report added later (parity
        with C's INJECT_REPORT) cannot read a pending zero."""
        src = 'fn main() { for x in xs { foo(); } }'
        result = instrument(src, 'rust')
        assert 'RucksAcc' not in result
        assert 'crate::rucks_rt::loop_inc();' in result

    def test_closure_loop_counts_direct(self):
        """A closure may outlive the frame, so a loop inside it must not
        reach for the enclosing function's accumulator."""
        src = 'fn f() { let g = |x| { for i in 0..n { foo(i); } }; }'
        result = instrument(src, 'rust')
        assert 'RucksAcc' not in result  # f itself has no top-level loop
        assert 'crate::rucks_rt::loop_inc();' in result

    def test_async_block_loop_counts_direct(self):
        src = 'fn f() { let fut = async { for i in 0..n { foo(i); } }; }'
        result = instrument(src, 'rust')
        assert 'RucksAcc' not in result
        assert 'crate::rucks_rt::loop_inc();' in result

    def test_no_use_added(self):
        """Rust uses crate:: prefix, so no use statement is inserted."""
        src = 'use std::io;\nfn f() { for x in xs { foo(); } }'
        result = instrument(src, 'rust')
        assert 'use rucks_rt::' not in result
        assert 'crate::rucks_rt::RucksAcc' in result
        assert '_rucks_acc.add();' in result

    def test_loops_only_mode_guard_without_func_inc(self):
        """track_funcs=False (the CLI default): a deferring function's entry
        is just the accumulator — no func_inc, no registration; the flush
        registers the thread."""
        src = 'fn f() { for x in xs { foo(); } }'
        result = instrument(src, 'rust', track_funcs=False)
        assert 'let mut _rucks_acc = crate::rucks_rt::RucksAcc::new();' in result
        assert 'rucks_rt::func_inc' not in result
        assert '_rucks_acc.add();' in result

    def test_loop_free_function_has_no_guard(self):
        src = 'fn f() { let x = 1; }'
        result = instrument(src, 'rust')
        assert 'RucksAcc' not in result
        assert 'crate::rucks_rt::func_inc();' in result

    def test_no_code_no_changes(self):
        src = 'const X: i32 = 1;'
        result = instrument(src, 'rust')
        assert result == src

    def test_function_entry(self):
        src = 'fn f() { let x = 1; }'
        result = instrument(src, 'rust')
        assert 'rucks_rt::func_inc();' in result

    def test_exclude_funcs(self):
        """Excluded functions get no entry counter and no loop counters."""
        src = 'fn f() { for x in xs { foo(); } } fn g() { }'
        result, _, _ = process_source(src.encode(), LANGUAGES['rust'],
                                      exclude_funcs=['f'])
        result = result.decode()
        # only g's entry is counted
        assert result.count('rucks_rt::func_inc();') == 1
        # f's loop is also skipped
        assert 'rucks_rt::loop_inc();' not in result

    def test_multiple_functions(self):
        src = 'fn a() { } fn b() { } fn c() { }'
        result = instrument(src, 'rust')
        assert result.count('rucks_rt::func_inc();') == 3


class TestRustIterators:
    def test_collect_gets_inspect(self):
        src = 'fn f() { let v: Vec<_> = xs.iter().collect(); }'
        result = instrument(src, 'rust')
        assert '.inspect(|_| { crate::rucks_rt::loop_inc(); }).collect()' in result

    def test_chain_collect(self):
        """Long chain ending in .collect() — inspect only before terminal."""
        src = 'fn f() { let v: Vec<_> = xs.iter().filter(|x| **x > 0).map(|x| x * 2).collect(); }'
        result = instrument(src, 'rust')
        assert result.count('.inspect(') == 1
        assert '.inspect(|_| { crate::rucks_rt::loop_inc(); }).collect()' in result

    def test_for_each_closure_instrumented(self):
        src = 'fn f() { xs.iter().for_each(|x| { println!("{}", x); }); }'
        result = instrument(src, 'rust')
        assert 'for_each(|x| { crate::rucks_rt::loop_inc();' in result
        assert '.inspect(' not in result

    def test_chain_for_each(self):
        """Long chain ending in .for_each() — only terminal closure instrumented."""
        src = 'fn f() { xs.iter().filter(|x| **x > 0).for_each(|x| { process(x); }); }'
        result = instrument(src, 'rust')
        assert result.count('loop_inc') == 1
        assert 'for_each(|x| { crate::rucks_rt::loop_inc();' in result

    def test_fold_inline_closure(self):
        src = 'fn f() { let s = xs.iter().fold(0, |acc, x| acc + x); }'
        result = instrument(src, 'rust')
        assert '|acc, x| { crate::rucks_rt::loop_inc(); acc + x }' in result

    def test_any(self):
        src = 'fn f() { let b = xs.iter().any(|x| *x > 0); }'
        result = instrument(src, 'rust')
        assert 'loop_inc()' in result

    def test_all(self):
        src = 'fn f() { let b = xs.iter().all(|x| *x > 0); }'
        result = instrument(src, 'rust')
        assert 'loop_inc()' in result

    def test_find(self):
        src = 'fn f() { let v = xs.iter().find(|x| **x == 3); }'
        result = instrument(src, 'rust')
        assert 'loop_inc()' in result

    def test_count_gets_inspect(self):
        src = 'fn f() { let n = xs.iter().count(); }'
        result = instrument(src, 'rust')
        assert '.inspect(' in result

    def test_sum_gets_inspect(self):
        src = 'fn f() { let s: i32 = xs.iter().sum(); }'
        result = instrument(src, 'rust')
        assert '.inspect(' in result

    def test_min_max_get_inspect(self):
        src = 'fn f() { let a = xs.iter().min(); let b = xs.iter().max(); }'
        result = instrument(src, 'rust')
        assert result.count('.inspect(') == 2

    def test_last_gets_inspect(self):
        src = 'fn f() { let v = xs.iter().last(); }'
        result = instrument(src, 'rust')
        assert '.inspect(' in result

    def test_chain_count(self):
        """filter().count() — inspect before terminal, not on intermediate."""
        src = 'fn f() { let n = xs.iter().filter(|x| **x > 0).count(); }'
        result = instrument(src, 'rust')
        assert result.count('loop_inc') == 1
        assert '.inspect(|_| { crate::rucks_rt::loop_inc(); }).count()' in result

    def test_chain_sum(self):
        src = 'fn f() { let s: i32 = xs.iter().map(|x| x * 2).sum(); }'
        result = instrument(src, 'rust')
        assert result.count('loop_inc') == 1
        assert '.inspect(' in result

    def test_nested_for_and_iterator(self):
        """For loop containing iterator chain — both counted. The for loop
        defers into the accumulator; the chain closure counts direct."""
        src = 'fn f() { for x in &xs { let v: Vec<_> = xs.iter().collect(); } }'
        result = instrument(src, 'rust')
        assert result.count('_rucks_acc.add();') == 1
        assert result.count('loop_inc') == 1

    def test_no_loops_skips_iterators(self):
        src = 'fn f() { let v: Vec<_> = xs.iter().collect(); }'
        result = instrument(src, 'rust', track_loops=False)
        assert '.inspect(' not in result
        assert 'func_inc' in result

    def test_intermediate_adapters_not_instrumented(self):
        """map/filter closures should NOT be instrumented."""
        src = 'fn f() { let v: Vec<_> = xs.iter().map(|x| x * 2).filter(|x| *x > 0).collect(); }'
        result = instrument(src, 'rust')
        # Only 1 loop_inc: the .inspect() before .collect()
        assert result.count('loop_inc') == 1

    def test_reduce(self):
        src = 'fn f() { let s = xs.iter().copied().reduce(|a, b| a + b); }'
        result = instrument(src, 'rust')
        assert 'loop_inc()' in result

    def test_partition(self):
        src = 'fn f() { let (a, b): (Vec<_>, Vec<_>) = xs.iter().partition(|x| **x > 0); }'
        result = instrument(src, 'rust')
        assert 'loop_inc()' in result

