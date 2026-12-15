---
title: CMake Integration
---

# CMake integration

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
| `FUNCS` | Also count function entries (off by default) |
| `NO_LOOPS` / `NO_FUNCS` | Skip loop or function instrumentation |
| `NO_DEFER` | Update loop counters on every iteration |
| `BUCKET_LINK_STYLE` | Match existing target link calls: `PRIVATE` (default), `PUBLIC`, `INTERFACE`, or `PLAIN` |
| `EXPORT_SET` | Install the generated runtime with this CMake export set |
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
