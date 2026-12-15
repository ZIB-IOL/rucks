BUILD    = build
DIFFLIB  = $(shell python3 -c "import difflib; print(difflib.__file__)")

.PHONY: all run clean

all: run

$(BUILD):
	mkdir -p $@

run: | $(BUILD)
	@# Copy sources into build dir
	cp $(DIFFLIB) $(BUILD)/difflib.py
	cp demo.py $(BUILD)/demo.py
	@# Generate runtime and instrument
	rucks init $(BUILD) -l python --force
	cd $(BUILD) && rucks inst difflib.py demo.py --inplace --no-include
	@# Manually add import (rucks auto-import misplaces it in multi-line docstrings)
	cd $(BUILD) && sed -i '' '1s/^/from rucks_rt import loop_inc, func_inc\n/' difflib.py
	cd $(BUILD) && sed -i '' '1s/^/from rucks_rt import loop_inc, func_inc\n/' demo.py
	@# Run
	cd $(BUILD) && python3 demo.py

clean:
	rm -rf $(BUILD)
