"""AST insertion-point helpers — language-agnostic primitives.

Each function takes an AST node and a counter statement, and returns a
description of where to insert that statement (or how to wrap an
expression). The Language classes in rucks.languages compose these.
"""


def find_body_node(node, body_field='body', body_type=None):
    """Return the body container of a loop/function node.

    Tries the named field first; falls back to the first child of the
    expected type (handles e.g. C `do_statement` where the body isn't
    field-tagged).
    """
    body = node.child_by_field_name(body_field)
    if body is None and body_type is not None:
        for c in node.children:
            if c.type == body_type:
                return c
    return body


def find_brace_insertion(body, stmt):
    """C/C++/Rust: insert *stmt* just after the opening brace of *body*."""
    if body and body.children and body.children[0].type == '{':
        return (body.children[0].end_byte, f' {stmt}')
    return None


def find_indented_insertion(body, stmt):
    """Python: insert *stmt* before the first non-comment child, at its indent."""
    for child in body.children:
        if child.type != 'comment':
            indent = child.start_point[1]
            line_start = child.start_byte - indent
            return (line_start, ' ' * indent + stmt + '\n')
    return None


def find_endblock_insertion(node, stmt, *, header_types, end_types,
                            decl_types=()):
    """Julia/Fortran: insert *stmt* before the first body statement.

    Body statements are direct children of *node*, between the header
    types (e.g. `for`/`while`/`function`, `for_binding`, `signature`) and
    the end types (`end`, `end_do_loop_statement`). Optional *decl_types*
    are skipped so we land after a declaration block (Fortran).
    """
    found_header_end = False
    for child in node.children:
        if child.type in header_types:
            found_header_end = True
            continue
        if not found_header_end:
            continue
        if child.type in decl_types:
            continue
        if child.type in end_types:
            # Empty body — insert before end, indented one level deeper.
            indent = child.start_point[1] + 4
            line_start = child.start_byte - child.start_point[1]
            return (line_start, ' ' * indent + stmt + '\n')
        if child.type == 'comment':
            continue
        indent = child.start_point[1]
        line_start = child.start_byte - indent
        return (line_start, ' ' * indent + stmt + '\n')
    return None


def has_preproc_error_before_body(loop_node, body):
    """C/C++: detect ERROR node between loop header `)` and *body*.

    Happens when a loop header is in one #ifdef branch and the body in
    another. Instrumenting such bodies would produce code that only
    compiles in one preprocessor path.
    """
    found_close_paren = False
    for child in loop_node.children:
        if child.type == ')':
            found_close_paren = True
            continue
        if found_close_paren:
            if child is body or child.start_byte >= body.start_byte:
                return False
            if child.type == 'ERROR':
                return True
    return False


def find_python_comprehension_wrap(node, stmt):
    """Wrap [expr for x in xs] -> [(stmt, expr)[-1] for x in xs]."""
    body = node.child_by_field_name('body')
    if body is None:
        return []
    if node.type == 'dictionary_comprehension':
        target = body.child_by_field_name('value')
        if target is None:
            return []
    else:
        target = body
    return [('wrap', target.start_byte, target.end_byte,
             f'({stmt}, ', ')[-1]')]


def find_julia_comprehension_wrap(node, stmt):
    """Wrap [expr for x in xs] -> [(stmt; expr) for x in xs]."""
    for child in node.children:
        if child.type in ('[', ']', 'for_clause', 'if_clause'):
            continue
        return [('wrap', child.start_byte, child.end_byte,
                 f'({stmt}; ', ')')]
    return []
