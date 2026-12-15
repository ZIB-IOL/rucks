---
title: Quick Start
---

# Quick Start

## 1. Install rucks

```bash
uv tool install rucks
# or: pip install rucks
```

## 2. Generate the runtime

```bash
rucks init myproject/
```

By default this generates **extern TLS** runtimes — counters declared `extern` in a header and defined in a small `.c` file. This works correctly across any number of translation units (source files) with zero overhead vs header-only mode.

| File | Language | Notes |
|------|----------|-------|
| `rucks_rt.h` | C / C++ | `extern _Thread_local` declarations + `static inline` query functions |
| `rucks_rt.c` | C / C++ | Counter definitions (compile and link with your project) |
| `rucks_rt.rs` | Rust | `thread_local!` + `Cell`, `#[inline(always)]` |
| `rucks_rt.py` | Python | Plain globals (TLS not needed in CPython) |
| `RucksRT.jl` | Julia | Plain globals |
| `rucks_rt.f90` | Fortran | Plain module variables |

For C/C++ projects, compile `rucks_rt.c` alongside your source — or use `-include`:

```bash
cc -O2 -include rucks_rt.h -o myapp *.c rucks_rt.c
```

For a single language only:

```bash
rucks init myproject/ -l rust
```

### Other modes

For **header-only** convenience in single-file projects (counters are `static`, not shared across TUs):

```bash
rucks init myproject/ --inline
```

The runtime is thread-safe by default — each thread gets its own TLS counters, and `rucks_report()` sums across all threads automatically.

## Counting across threads

On macOS, the C/C++ runtimes (including bucket and per-function modes) lose a worker thread's counts when that thread exits. Report while all workers are still alive and paused after finishing their work; reporting after joining them omits their counts. On glibc systems, exited threads' counts are retained. For comparable results, use the same source, instrumentation options, inputs, and execution configuration; parallel scheduling can change the work performed.

## 3. Instrument your source files

```bash
rucks inst myproject/src/
```

This copies your source files to `rucks_out/` with counters inserted. Originals are untouched.

**Before:**
```python
def solve(items, capacity):
    dp = [0] * (capacity + 1)
    for i in range(len(items)):
        w, v = items[i]
        for c in range(capacity, w - 1, -1):
            dp[c] = max(dp[c], dp[c - w] + v)
    return dp[capacity]
```

**After:**
```python
from rucks_rt import loop_inc, func_inc

def solve(items, capacity):
    func_inc()
    dp = [0] * (capacity + 1)
    for i in range(len(items)):
        loop_inc()
        w, v = items[i]
        for c in range(capacity, w - 1, -1):
            loop_inc()
            dp[c] = max(dp[c], dp[c - w] + v)
    return dp[capacity]
```

If threading code is detected (e.g. `pthread`, `std::thread`, `rayon`), rucks will remind you to compile and link `rucks_rt.c`.

## 4. Build and run

Build your instrumented code as usual. For C/C++, compile and link `rucks_rt.c` with your project. Call `rucks_report()` to print counters:

```python
import rucks_rt

result = solve(items, capacity)
rucks_rt.report()
```

Output (on stderr):
```
RUCKS_LOOPS=1504
RUCKS_FUNCS=1
RUCKS_TOTAL=1505
```

## Other output modes

```bash
# Modify files in place (no copy)
rucks inst src/ --inplace

# Generate a patch instead of writing files
rucks inst src/ --patch > instrumentation.patch
git apply instrumentation.patch

# Preview without writing anything
rucks check src/
```

## Per-function loop tracking

Want to know which function is responsible for the most loop work? Use `--per-function`:

```bash
rucks inst src/ --per-function
```

This generates per-function loop counters with zero additional overhead. Call `rucks_pf_report()` to see the breakdown:

```
RUCKS_PFLOOPS_tdefl_find_match=7202437
RUCKS_PFLOOPS_tdefl_compress_normal=1132383
RUCKS_PFLOOPS_tinfl_decompress=638017
RUCKS_PFLOOPS_mz_adler32=131261
RUCKS_PFLOOPS_tdefl_compress_lz_codes=83807
```

Currently supports C and C++. See [Runtime API](api) for details.

## Undoing instrumentation

```bash
rucks clean
```

## Next steps

- [CLI Reference](cli) — all commands and options
- [Runtime API](api) — query and reset counters programmatically
- [Adding a New Language](contributing) — extend rucks to your language
