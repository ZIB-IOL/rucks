#!/usr/bin/env python3
"""Append `mod rucks_rt;` to the end of a Rust lib.rs file."""
import sys

path = sys.argv[1]
with open(path, 'r') as f:
    content = f.read()

if 'mod rucks_rt' in content:
    sys.exit(0)

with open(path, 'a') as f:
    f.write('\nmod rucks_rt;\n')
