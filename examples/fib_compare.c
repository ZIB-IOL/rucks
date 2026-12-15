#include <stdio.h>
#include <string.h>
#include <time.h>
#include "rucks_rt.h"

int fib_recursive(int n) { RUCKS_FUNC_INC;
    if (n <= 1) return n;
    return fib_recursive(n-1) + fib_recursive(n-2);
}

long long memo[100];

int fib_memoized(int n) { RUCKS_FUNC_INC;
    if (n <= 1) return n;
    if (memo[n] != -1) return memo[n];
    memo[n] = fib_memoized(n-1) + fib_memoized(n-2);
    return memo[n];
}

long long fib_iterative(int n) { RUCKS_FUNC_INC;
    long long a = 0, b = 1;
    for (int i = 0; i < n; i++) { RUCKS_LOOP_INC;
        long long tmp = a + b;
        a = b;
        b = tmp;
    }
    return a;
}

int main() { RUCKS_FUNC_INC;
    int n = 30;

    struct timespec t0, t1;

    /* recursive */
    rucks_reset();
    clock_gettime(CLOCK_MONOTONIC, &t0);
    int r1 = fib_recursive(n);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double t_rec = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9;
    long long rec_loops = rucks_loop_count();
    long long rec_funcs = rucks_func_count();

    /* memoized */
    memset(memo, -1, sizeof(memo));
    rucks_reset();
    clock_gettime(CLOCK_MONOTONIC, &t0);
    int r2 = fib_memoized(n);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double t_memo = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9;
    long long memo_loops = rucks_loop_count();
    long long memo_funcs = rucks_func_count();

    /* iterative */
    rucks_reset();
    clock_gettime(CLOCK_MONOTONIC, &t0);
    long long r3 = fib_iterative(n);
    clock_gettime(CLOCK_MONOTONIC, &t1);
    double t_iter = (t1.tv_sec - t0.tv_sec) + (t1.tv_nsec - t0.tv_nsec) / 1e9;
    long long iter_loops = rucks_loop_count();
    long long iter_funcs = rucks_func_count();

    printf("fib(%d) = %d = %d = %lld\n\n", n, r1, r2, r3);

    printf("%-12s %12s %12s %12s %12s\n", "", "loops", "funcs", "total", "time (s)");
    printf("%-12s %12lld %12lld %12lld %12.6f\n",
           "recursive", rec_loops, rec_funcs, rec_loops + rec_funcs, t_rec);
    printf("%-12s %12lld %12lld %12lld %12.6f\n",
           "memoized", memo_loops, memo_funcs, memo_loops + memo_funcs, t_memo);
    printf("%-12s %12lld %12lld %12lld %12.6f\n",
           "iterative", iter_loops, iter_funcs, iter_loops + iter_funcs, t_iter);

    return 0;
}
