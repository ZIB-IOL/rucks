# Rust miniz_oxide benchmark — instruments vendored miniz_oxide,
# uses a shared library built from the extern runtime for cross-crate
# counter sharing.

VENDOR_MINIZ = vendor/miniz_oxide/src
# Exclude rucks_rt.rs (runtime), lib.rs (mod decl), inflate/mod.rs (.min() false positive)
MINIZ_RS = $(shell find $(VENDOR_MINIZ) -name '*.rs' ! -name 'rucks_rt.rs' ! -path '*/lib.rs' ! -path '*/inflate/mod.rs')
BUILD = build

UNAME := $(shell uname)
ifeq ($(UNAME), Darwin)
  LIBNAME = librucks_rt.dylib
  LDFLAGS_SHARED = -dynamiclib -install_name $(CURDIR)/$(BUILD)/$(LIBNAME)
else
  LIBNAME = librucks_rt.so
  LDFLAGS_SHARED = -shared
endif

.PHONY: all run clean vendor restore

all: run

vendor:
	cargo vendor
	mkdir -p .cargo
	@echo '[source.crates-io]' > .cargo/config.toml
	@echo 'replace-with = "vendored-sources"' >> .cargo/config.toml
	@echo '' >> .cargo/config.toml
	@echo '[source.vendored-sources]' >> .cargo/config.toml
	@echo 'directory = "vendor"' >> .cargo/config.toml

# Build extern runtime as a shared library
$(BUILD)/$(LIBNAME): | $(BUILD)
	rucks init $(BUILD) --force -l c
	cd $(BUILD) && cc -O2 -fPIC $(LDFLAGS_SHARED) -lpthread \
	    -o $(LIBNAME) rucks_rt.c

$(BUILD):
	mkdir -p $@

run: restore $(BUILD)/$(LIBNAME)
	@# Generate Rust runtime (standalone, uses FFI via RUCKS_LIB)
	rucks init $(BUILD) --force -l rust
	cp $(BUILD)/rucks_rt.rs src/rucks_rt.rs
	cp $(BUILD)/rucks_rt.rs $(VENDOR_MINIZ)/rucks_rt.rs
	python3 add_mod_rucks_rt.py $(VENDOR_MINIZ)/lib.rs
	python3 update_checksums.py vendor/miniz_oxide
	@# Instrument
	rucks inst $(MINIZ_RS) src/main.rs --inplace --no-include
	python3 update_checksums.py vendor/miniz_oxide
	@# Build and run (link against shared lib)
	RUSTFLAGS="-L $(CURDIR)/$(BUILD) -l dylib=rucks_rt" \
	DYLD_LIBRARY_PATH="$(CURDIR)/$(BUILD)" \
	cargo run --release 2>&1
	@# Restore
	$(MAKE) restore

restore:
	@rucks clean 2>/dev/null || true
	@sed -i '' '/^mod rucks_rt;$$/d' $(VENDOR_MINIZ)/lib.rs 2>/dev/null || true
	@rm -f $(VENDOR_MINIZ)/rucks_rt.rs src/rucks_rt.rs
	@python3 update_checksums.py vendor/miniz_oxide 2>/dev/null || true

clean: restore
	cargo clean 2>/dev/null || true
	rm -rf $(BUILD)
