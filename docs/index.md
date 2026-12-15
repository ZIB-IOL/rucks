---
title: Home
---

# rucks

Multi-language work counter using [tree-sitter](https://tree-sitter.github.io/tree-sitter/).

rucks instruments source files by inserting counters into **loop bodies** and **function entries**, measuring executed source-level work instead of wall-clock time. Comparing counters across repeated runs with the same input and configuration can help detect **non-determinism** in algorithms.

Supports **C**, **C++**, **Rust**, **Python**, **Julia**, and **Fortran**.

On macOS, the C/C++ runtimes (including bucket and per-function modes) lose a worker thread's counts when that thread exits. Report while all workers are still alive and paused after finishing their work; reporting after joining them omits their counts. On glibc systems, exited threads' counts are retained. For comparable results, use the same source, instrumentation options, inputs, and execution configuration; parallel scheduling can change the work performed.

## Install

```bash
uv tool install rucks     # or: pip install rucks
```

## Pages

- [Quick Start](quickstart) — instrument your first project in 4 steps
- [CLI Reference](cli) — all commands and options
- [Runtime API](api) — counter functions for each language
- [Benchmarks](benchmarks) — real-world results on miniz, stb_image, SoPlex, flate2, and difflib
- [Adding a New Language](contributing) — step-by-step guide

## Example

```
              loops        funcs        total
recursive         0      2692537      2692537
memoized          0           59           59
iterative        30            1           31
```

Three implementations of `fib(30)` — same result, but rucks reveals the algorithmic cost: naive recursion does **2.7 million** function calls, memoized does **59**, iterative does **31 total work**.

See the full [knapsack benchmark](https://mmghannam.github.io/rucks-knapsack/) comparing DP, HiGHS, microlp, and Open-WBO across C, Python, Rust, and Julia.
