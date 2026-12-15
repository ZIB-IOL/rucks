"""Julia language definition."""

from tree_sitter import Language as TSLanguage

from ..insertions import (
    find_endblock_insertion, find_julia_comprehension_wrap,
)
from ..language import Language, register
from ..postprocess import add_julia_using


class Julia(Language):
    name = 'julia'
    extensions = {'.jl'}
    loop_types = {'for_statement', 'while_statement'}
    func_types = {'function_definition'}
    loop_counter = 'loop_inc()'
    func_counter = 'func_inc()'

    HEADER_TYPES = {'for', 'while', 'function', 'for_binding', 'signature'}
    END_TYPES = {'end'}
    COMPREHENSION_TYPES = {'comprehension_expression'}

    # A local UInt64 turns the hot-loop operation into a scalar increment.
    # The surrounding try/finally flushes it on normal returns, early returns,
    # and exceptions. Queries performed inside a still-running function must
    # see its work immediately, so those functions keep direct increments.
    supports_accumulator = True
    report_markers = (b'RucksRT.report', b'RucksRT.loop_count',
                      b'RucksRT.total_count', b'report(', b'loop_count(',
                      b'total_count(', b'reset(')
    extras_use_entry_context = True
    entry_barrier_types = {'do_clause', 'arrow_function_expression'}
    _ASYNC_MACROS = {b'@async', b'@spawn', b'@threads', b'@distributed'}
    # Julia's var"..." spelling makes this a valid identifier while keeping
    # collision with ordinary user locals extraordinarily unlikely.
    _ACC = 'var"##rucks_acc#"'

    def _load_ts_language(self):
        import tree_sitter_julia as tsj
        return TSLanguage(tsj.language())

    def insert_in_body(self, node, stmt):
        # Body statements are direct children of the loop/function node.
        return find_endblock_insertion(node, stmt,
                                       header_types=self.HEADER_TYPES,
                                       end_types=self.END_TYPES)

    def can_defer_function(self, node, source):
        """Avoid paying for try/finally in functions without loops."""
        interesting = self.loop_types | self.COMPREHENSION_TYPES

        def contains_loop(current):
            for child in current.children:
                # A nested function owns a separate accumulator.
                # A closure or async/threading macro may outlive this frame
                # (or mutate from several threads), so it must count direct.
                if (child.type in self.func_types
                        or self.is_entry_barrier(child, source)):
                    continue
                if child.type in interesting or contains_loop(child):
                    return True
            return False

        return contains_loop(node)

    def is_entry_barrier(self, node, source):
        if super().is_entry_barrier(node, source):
            return True
        if node.type != 'macrocall_expression':
            return False
        return any(
            child.type == 'macro_identifier'
            and source[child.start_byte:child.end_byte] in self._ASYNC_MACROS
            for child in node.children)

    def entry_counter(self, pf=False, bucket=None, accum=False):
        if not accum:
            return self.func_counter
        return f'local {self._ACC} = UInt64(0); {self.func_counter}; try'

    def entry_ensure(self, pf=False, bucket=None, accum=False):
        if not accum:
            return None
        return f'local {self._ACC} = UInt64(0); try'

    def plain_loop_counter(self, checked=True, bucket=None, accum=False):
        return f'{self._ACC} += UInt64(1)' if accum else self.loop_counter

    def find_func_edits(self, node, source, counter):
        entry = self.insert_in_body(node, counter)
        if entry is None:
            return [], []
        if not counter.endswith('; try'):
            return [entry], []

        # Close the try immediately before the function's own `end` (not an
        # end belonging to a nested block). Julia ignores indentation, but
        # matching the source keeps generated output readable.
        end = next((c for c in reversed(node.children)
                    if c.type in self.END_TYPES), None)
        if end is None:
            return [], []
        line_start = end.start_byte - end.start_point[1]
        inner = ' ' * (end.start_point[1] + 4)
        nested = ' ' * (end.start_point[1] + 8)
        closing = (f'{inner}finally\n{nested}loop_inc({self._ACC})\n'
                   f'{inner}end\n')
        return [entry, (line_start, closing)], []

    def add_runtime_import(self, source, *, track_loops, track_funcs, **_):
        names = []
        if track_loops:
            names.append('loop_inc')
        if track_funcs:
            names.append('func_inc')
        return add_julia_using(source, f'using RucksRT: {", ".join(names)}')

    def extra_collectors(self):
        return [self._collect_comprehension]

    def _collect_comprehension(self, node, source, *, counter, **_):
        if node.type not in self.COMPREHENSION_TYPES:
            return [], []
        return [], find_julia_comprehension_wrap(node, counter())


register(Julia())
