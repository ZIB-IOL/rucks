"""Python language definition."""

from tree_sitter import Language as TSLanguage

from ..insertions import (
    find_body_node, find_indented_insertion, find_python_comprehension_wrap,
)
from ..language import Language, register
from ..postprocess import add_python_import


class Python(Language):
    name = 'python'
    extensions = {'.py'}
    loop_types = {'for_statement', 'while_statement'}
    func_types = {'function_definition'}
    loop_counter = 'loop_inc()'
    func_counter = 'func_inc()'

    body_field = 'body'
    body_type = 'block'

    COMPREHENSION_TYPES = {
        'list_comprehension', 'set_comprehension',
        'dictionary_comprehension', 'generator_expression',
    }

    def _load_ts_language(self):
        import tree_sitter_python as tspy
        return TSLanguage(tspy.language())

    def insert_in_body(self, node, stmt):
        body = find_body_node(node, self.body_field, self.body_type)
        if body is None or body.type != self.body_type:
            return None
        return find_indented_insertion(body, stmt)

    def add_runtime_import(self, source, *, track_loops, track_funcs, **_):
        names = []
        if track_loops:
            names.append('loop_inc')
        if track_funcs:
            names.append('func_inc')
        return add_python_import(source, f'from rucks_rt import {", ".join(names)}')

    def extra_collectors(self):
        return [self._collect_comprehension]

    def _collect_comprehension(self, node, source, *, counter, **_):
        if node.type not in self.COMPREHENSION_TYPES:
            return [], []
        return [], find_python_comprehension_wrap(node, counter())


register(Python())
