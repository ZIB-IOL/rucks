"""C language definition."""

from tree_sitter import Language as TSLanguage

from ..guards import is_inside_macro_def
from ..insertions import (
    find_body_node, find_brace_insertion, has_preproc_error_before_body,
)
from ..language import Language, register
from ..macro_loops import MACRO_DEF_TYPES, find_macro_loop_edits, macro_name
from ..postprocess import add_c_include



_LOOP_NODE_TYPES = ('do_statement', 'while_statement', 'for_statement')


def _contains_loop(node) -> bool:
    """True if *node* or any descendant is a C loop statement."""
    if node is None:
        return False
    if node.type in _LOOP_NODE_TYPES:
        return True
    return any(_contains_loop(c) for c in node.children)


class C(Language):
    name = 'c'
    extensions = {'.c', '.h'}
    loop_types = {'for_statement', 'while_statement', 'do_statement'}
    func_types = {'function_definition'}
    loop_counter = 'RUCKS_LOOP_INC;'
    func_counter = 'RUCKS_FUNC_INC;'

    # Deferred loop counting is available here (the runtime headers define
    # RUCKS_ACC_DECL / RUCKS_LOOP_ACC for C and C++). A function that prints
    # the counters must be left out of it: the accumulator flushes when the
    # function returns, which is after its own report has already run. That
    # is exactly main() in the conventional layout, but naming main() would
    # miss every other reporting site, so detect the call instead.
    supports_accumulator = True
    # Any function that OBSERVES the counters, not just the ones that print
    # them: a bucket query (SCIP's statistics block calls
    # rucks_loops("soplex")) would otherwise read its own frame's pending
    # count as missing. Over-excluding merely forgoes the optimization in
    # that one function, so the list errs wide.
    # Substring matches, so 'rucks_pf_report' covers
    # rucks_pf_report_thread and 'rucks_pf_loop_count' covers
    # rucks_pf_loop_count_thread. The rucks_pf_* entries are precautionary
    # rather than load-bearing: per-function mode never defers (entry_counter
    # and entry_ensure short-circuit on pf, and format_pf_counter has no
    # accumulator form), so a pf query cannot read a pending count today.
    # They are here so that stays true if pf ever gains deferral.
    report_markers = (b'rucks_report', b'rucks_core_report',
                      b'rucks_pf_report', b'rucks_loops', b'rucks_funcs',
                      b'rucks_total', b'rucks_loop_count',
                      b'rucks_func_count', b'rucks_thread_count',
                      b'rucks_pf_loop_count', b'rucks_pf_counters_ptr')
    # Entry points are excluded by name as well: the CMake module's
    # INJECT_REPORT adds the report call to the instrumented COPY, after
    # this pass has run, so the marker scan cannot see it there.
    no_defer_functions = frozenset({'main', 'wmain', 'WinMain', '_tmain'})

    body_field = 'body'
    body_type = 'compound_statement'

    def _load_ts_language(self):
        import tree_sitter_c as tsc
        return TSLanguage(tsc.language())

    def insert_in_body(self, node, stmt):
        body = find_body_node(node, self.body_field, self.body_type)
        if body is None or body.type != self.body_type:
            return None
        return find_brace_insertion(body, stmt)

    def find_loop_edits(self, node, source, counter):
        # A while_statement whose body is only the empty statement `;` is a
        # tree-sitter artifact of a do-while: either the `} while (...);`
        # tail of a braced do-while split across CPP branches, or - after
        # `else do stmt while(...);` with a non-braced body - the terminator
        # of a do-while whose `do` tree-sitter-c failed to fold into a
        # do_statement.  Wrapping it produces `while(...) { counter; ; }` and
        # makes the do-while syntactically invalid, so discard every such
        # shadow terminator.  (A genuine empty-body spin loop is rare and low
        # value to count; the real do_statement, when present, is still
        # instrumented.)
        if node.type == 'while_statement':
            body = node.child_by_field_name(self.body_field)
            if (body is not None
                    and source[body.start_byte:body.end_byte].strip() == b';'):
                return [], []
        # A do-while that tree-sitter garbles can carry the following
        # statement's while clause as a child while_statement (ASL printf.c:
        # `do put(*--s) while(s > buf);` followed by `while(--width >= 0)`
        # becomes a do_statement whose children include a while_statement).
        # A real do-while's terminator is a `while` token, not a
        # while_statement node, so this identifies the garbled form.
        if node.type == 'do_statement':
            if any(c.type == 'while_statement' for c in node.children):
                return [], []
        result = self.insert_in_body(node, counter)
        if result is not None:
            return [result], []
        # Braceless C loop: `for (...) stmt;` — wrap with braces around it.
        body = node.child_by_field_name(self.body_field)
        if body is None or body.type == self.body_type:
            return [], []
        if has_preproc_error_before_body(node, body):
            return [], []
        # tree-sitter error recovery can stretch a braceless loop's body
        # into a loop node that also carries the following statement's while
        # clause as a child while_statement (ASL printf.c: the body of a
        # braceless while became a do_statement that swallowed the following
        # do-while and while).  Wrapping such a garbled body corrupts the
        # source.  A clean single-statement body (a switch, an if, or a
        # properly nested braceless loop) has no stray while child and is
        # safe to wrap — so only skip bodies that show that garble signature.
        if body.type in _LOOP_NODE_TYPES and \
                any(c.type == 'while_statement' for c in body.children):
            return [], []
        return [], [('wrap', body.start_byte, body.end_byte,
                     f'{{ {counter} ', ' }')]

    def should_skip(self, node):
        if is_inside_macro_def(node):
            return True
        # Skip nodes whose body has zero length. Tree-sitter-c emits
        # these for the `while( FALSE )` / `while( 0 )` at the tail of
        # a `#define X do { ... } while(0)` macro when the parser sees
        # it as a standalone while_statement instead of folding it into
        # the macro definition — body becomes an empty expression_statement
        # at the same byte offset as the close-paren. Wrapping a zero-
        # length body misplaces braces into the surrounding source.
        body = node.child_by_field_name(self.body_field)
        if body is not None and body.start_byte == body.end_byte:
            return True
        # Skip while_statement nodes that are the terminator of a do-while:
        # tree-sitter sometimes fails to fold `} while(x);` into the
        # do_statement and places the while clause as a separate
        # while_statement nested under preproc_else / preproc_ifdef.  Such a
        # while lives OUTSIDE the do-while's body, so it is only skipped
        # when no do-while body compound separates it from the do_statement.
        # A while nested inside a `do { ... } while(...)` body is a real
        # loop and must be instrumented (ASL sphes.c).
        if node.type == 'while_statement':
            p = node.parent
            while p is not None:
                if p.type == 'compound_statement':
                    pp = p.parent
                    if (pp is not None and pp.type == 'do_statement'
                            and pp.child_by_field_name('body') == p):
                        # inside a do-while's body: a real nested loop
                        return False
                elif p.type == 'do_statement':
                    return True
                if p.type not in ('preproc_else', 'preproc_ifdef',
                                  'preproc_if', 'preproc_elif',
                                  'compound_statement', 'ERROR'):
                    break
                p = p.parent
        return False

    def get_function_name(self, node, source):
        decl = node.child_by_field_name('declarator')
        while decl is not None:
            if decl.type == 'identifier':
                return source[decl.start_byte:decl.end_byte].decode()
            inner = decl.child_by_field_name('declarator')
            if inner is not None:
                decl = inner
            else:
                for c in decl.children:
                    if c.type == 'identifier':
                        return source[c.start_byte:c.end_byte].decode()
                break
        return None

    def extra_collectors(self):
        return [self._collect_macro_loops, self._collect_probes]

    _PROBE_SENTINEL = b'RUCKS_PROBE('

    @staticmethod
    def _parse_probe(text: bytes):
        """Parse RUCKS_PROBE(...) content -> (label, value_or_None)."""
        i = text.find(C._PROBE_SENTINEL)
        if i < 0:
            return None
        j = i + len(C._PROBE_SENTINEL)
        depth = 0
        k = j
        while k < len(text):
            c = text[k]
            if c == ord('('):
                depth += 1
            elif c == ord(')'):
                if depth == 0:
                    break
                depth -= 1
            k += 1
        if k >= len(text):
            return None
        args = text[j:k]
        depth = 0
        for m, c in enumerate(args):
            if c == ord('('):
                depth += 1
            elif c == ord(')'):
                depth -= 1
            elif c == ord(',') and depth == 0:
                label = args[:m].strip()
                value = args[m + 1:].strip()
                return label, value
        return args.strip(), None

    def _collect_probes(self, node, source, *, counter, bucket=None, **_):
        """Turn `RUCKS_PROBE(label[, value])` comments into sub-counter
        increments.  The comment survives as documentation; the increment
        is emitted immediately after it.  With a value expression the
        emitted statement is RUCKS_SUB_ADD_<bucket>(value) so a probe can
        weigh work (e.g. a malloc probe adding the allocation size)."""
        if node.type != 'comment':
            return [], []
        parsed = self._parse_probe(source[node.start_byte:node.end_byte])
        if parsed is None:
            return [], []
        label, value = parsed
        if not label:
            return [], []
        sfx = self._bsfx(bucket)
        if value:
            return [(node.end_byte,
                     f' RUCKS_SUB_ADD{sfx}({value.decode()}); ')], []
        return [(node.end_byte, f' RUCKS_SUB_INC{sfx}; ')], []

    def _collect_macro_loops(self, node, source, *, counter,
                             per_function=False, func_map=None,
                             pf_prefix='', bucket=None, **_):
        if node.type not in MACRO_DEF_TYPES:
            return [], []
        if not per_function or func_map is None:
            return find_macro_loop_edits(self, node, source, counter())
        # Attribute macro loops to the macro itself, not the enclosing
        # scope — the loop runs wherever the macro is expanded.
        name = macro_name(node, source) or '_macro_'
        key = f'{pf_prefix}{name}'
        idx = func_map.get(key, len(func_map))
        ins, wrs = find_macro_loop_edits(self, node, source,
                                         self.format_pf_counter(idx, bucket=bucket))
        if ins:
            func_map[key] = idx
        return ins, wrs

    # ── function-entry registration ──────────────────────────────────
    # RUCKS_FUNC_INC / RUCKS_*ENSURE register the thread at function
    # entry, so loop counters inside instrumented functions skip the
    # per-iteration registration check (the slow-path call would also
    # block the compiler from keeping the counter in a register).
    #
    # In bucket mode every inserted macro carries the bucket suffix, so
    # a loop's bucket is fixed by the file it lives in — not by whichever
    # bucket header the compiling TU happens to force-include. This is
    # what keeps a header/template library (e.g. SoPlex) attributed to
    # its own bucket even when instantiated inside another project's TUs.

    @staticmethod
    def _bsfx(bucket):
        return f'_{bucket}' if bucket else ''

    def entry_counter(self, pf=False, bucket=None, accum=False):
        # Combined pf entry: one flag check registers both runtimes.
        if pf:
            return f'RUCKS_PF_FUNC_INC{self._bsfx(bucket)};'
        s = self._bsfx(bucket)
        base = self.bucket_func_counter(bucket) if bucket else self.func_counter
        # Unlike entry_ensure, this fires for every instrumented function,
        # including ones with no loops. That costs nothing: their
        # accumulator is never incremented, so the guarded flush folds
        # away entirely.
        return f'RUCKS_ACC_DECL{s}; {base}' if accum else base

    def entry_ensure(self, pf=False, bucket=None, accum=False):
        # Declaration first: the accumulator must be in scope for the
        # loops below, and C89 wants declarations ahead of statements.
        # This entry is emitted only for functions that contain loops
        # (see engine.collect_edits), so no loop-free function pays for
        # an accumulator it would never use.
        s = self._bsfx(bucket)
        if pf:
            return f'RUCKS_PF_ENSURE{s};'
        # A deferring function needs no registration at entry: its loops
        # accumulate in a register and reach the counter only at the flush,
        # which registers there. That leaves the entry with no thread-local
        # access at all — the dominant per-call cost on call-heavy code.
        return (f'RUCKS_ACC_DECL{s};' if accum else f'RUCKS_ENSURE{s};')

    def plain_loop_counter(self, checked=True, bucket=None, accum=False):
        # Unchecked means an instrumented function entry is in scope,
        # which is exactly when the accumulator declared there is in
        # scope too. Checked contexts (macro bodies, lambdas) have no
        # enclosing entry, so they keep counting straight into memory.
        s = self._bsfx(bucket)
        if checked:
            return f'RUCKS_LOOP_INC_CHK{s};'
        return f'RUCKS_LOOP_ACC{s};' if accum else f'RUCKS_LOOP_INC{s};'

    def bucket_func_counter(self, bucket):
        return f'RUCKS_FUNC_INC_{bucket};'

    def format_pf_counter(self, idx, checked=True, bucket=None):
        s = self._bsfx(bucket)
        if checked:
            return f'RUCKS_PFLOOP_INC_CHK{s}({idx});'
        return f'RUCKS_PFLOOP_INC{s}({idx});'

    def add_runtime_import(self, source, *, bucket=None, **_):
        header = f'rucks_rt_{bucket}.h' if bucket else 'rucks_rt.h'
        return add_c_include(source, header)

    def add_pf_runtime_import(self, source, bucket=None):
        header = f'rucks_pf_rt_{bucket}.h' if bucket else 'rucks_pf_rt.h'
        return add_c_include(source, header)


register(C())
