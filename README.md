# rucks

Multi-language work counter using [tree-sitter](https://tree-sitter.github.io/tree-sitter/).

rucks instruments source files to count loop iterations. Add `--funcs` to count function entries too. Comparing counters across runs with the same input and configuration can help detect differences in algorithm behavior, including non-determinism.

Supports **C**, **C++**, **Rust**, **Python**, **Julia**, and **Fortran**.

## Install

```bash
uv tool install rucks     # or: pip install rucks
```

From a source checkout:

```bash
git clone https://github.com/mmghannam/rucks.git
cd rucks
uv tool install .         # or: pip install .
```

## Quick start

With rucks and a C compiler installed, run this example in a fresh directory:

```bash
mkdir rucks-demo
cd rucks-demo
rucks init . -l c
cat > main.c <<'EOF'
#include "rucks_rt.h"

int main(void) {
    for (int iteration = 0; iteration < 10; ++iteration) {
    }
    rucks_report();
    return 0;
}
EOF
rucks inst main.c -o instrumented
cc -O2 -I. instrumented/main.c rucks_rt.c -pthread -o demo
./demo
```

The report goes to stderr:

```text
RUCKS_LOOPS=10
RUCKS_FUNCS=0
RUCKS_SUBS=0
RUCKS_TOTAL=10
```

The instrumented copy is in `instrumented/`; the original source is unchanged. Re-run the instrumentation command with `--funcs` to count the entry to `main` too, giving `RUCKS_FUNCS=1` and `RUCKS_TOTAL=11`.

See the [Quick Start](docs/quickstart.md) for a Python example and other workflows.

## Features

- **Total work:** loop iterations and optional function entries across supported languages.
- **Per-function counts:** `--per-function` attributes loop counts to C/C++ functions.
- **Per-project counts:** `--bucket NAME` separates linked C, C++, or Fortran projects.
- **Per-thread counts:** C/C++ and Rust offer thread-specific queries alongside aggregate reports.
- **CMake integration:** instrument copies of target sources in the build directory.

## Interpreting counts

Counts describe the instrumented source, rather than CPU instructions or elapsed time. Compare the same source, instrumentation options, inputs, and execution configuration; parallel scheduling can change the work performed.

C/C++, Rust, and Julia use deferred loop counting where supported: counts accumulate locally and become visible when the enclosing function returns. Use `--no-defer` when you need updates during execution. Overhead depends on the program, compiler, and platform; measure it on your workload.

On macOS, C/C++ counts from a worker thread are lost when that thread exits. Report while workers are still alive and paused after finishing their work. On glibc systems, exited threads' counts are retained.

## Documentation

- [Quick Start](docs/quickstart.md) — complete C and Python examples
- [CLI Reference](docs/cli.md) — commands, options, and reversing instrumentation
- [Runtime API](docs/api.md) — reporting, resetting, per-function counts, and visibility
- [Buckets](docs/buckets.md) — separate counters for linked projects
- [CMake Integration](docs/cmake.md) — targets, headers, and installed libraries
- [Overhead](docs/overhead.md) — runtime choices and performance considerations
- [Benchmarks](benchmarks/README.md) — workloads, results, and reproduction commands
- [Contributing](docs/contributing.md) — development setup and adding languages

## Development

```bash
uv sync --extra test
uv run pytest -v
```

## License

Apache 2.0
