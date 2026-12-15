/* rucks runtime — extern TLS counter for C/C++ (multi-TU, thread-safe).
   Counters are per-thread (zero contention). A lightweight thread registry
   lets rucks_report() sum across all threads.

   Build-time switches:
   -DRUCKS_SINGLE_THREAD  plain globals, no TLS, no registration checks.
                          Lowest overhead; only valid for single-threaded
                          programs (concurrent increments are a data race).
   -DRUCKS_NO_TLS_IE      opt out of the initial-exec TLS model (needed only
                          if an instrumented shared library is dlopen()ed).
   -DRUCKS_EAGER_REGISTER register threads when they are created rather than
                          on first counter use, which lets the per-use check
                          compile out. Requires every thread to come from
                          pthread_create resolved dynamically, and needs
                          dlsym (-ldl on glibc older than 2.34). ELF only —
                          see the note in rucks_rt.c before enabling it. */
#ifndef RUCKS_RT_H
#define RUCKS_RT_H

#include <stdio.h>

#ifdef RUCKS_SINGLE_THREAD
  #define RUCKS_TLS
#elif !defined(RUCKS_TLS)
  #if defined(_MSC_VER)
    #define RUCKS_TLS __declspec(thread)
  #elif defined(__GNUC__) || defined(__clang__)
    /* __thread, not thread_local, even in C++. The counters are PODs with
       constant initializers, so they never need dynamic initialization —
       but a compiler seeing only `extern thread_local` can't prove that,
       so per the Itanium ABI it routes every access through the wrapper
       function _ZTW<var>. That is a non-inlinable call on every access,
       i.e. inside the hot loop: it blocks register promotion of the
       counter and costs ~1ns per increment (measured 3x slowdown on
       SoPlex). __thread has no such wrapper — the address resolves once
       and hoists out of the loop. Also keeps the symbol ABI identical
       between C and C++ TUs of a mixed-language project. */
    #define RUCKS_TLS __thread
  #elif defined(__cplusplus)
    #define RUCKS_TLS thread_local
  #else
    #define RUCKS_TLS _Thread_local
  #endif
#endif

/* In shared-library builds on ELF (-fPIC, not -fPIE), pin counters to
   the initial-exec TLS model: replaces a __tls_get_addr call per access
   with a direct register-relative access. Executable builds already get
   local-exec/initial-exec from the compiler. */
#ifndef RUCKS_TLS_MODEL
  #if !defined(RUCKS_SINGLE_THREAD) && !defined(RUCKS_NO_TLS_IE) && \
      defined(__ELF__) && (defined(__GNUC__) || defined(__clang__)) && \
      defined(__PIC__) && !defined(__PIE__)
    #define RUCKS_TLS_MODEL __attribute__((tls_model("initial-exec")))
  #else
    #define RUCKS_TLS_MODEL
  #endif
#endif

#ifdef __cplusplus
extern "C" {
#endif

/* All per-thread state in ONE TLS object, not three.
   Reaching any thread-local costs an address materialization first —
   a __tls_get_addr call under general/local-dynamic, a tlv thunk call on
   Mach-O (which has no local-exec model at all). The compiler can share
   that address across accesses only when they are the same object, so
   three separate variables meant a function entry paid it twice: once
   for the registration flag, once for the counter. Merged, an entry
   materializes the block once and reaches flag and counters by offset —
   measured ~2x cheaper per instrumented call on arm64 macOS. */
typedef struct {
    unsigned long long loops;
    unsigned long long funcs;
    unsigned long long sub;      /* user-placed probe increments (RUCKS_SUB_INC) */
    int                registered;
} rucks_counters;

extern RUCKS_TLS rucks_counters _rucks_tls RUCKS_TLS_MODEL;

void _rucks_register(void);
void rucks_report(void);
void rucks_reset(void);
unsigned long long rucks_loop_count(void);
unsigned long long rucks_func_count(void);
unsigned long long rucks_sub_count(void);
unsigned long long rucks_total_count(void);
int rucks_thread_count(void);

/* Per-thread (calling thread) views. A thread reads only its own TLS
   block, so there is nothing to lock and no registry to walk: these are
   O(1) and safe to call from any thread at any time, including before the
   thread has registered (the count is simply 0). */
unsigned long long rucks_loop_count_thread(void);
unsigned long long rucks_func_count_thread(void);
unsigned long long rucks_total_count_thread(void);

/* Set output destination for rucks_report() / rucks_pf_report().
   NULL resets to stderr.  Caller is responsible for closing the file. */
void rucks_set_output(FILE *f);

/* Return current output destination (defaults to stderr). */
FILE *rucks_get_output(void);

/* Pointer API — for cross-language FFI (Python ctypes, Julia ccall).
   Returns a pointer to the calling thread's TLS counter.  Call once
   per thread, then increment directly: *ptr += 1.  Registers the
   thread automatically on first call. */
unsigned long long *rucks_loop_counter_ptr(void);
unsigned long long *rucks_func_counter_ptr(void);

#ifdef __cplusplus
}
#endif

static inline void _rucks_ensure_registered(void) {
#if defined(RUCKS_SINGLE_THREAD) || defined(RUCKS_EAGER_REGISTER)
    /* Nothing to do. SINGLE_THREAD has no registry at all; EAGER_REGISTER
       registers the main thread from a constructor and every other thread
       from an interposed pthread_create, so by the time any counter is
       reached the thread is already published. */
#else
    if (__builtin_expect(!_rucks_tls.registered, 0))
        _rucks_register();
#endif
}

/* Function-entry statements. RUCKS_FUNC_INC doubles as the per-thread
   registration point; RUCKS_ENSURE is inserted at function entries when
   function counting is off but loops need the registration guarantee. */
#define RUCKS_FUNC_INC (_rucks_ensure_registered(), ++_rucks_tls.funcs)
#define RUCKS_ENSURE   (_rucks_ensure_registered())

/* Loop counters — check-free fast path. A loop cannot execute before
   its enclosing function's entry statement has registered the thread,
   so no per-iteration registration check is needed. Keeping the slow-
   path call out of the loop also lets the compiler hoist the counter
   into a register. */
#define RUCKS_LOOP_INC (++_rucks_tls.loops)

/* Checked variant — for contexts without a function-entry guarantee
   (loops in macro bodies that may expand in uninstrumented functions,
   lambdas that may run on unregistered threads, fallback paths). */
#define RUCKS_LOOP_INC_CHK (_rucks_ensure_registered(), ++_rucks_tls.loops)

/* User-placed probe increment (see the bucketed runtime for the rationale).
   Reported as RUCKS_SUBS, separate from the loop totals. */
#define RUCKS_SUB_INC (_rucks_ensure_registered(), ++_rucks_tls.sub)

/* Valued variant — add an arbitrary expression instead of 1 (e.g. a
   malloc probe adding the allocation size). */
#define RUCKS_SUB_ADD(n) (_rucks_ensure_registered(), _rucks_tls.sub += (unsigned long long)(n))

/* ── deferred loop counting ────────────────────────────────────────
   A counter in memory cannot stay in a register across a call: the
   callee might reach the same counter — directly, or by re-entering
   this very function — so the compiler must reload and store it every
   iteration. That is the whole remaining cost of loop counting, and no
   storage class fixes it (measured: an internal, non-address-taken
   static is not promoted either, precisely because of reentrancy).

   A function-scoped LOCAL accumulator has no such problem: a reentrant
   call gets its own. The compiler keeps it in a register and frequently
   folds an entire loop into closed form, including loops with an early
   break. The pending count is flushed once per call, on every exit path
   — returns and thrown exceptions alike — by a destructor in C++ or
   __attribute__((cleanup)) in C.

   The flush is guarded on a non-zero count so a function whose loops
   seldom execute does not pay a counter write on every call.

   The flush also registers the thread. A deferring function reaches
   the counter ONLY here — its loops accumulate in a register — so the
   registration cannot be needed any earlier, and the function entry
   is left with no thread-local access at all. Functions that count
   straight into the counter still register at entry as before. */
#if defined(__cplusplus)
struct rucks_acc {
    unsigned long long k;
    rucks_acc() : k(0) {}
    ~rucks_acc() { if (k) { _rucks_ensure_registered(); _rucks_tls.loops += k; } }
};
  #define RUCKS_ACC_DECL rucks_acc _rucks_acc
  #define RUCKS_LOOP_ACC (++_rucks_acc.k)
#elif defined(__GNUC__) || defined(__clang__)
static inline void _rucks_acc_flush(unsigned long long *k) {
    if (*k) { _rucks_ensure_registered(); _rucks_tls.loops += *k; }
}
  #define RUCKS_ACC_DECL \
      unsigned long long _rucks_acc __attribute__((cleanup(_rucks_acc_flush))) = 0
  #define RUCKS_LOOP_ACC (++_rucks_acc)
#else
  /* No scope-exit hook (MSVC in C mode): count straight into the
     counter, exactly as before. */
  #define RUCKS_ACC_DECL ((void)0)
  #define RUCKS_LOOP_ACC RUCKS_LOOP_INC
#endif

#endif
