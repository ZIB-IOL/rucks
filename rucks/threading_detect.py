"""Detect threading idioms in source so the user remembers to link rucks_rt.c."""

import re
import sys


# Patterns that suggest multi-threaded code. Each entry is
# (compiled regex, human-readable label).
_THREADING_PATTERNS = [
    (re.compile(rb'#include\s*<pthread\.h>'),        'pthread'),
    (re.compile(rb'#include\s*<thread>'),            'std::thread'),
    (re.compile(rb'#pragma\s+omp\s'),                'OpenMP'),
    (re.compile(rb'omp_get_thread_num'),             'OpenMP'),
    (re.compile(rb'std::thread'),                    'std::thread'),
    (re.compile(rb'std::async'),                     'std::async'),
    (re.compile(rb'std::jthread'),                   'std::jthread'),
    (re.compile(rb'rayon::'),                        'rayon'),
    (re.compile(rb'\.par_iter\('),                   'rayon'),
    (re.compile(rb'threading\.Thread'),              'threading'),
    (re.compile(rb'multiprocessing\.Process'),       'multiprocessing'),
    (re.compile(rb'concurrent\.futures'),            'concurrent.futures'),
    (re.compile(rb'Threads\.@threads'),              'Julia Threads'),
    (re.compile(rb'Threads\.nthreads'),              'Julia Threads'),
    (re.compile(rb'@spawn'),                         'Julia Tasks'),
    (re.compile(rb'!\$omp\s', re.IGNORECASE),       'OpenMP (Fortran)'),
]


def warn_if_threaded(sources):
    """Print a warning if any source appears to use threading."""
    found = set()
    for src in sources:
        for pattern, label in _THREADING_PATTERNS:
            if pattern.search(src):
                found.add(label)
    if not found:
        return
    labels = ', '.join(sorted(found))
    print(f"\n  note: detected threading code ({labels}).", file=sys.stderr)
    print("  The default runtime sums across threads automatically.", file=sys.stderr)
    print("  Make sure to compile and link rucks_rt.c with your project.", file=sys.stderr)
