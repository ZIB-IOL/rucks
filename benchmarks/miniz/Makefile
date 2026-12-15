BUILD   = build
MINIZ   = miniz
CC     ?= cc
CFLAGS  = -O2

MINIZ_SRCS = miniz.c miniz_tdef.c miniz_tinfl.c miniz_zip.c
MINIZ_HDRS = miniz.h miniz_common.h miniz_tdef.h miniz_tinfl.h miniz_zip.h

.PHONY: all run clean

all: $(BUILD)/demo_pf

$(BUILD):
	mkdir -p $@

# Copy sources into build dir
$(BUILD)/%.c: $(MINIZ)/%.c | $(BUILD)
	cp $< $@

$(BUILD)/%.h: $(MINIZ)/%.h | $(BUILD)
	cp $< $@

$(BUILD)/demo.c: demo.c | $(BUILD)
	cp $< $@

$(BUILD)/miniz_export.h: | $(BUILD)
	echo '#define MINIZ_EXPORT' > $@

# Generate rucks runtime
$(BUILD)/rucks_rt.h: | $(BUILD)
	rucks init $(BUILD) -l c --force

# Instrument all C sources and generate per-function header
$(BUILD)/.instrumented: $(addprefix $(BUILD)/,$(MINIZ_SRCS) $(MINIZ_HDRS) demo.c miniz_export.h)
	cd $(BUILD) && rucks inst $(MINIZ_SRCS) demo.c --per-function --inplace --no-include
	touch $@

# Compile
$(BUILD)/demo_pf: $(BUILD)/.instrumented $(BUILD)/rucks_rt.h
	cd $(BUILD) && $(CC) $(CFLAGS) -include rucks_rt.h -include rucks_pf_rt.h \
	    -o demo_pf demo.c $(MINIZ_SRCS) rucks_rt.c rucks_pf_rt.c -lpthread

run: $(BUILD)/demo_pf
	$(BUILD)/demo_pf

clean:
	rm -rf $(BUILD)
