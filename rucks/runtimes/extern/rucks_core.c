/* rucks core — bucket registry implementation.
   Link this file once into any binary that uses bucketed runtimes. */
#include "rucks_core.h"
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

#ifndef RUCKS_MAX_BUCKETS
#define RUCKS_MAX_BUCKETS 64
#endif

static const rucks_bucket *_rucks_buckets[RUCKS_MAX_BUCKETS];
static int _rucks_n_buckets = 0;

void rucks_register_bucket(const rucks_bucket *b) {
    if (!b || !b->name) return;
    for (int i = 0; i < _rucks_n_buckets; i++) {
        if (_rucks_buckets[i] == b) return;
        if (strcmp(_rucks_buckets[i]->name, b->name) == 0) return;
    }
    if (_rucks_n_buckets < RUCKS_MAX_BUCKETS)
        _rucks_buckets[_rucks_n_buckets++] = b;
}

int rucks_bucket_count(void) {
    return _rucks_n_buckets;
}

const rucks_bucket *rucks_bucket_at(int i) {
    if (i < 0 || i >= _rucks_n_buckets) return NULL;
    return _rucks_buckets[i];
}

static const rucks_bucket *_rucks_find(const char *name) {
    if (!name) return NULL;
    for (int i = 0; i < _rucks_n_buckets; i++)
        if (strcmp(_rucks_buckets[i]->name, name) == 0)
            return _rucks_buckets[i];
    return NULL;
}

unsigned long long rucks_loops(const char *name) {
    const rucks_bucket *b = _rucks_find(name);
    return (b && b->loops) ? b->loops() : 0;
}

unsigned long long rucks_funcs(const char *name) {
    const rucks_bucket *b = _rucks_find(name);
    return (b && b->funcs) ? b->funcs() : 0;
}

unsigned long long rucks_subs(const char *name) {
    const rucks_bucket *b = _rucks_find(name);
    return (b && b->subs) ? b->subs() : 0;
}

const rucks_bucket *rucks_get_bucket(const char *name) {
    return _rucks_find(name);
}

void rucks_core_reset(void) {
    for (int i = 0; i < _rucks_n_buckets; i++)
        if (_rucks_buckets[i]->reset)
            _rucks_buckets[i]->reset();
}

static FILE *_rucks_output = NULL;

void rucks_core_set_output(FILE *f) { _rucks_output = f; }
FILE *rucks_core_get_output(void)   { return _rucks_output ? _rucks_output : stderr; }

void rucks_core_report(void) {
    FILE *out = rucks_core_get_output();
    unsigned long long g_loops = 0, g_funcs = 0, g_subs = 0;
    for (int i = 0; i < _rucks_n_buckets; i++) {
        const rucks_bucket *b = _rucks_buckets[i];
        unsigned long long L = b->loops ? b->loops() : 0;
        unsigned long long F = b->funcs ? b->funcs() : 0;
        unsigned long long S = b->subs ? b->subs() : 0;
        fprintf(out, "RUCKS_LOOPS_%s=%llu\n", b->name, L);
        fprintf(out, "RUCKS_FUNCS_%s=%llu\n", b->name, F);
        fprintf(out, "RUCKS_SUB_%s=%llu\n", b->name, S);
        g_loops += L;
        g_funcs += F;
        g_subs += S;
    }
    fprintf(out, "RUCKS_LOOPS=%llu\n", g_loops);
    fprintf(out, "RUCKS_FUNCS=%llu\n", g_funcs);
    fprintf(out, "RUCKS_SUBS=%llu\n", g_subs);
    fprintf(out, "RUCKS_TOTAL=%llu\n", g_loops + g_funcs);
}


/* ── per-thread initialisers ─────────────────────────────────────── */
#ifndef RUCKS_MAX_THREAD_INITS
#define RUCKS_MAX_THREAD_INITS 64
#endif
static rucks_bucket_void_fn _rucks_thread_inits[RUCKS_MAX_THREAD_INITS];
static int _rucks_n_thread_inits;

void rucks_register_thread_init(rucks_bucket_void_fn fn) {
    if (fn && _rucks_n_thread_inits < RUCKS_MAX_THREAD_INITS)
        _rucks_thread_inits[_rucks_n_thread_inits++] = fn;
}

/* ── eager registration (-DRUCKS_EAGER_REGISTER) ─────────────────────
   See the long note in rucks_rt.c: this trades the per-use registration
   check for a requirement that every thread comes from a dynamically
   resolved pthread_create. A thread that slips through has its counts
   LOST, not merely deferred. ELF only. */
#ifdef RUCKS_EAGER_REGISTER
#ifdef __APPLE__
#error "RUCKS_EAGER_REGISTER needs ELF symbol interposition; not available on Mach-O"
#endif
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>

typedef int (*_rucks_pthread_create_fn)(pthread_t *, const pthread_attr_t *,
                                        void *(*)(void *), void *);
static _rucks_pthread_create_fn _rucks_real_pthread_create;

typedef struct { void *(*fn)(void *); void *arg; } _rucks_start_ctx;

static void _rucks_run_thread_inits(void) {
    int i;
    for (i = 0; i < _rucks_n_thread_inits; i++)
        _rucks_thread_inits[i]();
}

static void *_rucks_thread_entry(void *p) {
    _rucks_start_ctx ctx = *(_rucks_start_ctx *)p;
    free(p);
    _rucks_run_thread_inits();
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
            return EAGAIN;
    }
    ctx = (_rucks_start_ctx *)malloc(sizeof(*ctx));
    if (!ctx)
        return _rucks_real_pthread_create(thread, attr, start, arg);
    ctx->fn = start;
    ctx->arg = arg;
    rc = _rucks_real_pthread_create(thread, attr, _rucks_thread_entry, ctx);
    if (rc != 0)
        free(ctx);
    return rc;
}

/* Priority 101 so this runs before the buckets' own constructors have
   necessarily finished registering — the main thread is initialised again
   below once they have. */
static void _rucks_eager_init(void) __attribute__((constructor(101)));
static void _rucks_eager_init(void) {
    _rucks_real_pthread_create =
        (_rucks_pthread_create_fn)dlsym(RTLD_NEXT, "pthread_create");
}

/* Default-priority constructors run after the priority ones, and bucket
   self-registration uses default priority, so by here every bucket has
   registered its initialiser. */
static void _rucks_eager_main(void) __attribute__((constructor(65535)));
static void _rucks_eager_main(void) { _rucks_run_thread_inits(); }
#endif /* RUCKS_EAGER_REGISTER */
