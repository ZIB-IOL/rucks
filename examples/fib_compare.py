from rucks_rt import loop_inc, func_inc
import time


def fib_recursive(n):
    func_inc()
    if n <= 1:
        return n
    return fib_recursive(n - 1) + fib_recursive(n - 2)


def fib_memoized(n, memo={}):
    func_inc()
    if n <= 1:
        return n
    if n in memo:
        return memo[n]
    memo[n] = fib_memoized(n - 1, memo) + fib_memoized(n - 2, memo)
    return memo[n]


def fib_iterative(n):
    func_inc()
    a, b = 0, 1
    for _ in range(n):
        loop_inc()
        a, b = b, a + b
    return a


def main():
    func_inc()
    n = 30

    import rucks_rt

    # recursive
    rucks_rt.reset()
    t0 = time.monotonic()
    r1 = fib_recursive(n)
    t_rec = time.monotonic() - t0
    rec_loops = rucks_rt.loop_count()
    rec_funcs = rucks_rt.func_count()

    # memoized
    rucks_rt.reset()
    t0 = time.monotonic()
    r2 = fib_memoized(n)
    t_memo = time.monotonic() - t0
    memo_loops = rucks_rt.loop_count()
    memo_funcs = rucks_rt.func_count()

    # iterative
    rucks_rt.reset()
    t0 = time.monotonic()
    r3 = fib_iterative(n)
    t_iter = time.monotonic() - t0
    iter_loops = rucks_rt.loop_count()
    iter_funcs = rucks_rt.func_count()

    print(f"fib({n}) = {r1} = {r2} = {r3}\n")

    print(f"{'':12s} {'loops':>12s} {'funcs':>12s} {'total':>12s} {'time (s)':>12s}")
    print(f"{'recursive':12s} {rec_loops:12d} {rec_funcs:12d} {rec_loops + rec_funcs:12d} {t_rec:12.6f}")
    print(f"{'memoized':12s} {memo_loops:12d} {memo_funcs:12d} {memo_loops + memo_funcs:12d} {t_memo:12.6f}")
    print(f"{'iterative':12s} {iter_loops:12d} {iter_funcs:12d} {iter_loops + iter_funcs:12d} {t_iter:12.6f}")


if __name__ == "__main__":
    main()
