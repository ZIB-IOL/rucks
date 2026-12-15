#!/usr/bin/env bash
# Build one Clarabel benchmark variant:
#   instrument.sh <variant> [rucks extra args...]
#   variant: base | direct | deferred
# Copies the clarabel submodule and the driver into build/<variant>/,
# instruments the clarabel copy (skipped for base), adds the explicit
# report() call (instrumented variants only), and cargo-builds --release.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
VARIANT="${1:?usage: instrument.sh <base|direct|deferred> [rucks args...]}"
shift || true
# Default to this repo's own venv rucks (ships the deferred Rust counting
# this benchmark measures); override with RUCKS=... to test another build.
RUCKS="${RUCKS:-$HERE/../../.venv/bin/rucks}"
BUILD="$HERE/build"
SRC="$HERE/clarabel"
DRIVER="$HERE/driver"
DEST="$BUILD/$VARIANT"

echo "================ Clarabel variant: $VARIANT ================"
rm -rf "$DEST"
mkdir -p "$DEST"

cp -R "$SRC" "$DEST/clarabel"
rm -rf "$DEST/clarabel/target"

if [ "$VARIANT" != "base" ]; then
  ( cd "$DEST/clarabel" && "$RUCKS" init src/ --force )
  ( cd "$DEST/clarabel" && "$RUCKS" inst src/ --inplace \
      --exclude rucks_rt.rs --exclude dense/fixed "$@" )
  # register the runtime as a module of the crate so the driver's
  # clarabel::rucks_rt::report() resolves
  printf '\npub mod rucks_rt;\n' >> "$DEST/clarabel/src/lib.rs"
fi

cp -R "$DRIVER" "$DEST/driver"
rm -rf "$DEST/driver/target"

if [ "$VARIANT" != "base" ]; then
  # The standalone Rust runtime has no atexit hook; the driver must call
  # report() explicitly. Add it just before main()'s closing brace.
  python3 "$HERE/add_report.py" "$DEST/driver/src/main.rs"
fi

( cd "$DEST/driver" && cargo build --release )
echo "  OK $DEST/driver/target/release/clarabel-driver"
