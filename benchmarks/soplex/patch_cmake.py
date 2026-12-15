#!/usr/bin/env python3
"""Patch SoPlex CMakeLists.txt to include rucks runtime .c files (as .cpp).

Usage:  patch_cmake.py <soplex_dir> [<runtime_basename>...]
        patch_cmake.py soplex                              # default per-function flow
        patch_cmake.py soplex rucks_rt_soplex rucks_core   # bucket flow
"""
import os
import sys

soplex_dir = sys.argv[1]
names = sys.argv[2:] or ['rucks_rt', 'rucks_pf_rt']
cmake_path = os.path.join(soplex_dir, 'src', 'CMakeLists.txt')

# Rename .c files to .cpp (headers have extern "C" guards)
extra_sources = []
for name in names:
    c_path = os.path.join(soplex_dir, 'src', f'{name}.c')
    cpp_path = os.path.join(soplex_dir, 'src', f'{name}.cpp')
    if os.path.exists(c_path):
        os.rename(c_path, cpp_path)
        extra_sources.append(f'${{CMAKE_CURRENT_SOURCE_DIR}}/{name}.cpp')

if not extra_sources:
    sys.exit(0)

# Patch CMakeLists.txt to add sources
with open(cmake_path) as f:
    text = f.read()
extra = ' '.join(extra_sources)
for target in ['libsoplex-pic', 'libsoplex', 'libsoplexshared']:
    text = text.replace(
        f'add_library({target} STATIC ${{sources}})',
        f'add_library({target} STATIC ${{sources}} {extra})')
    text = text.replace(
        f'add_library({target} SHARED ${{sources}})',
        f'add_library({target} SHARED ${{sources}} {extra})')
with open(cmake_path, 'w') as f:
    f.write(text)
