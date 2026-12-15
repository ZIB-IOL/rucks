BUILD     = build
SOPLEX    = soplex
SRCS      = $(shell find $(SOPLEX)/src -name '*.cpp' -o -name '*.hpp' | grep -v external)

.PHONY: all run run-bucket clean restore

all: run

$(BUILD):
	mkdir -p $@

$(BUILD)/bench.lp: gen_lp.py | $(BUILD)
	python3 gen_lp.py 500 300 > $@

run: $(BUILD)/bench.lp
	@# Generate rucks runtime
	rucks init $(SOPLEX)/src -l cpp --force
	@# Instrument in place
	rucks inst $(SRCS) -l cpp --per-function --inplace --no-include
	@# Inject rucks report calls before end of main()
	python3 inject_report.py $(SOPLEX)/src/soplexmain.cpp
	@# Patch CMake to include rucks_pf_rt
	python3 patch_cmake.py $(SOPLEX)
	@# Build with CMake
	cd $(SOPLEX) && cmake -B ../$(BUILD)/_cmake \
	    -DGMP=OFF -DMPFR=OFF -DBOOST=OFF \
	    -DCMAKE_BUILD_TYPE=Release \
	    -DCMAKE_CXX_FLAGS="-include $$(pwd)/src/rucks_rt.h -include $$(pwd)/src/rucks_pf_rt.h" \
	    2>&1 | tail -3
	cmake --build $(BUILD)/_cmake -j8 --target soplex 2>&1 | tail -5
	@echo ""
	@echo "=== solving 500x300 LP ==="
	$(BUILD)/_cmake/bin/soplex $(BUILD)/bench.lp
	@# Restore
	$(MAKE) restore

# Same flow but using bucket mode — counters land in a "soplex" bucket.
# A future SCIP-side driver could read this via rucks_loops("soplex").
run-bucket: $(BUILD)/bench.lp
	rucks init $(SOPLEX)/src -l cpp --bucket soplex --force
	rucks inst $(SRCS) -l cpp --bucket soplex --inplace --no-include
	python3 inject_report.py $(SOPLEX)/src/soplexmain.cpp 'rucks_core_report();'
	python3 patch_cmake.py $(SOPLEX) rucks_rt_soplex rucks_core
	cd $(SOPLEX) && cmake -B ../$(BUILD)/_cmake \
	    -DGMP=OFF -DMPFR=OFF -DBOOST=OFF \
	    -DCMAKE_BUILD_TYPE=Release \
	    -DCMAKE_CXX_FLAGS="-include $$(pwd)/src/rucks_rt_soplex.h" \
	    2>&1 | tail -3
	cmake --build $(BUILD)/_cmake -j8 --target soplex 2>&1 | tail -5
	@echo ""
	@echo "=== solving 500x300 LP (bucket=soplex) ==="
	$(BUILD)/_cmake/bin/soplex $(BUILD)/bench.lp
	$(MAKE) restore

restore:
	@rucks clean 2>/dev/null || true
	@cd $(SOPLEX) && git checkout -- . 2>/dev/null || true
	@rm -f $(SOPLEX)/src/rucks_rt.h $(SOPLEX)/src/rucks_rt.c \
	       $(SOPLEX)/src/rucks_rt.cpp $(SOPLEX)/src/rucks_pf_rt.h \
	       $(SOPLEX)/src/rucks_pf_rt.c $(SOPLEX)/src/rucks_pf_rt.cpp \
	       $(SOPLEX)/src/rucks_rt_soplex.h $(SOPLEX)/src/rucks_rt_soplex.c \
	       $(SOPLEX)/src/rucks_rt_soplex.cpp $(SOPLEX)/src/rucks_core.h \
	       $(SOPLEX)/src/rucks_core.c $(SOPLEX)/src/rucks_core.cpp

clean: restore
	rm -rf $(BUILD)
