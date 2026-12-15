"""Per-language guards: predicates that mark nodes the engine should skip."""


_MACRO_DEF_TYPES = {'preproc_def', 'preproc_function_def'}


def is_inside_macro_def(node):
    """Return True if *node* is inside a #define macro definition.

    Only matches `preproc_def` and `preproc_function_def` — NOT
    `preproc_ifdef` / `preproc_if`, which are conditional compilation
    guards that contain normal code.
    """
    parent = node.parent
    while parent is not None:
        if parent.type in _MACRO_DEF_TYPES:
            return True
        parent = parent.parent
    return False


def is_const_fn(node):
    """Return True if a Rust `function_item` has the `const` modifier."""
    for child in node.children:
        if child.type == 'function_modifiers':
            return b'const' in child.text
    return False
