"""difflib benchmark — work profiling with rucks."""
import sys
import random

# Will be instrumented in the build dir
sys.path.insert(0, ".")
import difflib
import rucks_rt

# Generate two large-ish texts that are similar but not identical
random.seed(42)
words = ["the", "quick", "brown", "fox", "jumps", "over", "lazy", "dog",
         "and", "then", "runs", "back", "to", "start", "again", "while"]

def generate_text(n_lines, seed):
    random.seed(seed)
    lines = []
    for _ in range(n_lines):
        n_words = random.randint(3, 12)
        line = " ".join(random.choice(words) for _ in range(n_words))
        lines.append(line)
    return lines

# Two versions of a 2000-line "document" with ~10% differences
a = generate_text(2000, seed=42)
b = list(a)  # copy
# Modify ~10% of lines
random.seed(99)
for i in random.sample(range(len(b)), 200):
    b[i] = " ".join(random.choice(words) for _ in range(random.randint(3, 12)))

# Run SequenceMatcher (the LCS / edit distance core)
sm = difflib.SequenceMatcher(None, a, b)
opcodes = sm.get_opcodes()

# Also generate unified diff
diff = list(difflib.unified_diff(a, b, lineterm=""))

print(f"lines_a:    {len(a)}", file=sys.stderr)
print(f"lines_b:    {len(b)}", file=sys.stderr)
print(f"opcodes:    {len(opcodes)}", file=sys.stderr)
print(f"diff_lines: {len(diff)}", file=sys.stderr)
print(f"ratio:      {sm.ratio():.3f}", file=sys.stderr)
print(file=sys.stderr)

print("=== global counters ===", file=sys.stderr)
rucks_rt.report()
