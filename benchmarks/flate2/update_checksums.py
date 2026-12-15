#!/usr/bin/env python3
"""Update .cargo-checksum.json for a vendored crate after modifying sources."""
import hashlib
import json
import os
import sys

crate_dir = sys.argv[1]
checksum_path = os.path.join(crate_dir, '.cargo-checksum.json')

with open(checksum_path) as f:
    cs = json.load(f)

for dirpath, _, filenames in os.walk(os.path.join(crate_dir, 'src')):
    for filename in filenames:
        filepath = os.path.join(dirpath, filename)
        relpath = os.path.relpath(filepath, crate_dir)
        with open(filepath, 'rb') as f:
            cs['files'][relpath] = hashlib.sha256(f.read()).hexdigest()

with open(checksum_path, 'w') as f:
    json.dump(cs, f)
