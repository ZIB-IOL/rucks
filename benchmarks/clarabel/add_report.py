#!/usr/bin/env python3
"""Append `clarabel::rucks_rt::report();` before main()'s closing brace.

The standalone Rust runtime has no atexit hook, so an instrumented build
must call report() explicitly at the end of main(). The base build omits it
(no runtime to call), which is what lets bench.py compare like for like.
"""
import sys

path = sys.argv[1]
text = open(path).read()
if "rucks_rt::report()" in text:
    sys.exit(0)
body = text.rstrip()
if not body.endswith("}"):
    sys.exit(f"ERROR: {path} does not end with main()'s closing brace")
body = body[:-1].rstrip() + "\n    clarabel::rucks_rt::report();\n}\n"
open(path, "w").write(body)
