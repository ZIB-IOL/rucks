---
title: Quick Start
---

# Quick Start

## 1. Install

```bash
uv tool install rucks
# or: pip install rucks
```

The C example also requires a C compiler and POSIX threads.

## 2. Create and instrument a C program

Run these commands in a fresh directory:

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
```

`rucks init . -l c` generates `rucks_rt.h` and `rucks_rt.c`. Instrumentation adds the runtime include and counter statements to a copy in `instrumented/`. The original `main.c` is unchanged.

## 3. Build and report

```bash
cc -O2 -I. instrumented/main.c rucks_rt.c -pthread -o demo
./demo
```

Compile the runtime exactly once and link it with the instrumented sources. The call to `rucks_report()` prints to stderr:

```text
RUCKS_LOOPS=10
RUCKS_FUNCS=0
RUCKS_SUBS=0
RUCKS_TOTAL=10
```

## 4. Count function entries

Loop iterations are counted by default. Function-entry counting requires `--funcs`:

```bash
rucks inst main.c -o instrumented --funcs
cc -O2 -I. instrumented/main.c rucks_rt.c -pthread -o demo
./demo
```

The loop count stays 10; the entry to `main` adds one function count:

```text
RUCKS_LOOPS=10
RUCKS_FUNCS=1
RUCKS_SUBS=0
RUCKS_TOTAL=11
```

## Python example

In a separate fresh directory, create a program that calls the generated runtime's reporting function:

```bash
mkdir rucks-python-demo
cd rucks-python-demo
rucks init . -l python
cat > main.py <<'EOF'
import rucks_rt

def solve():
    total = 0
    for value in range(10):
        total += value
    return total

print(solve())
rucks_rt.report()
EOF
rucks inst main.py -o instrumented --funcs
cp rucks_rt.py instrumented/
python instrumented/main.py
```

This prints `45` to stdout and the following counters to stderr:

```text
RUCKS_LOOPS=10
RUCKS_FUNCS=1
RUCKS_TOTAL=11
```

## Runtime files

Use `rucks init DIRECTORY -l LANGUAGE` to generate one language's runtime. Omitting `-l` generates all default runtimes.

| Files | Language | Counter storage |
|-------|----------|-----------------|
| `rucks_rt.h`, `rucks_rt.c` | C / C++ | Thread-local counters with a shared registry |
| `rucks_rt.rs` | Rust | Per-thread atomic counters with a shared registry |
| `rucks_rt.py` | Python | Module globals, or a C runtime selected through `RUCKS_LIB` |
| `RucksRT.jl` | Julia | Module globals, or a C runtime selected through `RUCKS_LIB` |
| `rucks_rt.f90` | Fortran | Module variables; use a bucket for the thread-local C backend |

See the [Runtime API](api.md) for language-specific imports, queries, and reporting.

## Other workflows

```bash
rucks inst src/ --inplace                  # modify originals
rucks inst src/ --patch > changes.patch    # generate a patch
git apply changes.patch
rucks check src/                          # preview without writing
```

To reverse the most recently saved instrumentation patch, run `rucks clean` from the directory where you ran `rucks inst`. See [CLI Reference](cli.md#rucks-clean).

For C/C++ per-function attribution, use `--per-function`. Compile and link both the generated `rucks_pf_rt.c` and `rucks_rt.c`, and call `rucks_pf_report()`. See [Per-function mode](api.md#per-function-mode-cc).

## Reporting considerations

C/C++, Rust, and Julia defer loop updates where supported until the enclosing function returns. Use `--no-defer` when you need counts during execution; see [When counts become visible](api.md#when-counts-become-visible).

On macOS, C/C++ worker counts are lost when the thread exits. Report while workers are still alive and paused after finishing their work. On glibc systems, exited threads' counts are retained.

## Next steps

- [CLI Reference](cli.md) — commands and options
- [Runtime API](api.md) — query, report, and reset counters
- [CMake Integration](cmake.md) — instrument build targets
- [Buckets](buckets.md) — separate counters for linked projects
- [Overhead](overhead.md) — runtime choices and performance considerations
