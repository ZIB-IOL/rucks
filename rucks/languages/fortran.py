"""Fortran language definition, including fixed-form source."""

import os
import re

from tree_sitter import Language as TSLanguage

from ..insertions import find_endblock_insertion
from ..language import Language, register


class Fortran(Language):
    name = 'fortran'
    fixed_extensions = {'.f', '.F', '.for', '.FOR', '.ftn', '.FTN'}
    extensions = {
        '.f90', '.F90', '.f95', '.F95', '.f03', '.F03', '.f08', '.F08',
        *fixed_extensions,
    }
    loop_types = {'do_loop_statement', 'do_label_statement'}
    func_types = {'function', 'subroutine'}
    loop_counter = 'call rucks_loop_inc()'
    func_counter = 'call rucks_func_inc()'

    def plain_loop_counter(self, checked=True, bucket=None, accum=False):
        if bucket:
            return f'call rucks_loop_inc_{bucket}()'
        return self.loop_counter

    def bucket_func_counter(self, bucket):
        return f'call rucks_func_inc_{bucket}()'

    def entry_counter(self, pf=False, bucket=None, accum=False):
        return self.bucket_func_counter(bucket) if bucket else self.func_counter

    HEADER_TYPES = {
        'do', 'loop_control_expression', 'while_statement',
        'subroutine_statement', 'function_statement', 'program_statement',
    }
    END_TYPES = {
        'end_do_loop_statement', 'end_subroutine_statement',
        'end_function_statement', 'end_program_statement',
    }
    DECL_TYPES = {
        'variable_declaration', 'implicit_statement', 'use_statement',
    }

    @staticmethod
    def _starts_with_end(node, source: bytes) -> bool:
        """True if the node's first line is an ``END`` statement.

        tree-sitter-fortran's error recovery sometimes fabricates a loop or
        program-unit container that opens on an ``end ...`` line (typically
        the end of the previous unit) and swallows the following unit.  A
        genuine DO loop or SUBROUTINE/FUNCTION/PROGRAM unit never starts with
        an END statement, so this identifies those recovery artifacts.
        """
        line_start = source.rfind(b'\n', 0, node.start_byte) + 1
        nl = source.find(b'\n', node.start_byte)
        if nl < 0:
            nl = len(source)
        return source[line_start:nl].strip().upper().startswith(b'END')

    def should_skip(self, node):
        # tree-sitter-fortran's error recovery sometimes fabricates a
        # do_loop_statement that opens with an `end ...` block label and
        # swallows the following program unit (the `do` keyword appears only
        # later, after block_label_start_expression / ERROR children).  Its
        # bogus body insertion point lands mid-declaration and breaks the
        # file.  A genuine DO loop opens with the `do`/`while` keyword as its
        # first content child; anything else is recovery noise.
        if node.type not in self.loop_types:
            return False
        for child in node.children:
            if child.type == 'comment':
                continue
            return child.type not in (
                'do', 'while', 'do_statement', 'while_statement',
                'do_label_statement')
        return False

    def _load_ts_language(self):
        import tree_sitter_fortran as tsf
        return TSLanguage(tsf.language())

    def parse(self, source, *, source_path=None):
        if not self._is_fixed_form(source_path):
            return self.parser().parse(source)
        # In fixed form, C/c, *, and ! in column one make the entire physical
        # line a comment.  tree-sitter-fortran does not consistently recognize
        # LAPACK's Doxygen-style `*>` lines and can parse documented signatures
        # and DO examples as live code.  Mask those lines for parsing while
        # preserving every byte offset used to edit the original source.
        masked = bytearray(source)
        offset = 0
        for line in source.splitlines(keepends=True):
            content_len = len(line.rstrip(b'\r\n'))
            if content_len and line[:1] in b'Cc*!':
                masked[offset:offset + content_len] = b' ' * content_len
            offset += len(line)
        return self.parser().parse(bytes(masked))

    def insert_in_body(self, node, stmt):
        return find_endblock_insertion(node, stmt,
                                       header_types=self.HEADER_TYPES,
                                       end_types=self.END_TYPES,
                                       decl_types=self.DECL_TYPES)

    def find_loop_edits(self, node, source, counter):
        if node.type != 'do_label_statement':
            return super().find_loop_edits(node, source, counter)
        # A legacy labelled DO is not represented as a container: its body
        # consists of following siblings up to the referenced statement label.
        # Count at the first physical body line, which naturally executes once
        # per iteration and not at all for a zero-trip loop.
        line_end = source.find(b'\n', node.end_byte)
        if line_end < 0:
            return [], []
        pos = line_end + 1
        next_end = source.find(b'\n', pos)
        if next_end < 0:
            next_end = len(source)
        body_line = source[pos:next_end]
        indent = len(body_line) - len(body_line.lstrip(b' '))
        indent = max(6, indent)
        return [(pos, ' ' * indent + counter + '\n')], []

    def _is_fixed_form(self, source_path):
        return bool(source_path and
                    os.path.splitext(source_path)[1] in self.fixed_extensions)

    def adjust_edits(self, insertions, wraps, *, source_path=None, source=None):
        if not self._is_fixed_form(source_path):
            return insertions, wraps
        adjusted = []
        for pos, text in insertions:
            # tree-sitter may expose the second physical line of a continued
            # fixed-form DO header as an ERROR/body node.  The generic body
            # insertion then points at that continuation line. Advance over
            # all column-6 continuation records and use the real body's
            # indentation; inserting between header records is invalid.
            moved = False
            if source is not None:
                while pos < len(source):
                    end = source.find(b'\n', pos)
                    if end < 0:
                        end = len(source)
                    line = source[pos:end]
                    continuation = (
                        len(line) >= 6 and not line[:5].strip()
                        and line[5:6] not in (b' ', b'0'))
                    if not continuation:
                        break
                    pos = min(end + 1, len(source))
                    moved = True
            if moved and source is not None:
                end = source.find(b'\n', pos)
                if end < 0:
                    end = len(source)
                line = source[pos:end]
                indent = len(line) - len(line.lstrip(b' '))
                text = ' ' * max(6, indent) + text.strip() + '\n'
            # An inserted fixed-form statement needs six leading columns. The
            # AST normally reports column 6+, but preprocessor branches and
            # labelled MUMPS loops can report column 0.
            leading = len(text) - len(text.lstrip(' '))
            if leading < 6:
                text = ' ' * 6 + text.lstrip(' ')
            adjusted.append((pos, text))
        return adjusted, wraps

    @staticmethod
    def _contains_own_counter(node, source):
        """Counter in this program unit, excluding nested program units."""
        unit_types = {'program', 'subroutine', 'function'}

        def visit(current):
            for child in current.children:
                if child is not node and child.type in unit_types:
                    continue
                text = source[child.start_byte:child.end_byte].lower()
                if (child.type in {'call_statement', 'subroutine_call'} and
                        (b'rucks_loop_inc' in text or b'rucks_func_inc' in text)):
                    return True
                if visit(child):
                    return True
            return False

        return visit(node)

    @staticmethod
    def _skip_header_continuations(source: bytes, pos: int) -> int:
        """Skip fixed-form continuation lines that begin exactly at *pos*.

        tree-sitter-fortran ends a SUBROUTINE/FUNCTION header node at the
        end of its first physical line even when the argument list continues
        on the next line(s) (a non-blank character in column 6).  For those
        headers ``header.end_byte`` points at the continuation line, so a USE
        inserted there splits the header.  Advance past any such lines and
        return the start of the first non-continuation line.
        """
        while True:
            nl = source.find(b'\n', pos)
            line = source[pos:nl if nl >= 0 else len(source)]
            # fixed-form continuation: columns 1-5 blank, column 6 non-blank.
            if (len(line) < 6 or line[:5].strip()
                    or line[5:6] in (b'', b' ', b'0')):
                return pos
            pos = nl + 1

    def add_runtime_import(self, source, *, bucket=None, source_path=None, **_):
        """Add the runtime USE to every instrumented program unit.

        A Fortran file can contain several independent subroutines, so one
        file-level USE is insufficient. Parse the instrumented result and add
        the import only to units that own a counter call.
        """
        tree = self.parse(source, source_path=source_path)
        fixed = self._is_fixed_form(source_path)
        module = f'rucks_rt_{bucket}' if bucket else 'rucks_rt'
        module_re = re.compile(
            rb'^\s*use(?:\s*,[^:]*)?\s*(?:::)?\s*' +
            re.escape(module.encode()) + rb'\b', re.IGNORECASE)
        unit_types = {'program', 'subroutine', 'function'}
        edits = []

        def walk(node):
            direct = list(node.children)
            # tree-sitter-fortran also uses ``function`` nodes for function
            # references in some fixed-form error recoveries (for example,
            # MIN(...) in old LAPACK sources).  Only constructs with an actual
            # program-unit header may receive a USE statement.
            header = next(
                (c for c in direct if c.type in self.HEADER_TYPES), None)
            if (node.type in unit_types and header is not None and
                    not self._starts_with_end(node, source) and
                    self._contains_own_counter(node, source)):
                uses = [c for c in direct if c.type == 'use_statement']
                if not any(module_re.search(source[c.start_byte:c.end_byte])
                           for c in uses):
                    implicit = next(
                        (c for c in direct if c.type == 'implicit_statement'), None)
                    reference = implicit or (uses[-1] if uses else None)
                    if reference is not None:
                        indent = reference.start_point[1]
                    else:
                        body = next((c for c in direct
                                     if c is not header and c.type not in self.END_TYPES),
                                    None)
                        indent = body.start_point[1] if body is not None else 4
                    indent = max(6, indent) if fixed else indent
                    statement = ' ' * indent + f'use {module}\n'
                    if implicit is not None:
                        pos = implicit.start_byte - implicit.start_point[1]
                    elif uses:
                        line_end = source.find(b'\n', uses[-1].end_byte)
                        pos = len(source) if line_end < 0 else line_end + 1
                    elif header is not None:
                        pos = self._skip_header_continuations(
                            source, header.end_byte)
                    else:
                        pos = node.start_byte
                    edits.append((pos, statement))
            # Traverse every container, not only nested program units: module
            # nodes commonly own the subroutines we need to reach.
            for child in node.children:
                walk(child)

        walk(tree.root_node)
        result = bytearray(source)
        for pos, text in sorted(edits, reverse=True):
            result[pos:pos] = text.encode()
        return bytes(result)


register(Fortran())
