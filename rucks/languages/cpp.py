"""C++ language definition — inherits most of C, adds for_range_loop."""

from tree_sitter import Language as TSLanguage

from ..language import register
from .c import C


class Cpp(C):
    name = 'cpp'
    extensions = {'.cpp', '.cxx', '.cc', '.C', '.hpp', '.hh', '.hxx', '.H'}
    loop_types = C.loop_types | {'for_range_loop'}
    # A lambda body may run on a thread that never passed an
    # instrumented function entry — loops inside keep the checked form.
    entry_barrier_types = {'lambda_expression'}

    def _load_ts_language(self):
        import tree_sitter_cpp as tscpp
        return TSLanguage(tscpp.language())


register(Cpp())
