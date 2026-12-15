---
title: Real-World Benchmarks
---

# Real-World Benchmarks

rucks has been tested on real libraries across C, C++, Rust, and Python. These benchmarks demonstrate that rucks scales to large codebases and produces meaningful work profiles with zero manual annotation.

## miniz (C, per-function)

[miniz](https://github.com/richgel999/miniz) — single-file zlib-replacement compression library.

**Workload:** Compress and decompress 1 MB of text-like data.
**331 instrumentation sites, 43 functions tracked.**

```
RUCKS_PFLOOPS_tdefl_find_match=7202437       ← LZ77 hash chain search
RUCKS_PFLOOPS_tdefl_compress_normal=1132383  ← main compression loop
RUCKS_PFLOOPS_tinfl_decompress=638017        ← Huffman decoding (decompress)
RUCKS_PFLOOPS_mz_adler32=131261              ← Adler-32 checksum
RUCKS_PFLOOPS_tdefl_compress_lz_codes=83807  ← Huffman encoding
RUCKS_PFLOOPS_tdefl_optimize_huffman_table=5263
RUCKS_PFLOOPS_tdefl_radix_sort_syms=5883
RUCKS_PFLOOPS_tdefl_start_dynamic_block=1578
RUCKS_PFLOOPS_tdefl_calculate_minimum_redundancy=1130
RUCKS_PFLOOPS_tdefl_huffman_enforce_max_code_size=384
RUCKS_PFLOOPS_tdefl_flush_block=11
RUCKS_PFLOOPS_mz_deflate=1
RUCKS_PFLOOPS_main=200498
```

`tdefl_find_match` dominates with 7.2M iterations — the LZ77 hash chain search that finds repeated byte sequences. This is the classic bottleneck in deflate compression.

## stb_image (C, per-function)

[stb_image](https://github.com/nothings/stb) — single-header image loader (part of the stb collection).

**Workload:** Encode a 1024x1024 RGB image to PNG in memory, then decode it back.
**563 instrumentation sites, 92 functions tracked.**

```
RUCKS_PFLOOPS_stbiw__zlib_countm=42520737     ← match-length counting (compress)
RUCKS_PFLOOPS_stbi_zlib_compress=37156358      ← zlib compression main loop
RUCKS_PFLOOPS_stbiw__encode_png_line=15725568  ← PNG row filtering
RUCKS_PFLOOPS_stbi_write_png_to_mem=15734784   ← PNG write orchestration
RUCKS_PFLOOPS_stbiw__zlib_bitrev=11739838      ← Huffman bit reversal
RUCKS_PFLOOPS_stbi__parse_huffman_block=4032995 ← Huffman decoding (decompress)
RUCKS_PFLOOPS_stbi__create_png_image_raw=3145732 ← pixel reconstruction
RUCKS_PFLOOPS_stbiw__crc32=2292178              ← CRC-32 checksum
RUCKS_PFLOOPS_stbiw__zlib_flushf=2292147        ← output flushing
RUCKS_PFLOOPS_stbi__fill_bits=2292148            ← bit buffer refills
RUCKS_PFLOOPS_stbi__zbuild_huffman=1724
RUCKS_PFLOOPS_main=1049600
```

The encode path dominates — `stbiw__zlib_countm` at 42.5M iterations is the match-finding inner loop, analogous to miniz's `tdefl_find_match`.

## SoPlex (C++, per-function)

[SoPlex](https://github.com/scipopt/soplex) — simplex-based LP solver from ZIB.

**Workload:** Solve a random 500x300 LP instance (2326 simplex iterations).
**2887 instrumentation sites, 386 functions tracked.**

```
RUCKS_PFLOOPS_vSolveUright=27030664      ← upper triangular solve (FTRAN)
RUCKS_PFLOOPS_updateRow=17058648          ← row update in LU factorization
RUCKS_PFLOOPS_vSolveLright=13003029       ← lower triangular solve
RUCKS_PFLOOPS_solveLleftNoNZ=12265775    ← left solve w/o nonzero tracking
RUCKS_PFLOOPS_forestUpdate=11396269       ← Forest-Tomlin LU update
RUCKS_PFLOOPS_solveLleftForest=5589796   ← forest kernel in BTRAN
RUCKS_PFLOOPS_colSingletons=3781956       ← singleton column processing
RUCKS_PFLOOPS_eliminatePivot=3729038      ← pivot elimination in LU
RUCKS_PFLOOPS_solveUleft=1947706          ← upper triangular left solve
RUCKS_PFLOOPS_remaxCol=1802365            ← column reallocation
RUCKS_PFLOOPS_selectPivots=1033051        ← pivot selection
RUCKS_PFLOOPS_readLPF=996492              ← LP file parsing
```

Linear algebra completely dominates — `vSolveUright` (forward substitution in the basis factorization) at 27M iterations is the single biggest hotspot. The top 5 functions are all LU factorization/solve operations, accounting for >80% of all loop work.

## miniz_oxide (Rust, global)

[miniz_oxide](https://crates.io/crates/miniz_oxide) — pure Rust port of miniz. Direct comparison with the C benchmark above.

**Workload:** Same 1 MB text-like data, compress and decompress.
**224 instrumentation sites across vendored miniz_oxide source.**

```
RUCKS_LOOPS=30568237
RUCKS_FUNCS=3451427
RUCKS_TOTAL=34019664
```

30.5M loop iterations vs C miniz's ~9.4M (sum of per-function) for the same algorithm and data. The difference reflects Rust's iterator patterns, bounds checking, and different loop structuring in the port.

## difflib (Python, global)

Python's stdlib `difflib` module — sequence matching and unified diff generation.

**Workload:** Compare two 2000-line documents with ~10% differences using SequenceMatcher and unified_diff.
**117 instrumentation sites.**

```
RUCKS_LOOPS=90242
RUCKS_FUNCS=945
RUCKS_TOTAL=91187
```

90K loop iterations for the LCS-based sequence matching algorithm. The ratio of loops to function calls (95:1) shows the algorithm is loop-dominated — most of the work is in the inner matching loops, not function call overhead.

## Running the benchmarks

```bash
git submodule update --init   # fetch C library sources
./benchmarks/run_all.sh       # run all benchmarks
```

Or individually:

```bash
make -C benchmarks/miniz run       # C — compression (per-function)
make -C benchmarks/stb_image run   # C — PNG encode/decode (per-function)
make -C benchmarks/soplex run      # C++ — LP solver (per-function)
make -C benchmarks/flate2 run      # Rust — compression (global)
make -C benchmarks/difflib run     # Python — text diff (global)
```
