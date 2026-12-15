/* rucks core — bucket registry for multi-project counter aggregation.
   Each bucket-specific runtime (rucks_rt_<name>.c) registers itself here at
   startup via __attribute__((constructor)). User code calls
   rucks_core_report() to print all buckets, or rucks_loops("soplex") to read
   one programmatically.

   The process-wide entry points carry a rucks_core_ prefix rather than
   reusing the unbucketed runtime's names (rucks_report, rucks_reset,
   rucks_{set,get}_output). Those names are defined by rucks_rt.c too, so
   sharing them made the two runtimes mutually exclusive at link time — a
   project using plain rucks that picked up a bucketed dependency got
   duplicate symbols with nothing to point at the cause. */
#ifndef RUCKS_CORE_H
#define RUCKS_CORE_H

#include <stdio.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef unsigned long long (*rucks_bucket_count_fn)(void);
typedef void              (*rucks_bucket_void_fn)(void);

typedef struct {
    const char            *name;
    rucks_bucket_count_fn  loops;   /* aggregated loop count across threads */
    rucks_bucket_count_fn  funcs;   /* aggregated func count across threads */
    rucks_bucket_count_fn  subs;    /* aggregated user-probe count across threads */
    rucks_bucket_void_fn   reset;   /* zero this bucket's counters */
} rucks_bucket;

/* Register a bucket. Idempotent — same pointer or duplicate name is a no-op. */
void rucks_register_bucket(const rucks_bucket *bucket);

/* Lookup by name. Returns 0 if no bucket with that name is registered.
   These do a linear scan + strcmp every call — fine for end-of-run reports,
   but for hot-path queries prefer one of the faster paths:

     1. Call the bucket-specific symbol directly:
            #include "rucks_rt_soplex.h"
            unsigned long long n = rucks_loops_soplex();
        — single function call, no string compare.

     2. Cache the bucket pointer once:
            static const rucks_bucket *b = NULL;
            if (!b) b = rucks_get_bucket("soplex");
            unsigned long long n = b->loops();
        — same speed as (1) after the first call, useful when the
        querying code can't include the bucket's header. */
unsigned long long rucks_loops(const char *bucket_name);
unsigned long long rucks_funcs(const char *bucket_name);
unsigned long long rucks_subs(const char *bucket_name);

/* Look up a bucket by name; returns NULL if not registered. The returned
   pointer is stable for the lifetime of the process — cache it. */
const rucks_bucket *rucks_get_bucket(const char *bucket_name);

/* Walks every registered bucket and prints per-bucket lines plus grand totals. */
void rucks_core_report(void);

/* Register a per-thread initialiser. Under -DRUCKS_EAGER_REGISTER the
   interposed pthread_create calls every registered initialiser on the new
   thread before the real start routine runs, so each bucket's counter block
   is published without a per-use check. Buckets register their own
   _rucks_register_<name> from their startup constructor. */
void rucks_register_thread_init(rucks_bucket_void_fn fn);

/* Reset every registered bucket. */
void rucks_core_reset(void);

/* Iterate registered buckets. */
int                  rucks_bucket_count(void);
const rucks_bucket  *rucks_bucket_at(int i);

/* Output destination — shared across all buckets. NULL resets to stderr.
   Caller owns the file handle. */
void  rucks_core_set_output(FILE *f);
FILE *rucks_core_get_output(void);

#ifdef __cplusplus
}
#endif

#endif
