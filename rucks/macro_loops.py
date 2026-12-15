"""Loops inside C/C++ macro definitions.

Tree-sitter parses a #define body as a single opaque `preproc_arg`
token, so a loop written in a macro (e.g. SCIP's FOR_EACH_NODE) never
shows up as a loop node in the file's AST and would be missed entirely
— at every expansion site.

This module re-parses the macro body: backslash-newline continuations
are blanked out in place (byte for byte, so fragment offsets map
directly back to file offsets), the text is wrapped in a dummy function
so statement fragments parse, and each non-trivial loop gets the
counter inserted right after the opening brace of its body — an edit
that adds no newline, which keeps the #define valid.

Macro bodies get two safety rules on top of normal loop handling:

- Only loops with braced bodies are instrumented. A braceless body may
  be a macro parameter or may be completed at the expansion site
  (`#define debugMessage while( FALSE ) printf`), so the wrap-in-braces
  fallback used for normal code could break expansions.
- Loops with a constant-false condition are skipped: `do { ... }
  while(0)` is the statement-grouping idiom and `while( FALSE )` is
  dead code, not work worth counting.
"""

MACRO_DEF_TYPES = ('preproc_def', 'preproc_function_def')

_FALSE_CONDITIONS = (b'0', b'FALSE', b'false')

_WRAP_PREFIX = b'void __rucks_macro__(void){\n'


def macro_name(node, source):
    """Return the name of a #define node, or None."""
    n = node.child_by_field_name('name')
    return source[n.start_byte:n.end_byte].decode() if n else None


def _has_false_condition(node, wrapped):
    cond = node.child_by_field_name('condition')
    if cond is None:
        return False
    text = wrapped[cond.start_byte:cond.end_byte].strip()
    while text.startswith(b'(') and text.endswith(b')'):
        text = text[1:-1].strip()
    return text in _FALSE_CONDITIONS


def find_macro_loop_edits(lang, node, source, counter):
    """Return (insertions, wraps) for loops inside a #define body.

    *node* must be a preproc_def / preproc_function_def; returns
    ([], []) for anything else. Wraps are never produced — only
    newline-free insertions are safe inside a macro definition.
    """
    if node.type not in MACRO_DEF_TYPES or '\n' in counter:
        return [], []
    val = node.child_by_field_name('value')
    if val is None or val.type != 'preproc_arg':
        return [], []
    frag = source[val.start_byte:val.end_byte]
    frag = frag.replace(b'\\\r\n', b' \r\n').replace(b'\\\n', b' \n')
    wrapped = _WRAP_PREFIX + frag + b'\n}'
    tree = lang.parser().parse(wrapped)

    insertions = []

    def visit(n):
        if n.type in lang.loop_types and not _has_false_condition(n, wrapped):
            result = lang.insert_in_body(n, counter)
            if result is not None:
                offset, text = result
                offset -= len(_WRAP_PREFIX)
                if 0 <= offset <= len(frag):
                    insertions.append((val.start_byte + offset, text))
        for c in n.children:
            visit(c)

    visit(tree.root_node)
    return insertions, []
