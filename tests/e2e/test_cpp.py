"""End-to-end: C++ instrument, compile, run."""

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


class TestCppEndToEnd:
    def _compile_and_run(self, src, tmp_path):
        instrumented = _instrument(src, 'cpp')
        (tmp_path / 'rucks_rt.h').write_text(RUNTIMES['cpp']['content'])
        # Rename to .cpp so it compiles with C++ TLS model
        (tmp_path / 'rucks_rt.cpp').write_text(RUNTIMES['c_source']['content'])
        (tmp_path / 'test.cpp').write_text(instrumented)
        _run(['c++', '-std=c++17', '-O2', '-o', 'test', 'test.cpp',
              'rucks_rt.cpp', '-lpthread'], cwd=tmp_path)
        return _run(['./test'], cwd=tmp_path)

    def test_range_for(self, tmp_path):
        src = textwrap.dedent("""\
            #include <cstdio>
            #include <vector>
            int main() {
                std::vector<int> v = {1, 2, 3, 4, 5};
                int sum = 0;
                for (auto x : v) {
                    sum += x;
                }
                printf("sum=%d\\n", sum);
                rucks_report();
                return 0;
            }
        """)
        stdout, stderr = self._compile_and_run(src, tmp_path)
        assert 'sum=15' in stdout
        assert _extract_loops(stderr) == 5
        assert _extract_funcs(stderr) == 1

