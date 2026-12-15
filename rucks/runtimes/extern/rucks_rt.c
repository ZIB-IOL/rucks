/* rucks runtime — thread-safe counter definitions with thread registry.
   Compile and link this file with your project. */
#include "rucks_rt.h"
#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <errno.h>
#ifndef RUCKS_SINGLE_THREAD
#include <pthread.h>
#endif

/* TLS counter block — one per thread, zero contention. Single object so
   one address materialization serves flag and both counters (see the
   comment on rucks_counters in rucks_rt.h).
   (A plain global under -DRUCKS_SINGLE_THREAD.) */
RUCKS_TLS rucks_counters _rucks_tls = {0, 0, 0, 0};

#ifdef RUCKS_SINGLE_THREAD

/* ── single-thread build: no registry, direct reads ──────────────── */

void _rucks_register(void) { _rucks_tls.registered = 1; }

unsigned long long rucks_loop_count(void)  { return _rucks_tls.loops; }
unsigned long long rucks_func_count(void)  { return _rucks_tls.funcs; }
unsigned long long rucks_sub_count(void)   { return _rucks_tls.sub; }

int rucks_thread_count(void) { return 1; }

void rucks_reset(void) {
    _rucks_tls.loops = 0;
    _rucks_tls.funcs = 0;
    _rucks_tls.sub = 0;
}

unsigned long long *rucks_loop_counter_ptr(void) { return &_rucks_tls.loops; }
unsigned long long *rucks_func_counter_ptr(void) { return &_rucks_tls.funcs; }

#else  /* !RUCKS_SINGLE_THREAD */

/* ── thread registry ─────────────────────────────────────────────── */
#define RUCKS_MAX_THREADS 256

/* Accumulated counts from exited threads. */
static unsigned long long _rucks_acc_loops = 0;
static unsigned long long _rucks_acc_funcs = 0;
static unsigned long long _rucks_acc_subs = 0;

/* Pointers to live threads' TLS blocks (NULL after thread exit). */
static rucks_counters *_rucks_live[RUCKS_MAX_THREADS];
static int _rucks_num_threads = 0;
static pthread_mutex_t _rucks_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_key_t _rucks_tls_key;
static pthread_once_t _rucks_key_once = PTHREAD_ONCE_INIT;

/* Called when a thread exits — unpublish its block, flushing the counts
   into the accumulator first where that is safe.

   The registry slot travels through the pthread specific value rather
   than a TLS variable: on Darwin, __thread storage is already torn down
   when key destructors run, so anything read from TLS here (including
   the thread's own slot index) is garbage. For the same reason the flush
   is skipped there — the counter block itself is gone, so a thread's
   counts are lost when it exits on macOS (report while threads are
   alive, or run on glibc, which runs destructors before TLS teardown).
   Clearing the slot is the part that matters on every platform: it stops
   rucks_report() from summing through a dangling block. */
static void _rucks_destructor(void *arg) {
    int idx = (int)(intptr_t)arg - 1;
    if (idx < 0 || idx >= RUCKS_MAX_THREADS)
        return;
    pthread_mutex_lock(&_rucks_lock);
    if (_rucks_live[idx]) {
#ifndef __APPLE__
        _rucks_acc_loops += _rucks_live[idx]->loops;
        _rucks_acc_funcs += _rucks_live[idx]->funcs;
        _rucks_acc_subs += _rucks_live[idx]->sub;
#endif
        _rucks_live[idx] = NULL;
    }
    pthread_mutex_unlock(&_rucks_lock);
}

static void _rucks_init_key(void) {
    pthread_key_create(&_rucks_tls_key, _rucks_destructor);
}

/* Slow path — called once per thread on first counter hit. */
void _rucks_register(void) {
    int idx = -1;
    pthread_once(&_rucks_key_once, _rucks_init_key);
    pthread_mutex_lock(&_rucks_lock);
    if (_rucks_num_threads < RUCKS_MAX_THREADS) {
        idx = _rucks_num_threads++;
        _rucks_live[idx] = &_rucks_tls;
    }
    _rucks_tls.registered = 1;
    pthread_mutex_unlock(&_rucks_lock);
    /* Slot index + 1, so the destructor can tell it apart from NULL. */
    if (idx >= 0)
        pthread_setspecific(_rucks_tls_key, (void *)(intptr_t)(idx + 1));
}

/* ── query / report ──────────────────────────────────────────────── */

unsigned long long rucks_loop_count(void) {
    unsigned long long total;
    pthread_mutex_lock(&_rucks_lock);
    total = _rucks_acc_loops;
    for (int t = 0; t < _rucks_num_threads; t++)
        if (_rucks_live[t])
            total += _rucks_live[t]->loops;
    pthread_mutex_unlock(&_rucks_lock);
    return total;
}

unsigned long long rucks_func_count(void) {
    unsigned long long total;
    pthread_mutex_lock(&_rucks_lock);
    total = _rucks_acc_funcs;
    for (int t = 0; t < _rucks_num_threads; t++)
        if (_rucks_live[t])
            total += _rucks_live[t]->funcs;
    pthread_mutex_unlock(&_rucks_lock);
    return total;
}

unsigned long long rucks_sub_count(void) {
    unsigned long long total;
    pthread_mutex_lock(&_rucks_lock);
    total = _rucks_acc_subs;
    for (int t = 0; t < _rucks_num_threads; t++)
        if (_rucks_live[t])
            total += _rucks_live[t]->sub;
    pthread_mutex_unlock(&_rucks_lock);
    return total;
}

int rucks_thread_count(void) {
    return _rucks_num_threads;
}

void rucks_reset(void) {
    pthread_mutex_lock(&_rucks_lock);
    _rucks_acc_loops = 0;
    _rucks_acc_funcs = 0;
    _rucks_acc_subs = 0;
    for (int t = 0; t < _rucks_num_threads; t++) {
        if (_rucks_live[t]) {
            _rucks_live[t]->loops = 0;
            _rucks_live[t]->funcs = 0;
            _rucks_live[t]->sub = 0;
        }
    }
    pthread_mutex_unlock(&_rucks_lock);
}

/* ── pointer API (cross-language FFI) ─────────────────────────────── */

unsigned long long *rucks_loop_counter_ptr(void) {
    _rucks_ensure_registered();
    return &_rucks_tls.loops;
}

unsigned long long *rucks_func_counter_ptr(void) {
    _rucks_ensure_registered();
    return &_rucks_tls.funcs;
}

#endif /* RUCKS_SINGLE_THREAD */

/* ── per-thread (calling thread) views ──────────────────────────────
   Identical in both builds: a thread reads only its own TLS block, so
   there is nothing to lock and no registry to walk. O(1) and safe to
   call from any thread at any time, including before the thread has
   registered (the count is simply 0). */
unsigned long long rucks_loop_count_thread(void) { return _rucks_tls.loops; }
unsigned long long rucks_func_count_thread(void) { return _rucks_tls.funcs; }
unsigned long long rucks_total_count_thread(void) {
    return rucks_loop_count_thread() + rucks_func_count_thread();
}

/* ── output destination ──────────────────────────────────────────── */

static FILE *_rucks_output = NULL;  /* NULL means stderr */

void rucks_set_output(FILE *f) {
    _rucks_output = f;
}

FILE *rucks_get_output(void) {
    return _rucks_output ? _rucks_output : stderr;
}

/* ── eager registration (-DRUCKS_EAGER_REGISTER) ─────────────────────
   Registering a thread on its first counter use costs a check on every
   use. Registering it at creation instead lets that check compile out
   (see _rucks_ensure_registered in rucks_rt.h).

   The main thread is registered from a constructor; every other thread
   is registered by interposing pthread_create and doing it inside the
   wrapper, before the real start routine runs.

   ONLY enable this when every thread in the process really does come
   from a dynamically resolved pthread_create. It holds for TinyCThread,
   libgomp and TBB, which all import pthread_create from libc — but a
   statically linked libc leaves nothing for RTLD_NEXT to chain to, a
   library built with -Bsymbolic can bind its own copy, and a thread
   spawned with a raw clone() bypasses it entirely. A thread that slips
   through is never published, so its counts are LOST rather than merely
   deferred, and nothing reports that. The lazy check is always correct;
   this is the trade you are making. RUCKS_EAGER=1 is printed alongside
   the thread count so an implausible count is at least visible. */
#ifdef RUCKS_EAGER_REGISTER
#ifdef RUCKS_SINGLE_THREAD
#error "RUCKS_EAGER_REGISTER is meaningless with RUCKS_SINGLE_THREAD (no registry)"
#endif
#ifdef __APPLE__
#error "RUCKS_EAGER_REGISTER needs ELF symbol interposition. Mach-O resolves \
pthread_create through the two-level namespace, so a plain definition here is \
never reached and threads would silently go unregistered — worse than the lazy \
check this replaces. Build without it on macOS."
#endif
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>

typedef int (*_rucks_pthread_create_fn)(pthread_t *, const pthread_attr_t *,
                                        void *(*)(void *), void *);
static _rucks_pthread_create_fn _rucks_real_pthread_create;

typedef struct { void *(*fn)(void *); void *arg; } _rucks_start_ctx;

static void *_rucks_thread_entry(void *p) {
    _rucks_start_ctx ctx = *(_rucks_start_ctx *)p;
    free(p);
    _rucks_register();              /* publish before any user code runs */
    return ctx.fn(ctx.arg);
}

int pthread_create(pthread_t *thread, const pthread_attr_t *attr,
                   void *(*start)(void *), void *arg) {
    _rucks_start_ctx *ctx;
    int rc;
    if (!_rucks_real_pthread_create) {
        _rucks_real_pthread_create =
            (_rucks_pthread_create_fn)dlsym(RTLD_NEXT, "pthread_create");
        if (!_rucks_real_pthread_create)
            return EAGAIN;          /* nothing sane to fall back to */
    }
    ctx = (_rucks_start_ctx *)malloc(sizeof(*ctx));
    if (!ctx)                       /* still create it; just unregistered */
        return _rucks_real_pthread_create(thread, attr, start, arg);
    ctx->fn = start;
    ctx->arg = arg;
    rc = _rucks_real_pthread_create(thread, attr, _rucks_thread_entry, ctx);
    if (rc != 0)
        free(ctx);
    return rc;
}

static void _rucks_eager_init(void) __attribute__((constructor));
static void _rucks_eager_init(void) {
    _rucks_real_pthread_create =
        (_rucks_pthread_create_fn)dlsym(RTLD_NEXT, "pthread_create");
    _rucks_register();              /* the main thread */
}
#endif /* RUCKS_EAGER_REGISTER */

/* ── reporting ───────────────────────────────────────────────────── */

unsigned long long rucks_total_count(void) {
    return rucks_loop_count() + rucks_func_count();
}

void rucks_report(void) {
    unsigned long long total_loops = rucks_loop_count();
    unsigned long long total_funcs = rucks_func_count();
    unsigned long long total_subs = rucks_sub_count();
    int n = rucks_thread_count();

    FILE *out = rucks_get_output();
#ifdef RUCKS_EAGER_REGISTER
    /* Make the mode visible: if interposition missed threads, the count
       is the only place it shows. */
    fprintf(out, "RUCKS_EAGER=1\n");
#endif
    if (n > 1)
        fprintf(out, "RUCKS_THREADS=%d\n", n);
    fprintf(out, "RUCKS_LOOPS=%llu\n", total_loops);
    fprintf(out, "RUCKS_FUNCS=%llu\n", total_funcs);
    fprintf(out, "RUCKS_SUBS=%llu\n", total_subs);
    fprintf(out, "RUCKS_TOTAL=%llu\n", total_loops + total_funcs);
}
