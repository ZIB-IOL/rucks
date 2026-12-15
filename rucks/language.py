"""Language interface: each supported language is a concrete subclass.

The engine in rucks.engine drives the AST walk in a language-agnostic
way and delegates per-language decisions to these methods. Adding a new
language means writing one new subclass and registering it.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from typing import Callable, ClassVar

from tree_sitter import Language as TSLanguage, Parser


class Language(ABC):
    # ── declared by subclasses ─────────────────────────────────────────
    name: ClassVar[str]
    extensions: ClassVar[set[str]]
    loop_types: ClassVar[set[str]]
    func_types: ClassVar[set[str]]
    loop_counter: ClassVar[str]
    func_counter: ClassVar[str]

    def __init__(self):
        self._ts_lang_cache: TSLanguage | None = None

    # ── grammar ────────────────────────────────────────────────────────
    @abstractmethod
    def _load_ts_language(self) -> TSLanguage:
        """Import the tree-sitter grammar and return a TSLanguage."""

    def parser(self) -> Parser:
        if self._ts_lang_cache is None:
            self._ts_lang_cache = self._load_ts_language()
        return Parser(self._ts_lang_cache)

    def parse(self, source: bytes, *, source_path: str | None = None):
        """Parse source, allowing a language to mask syntax-specific trivia."""
        return self.parser().parse(source)

    # ── instrumenting a single loop or function ────────────────────────
    @abstractmethod
    def insert_in_body(self, node, stmt: str):
        """Return (offset, text) for inserting *stmt* into *node*'s body, or None.

        *node* is the loop or function definition node itself; the
        language picks how to find its body and where to insert.
        """

    def find_loop_edits(self, node, source: bytes, counter: str):
        """Return (insertions, wraps) for instrumenting a loop node.

        Default: a single insertion produced by ``insert_in_body``.
        Override if the language has alternative shapes (e.g. C/C++
        braceless loops that need wrapping in `{ ... }`).
        """
        result = self.insert_in_body(node, counter)
        return ([result], []) if result is not None else ([], [])

    def find_func_edits(self, node, source: bytes, counter: str):
        """Return (insertions, wraps) for instrumenting a function entry."""
        result = self.insert_in_body(node, counter)
        return ([result], []) if result is not None else ([], [])

    # ── per-node decisions ─────────────────────────────────────────────
    def should_skip(self, node) -> bool:
        """True to skip this loop/function (macros, const fn, do-while shadow)."""
        return False

    def get_function_name(self, node, source: bytes) -> str | None:
        """Default: read the `name` field's text."""
        n = node.child_by_field_name('name')
        return source[n.start_byte:n.end_byte].decode() if n else None

    # ── function-entry statements (C/C++ override) ─────────────────────
    # Node types that break the function-entry registration guarantee
    # for everything beneath them (e.g. C++ lambdas, which may run on a
    # thread that never passed an instrumented function entry).
    entry_barrier_types: ClassVar[set[str]] = set()

    def is_entry_barrier(self, node, source: bytes) -> bool:
        """Whether descendants cannot rely on the enclosing entry context."""
        return node.type in self.entry_barrier_types

    # Deferred loop counting: languages opt in by defining the
    # RUCKS_ACC_DECL / RUCKS_LOOP_ACC macros in their runtime and
    # listing the report-call spellings that disqualify a function
    # from deferring (it would flush after printing its own count).
    supports_accumulator = False
    report_markers: tuple = ()
    no_defer_functions: frozenset = frozenset()
    extras_use_entry_context = False

    def can_defer_function(self, node, source: bytes) -> bool:
        """Whether *node* benefits from a function-local accumulator.

        Most accumulator-capable languages make the declaration effectively
        free when a function has no loops. Languages whose cleanup construct
        has a real entry/exit cost can override this to avoid wrapping such
        functions.
        """
        return True

    def entry_counter(self, pf: bool = False, bucket: str | None = None,
                      accum: bool = False) -> str:
        """Function-entry statement when functions are being counted.

        C/C++ append the per-function registration when *pf* is set, so
        loop counters inside can skip their per-iteration check. With
        *bucket*, the inserted macro carries the bucket suffix.
        """
        return self.func_counter

    def entry_ensure(self, pf: bool = False,
                     bucket: str | None = None,
                     accum: bool = False) -> str | None:
        """Registration-only entry statement (loops on, functions off).

        None (default) means the language has no registration concept;
        loops then keep their self-contained counters.
        """
        return None

    def bucket_func_counter(self, bucket: str) -> str:
        """Plain-bucket function-entry counter. Default: same as plain."""
        return self.func_counter

    # ── per-function counter formatting (C/C++ override) ───────────────
    def plain_loop_counter(self, checked: bool = True,
                           bucket: str | None = None,
                           accum: bool = False) -> str:
        """Plain loop counter; *checked* picks the self-registering form.

        With *bucket*, the macro carries the bucket suffix so a loop's
        bucket is fixed by the file it lives in.
        """
        return self.loop_counter

    def format_pf_counter(self, idx: int, checked: bool = True,
                          bucket: str | None = None) -> str:
        """Per-function loop counter for *idx*. Default: same as plain counter."""
        return self.loop_counter

    # ── extra collectors run for every node ────────────────────────────
    def extra_collectors(self) -> list[Callable]:
        """List of (node, source, *, counter) -> (insertions, wraps) callables.

        Used for things that don't fit the loop/func pattern: Python and
        Julia comprehensions, Rust iterator-method chains, C/C++ macro
        bodies, etc. *counter* is a zero-arg callable returning the
        counter statement — call it only after the node matches, so
        per-function maps stay free of functions without edits.
        """
        return []

    def adjust_edits(self, insertions: list, wraps: list, *,
                     source_path: str | None = None,
                     source: bytes | None = None) -> tuple[list, list]:
        """Apply source-format-specific adjustments before edits are written.

        Most languages use byte-position edits unchanged. Fortran overrides
        this for fixed-form files, whose statements must begin in column 7 or
        later.
        """
        return insertions, wraps

    # ── post-processing ────────────────────────────────────────────────
    def add_runtime_import(self, source: bytes, *,
                           track_loops: bool, track_funcs: bool,
                           per_function: bool = False,
                           bucket: str | None = None,
                           source_path: str | None = None) -> bytes:
        """Inject the runtime header / import / using line. Default: no-op."""
        return source

    def add_pf_runtime_import(self, source: bytes,
                              bucket: str | None = None) -> bytes:
        """Extra runtime import needed when per-function tracking is on."""
        return source


# ── registry ───────────────────────────────────────────────────────────

LANGUAGES: dict[str, Language] = {}
EXT_TO_LANG: dict[str, Language] = {}


def register(lang: Language) -> Language:
    """Register *lang* in the global LANGUAGES / EXT_TO_LANG tables."""
    LANGUAGES[lang.name] = lang
    for ext in lang.extensions:
        EXT_TO_LANG[ext] = lang
    return lang


def language_for_file(filepath: str) -> Language:
    """Return the registered Language for *filepath* based on its extension."""
    ext = os.path.splitext(filepath)[1]
    lang = EXT_TO_LANG.get(ext)
    if lang is None:
        raise ValueError(f"Unsupported file extension: {ext}")
    return lang
