"""Rust iterator-chain instrumentation.

Rust's standard idiom is `xs.iter().map(...).filter(...).<terminal>(...)`,
which has no `for_expression` node — the work happens inside the
terminal method's closure (or implicitly, in the case of `collect()` /
`count()` / `sum()`). We instrument:

  * Terminals WITH a closure (for_each, fold, ...): inject the counter
    inside the closure body.
  * Terminals WITHOUT a closure (collect, count, ...): inject an
    `.inspect(|_| { counter; })` adapter just before the terminal.

We only fire when the receiver chain contains an iterator-producing
method (.iter(), .par_iter(), etc.) so that scalar methods sharing a
name (KahanSum::sum) aren't wrapped.
"""

from .insertions import find_brace_insertion


# Terminals whose argument is a closure — instrument the closure body.
TERMINALS_WITH_CLOSURE = frozenset({
    'for_each', 'try_for_each',
    'fold', 'try_fold', 'reduce',
    'any', 'all',
    'find', 'find_map',
    'partition',
})

# Terminals taking no closure — inject .inspect(|_| { counter; }) before them.
TERMINALS_NO_CLOSURE = frozenset({
    'collect', 'count', 'sum', 'product',
    'min', 'max', 'min_by', 'max_by', 'min_by_key', 'max_by_key',
    'last', 'nth', 'unzip',
})

ITER_STARTERS = frozenset({
    'iter', 'iter_mut', 'into_iter',
    'par_iter', 'par_iter_mut', 'into_par_iter',
})

# Methods that consume the iterator and return a scalar — anything chained
# after them isn't an iterator anymore. Used to reject e.g.
# `xs.iter().reduce(f).unwrap_or(1).max(1)` from being matched as an
# iterator terminal on `.max`.
CHAIN_BREAKERS = (
    TERMINALS_WITH_CLOSURE
    | TERMINALS_NO_CLOSURE
    | frozenset({
        'unwrap', 'unwrap_or', 'unwrap_or_else', 'unwrap_or_default',
        'expect', 'ok', 'err',
    })
)


def _method_name(node, source):
    """For a `call_expression` with a field-access callee, return the method name."""
    if node.type != 'call_expression':
        return None
    callee = node.child_by_field_name('function')
    if callee is None or callee.type != 'field_expression':
        return None
    for child in callee.children:
        if child.type == 'field_identifier':
            return source[child.start_byte:child.end_byte].decode()
    return None


def _chain_has_iter_starter(node, source):
    """Walk back from a terminal call looking for .iter()/.par_iter()/etc."""
    current = node
    first = True
    while current is not None and current.type == 'call_expression':
        callee = current.child_by_field_name('function')
        if callee is None or callee.type != 'field_expression':
            break
        for child in callee.children:
            if child.type == 'field_identifier':
                name = source[child.start_byte:child.end_byte].decode()
                if name in ITER_STARTERS:
                    return True
                if not first and name in CHAIN_BREAKERS:
                    return False
        first = False
        receiver = None
        for child in callee.children:
            if child.type != '.' and child.type != 'field_identifier':
                receiver = child
                break
        current = receiver
    return False


def find_iterator_edits(node, source, counter):
    """Return (insertions, wraps) for a Rust iterator terminal call.

    Returns ([], []) if *node* isn't a recognised iterator terminal.
    """
    insertions = []
    wraps = []

    method = _method_name(node, source)
    if method is None:
        return insertions, wraps

    if method in TERMINALS_WITH_CLOSURE:
        if not _chain_has_iter_starter(node, source):
            return insertions, wraps
        args = node.child_by_field_name('arguments')
        if args is None:
            return insertions, wraps

        for child in args.children:
            if child.type != 'closure_expression':
                continue
            body = None
            for c in child.children:
                if c.type == 'closure_parameters':
                    continue
                if c.type in (':', 'return_type'):
                    continue
                body = c
                break
            if body is None:
                continue
            if body.type == 'block':
                result = find_brace_insertion(body, counter)
                if result is not None:
                    insertions.append(result)
            else:
                wraps.append(('wrap', body.start_byte, body.end_byte,
                              f'{{ {counter} ', ' }'))
        return insertions, wraps

    if method in TERMINALS_NO_CLOSURE:
        if not _chain_has_iter_starter(node, source):
            return insertions, wraps
        callee = node.child_by_field_name('function')
        dot_byte = None
        for child in callee.children:
            if child.type == '.':
                dot_byte = child.start_byte
        if dot_byte is not None:
            insertions.append((dot_byte, f'.inspect(|_| {{ {counter} }})'))
        return insertions, wraps

    return insertions, wraps
