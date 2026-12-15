---
title: Buckets
---

# Buckets — separate counters per project

When two instrumented projects link into the same binary (e.g. SCIP depends on SoPlex), buckets keep their counters apart and let one project read another's counts at runtime.

```bash
rucks init --bucket soplex src/soplex/   # generates rucks_rt_soplex.{h,c} + rucks_core.{h,c}
rucks inst --bucket soplex src/soplex/   # instruments + #includes the bucketed header
rucks init --bucket scip   src/scip/
rucks inst --bucket scip   src/scip/
```

Link `rucks_rt_soplex.c`, `rucks_rt_scip.c`, and one copy of `rucks_core.c` together, and call `rucks_core_report()` — the core's process-wide entry points carry a `rucks_core_` prefix so a binary can link both the bucket registry and the unbucketed runtime (whose `rucks_report()` / `rucks_reset()` they would otherwise collide with). The report breaks out per bucket and adds grand totals. For example, with `--funcs` enabled for SCIP:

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
