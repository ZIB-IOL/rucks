# rucks

Multi-language work counter using [tree-sitter](https://tree-sitter.github.io/tree-sitter/).

rucks instruments source files by inserting counters into **loop bodies** and **function entries**, measuring executed source-level work instead of wall-clock time. Comparing counters across repeated runs with the same input and configuration can help detect **non-determinism** in algorithms.

Supports **C**, **C++**, **Rust**, **Python**, **Julia**, and **Fortran**.

On macOS, the C/C++ runtimes (including bucket and per-function modes) lose a worker thread's counts when that thread exits. Report while all workers are still alive and paused after finishing their work; reporting after joining them omits their counts. On glibc systems, exited threads' counts are retained. For comparable results, use the same source, instrumentation options, inputs, and execution configuration; parallel scheduling can change the work performed.

**[Knapsack Benchmark](https://mmghannam.github.io/rucks-knapsack/)**

## Install

```bash
uv tool install rucks     # or: pip install rucks
```

To install from a source checkout:

```bash
git clone https://github.com/mmghannam/rucks.git
cd rucks
uv tool install .         # or: pip install .
```

## Quick start

```bash
rucks init myproject/              # generate rucks_rt.h + rucks_rt.c
rucks inst src/                    # instrument source (copies to rucks_out/)
# compile rucks_rt.c with your project, build, and run
```

## Example

Three implementations of `fib(30)` — same result, radically different work:

```
              loops        funcs        total
recursive         0      2692537      2692537
memoized          0           59           59
iterative        30            1           31
```

## Per-function mode

Track loop iterations per enclosing function with `--per-function`:

```bash
rucks inst src/ --per-function
```

Here's the output from profiling [miniz](https://github.com/richgel999/miniz) (zlib-replacement library) compressing 1 MB of data:

```
RUCKS_PFLOOPS_tdefl_find_match=7202437       ← LZ77 hash chain search
RUCKS_PFLOOPS_tdefl_compress_normal=1132383  ← main compression loop
RUCKS_PFLOOPS_tinfl_decompress=638017        ← Huffman decoding
RUCKS_PFLOOPS_mz_adler32=131261              ← checksum
RUCKS_PFLOOPS_tdefl_compress_lz_codes=83807  ← Huffman encoding
```

Zero additional overhead — counters are static arrays indexed by compile-time constants, resolved to fixed addresses by the compiler. No hash maps, no runtime registration. Currently supports C and C++.

Per-function names are prefixed with the source file stem by default to avoid collisions across translation units. Use `--pf-prefix none` for bare names, or `--pf-prefix-map /path/substr/=project` (repeatable) to assign project-level prefixes to groups of files.

The counters are per-thread, and `rucks_pf_report()` sums them. When threads are meant to be doing the same work, that sum hides which one wasn't — so `rucks_pf_report_thread(label)` prints just the calling thread, tagging each name with `label`:

```
RUCKS_PFLOOPS_shard-a::parse_row=41822
RUCKS_PFLOOPS_shard-b::parse_row=39104   ← this one
```

`rucks_pf_counters_ptr()` hands back that thread's array to sample live instead. See [docs/api.md](docs/api.md#per-thread-reporting).

See [benchmarks/](benchmarks/) for more results including stb_image, SoPlex (LP solver), miniz_oxide (Rust), and difflib (Python).

## Buckets — separate counters per project

When two instrumented projects link into the same binary (e.g. SCIP depends on SoPlex), buckets keep their counters apart and let one project read another's counts at runtime.

```bash
rucks init --bucket soplex src/soplex/   # generates rucks_rt_soplex.{h,c} + rucks_core.{h,c}
rucks inst --bucket soplex src/soplex/   # instruments + #includes the bucketed header
rucks init --bucket scip   src/scip/
rucks inst --bucket scip   src/scip/
```

Link `rucks_rt_soplex.c`, `rucks_rt_scip.c`, and `rucks_core.c` together, and call `rucks_core_report()` — the core's process-wide entry points carry a `rucks_core_` prefix so a binary can link both the bucket registry and the unbucketed runtime (whose `rucks_report()` / `rucks_reset()` they would otherwise collide with). The report breaks out per bucket and adds grand totals:

```
RUCKS_LOOPS_soplex=500
RUCKS_FUNCS_soplex=0
RUCKS_LOOPS_scip=10
RUCKS_FUNCS_scip=1
RUCKS_LOOPS=510
RUCKS_FUNCS=1
RUCKS_TOTAL=511
```

Cross-project reads work through the registry — SCIP can read SoPlex's count any time:

```c
#include "rucks_core.h"

unsigned long long lp_iters = rucks_loops("soplex");
unsigned long long bb_nodes = rucks_loops("scip");
```

`rucks_loops("name")` does a linear scan + `strcmp`. Cheap for end-of-run reports, but for hot-path queries (e.g. SCIP recording LP iterations per B&B node) prefer one of two faster paths:

```c
// (a) Call the bucket-specific symbol directly:
#include "rucks_rt_soplex.h"
unsigned long long n = rucks_loops_soplex();

// (b) Cache the bucket pointer once:
static const rucks_bucket *b;
if (!b) b = rucks_get_bucket("soplex");
unsigned long long n = b->loops();
```

Buckets are opt-in. Pass `BUCKET <name>` to `rucks_instrument()` (or `--bucket` to the CLI) to enable. Without it, instrumented targets share the global single-runtime counters.

```cmake
rucks_instrument(TARGET soplex BUCKET soplex BUCKET_LINK_STYLE PLAIN)  # soplex uses plain
rucks_instrument(TARGET scip   BUCKET scip)                            # default: PRIVATE
target_link_libraries(scip PRIVATE soplex)
```

The CMake module deduplicates `rucks_core` automatically — multiple bucketed targets in one build share one static library.

CMake locks every target into either plain or keyword (PUBLIC/PRIVATE/INTERFACE) `target_link_libraries` calls; it doesn't expose which one a target is locked to. So you tell us, via `BUCKET_LINK_STYLE`. Default is `PRIVATE`, which fits modern keyword-style projects (SCIP, most new code). Pass `BUCKET_LINK_STYLE PLAIN` if your target's other links use plain (SoPlex is the canonical example). Other accepted values: `PUBLIC`, `INTERFACE`.

Every inserted macro carries the bucket suffix (`RUCKS_LOOP_INC_<name>`, `RUCKS_PFLOOP_INC_<name>(idx)`, …), so a loop's bucket is fixed by the source file it lives in — not by whichever bucket runtime the compiling translation unit happens to include. This matters for **header/template libraries** (e.g. SoPlex's `clufactor.hpp`) that get instantiated inside another project's translation units: their loops still count into their own bucket. Instrumented header files self-carry their bucket's runtime `#include` even under `--no-include`, so the suffixed macro is defined wherever the header is compiled.

Buckets compose with `--per-function`: each bucket gets its own suffixed counter table (`rucks_pf_rt_<name>.{h,c}`), so several per-function instrumented projects can link into one binary. Call `rucks_pf_report_<name>()` for that bucket's per-function counts and loop total (in this mode loops are tallied in the per-function table, so the bucket's plain loop counter — and `rucks_loops("<name>")` — stays 0; function counts flow into the bucket as usual).

Fortran uses the same bucket registry and can be mixed with C/C++ buckets:

```bash
rucks init -l fortran --bucket mumps build/rucks
rucks inst -i -l fortran --bucket mumps src/mumps

cc -c build/rucks/rucks_rt_mumps.c build/rucks/rucks_core.c
gfortran -c build/rucks/rucks_rt_mumps_fortran.f90  # compile before instrumented sources
```

Instrumented program units `use rucks_rt_mumps`; the module forwards their
bucket-suffixed calls to the same thread-local C backend. Link its objects and
`rucks_core.o` with the final executable. `rucks_core_report()` then prints
the Fortran bucket alongside every C/C++ bucket and includes it in the grand
totals. Per-function attribution remains C/C++ only.

## Overhead

Loop counters are check-free: per-thread registration happens once at function entry (`RUCKS_FUNC_INC` doubles as the registration point), so a loop iteration costs a single counter increment with no branch — and with no slow-path call inside the loop, the compiler can keep the counter in a register. C/C++, Rust, and Julia additionally get **deferred loop counting** — increments go to a function-local accumulator the compiler keeps in a register and flushes to the thread counter once on return — so the steady-state per-iteration cost is a single `add`. On trivial throughput-bound microbenchmark kernels at `-O2` that can measure as ~0% cycle overhead, but that is a compiler-optimization artifact of simple code (the compiler can hoist, batch, or even fold the increments — see the `compute(int n)` example below), not a general guarantee. In real code the cost scales with loop iteration count whenever the increment can't be elided, plus one TLS increment per instrumented function call. Two build-time switches for C/C++:

- `-DRUCKS_SINGLE_THREAD` — plain globals instead of TLS, no registration at all. Only for single-threaded programs.
- `-DRUCKS_NO_TLS_IE` — opt out of the initial-exec TLS model used in shared-library builds (only needed if an instrumented `.so` is `dlopen()`ed).

The compiler fully optimizes through rucks counters — it can still eliminate loops, compute closed forms, and vectorize. When it does, it batches counter increments into a single add:

```c
int compute(int n) {
    int sum = 0;
    for (int i = 0; i < n; i++) {
        RUCKS_LOOP_INC;       // ← inserted by rucks
        sum += i * i;
    }
    return sum;
}
```

At `-O2`, the compiler replaces the loop with the closed-form sum-of-squares formula and emits a single `add` for the counter instead of `n` increments.

## Runtime

The runtime uses `extern _Thread_local` counters with a lightweight thread registry. Each thread gets its own counters (zero contention), and `rucks_report()` sums across all threads automatically. Just compile and link `rucks_rt.c` with your project.

The Rust runtime (`rucks_rt.rs`) works the same way — a per-thread counter block published in a registry, summed by `report()`. Rust also gets deferred loop counting (like C/C++ and Julia): loops inside a function increment a function-local `RucksAcc` accumulator that the compiler keeps in a register, and the count is flushed to the thread counter when the function returns — on normal returns, early returns, and unwinding alike. That removes the per-iteration thread-local access from the hot path; on the Clarabel solver benchmark (see `benchmarks/clarabel`) direct counting made the solve ~2.5x slower while deferred counting brought it back to baseline with identical counts.

Measured cost per increment on an M-series laptop, aggregate over threads:

| threads | uninstrumented | shared atomic (old) | per-thread (now) |
|---------|---------------|---------------------|------------------|
| 1       | 0.38 ns       | 1.57 ns             | 0.59 ns          |
| 2       | 0.14 ns       | 4.60 ns             | 0.30 ns          |
| 4       | 0.08 ns       | 8.90 ns             | 0.17 ns          |
| 8       | 0.04 ns       | 35.32 ns            | 0.09 ns          |

A single process-wide `fetch_add` gets *worse* as threads are added — every increment is a coherence round trip on one line. Per-thread counters scale with the program.

For cross-language projects (Python/Julia calling C), the runtime exposes a pointer API (`rucks_loop_counter_ptr()`, `rucks_func_counter_ptr()`) so other languages can increment the same TLS counters directly — no function-call overhead per increment.

Output is written to `stderr` by default. Redirect it with `rucks_set_output(FILE *)` (pass `NULL` to reset); the caller owns the file handle.

## CMake integration

rucks ships a CMake package that automates the instrumentation workflow. Sources are copied to the build directory, instrumented in place, and wired into your target — original sources are never modified.

```cmake
find_package(Rucks REQUIRED)

add_executable(myapp src/main.cpp src/solver.cpp src/utils.cpp)

rucks_instrument(
    TARGET myapp
    PER_FUNCTION
    INJECT_REPORT src/main.cpp
)
```

`find_package(Rucks)` works out of the box when `pip install rucks` has run into a CMake-visible prefix (a venv root, conda env, or `/usr/local`). Point CMake at it with `-DCMAKE_PREFIX_PATH=<prefix>` (or `-DRucks_DIR=<prefix>/share/cmake/Rucks`). `RucksConfig.cmake` derives the absolute path to the rucks binary from its own install location, so a successful `find_package` guarantees `RUCKS_EXECUTABLE` is runnable — no PATH dependency.

The `<prefix>` to pass depends on how rucks was installed:

| install method | prefix |
|---|---|
| `pip install rucks` (system / `/usr/local`) | the system prefix (often already searched) |
| `pip install rucks` into a venv | the venv root |
| `pip install rucks --user` | `~/.local` |
| `pip install rucks` into a conda env | the conda env root |
| `uv tool install rucks` | `~/.local/share/uv/tools/rucks` |
| `pipx install rucks` | `~/.local/pipx/venvs/rucks` |

By default the module discovers sources from the target itself, so you don't have to list them again. Instrumentation is deferred to the end of directory processing, which means `target_sources()` calls made *after* `rucks_instrument()` are also picked up.

| Option | Description |
|--------|-------------|
| `TARGET` | CMake target to instrument (required) |
| `LANGUAGE` | `C` or `CXX` — optional when auto-discovering, required when `SOURCES` is given. Inferred from the target's `LINKER_LANGUAGE` (if explicitly set) or its source file extensions otherwise |
| `SOURCES` | Source files to instrument. If omitted, all of the target's sources matching `LANGUAGE` are used |
| `HEADERS` | Header files to instrument (for functions *defined* in headers, e.g. `static inline` / C++ `inline`). Headers aren't translation units, so they're never auto-discovered — list them explicitly |
| `HEADER_BASE` | Include root the `HEADERS` are included relative to (default: current source dir). Used to mirror each header at the right sub-path so the instrumented copy shadows the original |
| `PER_FUNCTION` | Track loop iterations per enclosing function |
| `REPORT_AT_EXIT` | Auto-report counters via `atexit()` |
| `INJECT_REPORT <file>` | Insert `rucks_report()` before the last `return` in `<file>` |
| `NO_LOOPS` / `NO_FUNCS` | Skip loop or function instrumentation |
| `EXCLUDE <patterns...>` | Exclude paths containing these substrings |
| `EXCLUDE_FUNCS <globs...>` | Skip functions whose name matches these fnmatch globs (repeatable); entry counter and loops inside are left uninstrumented |
| `BUCKET <name>` | Opt in to the multi-project bucket flow with the given name (default: no bucket — use the single-runtime API) |

Pass `SOURCES` explicitly when you want to instrument only a subset of a target's files — in that case the module doesn't touch the rest of the target's sources.

### Instrumenting headers

Functions defined in headers (`static inline`, C++ `inline`/templates) only get counted if the header itself is instrumented. List those headers via `HEADERS`; the module mirrors each into a private include root, instruments it, and prepends that root to the target's include path so the instrumented copy shadows the original — within-build compilation then counts the header-defined work:

```cmake
add_executable(app src/main.c)
target_include_directories(app PRIVATE include)
rucks_instrument(TARGET app LANGUAGE C
    HEADERS include/mymath/util.h
    HEADER_BASE include)
```

For a **library that installs those headers**, install the instrumented copies (not the originals) so downstream consumers stay consistent and avoid an ODR mismatch on inline bodies. Use `rucks_install_headers()` in place of installing those headers yourself; it also ships `rucks_rt.h` alongside so the installed headers are self-contained:

```cmake
install(TARGETS mylib EXPORT mylibTargets ...)
rucks_install_headers(TARGET mylib DESTINATION include)   # instrumented copies + rucks_rt.h
```

Downstream consumers of the installed instrumented headers still need the rucks runtime linked (via the `EXPORT_SET` / `find_package` path) for the header bodies to compile and count. `HEADERS` is not yet composable with `PER_FUNCTION`.

The module runs at configure time, so a CMake reconfigure is needed when sources change. This is fine for instrumentation workflows where you typically instrument once, run, and collect data.

**Note:** Use either `REPORT_AT_EXIT` or `INJECT_REPORT`, not both — combining them produces duplicate output.

## Development

```bash
uv sync --extra test
uv run pytest -v
```

## License

Apache 2.0
