#!/usr/bin/env python3
"""Compare Clarabel solve times across the three benchmark variants.

Runs the base / direct / deferred binaries on the identical synthetic LP,
interleaving rounds so thermal drift and scheduler noise hit all three
equally, and reports the median solve time, the slowdown factor over the
uninstrumented baseline, the fraction of direct-counting overhead that
deferred counting removes, and — the exactness check — that direct and
deferred report the same loop count.

Usage: ROUNDS=5 CLARABEL_N=3000 python3 bench.py
"""
import os
import statistics
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROUNDS = int(os.environ.get("ROUNDS", "5"))
VARIANTS = ("base", "direct", "deferred")


def binary(variant: str) -> str:
    return os.path.join(HERE, "build", variant, "driver", "target",
                        "release", "clarabel-driver")


def run(variant: str):
    r = subprocess.run([binary(variant)], capture_output=True, text=True,
                       timeout=600)
    if r.returncode != 0:
        return None, f"rc={r.returncode}: {r.stderr[-300:]}"
    vals = {}
    for line in r.stdout.splitlines():
        for key in ("status", "iterations", "solve time"):
            if line.startswith(f"Clarabel {key}:"):
                _, v = line.split(":", 1)
                vals[key] = v.strip() if key == "status" else float(v)
    loops = None
    for line in r.stderr.splitlines():
        if line.startswith("RUCKS_LOOPS="):
            loops = int(line.split("=", 1)[1])
    return (vals, loops), None


def main():
    # warm up once so page cache / frequency scaling don't hit the first round
    for v in VARIANTS:
        run(v)
    times = {v: [] for v in VARIANTS}
    counts = {}
    iters = None
    status = None
    for _ in range(ROUNDS):
        for v in VARIANTS:
            (vals, loops), err = run(v)
            if err:
                raise RuntimeError(f"{v}: {err}")
            if iters is None:
                iters = vals["iterations"]
                status = vals["status"]
            if v in ("direct", "deferred"):
                counts[v] = loops
            times[v].append(vals["solve time"])

    med = {v: statistics.median(times[v]) for v in VARIANTS}
    base = med["base"]
    dir_x = med["direct"] / base
    def_x = med["deferred"] / base
    if med["direct"] > base:
        removed = (med["direct"] - med["deferred"]) / (med["direct"] - base)
        # deferred at/below baseline within noise: report the whole overhead
        # as removed rather than a >100% figure.
        removed = min(removed, 1.0)
    else:
        removed = float("nan")
    agree = counts.get("direct") == counts.get("deferred")

    print(f"\nClarabel benchmark — synthetic LP (n={os.environ.get('CLARABEL_N', '3000')}, "
          f"{iters} IPM iterations, status {status})")
    print(f"{'variant':10s} {'solve time':>10s} {'vs base':>8s} "
          f"{'loops':>14s} {'direct==deferred':>16s}")
    print("-" * 62)
    print(f"{'base':10s} {base:9.4f}s {'1.00x':>8s}")
    print(f"{'direct':10s} {med['direct']:9.4f}s {dir_x:7.2f}x "
          f"{counts.get('direct'):>14d}")
    print(f"{'deferred':10s} {med['deferred']:9.4f}s {def_x:7.2f}x "
          f"{counts.get('deferred'):>14d} {str(agree):>16}")
    print("-" * 62)
    if removed == removed:  # not NaN
        print(f"deferred removes {removed * 100:.1f}% of the direct-counting "
              f"overhead ({med['direct'] - med['deferred']:.3f}s of "
              f"{med['direct'] - base:.3f}s)")


if __name__ == "__main__":
    main()
