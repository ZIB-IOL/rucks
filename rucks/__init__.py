#!/usr/bin/env python3
"""rucks — Multi-language work counter using tree-sitter.

Instruments source files by inserting counter statements into loop bodies
and function entries. Supports C, C++, Rust, Python, Julia, and Fortran.

Usage:
    rucks inst file1.c file2.rs file3.py ...
    rucks inst -d src/
    rucks check -d src/
    rucks clean
    rucks init
    rucks langs
"""

__version__ = '0.10.0'

from .language import Language, LANGUAGES, EXT_TO_LANG, language_for_file
from . import languages as _languages  # noqa: F401  — registers every Language

from .engine import (
    apply_edits, collect_edits, parse_source, process_file, process_source,
)
from .runtimes import (
    DEFAULT_RUNTIMES, RUNTIMES,
    generate_pf_header, generate_pf_source,
    render_bucket_runtime, validate_bucket_name,
)
from .cli import main

# Backwards-compat alias for the old public name.
config_for_file = language_for_file


if __name__ == '__main__':
    import sys
    sys.exit(main())
