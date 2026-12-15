---
title: Runtime API
---

# Runtime API

The rucks runtime provides counter functions that get inserted automatically by `rucks inst`. You can also call them manually to query, reset, or report counters.

## Counting across threads

On macOS, the C/C++ runtimes (including bucket and per-function modes) lose a worker thread's counts when that thread exits. Report while all workers are still alive and paused after finishing their work; reporting after joining them omits their counts. On glibc systems, exited threads' counts are retained. For comparable results, use the same source, instrumentation options, inputs, and execution configuration; parallel scheduling can change the work performed.

## Runtime

The runtime uses extern TLS counters with a lightweight thread registry. Each thread gets its own counters (zero contention), and `rucks_report()` sums across all threads automatically. Compile and link `rucks_rt.c` with your project.

For cross-language projects, the runtime exposes a pointer API so Python/Julia can increment the same TLS counters directly — no function-call overhead per increment.

## C / C++

Include `rucks_rt.h`:

```c
#include "rucks_rt.h"

// Macros (inserted automatically by rucks):
RUCKS_ACC_DECL;                     // declare the function's loop accumulator
RUCKS_LOOP_ACC;                     // count an iteration into it (the default)
RUCKS_LOOP_INC;                     // increment loop counter directly
RUCKS_FUNC_INC;                     // increment function counter + register thread
RUCKS_ENSURE;                       // register thread only (entry, --no-funcs)
RUCKS_LOOP_INC_CHK;                 // self-registering variant
                                    // (macro-body loops, lambdas)

// Query:
long long rucks_loop_count(void);   // total loops (all threads)
long long rucks_func_count(void);   // total funcs (all threads)
long long rucks_total_count(void);  // loops + funcs
int rucks_thread_count(void);       // number of registered threads

// Per-thread views (calling thread only, no registry lock):
long long rucks_loop_count_thread(void);   // this thread's loops
long long rucks_func_count_thread(void);   // this thread's funcs
long long rucks_total_count_thread(void);  // this thread's loops + funcs

// Pointer API (for cross-language FFI):
long long *rucks_loop_counter_ptr(void);  // pointer to this thread's loop counter
long long *rucks_func_counter_ptr(void);  // pointer to this thread's func counter

// Control:
void rucks_reset(void);             // zero all counters (all threads)
void rucks_report(void);            // print counters to stderr
```

Compile and link `rucks_rt.c` with your project (`cc -c rucks_rt.c -lpthread`).

## Python

```python
from rucks_rt import loop_inc, func_inc
import rucks_rt

# Counters (inserted automatically):
loop_inc()                  # returns new count
func_inc()                  # returns new count

# Query:
rucks_rt.loop_count()       # total loops
rucks_rt.func_count()       # total funcs
rucks_rt.total_count()      # loops + funcs

# Control:
rucks_rt.reset()            # zero all counters
rucks_rt.report()           # print to stderr
```

For cross-language counting (sharing counters with C code in the same process), set `RUCKS_LIB` to the target library containing the compiled `rucks_rt.c`. The Python binding will use ctypes to increment the C runtime's TLS counters directly.

## Rust

```rust
mod rucks_rt;

// Counters (inserted automatically):
rucks_rt::loop_inc();
rucks_rt::func_inc();

// Query:
rucks_rt::loop_count();     // summed over all threads
rucks_rt::func_count();
rucks_rt::total_count();
rucks_rt::thread_count();   // threads that counted anything

// Per-thread views (calling thread only, lock-free):
rucks_rt::loop_count_thread();     // this thread's loops
rucks_rt::func_count_thread();     // this thread's funcs
rucks_rt::total_count_thread();    // this thread's loops + funcs

// Control:
rucks_rt::reset();
rucks_rt::report();         // print to stderr
```

The Rust runtime shards counters per thread and sums them on report, the
same design as the C runtime — no shared counter, so instrumented rayon or
`std::thread` code doesn't serialize on one cache line. Reports are exact
whether the worker threads have exited or are still parked in a pool, and
`report()` prints `RUCKS_THREADS=` when more than one thread counted.

Loop counting is deferred into a function-scoped accumulator, the same
optimization C/C++ and Julia use. A deferring function declares a
`rucks_rt::RucksAcc` guard on entry; its loops increment a plain local
(`_rucks_acc.add()` — kept in a register, no TLS on the hot path) and the
count is flushed into the thread counter when the guard drops, on every
exit path: normal returns, early returns, and unwinding. Functions that
observe the counters (`report()`, `loop_count()`, `reset()`, …) count
directly instead, so a query never reads its own frame's pending count as
zero. Loops inside closures and `async` blocks also count directly — they
may outlive the frame or run on another thread, where the enclosing
function's guard is long gone.

## Fortran

```fortran
use rucks_rt

! Counters (inserted automatically):
call rucks_loop_inc()
call rucks_func_inc()

! Query:
integer(8) :: n
n = rucks_loop_count()
n = rucks_func_count()
n = rucks_total_count()

! Control:
call rucks_reset()
call rucks_report()
```

Compile the runtime module first: `gfortran -c rucks_rt.f90`, then link with your code.
Both free-form (`.f90`, `.f95`, `.f03`, `.f08`) and fixed-form (`.f`, `.for`,
`.ftn`, including uppercase suffixes) sources are discovered automatically.
Fixed-form counter and `USE` statements are emitted in column 7 or later.

For a named bucket, generate both the Fortran bridge and its C registry
backend:

```bash
rucks init -l fortran --bucket mumps build/rucks
```

This emits `rucks_rt_mumps_fortran.f90`, `rucks_rt_mumps.{h,c}`, and
`rucks_core.{h,c}`. Instrumented units use `rucks_rt_mumps` and call
`rucks_loop_inc_mumps()` / `rucks_func_inc_mumps()`. Compile the C files with
a C compiler, compile the Fortran module before the instrumented sources, and
link all objects together. The module also exposes `rucks_loops_mumps()`,
`rucks_funcs_mumps()`, `rucks_total_mumps()`, `rucks_reset_mumps()`, and
`rucks_report_mumps()`; the last one reports every registered bucket plus the
combined totals.

## Julia

```julia
using RucksRT: loop_inc, func_inc

# Counters:
loop_inc()
func_inc()

# Query and control:
RucksRT.loop_count()
RucksRT.func_count()
RucksRT.total_count()
RucksRT.reset()
RucksRT.report()
```

## Per-function mode (C/C++)

When instrumented with `--per-function`, `rucks_pf_rt.h` and `rucks_pf_rt.c` are generated. Compile and link `rucks_pf_rt.c` alongside `rucks_rt.c`. Include the generated header alongside `rucks_rt.h`:

```c
#include "rucks_rt.h"
#include "rucks_pf_rt.h"

// Macro (inserted automatically by rucks --per-function):
RUCKS_PFLOOP_INC(idx);              // increment per-function loop counter

// Query and control (summed over all threads):
void rucks_pf_report(void);         // print per-function loop counts to stderr
void rucks_pf_reset(void);          // zero all per-function counters
unsigned long long rucks_pf_loop_count(void);

// The calling thread on its own:
void rucks_pf_report_thread(const char *label);
unsigned long long rucks_pf_loop_count_thread(void);
unsigned long long *rucks_pf_counters_ptr(void);
int rucks_pf_num_funcs(void);
const char *rucks_pf_name(int idx);
```

The generated runtime defines counter arrays sized to the instrumented functions, with declarations in the header. Counter indices are compile-time constants, avoiding per-increment name lookups.

Global counters (`rucks_report()`, `rucks_loop_count()`, etc.) continue to work alongside per-function counters.

### Per-function report format

Names include the source file stem by default. The following example uses
`--pf-prefix none` for bare names; `--pf-prefix-map SUBSTR=NAME` assigns a
prefix to matching source paths.

```
RUCKS_PFLOOPS_tdefl_find_match=7202437
RUCKS_PFLOOPS_tdefl_compress_normal=1132383
RUCKS_PFLOOPS_tinfl_decompress=638017
RUCKS_PFLOOPS_mz_adler32=131261
RUCKS_PFLOOPS_tdefl_compress_lz_codes=83807
```

Only functions with non-zero loop counts are printed. Functions that contain no loops (or whose loops were never executed) are omitted.

### Per-thread reporting

The counters are per-thread already — `rucks_pf_report()` sums over every thread before printing. When threads are *supposed* to be doing the same work, that sum hides the thing you want to see: which thread did something different. `rucks_pf_report_thread(label)` prints only the calling thread's counts, tagging each name with `label` so several threads can report into one stream:

```c
static void *worker(void *arg) {
    run_shard(arg);
    rucks_pf_report_thread(shard_name(arg));   // NULL -> thread index
    return NULL;
}
```

```
RUCKS_PFLOOPS_shard-a::parse_row=41822
RUCKS_LOOPS::shard-a=41822
RUCKS_PFLOOPS_shard-b::parse_row=41822
RUCKS_LOOPS::shard-b=41822
```

Lines keep the `RUCKS_PFLOOPS_<name>=<count>` shape, so existing parsers read them with the label as part of the name. Each line is one `fprintf`, so concurrent reporters interleave whole lines and never split one.

The `::` on the total line is what keeps a label out of the bucket namespace: bucket totals are `RUCKS_LOOPS_<bucket>`, so a thread labelled `soplex` printing `RUCKS_LOOPS_soplex` would be indistinguishable from one. `::` never appears in a bucket name.

Keep labels free of `=` and newlines — they go into the line verbatim, and either one makes it unparseable.

A `NULL` label names the thread by its registration slot (`0`, `1`, …). The registry holds 256 threads; past that a thread gets no slot and falls back to its pthread id (`t4302837760`). Either way the label is unique among live threads — which is the property that matters, since a shared label would silently merge the threads you called this to tell apart.

To sample a thread mid-run instead of reporting at the end, take its counter array once and read it live:

```c
unsigned long long *c = rucks_pf_counters_ptr();      /* this thread's array */
for (int i = 0; i < rucks_pf_num_funcs(); i++)
    printf("%s=%llu\n", rucks_pf_name(i), c[i]);
```

Two lifetime caveats, and they are different things:

- **The pointer dies with its thread.** It points into that thread's TLS block. Passing it to a monitor thread is the natural way to watch a worker mid-run, but the monitor has to stop reading before the worker exits — after that it is reading freed storage, on every platform. `rucks_pf_report()` has no such hazard: it walks the registry, which the thread-exit destructor unpublishes under the lock.
- **On Darwin the counts themselves are gone once a thread exits**, inherited from the aggregate report — TLS is torn down before the pthread key destructor runs, so there is nothing left to accumulate. Report while the thread is still alive.

With `--bucket <name>`, every one of these carries the bucket suffix: `rucks_pf_report_thread_<name>()`, `rucks_pf_counters_ptr_<name>()`, and so on. The lines then carry both — `RUCKS_PFLOOPS_<label>::<bucket>::<func>` and `RUCKS_LOOPS_<bucket>::<label>`.

## When counts become visible

By default rucks does not write to the loop counter on every iteration. Each
instrumented function keeps a local accumulator and adds it to the counter
once, when the function returns. This applies to C/C++, Rust, and Julia where
deferred counting is supported. It reduces runtime counter accesses and can
let the compiler keep the accumulator in a register or fold increments.
The resulting overhead depends on the program and compiler; see [Overhead](overhead.md).

The consequence is that **a loop's count becomes visible when its function
returns, not while it is still running.**

For the usual pattern — count some work, print at the end — this is invisible:

```c
int main(void) {
    solve();            /* every frame inside has returned by now */
    rucks_report();     /* sees everything */
}
```

It matters only if you read the counters *while* the code you are counting is
still on the stack:

```c
void outer(void) {
    for (int i = 0; i < n; i++) work();   /* still pending here */
    audit();                              /* reads a total that omits it */
}
```

rucks handles the direct case for you: a function whose body calls
`rucks_report()`, `rucks_loop_count()`, `rucks_loops()` or any other query is
excluded from deferring and counts straight into the counter, as are `main`
and other entry points. So `audit()` above reports its *own* loops correctly
— what it cannot see is `outer`'s pending count, because `outer` names no
query call and there is no way to find that by looking at one function at a
time.

If you need counts that are exact at every instant, instrument with
`--no-defer`. Deferred accumulators flush on supported function-exit paths,
including C++ exception unwinding and Rust guard drops. Report after the
counted work has returned, and observe the thread-lifetime requirements above;
abrupt termination can bypass pending updates and reporting.

`--no-defer` is also **required** for code that uses `setjmp`/`longjmp`. A
`longjmp` discards the frames it jumps over without running the destructors
and cleanup handlers that flush pending counts, so those counts would be
lost. `rucks inst` detects `setjmp`/`longjmp` in the sources and refuses to
run rather than under-report; pass `--no-defer` to proceed.

### Threads

A worker thread has no registering entry statement in the default mode: its
loops accumulate in a local and the thread joins the registry when its first
accumulator flushes. Counts from threads that have finished are summed
correctly — on glibc, including threads that have already exited. (On macOS
they are not, but that is a platform limitation of `__thread` teardown order
that applies to direct counting too, not something deferral introduces.)

What deferral does change is the multithreaded *reporting* case. A report taken
while other threads are still running cannot see their pending counts, and a
thread deep in a long-lived frame can be holding a large one. Measured on SCIP
with 8 concurrent solvers, reporting from the statistics block while solvers
were still winding down: 2 runs in 9 came back **20-31% low**, with the solve
itself (nodes, status) perfectly correct — so nothing looks wrong.

The cause is asynchronous termination. SCIP's default *opportunistic* parallel
mode has the first solver to finish stop the others where they stand, so losing
solvers are abandoned mid-frame and never flush. Its **deterministic** mode
synchronises and terminates them in order, and the problem disappears — 14 runs,
all within 0.10%, matching direct counting:

```
scip -c "set parallel mode 1" -c "read prob.mps" -c "concurrentopt" ...
```

Note the space-separated parameter path. `set parallel/mode 1` with a slash
silently does nothing in SCIP's shell — it navigates a menu, leaves the
parameter at its default, and exits 0.

So for a counted concurrent run: use deterministic mode, or instrument with
`--no-defer`. Deterministic mode is what reproducible benchmarking wants
anyway, so the safe configuration and the correct one coincide.

### `rucks_thread_count()`

Because a thread registers at its first flush, a thread that ran no counted
loops never registers and is not included. `rucks_thread_count()` therefore
reports threads that did loop work, not every thread that existed. Instrument
with `--no-defer` if you need the older behaviour.

## Single-threaded builds

`-DRUCKS_SINGLE_THREAD` makes the counters plain globals, drops the thread
registry, and compiles the registration check out. It is only valid for
single-threaded programs — concurrent increments are an unsynchronised data
race and nothing warns you.

What it is worth depends on the platform and on the code, and the two interact
in a way that is easy to get backwards:

| | SoPlex | SCIP |
|---|---|---|
| thread-local (default) | +1.98% | +2.68% |
| `-DRUCKS_SINGLE_THREAD` | +1.79% | **+1.31%** |

(Instruction overhead, Linux/aarch64, gcc 14.2.) On ELF a thread-local access
is already a direct register-relative load, so the storage class itself buys
almost nothing — the saving is the registration check inside each flush, which
fires once per call that ran loops. Code that runs many iterations per call
(SoPlex) barely notices; code that makes many short calls (SCIP) halves its
overhead. On Mach-O, which has no local-exec model, the trade-off is different
again because reaching a thread-local costs a `tlv` thunk call.

## Eager thread registration

By default a thread joins the registry the first time one of its accumulators
flushes, which costs a check at every flush. `-DRUCKS_EAGER_REGISTER` registers
the main thread from a constructor and every other thread from an interposed
`pthread_create`, so that check compiles out:

| SCIP | instruction overhead |
|---|---|
| default (lazy check) | +2.68% |
| `-DRUCKS_EAGER_REGISTER` | **+1.42%** |
| `-DRUCKS_SINGLE_THREAD` | +1.31% |

It recovers most of what single-thread mode offers while remaining thread-safe;
the small remainder is the registry itself, which only `SINGLE_THREAD` drops.

**Enable it only when every thread in the process comes from a dynamically
resolved `pthread_create`.** That holds for TinyCThread, libgomp and TBB — all
of them import `pthread_create` from libc, so the wrapper intercepts even
threads created inside `libtbb.so`. It does **not** hold for a statically
linked libc (nothing for `RTLD_NEXT` to chain to), a library built with
`-Bsymbolic`, or a thread spawned with a raw `clone()`. A thread that slips
through is never published and its counts are **lost**, not merely deferred,
and nothing reports that — which is why this is opt-in and the lazy check,
always correct, is the default.

ELF only; it fails to compile on macOS, where Mach-O's two-level namespace
means a plain definition is never reached. `rucks_report()` prints
`RUCKS_EAGER=1` alongside the thread count when the mode is active, so a wrong
assumption shows up as an implausible thread count rather than as nothing.

## Report format

`rucks_report()` writes to stderr in a machine-parseable format:

### Single-threaded

```
RUCKS_LOOPS=4191
RUCKS_FUNCS=43552
RUCKS_TOTAL=47743
```

### Multi-threaded

When multiple threads are detected, `rucks_report()` shows the thread count:

```
RUCKS_THREADS=4
RUCKS_LOOPS=200000
RUCKS_FUNCS=4
RUCKS_TOTAL=200004
```

## Typical usage patterns

### Compare two algorithms

```c
rucks_reset();
algorithm_a(data);
long long work_a = rucks_total_count();

rucks_reset();
algorithm_b(data);
long long work_b = rucks_total_count();

printf("A: %lld work, B: %lld work\n", work_a, work_b);
```

```python
import rucks_rt

rucks_rt.reset()
algorithm_a(data)
work_a = rucks_rt.total_count()

rucks_rt.reset()
algorithm_b(data)
work_b = rucks_rt.total_count()

print(f"A: {work_a} work, B: {work_b} work")
```

### Cross-language counting

With the shared library, Python and C code in the same process share counters:

```python
import ctypes
import rucks_rt

mylib = ctypes.CDLL("./libmylib.so")  # C library instrumented with rucks

rucks_rt.reset()
mylib.compute(42)                       # C work counted
result = my_python_function()           # Python work counted
rucks_rt.report()                       # combined total
```

### Benchmarking across sizes

```python
import rucks_rt

for n in [10, 100, 1000, 10000]:
    rucks_rt.reset()
    solve(generate_instance(n))
    print(f"n={n}: {rucks_rt.total_count()} work")
```

## What gets instrumented

| Construct | C/C++ | Rust | Python | Julia | Fortran |
|-----------|-------|------|--------|-------|---------|
| for loops | `RUCKS_LOOP_INC;` | `rucks_rt::loop_inc();` | `loop_inc()` | `loop_inc()` | — |
| while loops | `RUCKS_LOOP_INC;` | `rucks_rt::loop_inc();` | `loop_inc()` | `loop_inc()` | — |
| do loops | `RUCKS_LOOP_INC;` | — | — | — | `call rucks_loop_inc()` |
| do while | — | — | — | — | `call rucks_loop_inc()` |
| loop (Rust) | — | `rucks_rt::loop_inc();` | — | — | — |
| range-for (C++) | `RUCKS_LOOP_INC;` | — | — | — | — |
| while let (Rust) | — | `rucks_rt::loop_inc();` | — | — | — |
| comprehensions | — | — | `(loop_inc(), expr)[-1]` | `(loop_inc(); expr)` | — |
| braceless loops (C) | wrapped in braces | — | — | — | — |
| loops in `#define` bodies (C/C++) | `RUCKS_LOOP_INC;` | — | — | — | — |
| function entry | `RUCKS_FUNC_INC;` | `rucks_rt::func_inc();` | `func_inc()` | `func_inc()` | `call rucks_func_inc()` |
| subroutine entry | — | — | — | — | `call rucks_func_inc()` |

Loops in macro bodies are re-parsed from the `#define` text and the
counter is inserted without breaking line continuations. In
`--per-function` mode they are attributed to the macro name (the loop
runs wherever the macro is expanded). Two macro-specific exclusions
apply:

- Trivial loops — `do { ... } while(0)` statement-grouping and
  `while(0)` / `while(FALSE)` dead code — are not counted.
- Braceless loop bodies inside macros are left alone (the body may be a
  macro parameter or completed at the expansion site, e.g.
  `#define debugMessage while( FALSE ) printf`).

### Skipped

- Function definitions inside `#define` macros (C/C++)
- Empty files and comments-only files
