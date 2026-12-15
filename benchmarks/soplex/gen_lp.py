#!/usr/bin/env python3
"""Generate a random LP instance in .lp format for benchmarking."""
import random
import sys

n_vars = int(sys.argv[1]) if len(sys.argv) > 1 else 500
n_cons = int(sys.argv[2]) if len(sys.argv) > 2 else 300
density = 0.3
seed = 42

random.seed(seed)

print("minimize")
obj_terms = []
for j in range(n_vars):
    coeff = round(random.uniform(1, 100), 2)
    obj_terms.append(f"{coeff} x{j}")
print("  obj: " + " + ".join(obj_terms))

print("subject to")
for i in range(n_cons):
    terms = []
    for j in range(n_vars):
        if random.random() < density:
            coeff = round(random.uniform(-10, 10), 2)
            terms.append(f"{coeff:+g} x{j}")
    if not terms:
        terms.append(f"1 x{random.randint(0, n_vars-1)}")
    rhs = round(random.uniform(-50, 50), 2)
    print(f"  c{i}: {' '.join(terms)} >= {rhs}")

print("bounds")
for j in range(n_vars):
    print(f"  0 <= x{j} <= 100")
print("end")
