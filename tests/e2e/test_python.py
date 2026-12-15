"""End-to-end: Python instrument, run."""

import os
import platform
import shutil
import subprocess
import textwrap

import pytest

from rucks import (DEFAULT_RUNTIMES, LANGUAGES, RUNTIMES,
                   generate_pf_header, generate_pf_source, process_source,
                   render_bucket_runtime)

from tests.conftest import (
    _CMAKE, _PROJECT_ROOT, _RUCKS_CMAKE, _RUCKS_CMAKE_DIR,
    _extract, _extract_funcs, _extract_loops, _extract_total,
    _has_gfortran, _instrument, _instrument_bucket, _run,
)


class TestPythonEndToEnd:
    def _run_python(self, src, tmp_path):
        instrumented = _instrument(src, 'python')
        (tmp_path / 'rucks_rt.py').write_text(RUNTIMES['python']['content'])
        (tmp_path / 'test.py').write_text(instrumented)
        return _run(['python3', 'test.py'], cwd=tmp_path)

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            total = sum(i for i in range(100))
            print(f"sum={total}")
            import rucks_rt
            rucks_rt.report()
        """)
        stdout, stderr = self._run_python(src, tmp_path)
        assert 'sum=4950' in stdout
        assert _extract_loops(stderr) == 100

    def test_nested_loops(self, tmp_path):
        src = textwrap.dedent("""\
            total = 0
            for i in range(5):
                for j in range(10):
                    total += 1
            print(f"total={total}")
            import rucks_rt
            rucks_rt.report()
        """)
        stdout, stderr = self._run_python(src, tmp_path)
        assert 'total=50' in stdout
        assert _extract_loops(stderr) == 5 + 50

    def test_list_comprehension(self, tmp_path):
        src = textwrap.dedent("""\
            xs = [i * 2 for i in range(10)]
            print(f"sum={sum(xs)}")
            import rucks_rt
            rucks_rt.report()
        """)
        stdout, stderr = self._run_python(src, tmp_path)
        assert 'sum=90' in stdout
        assert _extract_loops(stderr) == 10

    def test_dict_comprehension(self, tmp_path):
        src = textwrap.dedent("""\
            d = {k: k * 2 for k in range(5)}
            print(f"vals={sorted(d.values())}")
            import rucks_rt
            rucks_rt.report()
        """)
        stdout, stderr = self._run_python(src, tmp_path)
        assert 'vals=[0, 2, 4, 6, 8]' in stdout
        assert _extract_loops(stderr) == 5

    def test_recursive_function(self, tmp_path):
        src = textwrap.dedent("""\
            def fib(n):
                if n <= 1:
                    return n
                return fib(n-1) + fib(n-2)

            result = fib(10)
            print(f"fib={result}")
            import rucks_rt
            rucks_rt.report()
        """)
        stdout, stderr = self._run_python(src, tmp_path)
        assert 'fib=55' in stdout
        assert _extract_funcs(stderr) == 177
        assert _extract_loops(stderr) == 0

    def test_function_with_loop(self, tmp_path):
        src = textwrap.dedent("""\
            def process(n):
                total = 0
                for i in range(n):
                    total += i
                return total

            result = process(100)
            print(f"r={result}")
            import rucks_rt
            rucks_rt.report()
        """)
        stdout, stderr = self._run_python(src, tmp_path)
        assert 'r=4950' in stdout
        assert _extract_funcs(stderr) == 1
        assert _extract_loops(stderr) == 100
        assert _extract_total(stderr) == 101

