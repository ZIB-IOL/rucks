"""Per-language post-processors: insert the runtime import line.

Each function takes the (already-instrumented) source bytes and returns
new source bytes with the import / include / use statement injected at
the appropriate location for that language.
"""


def add_c_include(source, header='rucks_rt.h'):
    """Add an unconditional #include after the initial include prologue.

    Putting the runtime header after the last top-level include is unsafe:
    generated and optimized C occasionally includes a fragment *after* its
    function definitions.  Counters before that late include then compile as
    undeclared identifiers.  Putting it before everything is also unsafe:
    project headers may define libc feature-test macros such as ``_GNU_SOURCE``
    before including system headers.  Scan only the leading comment and
    preprocessor prologue and insert after its last top-level include.
    """
    marker = header.encode()
    if marker in source:
        return source
    lines = source.splitlines(keepends=True)
    last_include = -1
    depth = 0
    in_comment = False
    in_directive = False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if in_comment:
            if b'*/' in stripped:
                in_comment = False
            continue
        if in_directive:
            in_directive = line.rstrip().endswith(b'\\')
            continue
        if not stripped or stripped.startswith(b'//'):
            continue
        if stripped.startswith(b'/*'):
            in_comment = b'*/' not in stripped
            continue
        if not stripped.startswith(b'#'):
            break
        if (stripped.startswith(b'#if')
                or stripped.startswith(b'#ifdef')
                or stripped.startswith(b'#ifndef')):
            depth += 1
        elif stripped.startswith(b'#endif'):
            depth = max(0, depth - 1)
        if stripped.startswith(b'#include') and depth == 0:
            last_include = i
        in_directive = line.rstrip().endswith(b'\\')

    include = f'#include "{header}"\n'.encode()
    if last_include < 0:
        return include + source
    lines.insert(last_include + 1, include)
    return b''.join(lines)


def add_python_import(source, import_line='from rucks_rt import loop_inc, func_inc'):
    """Add an import at the top of a Python file if not already present."""
    marker = import_line.encode()
    if marker in source:
        return source
    lines = source.split(b'\n')
    insert_at = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if (stripped.startswith(b'#') or
                stripped.startswith(b'"""') or stripped.startswith(b"'''") or
                stripped == b'' or
                b'__future__' in stripped):
            insert_at = i + 1
        else:
            break
    lines.insert(insert_at, marker)
    return b'\n'.join(lines)


def add_julia_using(source, using_line='using RucksRT: loop_inc, func_inc'):
    """Add a using statement at the top of a Julia file if not already present."""
    marker = using_line.encode()
    if marker in source:
        return source
    lines = source.split(b'\n')
    insert_at = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(b'#') or stripped == b'':
            insert_at = i + 1
        else:
            break
    lines.insert(insert_at, marker)
    return b'\n'.join(lines)


def add_fortran_use(source, use_line='use rucks_rt'):
    """Add a use statement after implicit none / variable declarations in Fortran."""
    marker = use_line.encode()
    if marker in source:
        return source
    lines = source.split(b'\n')
    last_use = -1
    implicit_none = -1
    for i, line in enumerate(lines):
        stripped = line.strip().lower()
        if stripped.startswith(b'use '):
            last_use = i
        if stripped == b'implicit none':
            implicit_none = i
    if last_use >= 0:
        lines.insert(last_use + 1, b'    ' + marker)
    elif implicit_none >= 0:
        lines.insert(implicit_none, b'    ' + marker)
    else:
        lines.insert(0, marker)
    return b'\n'.join(lines)


def add_rust_use(source, use_line='use rucks_rt::{loop_inc, func_inc};'):
    """Add a use statement after existing use statements in a Rust file."""
    marker = use_line.encode()
    if marker in source:
        return source
    lines = source.split(b'\n')
    last_use = -1
    for i, line in enumerate(lines):
        if line.strip().startswith(b'use '):
            last_use = i
    if last_use >= 0:
        lines.insert(last_use + 1, marker)
    else:
        insert_at = 0
        for i, line in enumerate(lines):
            if line.strip().startswith(b'#!['):
                insert_at = i + 1
            else:
                break
        lines.insert(insert_at, marker)
    return b'\n'.join(lines)
