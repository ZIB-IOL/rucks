// examples/fib_compare.cpp
// C++ version of the Fibonacci benchmark used by the end‑to‑end tests.

#include <iostream>
#include "rucks_rt.h"   // added automatically by the instrumentation step

// Recursive version (inefficient)
int fib_rec(int n) {
    func_inc(__func__);   // instrumentation hook inserted by Rucks
    if (n <= 1) return n;
    return fib_rec(n - 1) + fib_rec(n - 2);
}

// Memoized version
int fib_memo(int n) {
    static int memo[100] = {0};
    func_inc(__func__);
    if (n <= 1) return n;
    if (memo[n] != 0) return memo[n];
    memo[n] = fib_memo(n - 1) + fib_memo(n - 2);
    return memo[n];
}

// Iterative version (fast)
int fib_iter(int n) {
    func_inc(__func__);
    if (n <= 1) return n;
    int a = 0, b = 1, c = 0;
    for (int i = 2; i <= n; ++i) {
        loop_inc();       // instrumentation hook for the loop
        c = a + b;
        a = b;
        b = c;
    }
    return b;
}

int main(int argc, char** argv) {
    int n = 30;                     // default value
    if (argc > 1) n = std::stoi(argv[1]);

    std::cout << "fib_rec(" << n << ") = " << fib_rec(n) << "\n";
    std::cout << "fib_memo(" << n << ") = " << fib_memo(n) << "\n";
    std::cout << "fib_iter(" << n << ") = " << fib_iter(n) << "\n";

    // Rucks prints the collected counters automatically at program exit.
    return 0;
}
