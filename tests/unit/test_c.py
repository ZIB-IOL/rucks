"""Unit tests: C loop/function/macro/per-function emission."""

import textwrap

import pytest

from rucks import LANGUAGES, process_source

from tests.conftest import count, instrument


class TestC:
    def test_for_loop(self):
        src = 'void f() { for (int i=0; i<n; i++) { x++; } }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' in result
        assert result.count('RUCKS_LOOP_ACC;') == 1

    def test_while_loop(self):
        src = 'void f() { while (x) { y++; } }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' in result

    def test_do_while(self):
        src = 'void f() { do { x++; } while (x > 0); }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' in result

    def test_empty_body_while_not_wrapped(self):
        # A while_statement whose body is only `;` is usually a tree-sitter
        # artifact of a do-while terminator (ASL dtoa.c has
        # `else do *x++ = *x++; while(x < xe);` where the `do` is dropped and
        # the trailing while becomes a standalone empty-body statement).
        # Wrapping it into `while(...) { counter; ; }` corrupts the do-while.
        src = 'void f(int *x, int *xe) { while(x < xe); x = xe; }'
        result = instrument(src, 'c')
        assert 'while(x < xe);' in result
        assert 'while(x < xe){' not in result
        assert result.count('RUCKS_LOOP_ACC;') == 0

    def test_do_while_braceless_adjacent_not_corrupted(self):
        # ASL printf.c x_sprintf runs a braceless while, a braceless do-while
        # and a braceless while back to back.  In the full-file context
        # tree-sitter garbles this (a do_statement can absorb the next
        # statement's while clause); instrumenting the garbled node corrupts
        # the source.  The do-while must be left untouched.
        src = textwrap.dedent('''\
            void f(char *s, int prec, int width) {
              while(--prec >= 0)
                put('0');
              do put(*--s)
                while(s > buf);
              while(--width >= 0)
                put(' ');
            }
        ''')
        result = instrument(src, 'c')
        assert 'do put(*--s)' in result
        assert 'while(s > buf);' in result
        assert 'while(s > buf){' not in result

    def test_braceless_nested_loop_both_wrapped(self):
        # A clean nested braceless loop (`while (x) while (x--) foo();`) is a
        # single-statement body and is safe to wrap: both loops get counters.
        # Only a garbled body that carries a stray while child (a tree-sitter
        # stretch, ASL printf.c) is left alone.
        src = 'void f(int x) { while (x) while (x--) foo(); }'
        result = instrument(src, 'c')
        assert 'while (x) { RUCKS_LOOP_ACC; while (x--) { RUCKS_LOOP_ACC; foo(); } }' in result

    def test_braceless_body_garbled_while_child_skipped(self):
        # A braceless loop whose body tree-sitter stretched into a loop node
        # carrying the next statement's while clause must not be wrapped
        # (wrapping would corrupt the source).  Build the garble signature
        # directly: body is a do_statement with a while_statement child.
        src = textwrap.dedent('''\
            void f(char *s) {
              while (x)
                do put(*--s)
                  while (s > buf);
                while (--width >= 0)
                  put(' ');
            }
        ''')
        result = instrument(src, 'c')
        # the outer while must not wrap the (garbled) do-while body
        assert 'while (x) do' not in result

    def test_probe_sentinel_emits_sub_increment(self):
        # A `/* RUCKS_PROBE(label) */` comment becomes a sub-counter
        # increment in the file's bucket — separate from the loop total,
        # so it can capture recursion / startup / loop-body costs that
        # automatic loop instrumentation cannot reach.
        src = textwrap.dedent('''\
            void f(int n) {
              /* RUCKS_PROBE(recursion) */
              if (n < 2) return;
              f(n - 1);
            }
        ''')
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      bucket='asl')
        text = result.decode()
        assert '/* RUCKS_PROBE(recursion) */ RUCKS_SUB_INC_asl;' in text

    def test_probe_sentinel_no_bucket(self):
        src = 'void f() { /* RUCKS_PROBE(loop_body) */ x++; }'
        result = instrument(src, 'c')
        assert 'RUCKS_SUB_INC;' in result

    def test_probe_sentinel_with_value(self):
        # RUCKS_PROBE(label, expr) emits a valued sub add (e.g. malloc
        # probe adding the allocation size) instead of a plain +1.
        src = textwrap.dedent('''\
            void f(size_t n) {
              void *p = malloc(n);
              /* RUCKS_PROBE(alloc, n) */
              free(p);
            }
        ''')
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      bucket='asl')
        text = result.decode()
        assert 'RUCKS_SUB_ADD_asl(n);' in text

    def test_probe_value_with_nested_parens(self):
        src = 'void f(size_t n, size_t m) { /* RUCKS_PROBE(alloc, n*m + (n+m)) */ x++; }'
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      bucket='asl')
        assert 'RUCKS_SUB_ADD_asl(n*m + (n+m));' in result.decode()

    def test_probe_absent_is_ignored(self):
        src = 'void f() { for (;;) { /* ordinary comment */ x++; } }'
        result = instrument(src, 'c')
        assert 'RUCKS_SUB' not in result

    def test_do_while_condition_split_by_preprocessor(self):
        src = textwrap.dedent('''\
            void f(int n) {
              int current = 0;
              do {
            #ifndef LOWER
                current++;
              } while (current != n);
            #else
                current--;
              } while (current >= 0);
            #endif
            }
        ''')
        result = instrument(src, 'c')
        # Count the do loop once.  In particular, do not turn either
        # terminating `while (...);` into a standalone braced while loop.
        assert result.count('RUCKS_LOOP_ACC;') == 1
        assert '} while (current != n);' in result
        assert '} while (current >= 0);' in result
        assert 'while (current != n) {' not in result
        assert 'while (current >= 0) {' not in result

    def test_nested_loops(self):
        src = 'void f() { for (;;) { while (x) { y++; } } }'
        result = instrument(src, 'c')
        assert result.count('RUCKS_LOOP_ACC;') == 2

    def test_braceless_for(self):
        src = 'void f() { for (int i=0; i<n; i++) x++; }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' in result
        assert '{ RUCKS_LOOP_ACC;' in result

    def test_braceless_while(self):
        src = 'void f() { while (x) foo(); }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' in result
        assert '{ RUCKS_LOOP_ACC;' in result

    def test_braced_loop_in_macro_instrumented(self):
        src = '#define LOOP_MACRO for (int i=0; i<n; i++) { x++; }'
        result = instrument(src, 'c')
        assert '{ RUCKS_LOOP_INC_CHK; x++; }' in result

    def test_include_added(self):
        src = '#include <stdio.h>\nvoid f() { for (;;) { x++; } }'
        result = instrument(src, 'c')
        assert '#include "rucks_rt.h"' in result
        assert '#include <stdio.h>\n#include "rucks_rt.h"\n' in result

    def test_include_precedes_late_top_level_include(self):
        src = 'void f() { while (x) { y++; } }\n#include "fragment.h"\n'
        result = instrument(src, 'c')
        assert result.startswith('#include "rucks_rt.h"\n')
        assert result.index('rucks_rt.h') < result.index('RUCKS_')
        assert result.index('rucks_rt.h') < result.index('fragment.h')

    def test_include_follows_feature_macro_and_project_header(self):
        src = textwrap.dedent('''\
            #define _GNU_SOURCE
            #include "common.h"
            void f() { while (x) { y++; } }
        ''')
        result = instrument(src, 'c')
        assert result.startswith('#define _GNU_SOURCE\n#include "common.h"\n')
        assert '#include "common.h"\n#include "rucks_rt.h"\n' in result

    def test_include_not_duplicated(self):
        src = '#include "rucks_rt.h"\nvoid f() { for (;;) { x++; } }'
        result = instrument(src, 'c')
        assert result.count('rucks_rt.h') == 1

    def test_no_loops_or_funcs_no_changes(self):
        src = 'int x = 1;'
        result = instrument(src, 'c')
        assert result == src

    def test_empty_loop_body(self):
        src = 'void f() { for (;;) { } }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' in result

    def test_function_entry(self):
        src = 'void f() { int x = 1; }'
        result = instrument(src, 'c')
        assert 'RUCKS_FUNC_INC;' in result

    def test_exclude_funcs_skips_entry_and_loops(self):
        """An excluded function is left entirely uninstrumented: no entry
        counter and no loops inside it."""
        src = 'void f() { for (int i=0; i<n; i++) { x++; } } void g() { }'
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      exclude_funcs=['f'])
        result = result.decode()
        # only g's entry is counted; f is untouched
        assert result.count('RUCKS_FUNC_INC;') == 1
        assert 'RUCKS_LOOP_ACC;' not in result
        assert 'RUCKS_LOOP_INC_CHK;' not in result

    def test_exclude_funcs_glob(self):
        """Exclude patterns are fnmatch globs, matched against the bare name."""
        src = 'void getFoo() { } void setFoo() { } void solve() { }'
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      exclude_funcs=['*Foo'])
        result = result.decode()
        assert result.count('RUCKS_FUNC_INC;') == 1  # only solve

    def test_exclude_funcs_loops_only_mode(self):
        """In loops-only mode an excluded function's loops are not counted."""
        src = 'void f() { for (int i=0; i<n; i++) { x++; } }'
        result, _, _ = process_source(src.encode(), LANGUAGES['c'],
                                      track_funcs=False,
                                      exclude_funcs=['f'])
        result = result.decode()
        assert 'RUCKS_LOOP_INC_CHK;' not in result
        assert 'RUCKS_LOOP_ACC;' not in result
        assert 'RUCKS_ENSURE;' not in result
        assert 'RUCKS_ACC_DECL;' not in result

    def test_multiple_functions(self):
        src = 'void f() { } void g() { } void h() { }'
        result = instrument(src, 'c')
        assert result.count('RUCKS_FUNC_INC;') == 3

    def test_function_with_loop(self):
        src = 'void f() { for (int i=0; i<n; i++) { x++; } }'
        result = instrument(src, 'c')
        assert 'RUCKS_FUNC_INC;' in result
        assert 'RUCKS_LOOP_ACC;' in result

    def test_function_in_macro_skipped(self):
        src = '#define MAKE_FUNC void f() { return; }'
        result = instrument(src, 'c')
        assert 'RUCKS_FUNC_INC;' not in result


class TestCMacroLoops:
    """Loops inside #define bodies (re-parsed from the preproc_arg)."""

    FOR_EACH = textwrap.dedent('''\
        #define FOR_EACH_NODE(type, n, r, body) \\
           { \\
             type n; \\
             type __next;  \\
             n = (type) first(r); \\
             while( n != NULL ) \\
             { \\
                __next = (type) successor(n); \\
                body \\
                n = __next; \\
             } \\
           }
        ''')

    def test_multiline_macro_instrumented(self):
        result = instrument(self.FOR_EACH, 'c')
        assert result.count('RUCKS_LOOP_INC_CHK;') == 1

    def test_multiline_macro_keeps_continuations(self):
        result = instrument(self.FOR_EACH, 'c')
        # Counter lands on the same line, before the backslash, so
        # every line of the #define still ends with a continuation.
        assert '{ RUCKS_LOOP_INC_CHK; \\\n' in result
        body = result.split('#define')[1]
        lines = body.rstrip('\n').split('\n')
        assert all(line.endswith('\\') for line in lines[:-1])

    def test_do_while_zero_skipped(self):
        src = '#define ADD(p) do { (void)(p); } while(0)'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' not in result

    def test_while_false_skipped(self):
        src = '#define SPIN while( FALSE ) { x++; }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' not in result

    def test_while_zero_skipped(self):
        src = '#define SPIN while (0) { x++; }'
        result = instrument(src, 'c')
        assert 'RUCKS_LOOP_ACC;' not in result

    def test_braceless_loop_in_macro_not_wrapped(self):
        # The loop body may be completed at the expansion site
        # (`debugMessage(...)`) — wrapping it in braces would break that.
        src = '#define debugMessage while( FALSE ) printf'
        result = instrument(src, 'c')
        assert result == src
        src2 = '#define repeat(n) for (int i=0; i<n; i++) run'
        result2 = instrument(src2, 'c')
        assert 'RUCKS_LOOP_ACC;' not in result2

    def test_loop_inside_do_while_zero_instrumented(self):
        src = '#define M(n) do { for (int i=0; i<n; i++) { f(i); } } while(0)'
        result = instrument(src, 'c')
        assert result.count('RUCKS_LOOP_INC_CHK;') == 1
        assert '{ RUCKS_LOOP_INC_CHK; f(i); }' in result

    def test_body_parameter_loop(self):
        src = '#define LOOP(body) while (cond) { body }'
        result = instrument(src, 'c')
        assert '{ RUCKS_LOOP_INC_CHK; body }' in result


class TestCPerFunctionEmission:
    def _pf(self, src, add_include=False, **kw):
        result, _, fmap = process_source(src.encode(), LANGUAGES['c'],
                                         add_include=add_include,
                                         per_function=True, **kw)
        return result.decode(), fmap

    def test_entry_is_combined_macro(self):
        # One flag check registers both runtimes; loop counter check-free.
        result, _ = self._pf('void g() { while (x) { a(); } }')
        assert 'RUCKS_PF_FUNC_INC;' in result
        assert 'RUCKS_PFLOOP_INC(0);' in result
        assert 'RUCKS_FUNC_INC;' not in result

    def test_no_funcs_entry_is_ensure_only(self):
        result, _ = self._pf('void g() { while (x) { a(); } }',
                             track_funcs=False)
        assert 'RUCKS_PF_ENSURE;' in result
        assert 'RUCKS_PF_FUNC_INC;' not in result

    def test_macro_loop_uses_checked_pf_counter(self):
        result, fmap = self._pf('#define L(n) while (n) { a(); }')
        assert 'RUCKS_PFLOOP_INC_CHK(0);' in result
        assert fmap == {'L': 0}

    def test_bucket_composes(self):
        # Bucket mode suffixes every inserted macro, so a loop's bucket is
        # fixed by its source file — not by the including TU's force-include.
        result, _ = self._pf('void g() { while (x) { a(); } }',
                             bucket='sx', add_include=True)
        assert '#include "rucks_rt_sx.h"' in result
        assert '#include "rucks_pf_rt_sx.h"' in result
        assert 'RUCKS_PF_FUNC_INC_sx;' in result
        assert 'RUCKS_PFLOOP_INC_sx(0);' in result
        # No unsuffixed macros that a foreign bucket header could capture.
        assert 'RUCKS_PFLOOP_INC(' not in result
        assert 'RUCKS_PF_FUNC_INC;' not in result

    def test_bucket_macro_loop_suffixed(self):
        result, _ = self._pf('#define L(n) while (n) { a(); }', bucket='sx')
        assert 'RUCKS_PFLOOP_INC_CHK_sx(0);' in result

    def test_plain_bucket_loop_suffixed(self):
        # Plain bucket (no --per-function): suffixed counters, and the loop
        # counter is the check-free form — the entry statement registers.
        out, _, _ = process_source(
            b'void g() { while (x) { a(); } }', LANGUAGES['c'],
            add_include=False, bucket='sx')
        result = out.decode()
        assert 'RUCKS_LOOP_ACC_sx;' in result
        assert 'RUCKS_FUNC_INC_sx;' in result
        assert 'RUCKS_LOOP_INC_CHK_sx;' not in result
        assert 'RUCKS_LOOP_ACC;' not in result
        assert 'RUCKS_FUNC_INC;' not in result

    def test_plain_bucket_no_funcs_gets_accumulator_entry(self):
        # --no-funcs + --bucket: the entry is the accumulator declaration
        # alone. Registration moves to the flush, which is the only place a
        # deferring function reaches the counter, so the loop counter still
        # skips its per-iteration check and the entry touches no TLS.
        out, _, _ = process_source(
            b'void g() { while (x) { a(); } }', LANGUAGES['c'],
            add_include=False, bucket='sx', track_funcs=False)
        result = out.decode()
        assert 'RUCKS_ACC_DECL_sx;' in result
        assert 'RUCKS_ENSURE_sx;' not in result
        assert 'RUCKS_LOOP_ACC_sx;' in result
        assert 'RUCKS_LOOP_INC_CHK_sx;' not in result

    def test_plain_bucket_macro_loop_is_checked(self):
        # A macro body may expand inside an uninstrumented function, so it
        # keeps the self-registering counter even in bucket mode.
        out, _, _ = process_source(
            b'#define L(n) while (n) { a(); }', LANGUAGES['c'],
            add_include=False, bucket='sx')
        assert 'RUCKS_LOOP_INC_CHK_sx;' in out.decode()

    def test_bucket_runtime_defines_full_macro_set(self):
        from rucks import render_bucket_runtime
        h = render_bucket_runtime('sx')['rucks_rt_sx.h']
        assert '#define RUCKS_LOOP_INC_sx (++_rucks_tls_sx.loops)' in h
        assert '#define RUCKS_LOOP_INC_CHK_sx (_rucks_ensure_registered_sx()' in h
        assert '#define RUCKS_ENSURE_sx   (_rucks_ensure_registered_sx())' in h

    def test_bucket_runtime_pins_initial_exec_tls(self):
        # A bucketed library is typically a .so linked into a host binary
        # (SoPlex inside SCIP); without this the counters get
        # general-dynamic TLS and a __tls_get_addr call per increment.
        from rucks import render_bucket_runtime
        h = render_bucket_runtime('sx')['rucks_rt_sx.h']
        assert 'tls_model("initial-exec")' in h
        assert ('extern RUCKS_TLS rucks_counters_sx _rucks_tls_sx '
                'RUCKS_TLS_MODEL;') in h

    def test_bucket_pf_runtime_symbols_suffixed(self):
        from rucks import generate_pf_header, generate_pf_source
        h = generate_pf_header({'sx::g': 0}, bucket='sx')
        c = generate_pf_source({'sx::g': 0}, bucket='sx')
        assert 'loops[RUCKS_PF_NUM_FUNCS_SX]' in h
        assert 'rucks_pf_counters_sx _rucks_pf_tls_sx' in h
        # func counter lives in the bucket's base block
        assert '++_rucks_tls_sx.funcs' in h
        assert 'rucks_pf_report_sx' in c
        assert '_rucks_ensure_registered_sx();' in c
        assert 'RUCKS_LOOPS_sx=' in c
