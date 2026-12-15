BUILD   = build
STB     = stb
CC     ?= cc
CFLAGS  = -O2

.PHONY: all run clean

all: $(BUILD)/demo_pf

$(BUILD):
	mkdir -p $@

# Copy sources into build dir
$(BUILD)/demo.c: demo.c | $(BUILD)
	cp $< $@

$(BUILD)/stb_image.h: $(STB)/stb_image.h | $(BUILD)
	cp $< $@

$(BUILD)/stb_image_write.h: $(STB)/stb_image_write.h | $(BUILD)
	cp $< $@

# Generate rucks runtime
$(BUILD)/rucks_rt.h: | $(BUILD)
	rucks init $(BUILD) -l c --force

# Instrument — include .h files with -l c since stb is header-only
$(BUILD)/.instrumented: $(BUILD)/demo.c $(BUILD)/stb_image.h $(BUILD)/stb_image_write.h
	cd $(BUILD) && rucks inst demo.c stb_image.h stb_image_write.h \
	    -l c --per-function --inplace --no-include
	touch $@

# Compile
$(BUILD)/demo_pf: $(BUILD)/.instrumented $(BUILD)/rucks_rt.h
	cd $(BUILD) && $(CC) $(CFLAGS) -include rucks_rt.h -include rucks_pf_rt.h \
	    -o demo_pf demo.c rucks_rt.c rucks_pf_rt.c -lm -lpthread

run: $(BUILD)/demo_pf
	$(BUILD)/demo_pf

clean:
	rm -rf $(BUILD)
