"""Rust language definition."""

from tree_sitter import Language as TSLanguage

from ..guards import is_const_fn
from ..insertions import find_body_node, find_brace_insertion
from ..language import Language, register
from ..rust_iter import find_iterator_edits


class Rust(Language):
    name = 'rust'
    extensions = {'.rs'}
    loop_types = {'for_expression', 'while_expression', 'loop_expression'}
    func_types = {'function_item'}
    loop_counter = 'crate::rucks_rt::loop_inc();'
    func_counter = 'crate::rucks_rt::func_inc();'

    body_field = 'body'
    body_type = 'block'

    # Deferred loop counting: a function-scoped RucksAcc guard flushes on
    # drop — normal returns, early returns, and unwinding — the RAII
    # analogue of C++'s destructor. A function that OBSERVES the counters
    # must not defer: its own pending count has not flushed yet, so a query
    # or report inside it would read a frame-local zero. Substring matches,
    # so 'rucks_rt::loop_count' covers loop_count_thread and both the bare
    # `rucks_rt::…` and `crate::rucks_rt::…` spellings.
    supports_accumulator = True
    report_markers = (
        b'rucks_rt::report', b'rucks_rt::loop_count',
        b'rucks_rt::func_count', b'rucks_rt::total_count',
        b'rucks_rt::thread_count', b'rucks_rt::reset',
    )
    # The conventional reporting site. The marker scan already catches the
    # report call when it is present in the source, but keeping main() here
    # makes a main() with loops count directly even if the report is added
    # later (parity with C, where INJECT_REPORT lands after the pass).
    no_defer_functions = frozenset({'main'})
    # A closure or async block can outlive this frame (or run on another
    # thread), so the enclosing function's accumulator would be dropped or
    # racy by then. Loops inside count straight into the counter.
    entry_barrier_types = {'closure_expression', 'async_block'}
    # The generated guard local. Prefix underscores keep it out of normal
    # user identifiers' way; the runtime namespace is already rucks_rt::.
    _ACC = '_rucks_acc'

    def _load_ts_language(self):
        import tree_sitter_rust as tsrs
        return TSLanguage(tsrs.language())

    def insert_in_body(self, node, stmt):
        body = find_body_node(node, self.body_field, self.body_type)
        if body is None or body.type != self.body_type:
            return None
        return find_brace_insertion(body, stmt)

    def should_skip(self, node):
        return is_const_fn(node)

    def can_defer_function(self, node, source):
        """Only functions with loops get an accumulator guard.

        A guard in a loop-free function is pure overhead (Julia avoids the
        same cost for its try/finally). Iterator chains are counted
        directly — their closures may outlive the frame — so they don't
        count as a loop here, and such functions correctly skip the guard.
        """
        interesting = self.loop_types

        def contains_loop(current):
            for child in current.children:
                # A nested function owns a separate accumulator; a closure
                # or async block counts direct regardless.
                if (child.type in self.func_types
                        or self.is_entry_barrier(child, source)):
                    continue
                if child.type in interesting or contains_loop(child):
                    return True
            return False

        return contains_loop(node)

    def entry_counter(self, pf=False, bucket=None, accum=False):
        if not accum:
            return self.func_counter
        return (f'let mut {self._ACC} = crate::rucks_rt::RucksAcc::new(); '
                f'{self.func_counter}')

    def entry_ensure(self, pf=False, bucket=None, accum=False):
        # A deferring function needs no registration at entry: its loops
        # accumulate in a register and the guard's drop reaches the counter
        # (and registers the thread) when the function returns. Without the
        # accumulator, Rust has no registration concept — loop_inc()
        # self-registers on first use.
        if not accum:
            return None
        return f'let mut {self._ACC} = crate::rucks_rt::RucksAcc::new();'

    def plain_loop_counter(self, checked=True, bucket=None, accum=False):
        # Unchecked means an instrumented function entry is in scope, which
        # is exactly when the accumulator declared there is too. Checked
        # contexts (closures, async blocks, iterator-chain closures, loops
        # with no enclosing entry) keep counting straight into memory.
        if not checked:
            return f'{self._ACC}.add();' if accum else self.loop_counter
        return self.loop_counter

    def extra_collectors(self):
        return [self._collect_iterator_chain]

    def _collect_iterator_chain(self, node, source, *, counter, **_):
        if node.type != 'call_expression':
            return [], []
        return find_iterator_edits(node, source, counter())


register(Rust())
