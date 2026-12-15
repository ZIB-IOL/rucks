"""Instrumentation engine — language-agnostic AST walking and editing."""

from __future__ import annotations

import fnmatch
import os

from .language import Language, language_for_file


def _is_excluded(name: str | None, patterns) -> bool:
    """True if *name* matches any *patterns* glob.

    None (a function with no name to match) is never excluded.
    """
    if not name or not patterns:
        return False
    return any(fnmatch.fnmatchcase(name, p) for p in patterns)


def parse_source(source: bytes, lang: Language, *, source_path=None):
    """Parse source bytes and return the tree."""
    return lang.parse(source, source_path=source_path)


def collect_edits(tree, source: bytes, lang: Language,
                  track_loops: bool = True, track_funcs: bool = True,
                  per_function: bool = False,
                  func_map: dict | None = None,
                  pf_prefix: str = '',
                  bucket: str | None = None,
                  defer: bool = True,
                  exclude_funcs=()):
    """Walk the AST and collect all instrumentation edits.

    Returns (insertions, wraps, func_map):
    - insertions: [(byte_offset, text_to_insert), ...]
    - wraps: [('wrap', start_byte, end_byte, prefix, suffix), ...]
    - func_map: dict mapping function names to indices (only when per_function=True)

    If *func_map* is provided, new functions are appended to it (for global
    index assignment across multiple files). If *pf_prefix* is given, it is
    prepended to every function name in the per-function map.

    Loops inside an instrumented function entry get check-free counters:
    the entry statement registers the thread, so the per-iteration
    registration check is dropped. This holds in every mode — plain,
    bucketed and per-function — since each runtime header defines the
    full macro set (ENSURE / unchecked / _CHK), bucket-suffixed where
    applicable.
    """
    insertions: list = []
    wraps: list = []
    seen: set = set()
    if func_map is None:
        func_map = {}
    extras = lang.extra_collectors()

    def _loop_counter(enclosing_func, checked=True, accum=False):
        if not per_function:
            return lang.plain_loop_counter(checked=checked, bucket=bucket,
                                           accum=accum)
        fn = enclosing_func or '_toplevel_'
        key = f'{pf_prefix}{fn}' if pf_prefix else fn
        if key not in func_map:
            func_map[key] = len(func_map)
        return lang.format_pf_counter(func_map[key], checked=checked,
                                      bucket=bucket)

    def _add(kind, ins, wrs):
        for pos, text in ins:
            k = (kind, pos)
            if k not in seen:
                seen.add(k)
                insertions.append((pos, text))
        for w in wrs:
            k = (kind, w[1])
            if k not in seen:
                seen.add(k)
                wraps.append(w)

    def _may_defer(node, name):
        """Whether this function's loops may use the deferred accumulator.

        The accumulator flushes when the function returns, so a function
        that prints the counters itself would report its own loops as
        zero. Detected by looking for a report call anywhere in the body
        — which is main() in the conventional layout, but catches any
        other reporting site too.
        """
        if not defer:
            return False
        if not (lang.supports_accumulator and lang.report_markers):
            return False
        if name in lang.no_defer_functions:
            return False
        if not lang.can_defer_function(node, source):
            return False
        body = source[node.start_byte:node.end_byte]
        return not any(m in body for m in lang.report_markers)

    def visit(node, enclosing_func, entry_ok, accum_ok):
        current_func = enclosing_func
        deferred_entry = None
        if node.type in lang.func_types:
            name = lang.get_function_name(node, source)
            if name:
                current_func = name
            if _is_excluded(name, exclude_funcs):
                # An excluded function is left entirely uninstrumented: no
                # entry counter, and no loops (or nested functions) inside it.
                return
            entry_ok = False
            accum_ok = False
            if not lang.should_skip(node):
                acc = _may_defer(node, name)
                if track_funcs:
                    stmt = lang.entry_counter(pf=per_function and track_loops,
                                              bucket=bucket, accum=acc)
                    ins, wrs = lang.find_func_edits(node, source, stmt)
                    if ins or wrs:
                        _add('func', ins, wrs)
                        entry_ok = True
                        accum_ok = acc
                elif track_loops:
                    # Registration-only entry — emitted after the walk,
                    # and only if the function actually contains loops.
                    stmt = lang.entry_ensure(pf=per_function, bucket=bucket,
                                             accum=acc)
                    if stmt is not None:
                        ins, wrs = lang.find_func_edits(node, source, stmt)
                        if ins or wrs:
                            deferred_entry = (ins, wrs)
                            entry_ok = True
                            accum_ok = acc

        if (track_loops and node.type in lang.loop_types
                and not lang.should_skip(node)):
            counter = _loop_counter(current_func, checked=not entry_ok,
                                    accum=accum_ok)
            ins, wrs = lang.find_loop_edits(node, source, counter)
            _add('loop', ins, wrs)

        if track_loops and extras:
            # Lazy: collectors call counter() only after matching their
            # node type, so per-function maps don't accumulate every
            # function the walk merely passes through. Macro bodies must
            # stay checked because they may expand in uninstrumented
            # functions. Lexically scoped constructs such as Julia
            # comprehensions may opt into their enclosing entry context.
            def counter(fn=current_func):
                contextual = lang.extras_use_entry_context
                return _loop_counter(
                    fn, checked=not entry_ok if contextual else True,
                    accum=accum_ok if contextual else False)
            for collect in extras:
                ins, wrs = collect(node, source, counter=counter,
                                   per_function=per_function,
                                   func_map=func_map, pf_prefix=pf_prefix,
                                   bucket=bucket)
                _add('extra', ins, wrs)

        if lang.is_entry_barrier(node, source):
            entry_ok = False
            accum_ok = False

        if deferred_entry is not None:
            before = len(insertions) + len(wraps)
            for child in node.children:
                visit(child, current_func, entry_ok, accum_ok)
            if len(insertions) + len(wraps) > before:
                _add('func', *deferred_entry)
            return

        for child in node.children:
            visit(child, current_func, entry_ok, accum_ok)

    visit(tree.root_node, None, False, False)
    return insertions, wraps, (func_map if per_function else None)


def apply_edits(source: bytes, insertions: list, wraps: list) -> bytes:
    """Apply collected edits to the source bytes."""
    points = []
    for pos, text in insertions:
        points.append((pos, 0, text))
    for _, start, end, prefix, suffix in wraps:
        points.append((start, 0, prefix))
        points.append((end, 1, suffix))
    points.sort(key=lambda e: (e[0], e[1]), reverse=True)
    result = bytearray(source)
    for pos, _, text in points:
        result[pos:pos] = text.encode()
    return bytes(result)


def process_source(source: bytes, lang: Language,
                   add_include: bool = True,
                   track_loops: bool = True,
                   track_funcs: bool = True,
                   per_function: bool = False,
                   func_map: dict | None = None,
                   pf_prefix: str = '',
                   bucket: str | None = None,
                   defer: bool = True,
                   exclude_funcs=(),
                   source_path: str | None = None) -> tuple[bytes, int, dict | None]:
    """Instrument source bytes. Returns (new_source, edit_count, func_map).

    If *add_include* is False, the language-specific runtime import is
    skipped (useful when the header is provided via compiler flags such
    as ``-include rucks_rt.h``).
    """
    tree = parse_source(source, lang, source_path=source_path)
    insertions, wraps, func_map = collect_edits(
        tree, source, lang,
        track_loops=track_loops, track_funcs=track_funcs,
        per_function=per_function, func_map=func_map,
        pf_prefix=pf_prefix, bucket=bucket, defer=defer,
        exclude_funcs=exclude_funcs)

    count = len(insertions) + len(wraps)
    if count == 0:
        return source, 0, None

    insertions, wraps = lang.adjust_edits(
        insertions, wraps, source_path=source_path, source=source)
    result = apply_edits(source, insertions, wraps)

    if add_include:
        result = lang.add_runtime_import(
            result,
            track_loops=track_loops, track_funcs=track_funcs,
            per_function=per_function, bucket=bucket,
            source_path=source_path)
        if per_function and func_map:
            result = lang.add_pf_runtime_import(result, bucket=bucket)

    return result, count, func_map


def process_file(filepath: str, lang: Language | None = None,
                 dry_run: bool = False, outpath: str | None = None,
                 add_include: bool = True,
                 track_loops: bool = True,
                 track_funcs: bool = True,
                 per_function: bool = False,
                 exclude_funcs=()) -> tuple[int, dict | None]:
    """Process a single source file. Returns (edit_count, func_map).

    If *outpath* is given, writes the result there instead of modifying
    the original. If *outpath* is None and *dry_run* is False, modifies
    the file in place.
    """
    if lang is None:
        lang = language_for_file(filepath)
    with open(filepath, 'rb') as f:
        source = f.read()
    result, count, func_map = process_source(
        source, lang, add_include=add_include,
        track_loops=track_loops, track_funcs=track_funcs,
        per_function=per_function, exclude_funcs=exclude_funcs,
        source_path=filepath)
    if count > 0 and not dry_run:
        dest = outpath or filepath
        os.makedirs(os.path.dirname(dest) or '.', exist_ok=True)
        with open(dest, 'wb') as f:
            f.write(result)
    return count, func_map
