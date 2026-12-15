"""Shared helpers and toolchain detection for the rucks test suite.

Split across tests/unit/ (fast, text-level instrumentation) and
tests/e2e/ (instrument, compile, run, check counts). Both import the
helpers below from here so there is a single source of truth.
"""

import os
import shutil
import subprocess

from rucks import LANGUAGES, process_source

# ---------------------------------------------------------------------------
# Project paths / toolchain detection (evaluated once at import).
# conftest.py lives in tests/, so the repo root is two levels up.
# ---------------------------------------------------------------------------
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_RUCKS_CMAKE_DIR = os.path.join(_PROJECT_ROOT, 'cmake')
_RUCKS_CMAKE = os.path.join(_RUCKS_CMAKE_DIR, 'RucksInstrument.cmake')

_has_gfortran = shutil.which('gfortran') is not None
_has_rustc = shutil.which('rustc') is not None
_has_julia = shutil.which('julia') is not None
_CMAKE = shutil.which('cmake')


# ---------------------------------------------------------------------------
# Text-level instrumentation helpers (unit tests).
# ---------------------------------------------------------------------------
def instrument(source: str, lang: str, track_loops: bool = True,
               track_funcs: bool = True) -> str:
    """Helper: instrument source string, return result string."""
    config = LANGUAGES[lang]
    result, count, _ = process_source(source.encode(), config,
                                      track_loops=track_loops,
                                      track_funcs=track_funcs)
    return result.decode()


def count(source: str, lang: str, track_loops: bool = True,
          track_funcs: bool = True) -> int:
    """Helper: return number of edits."""
    config = LANGUAGES[lang]
    _, n, _ = process_source(source.encode(), config,
                             track_loops=track_loops,
                             track_funcs=track_funcs)
    return n


def _instrument(source: str, lang: str) -> str:
    config = LANGUAGES[lang]
    result, _, _ = process_source(source.encode(), config)
    return result.decode()


def _instrument_loops_only(source: str, lang: str) -> str:
    """Instrument with function counting off — the CLI default, and the mode
    in which loops defer into a function-scoped accumulator."""
    config = LANGUAGES[lang]
    result, _, _ = process_source(source.encode(), config, track_funcs=False)
    return result.decode()


def _instrument_bucket(source: str, lang: str, bucket: str) -> str:
    config = LANGUAGES[lang]
    result, _, _ = process_source(source.encode(), config, bucket=bucket)
    return result.decode()


# ---------------------------------------------------------------------------
# Compile / run / parse helpers (e2e tests).
# ---------------------------------------------------------------------------
def _run(cmd, cwd, timeout=30):
    result = subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(
            f"Command {cmd} failed (rc={result.returncode}):\n"
            f"stdout: {result.stdout}\nstderr: {result.stderr}")
    return result.stdout, result.stderr


def _extract(output: str, key: str) -> int:
    for line in output.strip().splitlines():
        if line.startswith(f'{key}='):
            return int(line.split('=', 1)[1])
    raise ValueError(f"{key} not found in output:\n{output}")


def _extract_loops(stderr: str) -> int:
    return _extract(stderr, 'RUCKS_LOOPS')


def _extract_funcs(stderr: str) -> int:
    return _extract(stderr, 'RUCKS_FUNCS')


def _extract_total(stderr: str) -> int:
    return _extract(stderr, 'RUCKS_TOTAL')
