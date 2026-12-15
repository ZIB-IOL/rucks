"""End-to-end: Julia instrument, run, check counts.

The runtime ships as a `RucksRT` module and instrumented code emits
`using RucksRT: ...`, so the module must be resolvable as a package. We
drop `RucksRT.jl` into the temp dir and add that dir to `LOAD_PATH`,
where Julia's implicit-environment rule discovers a bare `RucksRT.jl`
as the package `RucksRT`. The program runs during `include` (counters
increment); the driver then imports `RucksRT` and calls `report()`.
"""

import textwrap

import pytest

from rucks import RUNTIMES

from tests.conftest import (
    _extract_funcs, _extract_loops, _has_julia, _instrument, _run,
)

# Load the standalone runtime, run the program, then report to stderr.
_DRIVER = 'push!(LOAD_PATH, pwd()); include("test.jl"); ' \
          'using RucksRT; RucksRT.report()'


@pytest.mark.skipif(not _has_julia, reason='julia not found')
class TestJuliaEndToEnd:
    def _run(self, src, tmp_path):
        instrumented = _instrument(src, 'julia')
        (tmp_path / 'RucksRT.jl').write_text(RUNTIMES['julia']['content'])
        (tmp_path / 'test.jl').write_text(instrumented)
        return _run(['julia', '--startup-file=no', '-e', _DRIVER],
                    cwd=tmp_path, timeout=120)

    def test_for_loop(self, tmp_path):
        src = textwrap.dedent("""\
            function main()
                total = 0
                for i in 1:100
                    total += i
                end
                println("sum=", total)
            end
            main()
        """)
        stdout, stderr = self._run(src, tmp_path)
        assert 'sum=5050' in stdout
        assert _extract_loops(stderr) == 100
        assert _extract_funcs(stderr) == 1

    def test_nested_loops(self, tmp_path):
        src = textwrap.dedent("""\
            function main()
                total = 0
                for i in 1:10
                    for j in 1:20
                        total += 1
                    end
                end
                println("sum=", total)
            end
            main()
        """)
        stdout, stderr = self._run(src, tmp_path)
        assert 'sum=200' in stdout
        assert _extract_loops(stderr) == 10 + 200
        assert _extract_funcs(stderr) == 1

    def test_recursive_function(self, tmp_path):
        src = textwrap.dedent("""\
            function fib(n)
                if n <= 1
                    return n
                end
                return fib(n-1) + fib(n-2)
            end
            r = fib(10)
            println("fib=", r)
        """)
        stdout, stderr = self._run(src, tmp_path)
        assert 'fib=55' in stdout
        assert _extract_funcs(stderr) == 177  # 177 fib calls
        assert _extract_loops(stderr) == 0

    def test_comprehension(self, tmp_path):
        src = textwrap.dedent("""\
            function main()
                xs = [x*x for x in 1:10]
                println("len=", length(xs))
            end
            main()
        """)
        stdout, stderr = self._run(src, tmp_path)
        assert 'len=10' in stdout
        assert _extract_loops(stderr) == 10
        assert _extract_funcs(stderr) == 1

    def test_early_return_flushes_deferred_count(self, tmp_path):
        src = textwrap.dedent("""\
            function first_over(n, limit)
                for i in 1:n
                    if i > limit
                        return i
                    end
                end
                return 0
            end
            println("result=", first_over(100, 7))
        """)
        stdout, stderr = self._run(src, tmp_path)
        assert 'result=8' in stdout
        assert _extract_loops(stderr) == 8

    def test_exception_flushes_deferred_count(self, tmp_path):
        src = textwrap.dedent("""\
            function fail_after(n)
                for i in 1:n
                    i == 6 && error("stop")
                end
            end
            try
                fail_after(100)
            catch
                println("caught")
            end
        """)
        stdout, stderr = self._run(src, tmp_path)
        assert 'caught' in stdout
        assert _extract_loops(stderr) == 6
