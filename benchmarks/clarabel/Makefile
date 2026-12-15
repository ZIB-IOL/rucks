# Clarabel (Rust) benchmark — deferred vs direct loop counting on a real solver.
#
# Builds three release variants of the Clarabel driver and compares solve
# times on an identical synthetic LP (a deterministic box LP with random
# sparse coupling rows; ~30-40 IPM iterations, a few seconds):
#
#   base      — uninstrumented
#   direct    — rucks --no-defer: loop_inc() into the thread counter every
#               iteration (the pre-deferred behaviour)
#   deferred  — rucks default: function-local RucksAcc accumulator, flushed
#               once on function return (normal return, early return, panic)
#
# All three build with the same release profile (LTO, codegen-units=1) from
# the same clarabel source, so the only difference is the counting mechanism.
# Run `make run` to build everything and print the comparison table.
#
# Requires: the clarabel submodule checked out (`git submodule update --init
# benchmarks/clarabel`), cargo + rustc, and a rucks with deferred Rust loop
# counting (v0.2.x). Defaults to this repo's own venv so the benchmark always
# exercises the shipped version; override with RUCKS=... to test another.

RUCKS ?= $(abspath $(CURDIR)/../../.venv/bin/rucks)
ROUNDS ?= 5
CLARABEL_N ?= 3000
BUILD = build
BIN = $(BUILD)/%s/driver/target/release/clarabel-driver

.PHONY: all run base direct deferred clean

all: run

run: base direct deferred
	CLARABEL_N=$(CLARABEL_N) ROUNDS=$(ROUNDS) python3 bench.py

base:
	./instrument.sh base

direct:
	./instrument.sh direct --no-defer

deferred:
	./instrument.sh deferred

clean:
	rm -rf $(BUILD)
