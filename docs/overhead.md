---
title: Overhead
---

# Instrumentation overhead

Instrumentation adds work to the program. Its cost depends on the workload, compiler optimizations, runtime mode, and platform. Measure elapsed time alongside counts when assessing the effect on your application.

## Deferred loop counting

C/C++, Rust, and Julia use local loop accumulators where supported, flushing them to the runtime when a function returns. This reduces accesses to thread-local or global counters inside loops. The compiler may keep an accumulator in a register, batch increments, or fold them into a closed-form calculation. Simple kernels can therefore show negligible measured overhead; that does not establish a general overhead bound.

Use `--no-defer` for direct updates when querying counts during execution. It is also required for C/C++ code using `setjmp`/`longjmp`. See [When counts become visible](api.md#when-counts-become-visible) for exceptions and reporting behavior.

Function-entry counting is optional (`--funcs`). It can be costly for frequently called, otherwise inexpensive helpers. Use `--exclude-funcs` to exclude selected functions and their loops.

## Runtime choices

The default C/C++ runtime keeps counters per thread and registers participating threads. Per-function mode uses compile-time indices into counter arrays, avoiding a name lookup on each increment. Neither mode guarantees zero overhead.

- `-DRUCKS_SINGLE_THREAD` uses plain globals without thread registration. Use it only for single-threaded programs.
- `-DRUCKS_NO_TLS_IE` disables the initial-exec TLS model, for shared-library loading configurations that require it.

Rust also keeps counters per thread, using atomic loads and stores so aggregate reports can safely read live workers' counters. Deferred counting reduces accesses to these counters.

## Measure on your platform

The [platform probe](../benchmarks/README.md#platform-probe) compares TLS code generation, counter costs, and thread-exit behavior on the current machine.

The [Clarabel benchmark](../benchmarks/clarabel/README.md) compares direct and deferred Rust counting. The [benchmark suite](../benchmarks/README.md) provides additional workloads. Treat measured overhead as specific to the workload and build configuration.
