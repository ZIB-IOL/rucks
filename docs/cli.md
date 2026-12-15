---
title: CLI Reference
---

# CLI Reference

## Commands

### `rucks inst` (instrument)

Instrument source files with work counters.

```bash
rucks inst src/main.c src/utils.c    # specific files
rucks inst src/                       # entire directory (recursive)
rucks inst src/ --exclude test        # skip paths containing "test"
```

By default, instrumented files are written to `rucks_out/`. Originals are untouched.
Only loop iterations are counted by default; add `--funcs` for function entries.

**Options:**

| Flag | Description |
|------|-------------|
| `-o, --output DIR` | Output directory (default: `rucks_out/`) |
| `-i, --inplace` | Modify files in place instead of copying |
| `-p, --patch` | Output a unified diff to stdout |
| `-n, --dry-run` | Preview without writing |
| `-l, --lang LANG` | Force language (`c`, `cpp`, `rust`, `python`, `julia`, `fortran`) |
| `--exclude STR` | Exclude paths containing STR (repeatable) |
| `--funcs` | Also count function entries (off by default) |
| `--exclude-funcs GLOB` | Skip functions whose name matches GLOB (fnmatch glob, repeatable). Entry counter and loops inside are left uninstrumented |
| `--no-loops` | Skip loop instrumentation (function entries only) |
| `--no-defer` | Count every iteration straight into the counter instead of accumulating locally and flushing at function exit |
| `--per-function, --pf` | Track loop iterations per enclosing function (C/C++ only) |
| `--pf-prefix file\|none` | Prefix per-function names with the file stem (default: `file`) |
| `--pf-prefix-map SUBSTR=NAME` | Use NAME as the prefix for matching paths (repeatable) |
| `--bucket NAME` | Use a project-specific runtime (C/C++/Fortran); pair with `rucks init --bucket NAME` |
| `--no-include` | Skip adding the runtime include/import |
| `--h-as-cpp` | Parse `.h` files as C++ |
| `--no-funcs` | Disable function-entry counting (compatibility option; already the default) |

**Examples:**

```bash
rucks inst src/ -o build/instrumented/    # custom output dir
rucks inst src/ --inplace                 # modify originals
rucks inst src/ --patch > changes.patch   # generate patch file
rucks inst src/ --patch | git apply       # apply directly
rucks inst src/ -l cpp                    # force C++ parsing
rucks inst src/ --exclude vendor --exclude test
rucks inst src/ --per-function              # per-function loop attribution
rucks inst src/ --funcs                     # also count function entries
rucks inst src/ --funcs --exclude-funcs '*get*'  # skip accessors
rucks inst src/ --no-defer                  # exact counts at every instant
```

#### Excluding functions from entry counting

`--exclude-funcs GLOB` (repeatable) skips an entire function whose name
matches the glob — its entry counter and the loops inside it are both left
uninstrumented — so boilerplate (trivial accessors, constructors, `get*`/
`set*` pairs) or a helper you don't want in the count doesn't drown out the
functions that actually do work. This is the counter to `--funcs`: without
it, entry counting is all-or-nothing, and there's no way to drop a hot
helper's loops from the report.

#### Deferred counting and `--no-defer`

By default a loop's iterations accumulate in a local variable and are added
to the counter when the enclosing function returns. That keeps the counter
access out of the loop body, reducing counter access overhead. Pending
counts become visible when the function returns. This applies to C/C++,
Rust, and Julia where deferred counting is supported; some functions count
directly. See
[When counts become visible](api.md#when-counts-become-visible).

Use `--no-defer` when you read counters while the counted code is still
running, or when you want the older per-iteration behaviour.

It is **required** for code using `setjmp`/`longjmp`: a `longjmp` skips the
cleanup that flushes pending counts, so `rucks inst` refuses to instrument
such code unless you pass it.

```
Error: deferred loop counting is unsafe in code that uses setjmp/longjmp.
  ...
  Re-run with --no-defer to count directly into the counter instead.
```

#### Per-function mode

`--per-function` (or `--pf`) attributes loop iterations to the enclosing function. Instead of a single global loop counter, each function gets its own counter. This generates:

- Per-function counter statements in the instrumented code (e.g. `RUCKS_PFLOOP_INC(0);`)
- `rucks_pf_rt.h` and `rucks_pf_rt.c` in the output directory. Compile and link the generated `.c` file alongside `rucks_rt.c` and your instrumented sources.

Call `rucks_pf_report()` to print per-function loop counts:

Names use the source file stem as a prefix by default. The example below
uses `--pf-prefix none` for bare function names. Use
`--pf-prefix-map SUBSTR=NAME` to assign a prefix to matching paths.

```
RUCKS_PFLOOPS_tdefl_find_match=7202437
RUCKS_PFLOOPS_tdefl_compress_normal=1132383
RUCKS_PFLOOPS_tinfl_decompress=638017
RUCKS_PFLOOPS_mz_adler32=131261
RUCKS_PFLOOPS_tdefl_compress_lz_codes=83807
```

Counter indices are compile-time constants, avoiding per-increment name lookups. Threads register with the runtime when they first participate. Instrumentation still has a cost; see [Overhead](overhead.md). `-DRUCKS_SINGLE_THREAD` (plain global array, no TLS) and `-DRUCKS_NO_TLS_IE` apply here too.

Currently supports C and C++. Global counters (`rucks_report()`) continue to work alongside per-function counters.

Composes with `--bucket NAME`: the counter table is generated as `rucks_pf_rt_NAME.{h,c}` with bucket-suffixed symbols *and macros* (`RUCKS_PFLOOP_INC_NAME(idx)`), so several per-function instrumented projects can link into one binary and header/template code is attributed to the bucket of the file it lives in, not the including translation unit. Report with `rucks_pf_report_NAME()`; function entries count into the bucket's func counter, while loops are tallied in the per-function table (the bucket's plain loop counter stays 0 in this mode).

### `rucks check`

Dry-run: show what would be instrumented without writing anything.

```bash
rucks check src/
```

### `rucks clean`

Reverse the most recently saved instrumentation patch in `.rucks/patch`.
Run this from the same directory where you ran `rucks inst`. It accepts no
path arguments and requires the `patch` utility. It reverses source edits;
generated runtime files are left in place.

```bash
rucks clean
```

### `rucks init`

Generate runtime files for your project.

Options: `-l, --lang LANG` selects a language (default: all), `-f, --force`
overwrites existing files, `--atexit` enables automatic exit reporting for
the C runtime, and `--bucket NAME` generates a bucketed runtime. The output
directory defaults to the current directory.

```bash
rucks init myproject/                   # generate runtime files
rucks init myproject/ -l rust           # only Rust runtime
rucks init myproject/ --force           # overwrite existing files
rucks init build/rucks -l fortran --bucket mumps
```

Generates `rucks_rt.h` (extern declarations) and `rucks_rt.c` (definitions with thread registry). Compile and link `rucks_rt.c` with your project. Counters are TLS (zero contention), and `rucks_report()` sums across all threads automatically.

For cross-language projects (Python/Julia calling C), the runtime exposes a pointer API (`rucks_loop_counter_ptr()`) so other languages can increment the same counters directly. Set `RUCKS_LIB` to point the Python/Julia binding at your target library.

`--bucket NAME` supports C, C++, and Fortran. The Fortran form emits a
`rucks_rt_NAME_fortran.f90` module in addition to the bucket C backend and
shared core. Compile that module before the instrumented Fortran sources and
link all generated objects with `-lpthread`.

### `rucks langs`

List all supported languages with their loop types, function types, and counter statements.

```bash
rucks langs
```

### `rucks version`

Print version number.

## Environment variables

| Variable | Description |
|----------|-------------|
| `RUCKS_LIB` | Path to the shared library containing rucks runtime (used by Python/Julia bindings for cross-language counting) |
