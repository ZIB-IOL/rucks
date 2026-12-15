#!/usr/bin/env python3
"""Inject rucks report calls before the last closing brace of a C/C++ file.

Usage:  inject_report.py <file> [<call>...]
        inject_report.py soplexmain.cpp                          # default: per-function flow
        inject_report.py soplexmain.cpp 'rucks_report();'        # bucket flow
"""
import sys

path = sys.argv[1]
calls = sys.argv[2:] or ['rucks_report();', 'rucks_pf_report();']

with open(path) as f:
    lines = f.readlines()

# Find the last '}' line (end of main)
i = len(lines) - 1
while i >= 0 and '}' not in lines[i]:
    i -= 1

lines.insert(i, '   ' + ' '.join(calls) + '\n')

with open(path, 'w') as f:
    f.writelines(lines)
