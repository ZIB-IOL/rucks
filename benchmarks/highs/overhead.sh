#!/bin/bash
# Overhead benchmark: measure rucks instrumentation cost on HiGHS.
# Modes: none / loops / funcs / both / perfunc.
# Methodology: matched build flags, warmup run discarded, N timed runs,
# report median + mean + stddev + min/max + ns per counter increment.
set -euo pipefail
cd "$(dirname "$0")"

HIGHS=HiGHS
BUILD=build
INSTANCE=${INSTANCE:-$HOME/instances/p0201.mps}
RUNS=${RUNS:-10}
WARMUP=${WARMUP:-1}
JOBS=${JOBS:-8}

# ── helpers ──────────────────────────────────────────────────────────
srcs() {
    # Skip: extern deps, highspy (Python bindings), test_kkt, rucks's own files,
    # and a handful of headers with constexpr functions that rucks can't detect
    # (it would insert RUCKS_FUNC_INC into constexpr bodies and break the build).
    find $HIGHS/highs \( -name '*.cpp' -o -name '*.hpp' -o -name '*.h' \) \
        | grep -v extern | grep -v highspy | grep -v test_kkt | grep -v 'rucks_' \
        | grep -v 'HighsHash\.h' \
        | grep -v 'HighsHashTree\.h' \
        | grep -v 'HighsRbTree\.h' \
        | grep -v 'HighsMatrixSlice\.h' \
        | grep -v 'HighsGFkSolve\.h' \
        | grep -v 'HighsImplications\.h' \
        | grep -v 'HighsCacheAlign\.h' \
        | grep -v 'HighsSplitDeque\.h'
}

restore() {
    ( cd $HIGHS && git checkout -- . 2>/dev/null && git clean -fdq highs/ 2>/dev/null ) || true
    rm -rf $HIGHS/.rucks
}

patch_cmake() {
    local mode=$1
    local highs_src=$HIGHS/highs
    local highs_abs
    highs_abs=$(cd "$highs_src" && pwd)

    # Compile the runtime as C++ so the Apple TLS C++ wrapper routines exist for
    # C++ TUs that reference them (extern "C" guards keep the symbol names intact).
    mv "$highs_src/rucks_rt.c" "$highs_src/rucks_rt.cpp"
    # atexit needs <cstdlib> when built as C++ (C version pulled it transitively).
    printf '#include <cstdlib>\n' | cat - "$highs_src/rucks_rt.cpp" > "$highs_src/rucks_rt.cpp.tmp"
    mv "$highs_src/rucks_rt.cpp.tmp" "$highs_src/rucks_rt.cpp"
    local extras='${CMAKE_CURRENT_SOURCE_DIR}/rucks_rt.cpp'
    # No -DRUCKS_TLS override needed: rucks_rt.h now picks __thread on GCC/Clang
    # in C++ too, so the C and C++ TUs agree and no _ZTW wrapper call is emitted.
    local includes="-include $highs_abs/rucks_rt.h"
    if [ "$mode" = "perfunc" ]; then
        mv "$highs_src/rucks_pf_rt.c" "$highs_src/rucks_pf_rt.cpp"
        extras="$extras "'${CMAKE_CURRENT_SOURCE_DIR}/rucks_pf_rt.cpp'
        includes="$includes -include $highs_abs/rucks_pf_rt.h"
        # atexit is registered only for rucks_report by --atexit; add one for pf too.
        cat >> "$highs_src/rucks_pf_rt.cpp" <<'EOF'

#include <cstdlib>
namespace {
__attribute__((constructor))
void _rucks_pf_register_atexit_ctor(void) { std::atexit(rucks_pf_report); }
}
EOF
    fi

    # Inject add_compile_options at the top of the root CMakeLists.txt, after project().
    # HiGHS overwrites CMAKE_C_FLAGS internally, so add_compile_options is more reliable.
    # Use SHELL: prefix to prevent CMake from deduplicating repeated "-include" tokens.
    python3 - "$HIGHS/CMakeLists.txt" "$includes" <<'PY'
import sys, re
path, flags = sys.argv[1], sys.argv[2]
# Parse flags: turn "-include X" pairs into single SHELL: items.
toks = flags.split()
items = []
i = 0
while i < len(toks):
    if toks[i] == '-include' and i + 1 < len(toks):
        items.append(f'"SHELL:-include {toks[i+1]}"')
        i += 2
    else:
        items.append(f'"{toks[i]}"')
        i += 1
text = open(path).read()
inject = '\n# rucks instrumentation include\nadd_compile_options(' + ' '.join(items) + ')\n'
m = re.search(r'^project\([^\)]*\)\s*$', text, re.MULTILINE)
if not m:
    raise SystemExit('could not find project() line')
i = m.end()
text = text[:i] + inject + text[i:]
open(path, 'w').write(text)
PY

    cat >> "$highs_src/CMakeLists.txt" <<EOF

# rucks instrumentation runtime
if(FAST_BUILD)
  target_sources(highs PRIVATE $extras)
endif()
EOF
}

build_highs() {
    local mode=$1
    local cmake_dir=$BUILD/_cmake_$mode
    rm -rf "$cmake_dir"
    mkdir -p "$BUILD"

    if ! ( cd $HIGHS && cmake -B "../$cmake_dir" \
        -DCMAKE_BUILD_TYPE=Release -DFAST_BUILD=ON -DBUILD_TESTING=OFF \
        > "../$cmake_dir.cfg.log" 2>&1 ); then
        echo "   cmake configure failed (see $cmake_dir.cfg.log)"
        tail -15 "$cmake_dir.cfg.log"
        return 1
    fi
    if ! cmake --build "$cmake_dir" -j$JOBS --target highs-bin > "$cmake_dir.build.log" 2>&1; then
        echo "   build failed (see $cmake_dir.build.log)"
        tail -15 "$cmake_dir.build.log"
        return 1
    fi
}

mode_desc() {
    case $1 in
        none)    echo "no instrumentation (baseline)" ;;
        loops)   echo "--no-funcs (loop counters only)" ;;
        funcs)   echo "--no-loops (func counters only)" ;;
        both)    echo "loops + funcs (default)" ;;
        perfunc) echo "--per-function (loops per function + funcs)" ;;
    esac
}

# ── setup ────────────────────────────────────────────────────────────
[ -f "$INSTANCE" ] || { echo "Instance not found: $INSTANCE" >&2; exit 1; }
[ -d "$HIGHS" ] || { echo "HiGHS checkout missing at $HIGHS" >&2; exit 1; }
mkdir -p $BUILD

MODES=(none loops funcs both perfunc)

# ── build all modes ──────────────────────────────────────────────────
for mode in "${MODES[@]}"; do
    echo ">> building: $(mode_desc $mode)"
    restore
    if [ "$mode" != "none" ]; then
        rucks init $HIGHS/highs -l cpp --force --atexit > /dev/null 2>&1
        case $mode in
            loops)   rucks inst $(srcs) -l cpp --no-funcs       --inplace --no-include > /dev/null 2>&1 ;;
            funcs)   rucks inst $(srcs) -l cpp --no-loops       --inplace --no-include > /dev/null 2>&1 ;;
            both)    rucks inst $(srcs) -l cpp                  --inplace --no-include > /dev/null 2>&1 ;;
            perfunc) rucks inst $(srcs) -l cpp --per-function   --inplace --no-include > /dev/null 2>&1
                     # rucks drops rucks_pf_rt.{c,h} next to the first source file — relocate to highs/.
                     pf=$(find $HIGHS/highs -name 'rucks_pf_rt.c' | head -1)
                     if [ -n "$pf" ] && [ "$pf" != "$HIGHS/highs/rucks_pf_rt.c" ]; then
                         mv "$pf" "$HIGHS/highs/rucks_pf_rt.c"
                         mv "${pf%.c}.h" "$HIGHS/highs/rucks_pf_rt.h"
                     fi ;;
        esac
        patch_cmake "$mode"
    fi
    build_highs "$mode"
done
restore

# ── confirm counter totals (one run each, capture rucks output) ──────
echo ""
echo ">> instrumentation counts (one run each, for ns/increment normalization)"
C_none=0 C_loops=0 C_funcs=0 C_both=0 C_perfunc=0
for mode in "${MODES[@]}"; do
    bin=$BUILD/_cmake_$mode/bin/highs
    if [ "$mode" = "none" ]; then continue; fi
    out=$("$bin" "$INSTANCE" 2>&1 >/dev/null || true)
    total=$(echo "$out" | awk -F= '/^RUCKS_(LOOPS|FUNCS|PFLOOPS_)/ {s+=$2} END{print s+0}')
    eval "C_$mode=$total"
    printf "  %-8s total counter increments = %s\n" "$mode" "$total"
done

# ── timing runs ──────────────────────────────────────────────────────
echo ""
echo ">> timing: instance=$INSTANCE  warmup=$WARMUP  runs=$RUNS"

PY=$(command -v python3)
"$PY" - "$INSTANCE" "$BUILD" "$RUNS" "$WARMUP" \
    "$C_none" "$C_loops" "$C_funcs" "$C_both" "$C_perfunc" <<'PYEOF'
import subprocess, time, statistics, sys
instance, build, runs, warmup = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
counts = {'none': int(sys.argv[5]), 'loops': int(sys.argv[6]),
          'funcs': int(sys.argv[7]), 'both': int(sys.argv[8]),
          'perfunc': int(sys.argv[9])}
modes = ['none', 'loops', 'funcs', 'both', 'perfunc']

results = {}
for m in modes:
    binp = f'{build}/_cmake_{m}/bin/highs'
    for _ in range(warmup):
        subprocess.run([binp, instance], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        subprocess.run([binp, instance], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        times.append(time.perf_counter() - t0)
    results[m] = times

base = statistics.median(results['none'])
print()
print(f"{'mode':9} {'median':>9} {'mean':>9} {'stddev':>9} {'min':>9} {'max':>9} | {'overhead':>10} {'%':>7} {'ns/inc':>9}")
print('-' * 95)
for m in modes:
    ts = results[m]
    med = statistics.median(ts)
    mean = statistics.mean(ts)
    sd = statistics.stdev(ts) if len(ts) > 1 else 0.0
    over_s = med - base
    pct = (med / base - 1) * 100 if base else 0.0
    ns_per = (over_s * 1e9 / counts[m]) if counts[m] else 0.0
    print(f"{m:9} {med*1000:8.2f}ms {mean*1000:8.2f}ms {sd*1000:8.2f}ms "
          f"{min(ts)*1000:8.2f}ms {max(ts)*1000:8.2f}ms | "
          f"{over_s*1000:+8.2f}ms {pct:+6.1f}% {ns_per:8.2f}")
PYEOF

echo ""
echo "Done. Re-run with: RUNS=20 INSTANCE=/path/to/other.mps ./overhead.sh"
