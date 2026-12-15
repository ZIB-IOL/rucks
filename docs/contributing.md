---
title: Contributing
---

# Contributing to rucks

## Development setup

```bash
git clone https://github.com/mmghannam/rucks.git
cd rucks
uv sync --extra test
uv run pytest tests/unit -q
uv run pytest tests/e2e -q
```

End-to-end tests use C/C++, Rust, Fortran, Julia, and CMake toolchains.
Tests for optional toolchains are skipped when the tool is unavailable.
Benchmark sources are optional; fetch them with `git submodule update --init`.

## Adding a language

Each language is a subclass of `Language` in `rucks/language.py`. The engine
in `rucks/engine.py` walks the syntax tree and delegates language-specific
insertion and import handling to that subclass.

1. Add the tree-sitter grammar dependency to `pyproject.toml` with
   `uv add tree-sitter-yourlang`.
2. Inspect the grammar's syntax tree for loops, function definitions, and
   their bodies. `rucks/languages/python.py` is a compact example;
   `rucks/languages/c.py` covers braceless loops and more complex cases.
3. Create `rucks/languages/yourlang.py`. Define `name`, `extensions`,
   `loop_types`, `func_types`, `loop_counter`, and `func_counter`. Implement
   `_load_ts_language()` and `insert_in_body(node, stmt)`. An insertion is
   an `(offset, text)` pair, or `None` when the node cannot be instrumented.
4. Override `add_runtime_import()` to insert the runtime import or include.
   Override `find_loop_edits()`, `should_skip()`, or `extra_collectors()`
   where the language needs wrapping, exclusions, or comprehension handling.
   See the method docstrings in `Language` for the expected return values.
5. Register an instance with `register(YourLanguage())` and import its module
   from `rucks/languages/__init__.py`.
6. Add the runtime under `rucks/runtimes/standalone/` and an entry in
   `DEFAULT_RUNTIMES` in `rucks/runtimes.py`. Update language-specific CLI
   generation or cleaning in `rucks/cli.py` where necessary.
7. Add unit tests under `tests/unit/` for the generated source and edge cases.
   Add end-to-end tests under `tests/e2e/` that run the instrumented program,
   check its original result, and verify exact counter values. Shared helpers
   live in `tests/conftest.py`.
8. Update the CLI documentation, supported-language lists, and CI toolchains
   in `.github/workflows/ci.yml`. Verify that `uv run rucks langs` lists the
   new language.

Runtime changes should cover normal returns, early returns, exceptions where
applicable, and thread lifetime. Counter correctness and instrumentation
overhead are separate checks; benchmark any performance claims on real code.

## Publishing

The `Publish to PyPI` workflow runs the Linux CI matrix, builds the wheel and source
archive, checks metadata, and publishes with PyPI trusted publishing. It runs
when a GitHub release is published, or manually with an existing version tag
in the `tag` input. The tag must
match `rucks.__version__`, for example `v0.10.0`.
Regular CI also tests macOS; publishing does not wait for macOS runners.

Configure the PyPI publisher for owner `ZIB-IOL`, repository `rucks`, workflow
`publish.yml`, and environment `pypi`. For the first release, register a pending
publisher for project `rucks` in your PyPI account. No API token is stored in
the repository.
