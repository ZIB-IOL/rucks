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
out of the loop body, which is what makes loop counting nearly free — but it
means **a count is only visible once its function has returned**. See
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
- A `rucks_pf_rt.h` header in the output directory with static arrays for counters and function names

Call `rucks_pf_report()` to print per-function loop counts:

```
RUCKS_PFLOOPS_tdefl_find_match=7202437
RUCKS_PFLOOPS_tdefl_compress_normal=1132383
RUCKS_PFLOOPS_tinfl_decompress=638017
RUCKS_PFLOOPS_mz_adler32=131261
RUCKS_PFLOOPS_tdefl_compress_lz_codes=83807
```

This mode avoids hash maps and runtime registration — counter indices are compile-time constants, so the compiler resolves each `RUCKS_PFLOOP_INC(idx)` to a direct increment of a static address. Per-thread registration happens once at function entry, so the in-loop counter is check-free and can be kept in a register by the compiler. `-DRUCKS_SINGLE_THREAD` (plain global array, no TLS) and `-DRUCKS_NO_TLS_IE` apply here too.

Currently supports C and C++. Global counters (`rucks_report()`) continue to work alongside per-function counters.

Composes with `--bucket NAME`: the counter table is generated as `rucks_pf_rt_NAME.{h,c}` with bucket-suffixed symbols *and macros* (`RUCKS_PFLOOP_INC_NAME(idx)`), so several per-function instrumented projects can link into one binary and header/template code is attributed to the bucket of the file it lives in, not the including translation unit. Report with `rucks_pf_report_NAME()`; function entries count into the bucket's func counter, while loops are tallied in the per-function table (the bucket's plain loop counter stays 0 in this mode).

### `rucks check`

Dry-run: show what would be instrumented without writing anything.

```bash
rucks check src/
```

### `rucks clean`

Remove rucks instrumentation from files (operates in place).

```bash
rucks clean rucks_out/
```

### `rucks init`

Generate runtime files for your project.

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
