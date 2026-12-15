# Clarabel (Rust) benchmark — deferred vs direct loop counting

Measures the cost of loop counting on a real Rust solver: **Clarabel**, a
pure-Rust conic interior-point solver (a submodule pinned at v0.11.1, the
default non-SDP build — single-threaded, no external BLAS).

## What it measures

The driver generates a deterministic box-constrained LP with random sparse
coupling rows (fixed-seed xorshift, so the problem is bit-identical every
run) and solves it with Clarabel's default IPM: ~30-40 interior-point
iterations, a few seconds, a few hundred million loop iterations.

Three release builds of the same driver are compared (identical LTO release
profile, same source):

| variant   | instrumentation                                        |
|-----------|--------------------------------------------------------|
| `base`    | uninstrumented                                         |
| `direct`  | `rucks --no-defer`: `loop_inc()` into the thread counter every iteration |
| `deferred`| `rucks` default: function-local `RucksAcc` accumulator, flushed once on function return |

Deferred counting is the optimization that keeps the per-iteration count in
a register (and lets the compiler fold whole loops), flushing it to the
thread counter on every exit path — normal return, early return, and panic.
Direct counting touches thread-local storage every iteration.

## Run

```bash
git submodule update --init benchmarks/clarabel   # fetch the Clarabel submodule
make -C benchmarks/clarabel run                    # build all 3 variants + compare
```

`make run` builds the three variants (LTO release builds, a few minutes the
first time) then runs `bench.py`, which interleaves solves of each variant
and prints the median solve time, the slowdown over baseline, and — the
exactness check — that direct and deferred report identical loop counts.

`ROUNDS`, `CLARABEL_N` (problem size, default 3000) and `RUCKS` (defaults to
this repo's own `.venv/bin/rucks`) can be overridden:

```bash
ROUNDS=7 CLARABEL_N=5000 make -C benchmarks/clarabel run
```

On a recent Apple-silicon machine this reproduces the headline result:
direct counting makes Clarabel ~2.5x slower, deferred counting brings it
back to ~baseline while reporting the exact same loop count.
