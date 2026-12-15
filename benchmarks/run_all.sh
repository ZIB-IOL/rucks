#!/bin/bash
# Run all rucks per-function benchmarks.
# Prerequisites: rucks installed, cc available, submodules checked out.
#
# Usage:
#   git submodule update --init
#   ./benchmarks/run_all.sh

set -e
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

run_benchmark() {
    local name=$1
    local dir="$SCRIPT_DIR/$name"
    echo "========================================"
    echo "  $name"
    echo "========================================"
    make -C "$dir" run
    echo
}

run_benchmark miniz
run_benchmark stb_image
run_benchmark soplex
run_benchmark flate2
run_benchmark clarabel
run_benchmark difflib

echo "All benchmarks complete."
