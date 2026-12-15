# rucks

Multi-language work counter using [tree-sitter](https://tree-sitter.github.io/tree-sitter/).

rucks counts loop iterations and optional function entries to compare algorithmic work and detect non-determinism across runs.

Supports **C**, **C++**, **Rust**, **Python**, **Julia**, and **Fortran**.

## Install

```bash
uv tool install rucks     # or: pip install rucks
```

## Quick start

For a C program in `main.c`, add a call to `rucks_report()` after the work you want to measure, then:

```bash
rucks init . -l c
rucks inst main.c -o instrumented
cc -O2 -I. instrumented/main.c rucks_rt.c -pthread -o demo
./demo
```

Original sources are unchanged; counts are printed to stderr. Add `--funcs` for function entries or `--per-function` for C/C++ loop attribution.

## Documentation

- [Quick Start](docs/quickstart.md) · [CLI Reference](docs/cli.md) · [Runtime API](docs/api.md)
- [CMake](docs/cmake.md) · [Buckets](docs/buckets.md) · [Overhead](docs/overhead.md)
- [Benchmarks](benchmarks/README.md) · [Contributing](docs/contributing.md)

See the Runtime API for deferred counting and thread-lifetime limitations, including reporting worker counts on macOS.

## License

Apache 2.0
