#!/bin/bash
# Overhead benchmark: measure instrumentation cost on SoPlex.
# Compares: baseline (no instrumentation) vs loop-only vs func-only vs both.
set -euo pipefail
cd "$(dirname "$0")"

SOPLEX=soplex
BUILD=build
LP=$BUILD/bench.lp
RUNS=${1:-5}

# ── helpers ──────────────────────────────────────────────────────────
srcs() { find $SOPLEX/src -name '*.cpp' -o -name '*.hpp' | grep -v external; }

restore() {
    cd $SOPLEX && git checkout -- . 2>/dev/null && cd ..
    rm -f $SOPLEX/src/rucks_rt.h $SOPLEX/src/rucks_pf_rt.*
}

inject_report() {
    # Insert rucks_report() before the last '}' in soplexmain.cpp
    python3 -c "
import sys
path = sys.argv[1]
lines = open(path).readlines()
i = len(lines) - 1
while i >= 0 and '}' not in lines[i]:
    i -= 1
lines.insert(i, '   rucks_report();\n')
open(path, 'w').writelines(lines)
" "$1"
}

build_soplex() {
    local mode=$1
    local cmake_dir=$BUILD/_cmake_$mode
    local extra_cxx=""

    if [ "$mode" != "none" ]; then
        extra_cxx="-include $(cd $SOPLEX && pwd)/src/rucks_rt.h"
    fi

    cd $SOPLEX && cmake -B ../$cmake_dir \
        -DGMP=OFF -DMPFR=OFF -DBOOST=OFF \
        -DCMAKE_BUILD_TYPE=Release \
        ${extra_cxx:+-DCMAKE_CXX_FLAGS="$extra_cxx"} \
        2>&1 | tail -1
    cd ..
    cmake --build $cmake_dir -j8 --target soplex 2>&1 | tail -1
}

time_runs() {
    local mode=$1
    local bin=$BUILD/_cmake_$mode/bin/soplex
    local times=()

    for i in $(seq 1 $RUNS); do
        # Capture wall-clock time; suppress soplex stdout, keep stderr for time
        t=$( { /usr/bin/time -p "$bin" "$LP" > /dev/null; } 2>&1 | grep '^real' | awk '{print $2}')
        times+=("$t")
    done

    # Print individual times and compute mean
    printf "  %-12s" "$mode"
    for t in "${times[@]}"; do printf "%8s" "$t"; done
    local mean
    mean=$(printf '%s\n' "${times[@]}" | awk '{s+=$1} END{printf "%.2f", s/NR}')
    printf "  | mean=%s\n" "$mean"
}

# ── setup ────────────────────────────────────────────────────────────
mkdir -p $BUILD
if [ ! -f "$LP" ]; then
    echo "Generating LP instance..."
    python3 gen_lp.py 500 300 > "$LP"
fi

mode_desc() {
    case $1 in
        none)  echo "no instrumentation" ;;
        loops) echo "--no-funcs (loop counters only)" ;;
        funcs) echo "--no-loops (func counters only)" ;;
        both)  echo "loops + funcs (default)" ;;
    esac
}

# ── build all modes ──────────────────────────────────────────────────
for mode in none loops funcs both; do
    echo ""
    echo "=== Building: $(mode_desc $mode) ==="
    restore

    if [ "$mode" != "none" ]; then
        rucks init $SOPLEX/src -l cpp --force 2>/dev/null

        case $mode in
            loops) rucks inst $(srcs) -l cpp --no-funcs --inplace --no-include ;;
            funcs) rucks inst $(srcs) -l cpp --no-loops --inplace --no-include ;;
            both)  rucks inst $(srcs) -l cpp --inplace --no-include ;;
        esac

        inject_report $SOPLEX/src/soplexmain.cpp
    fi

    build_soplex "$mode"
done

restore

# ── run all modes ────────────────────────────────────────────────────
echo ""
echo "=== Overhead benchmark: SoPlex 500x300 LP, $RUNS runs ==="
printf "  %-12s" "mode"
for i in $(seq 1 $RUNS); do printf "%8s" "run$i"; done
echo "  |"
echo "  $(printf '%0.s-' $(seq 1 $((12 + RUNS*8 + 12))))"

for mode in none loops funcs both; do
    time_runs "$mode"
done

echo ""
echo "Done."
