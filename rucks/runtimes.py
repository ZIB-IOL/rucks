"""Runtime file generation: defaults, buckets, per-function counters, atexit."""

import re
import string
import textwrap
from pathlib import Path


_RUNTIMES_DIR = Path(__file__).parent / 'runtimes'
_PF_TPL_DIR = _RUNTIMES_DIR / 'pf'


def _rt(mode: str, filename: str) -> dict:
    """Load a runtime template file and return {filename, content}."""
    return {
        'filename': filename,
        'content': (_RUNTIMES_DIR / mode / filename).read_text(),
    }


# Default runtimes — extern TLS for C/C++ (multi-TU, thread-safe, with
# thread registry for cross-thread reporting). Other languages get
# single-file runtimes with standalone counters.
DEFAULT_RUNTIMES = {
    'c':        _rt('extern', 'rucks_rt.h'),
    'c_source': _rt('extern', 'rucks_rt.c'),
    'rust':     _rt('standalone', 'rucks_rt.rs'),
    'python':   _rt('standalone', 'rucks_rt.py'),
    'julia':    _rt('standalone', 'RucksRT.jl'),
    'fortran':  _rt('standalone', 'rucks_rt.f90'),
}
DEFAULT_RUNTIMES['cpp'] = DEFAULT_RUNTIMES['c']

RUNTIMES = DEFAULT_RUNTIMES  # backwards-compat alias


# ── bucketed runtime (C/C++) ──────────────────────────────────────────

_BUCKET_NAME_RE = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]*$')


def validate_bucket_name(name: str) -> str:
    """Return *name* if valid, else raise ValueError.

    Bucket names become part of C symbol names, so they must match
    ``[A-Za-z_][A-Za-z0-9_]*``. CMake-side sanitization is the caller's
    responsibility (``${PROJECT_NAME}`` may contain mixed case or hyphens).
    """
    if not name:
        raise ValueError("bucket name must not be empty")
    if not _BUCKET_NAME_RE.match(name):
        raise ValueError(
            f"invalid bucket name {name!r} — must match [A-Za-z_][A-Za-z0-9_]* "
            f"(it becomes part of a C symbol)")
    return name


def render_bucket_runtime(name: str, language: str = 'c') -> dict[str, str]:
    """Render bucket runtime files for *name* and *language*.

    Returns ``{'rucks_rt_<name>.h': ..., 'rucks_rt_<name>.c': ...,
    'rucks_core.h': ..., 'rucks_core.c': ...}``. For Fortran, the result
    additionally contains ``rucks_rt_<name>_fortran.f90``, whose module forwards
    counters and queries to the same process-wide C bucket registry.
    """
    validate_bucket_name(name)
    if language not in ('c', 'cpp', 'fortran'):
        raise ValueError(
            f"bucket runtimes are only supported for C, C++, and Fortran "
            f"(got {language!r})")
    extern = _RUNTIMES_DIR / 'extern'
    h_tpl = string.Template((extern / 'rucks_rt_bucket.h.template').read_text())
    c_tpl = string.Template((extern / 'rucks_rt_bucket.c.template').read_text())
    subs = {'name': name, 'NAME_UPPER': name.upper()}
    files = {
        f'rucks_rt_{name}.h': h_tpl.substitute(subs),
        f'rucks_rt_{name}.c': c_tpl.substitute(subs),
        'rucks_core.h':       (extern / 'rucks_core.h').read_text(),
        'rucks_core.c':       (extern / 'rucks_core.c').read_text(),
    }
    if language == 'fortran':
        f_tpl = string.Template(
            (extern / 'rucks_rt_bucket.f90.template').read_text())
        # Keep a distinct basename from the C backend so simple Makefiles do
        # not map both sources to the same rucks_rt_<name>.o target.
        files[f'rucks_rt_{name}_fortran.f90'] = f_tpl.substitute(subs)
    return files


# ── per-function runtime (C/C++) ─────────────────────────────────────

def _pf_subs(bucket: str | None) -> dict[str, str]:
    """Template holes shared by the per-function header and source.

    With *bucket*, symbols carry the bucket suffix and the entry macro
    targets the bucketed runtime's counters, so multiple per-function
    instrumented projects can link into one binary.
    """
    if bucket:
        validate_bucket_name(bucket)
        return {
            'sfx': f'_{bucket}',
            'SFXU': f'_{bucket.upper()}',
            'rt_header': f'rucks_rt_{bucket}.h',
            'rt_ensure': f'_rucks_ensure_registered_{bucket}',
            'rt_get_output': 'rucks_core_get_output',
            'func_count': f'_rucks_tls_{bucket}.funcs',
            'loops_label': f'RUCKS_LOOPS_{bucket}',
        }
    return {
        'sfx': '',
        'SFXU': '',
        'rt_header': 'rucks_rt.h',
        'rt_ensure': '_rucks_ensure_registered',
        'rt_get_output': 'rucks_get_output',
        'func_count': '_rucks_tls.funcs',
        'loops_label': 'RUCKS_LOOPS',
    }


def generate_pf_header(func_map: dict[str, int],
                       bucket: str | None = None) -> str:
    """Render rucks_pf_rt[_<bucket>].h for per-function loop tracking.

    Thread-safe: each thread gets its own TLS counter array. The fast
    path (RUCKS_PFLOOP_INC) is a check-free array increment — the
    registration check lives in the function-entry statement.
    """
    tpl = string.Template((_PF_TPL_DIR / 'rucks_pf_rt.h.template').read_text())
    return tpl.substitute(num=len(func_map), **_pf_subs(bucket))


def generate_pf_source(func_map: dict[str, int],
                       bucket: str | None = None) -> str:
    """Render rucks_pf_rt[_<bucket>].c — per-function counter definitions."""
    tpl = string.Template((_PF_TPL_DIR / 'rucks_pf_rt.c.template').read_text())
    sorted_entries = sorted(func_map.items(), key=lambda x: x[1])
    name_literals = ',\n    '.join(f'"{name}"' for name, _ in sorted_entries)
    return tpl.substitute(num=len(func_map), name_literals=name_literals,
                          **_pf_subs(bucket))


# ── atexit auto-report injection (C runtime) ─────────────────────────

_ATEXIT_SNIPPET = """\

    /* Auto-report counters on process exit (rucks init --atexit). */
    #include <stdlib.h>
    __attribute__((constructor))
    static void _rucks_register_atexit(void) {
        atexit($report);
    }
"""


def inject_atexit(content: str, is_source: bool = False,
                  report: str = 'rucks_report') -> str:
    """Inject atexit auto-report into a C runtime header or source file.

    For headers: insert before the final #endif (include guard).
    For .c sources: append at end.
    """
    snippet = textwrap.dedent(
        string.Template(_ATEXIT_SNIPPET).substitute(report=report))
    if is_source:
        return content.rstrip() + '\n' + snippet
    idx = content.rfind('#endif')
    if idx >= 0:
        return content[:idx] + snippet + content[idx:]
    return content + snippet
