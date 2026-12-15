BUILD       = build
SCIP        = scip
SOPLEX      = ../soplex/soplex
RUCKS_DIR   = $(HOME)/.local/share/uv/tools/rucks/share/cmake/Rucks

.PHONY: all run-bucket run-bucket-with-soplex restore clean

all: run-bucket

$(BUILD):
	mkdir -p $@

# Tiny MIP just to exercise the solver end-to-end.
$(BUILD)/tiny.mps: | $(BUILD)
	@printf 'NAME          tiny\nROWS\n N  COST\n L  LIM1\nCOLUMNS\n    X1   COST  1.0  LIM1  1.0\n    X2   COST  1.0  LIM1  1.0\nRHS\n    RHS  LIM1  3.0\nBOUNDS\n UI BND  X1    5\n UI BND  X2    5\nENDATA\n' > $@

# Build SCIP with rucks instrumentation under bucket "scip", solve a small
# MIP, and print the bucket counters. LPS=none keeps the build hermetic —
# no SoPlex/CPX/etc dependency. For the cross-bucket demo (SCIP reading
# SoPlex counters), see `run-bucket-with-soplex` below.
run-bucket: $(BUILD)/tiny.mps
	cd $(SCIP) && cmake -B $(CURDIR)/$(BUILD)/_cmake \
	    -DRUCKS=ON -DRucks_DIR=$(RUCKS_DIR) \
	    -DLPS=none -DSHARED=OFF \
	    -DGMP=OFF -DZIMPL=OFF -DPAPILO=OFF -DREADLINE=OFF \
	    -DIPOPT=OFF -DAMPL=OFF \
	    -DCMAKE_BUILD_TYPE=Release 2>&1 | tail -3
	cmake --build $(BUILD)/_cmake -j8 --target scip 2>&1 | tail -3
	@echo ""
	@echo "=== solving tiny MIP (bucket=scip) ==="
	$(BUILD)/_cmake/bin/scip -f $(BUILD)/tiny.mps | grep -B1 -A6 "Rucks counters"
	$(MAKE) restore

# Cross-bucket demo: SoPlex built with BUCKET=soplex, SCIP linked against it
# with BUCKET=scip + RUCKS_SOPLEX=ON so scip's stats also print soplex's
# counters via rucks_loops("soplex") / rucks_funcs("soplex").
run-bucket-with-soplex: $(BUILD)/tiny.mps
	# 1. Build instrumented SoPlex
	cd $(SOPLEX) && rm -rf build && cmake -B build \
	    -DRUCKS=ON -DRucks_DIR=$(RUCKS_DIR) \
	    -DCMAKE_BUILD_TYPE=Release \
	    -DGMP=OFF -DMPFR=OFF -DBOOST=OFF -DPAPILO=OFF 2>&1 | tail -3
	cmake --build $(SOPLEX)/build -j8 --target libsoplex soplex 2>&1 | tail -3
	# 2. Build instrumented SCIP, pointing it at the SoPlex build tree
	cd $(SCIP) && cmake -B $(CURDIR)/$(BUILD)/_cmake \
	    -DRUCKS=ON -DRUCKS_SOPLEX=ON -DRucks_DIR=$(RUCKS_DIR) \
	    -DLPS=spx -DSOPLEX_DIR=$(CURDIR)/$(SOPLEX)/build \
	    -DSHARED=OFF \
	    -DGMP=OFF -DZIMPL=OFF -DPAPILO=OFF -DREADLINE=OFF \
	    -DIPOPT=OFF -DAMPL=OFF \
	    -DCMAKE_BUILD_TYPE=Release 2>&1 | tail -3
	cmake --build $(BUILD)/_cmake -j8 --target scip 2>&1 | tail -3
	@echo ""
	@echo "=== solving tiny MIP (bucket=scip + bucket=soplex) ==="
	$(BUILD)/_cmake/bin/scip -f $(BUILD)/tiny.mps | grep -B1 -A8 "Rucks counters"
	$(MAKE) restore

# rucks_instrument(TARGET libscip ...) instruments build-tree COPIES of the
# sources (not the originals), so unlike soplex's --inplace flow we don't
# need a git-checkout restore step. Do nothing here on purpose.
restore:
	@true

clean:
	rm -rf $(BUILD)
	cd $(SOPLEX) && rm -rf build 2>/dev/null || true
