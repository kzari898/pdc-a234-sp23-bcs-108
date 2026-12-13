#!/usr/bin/env python3
# reducer.py - Reduce step: sum the counts per path and print the top 20.
# (Works with Hadoop Streaming, or locally:  python mapper.py < log.txt | python reducer.py)
import sys
from collections import defaultdict

counts = defaultdict(int)
for line in sys.stdin:
    line = line.rstrip("\r\n")
    if not line:
        continue
    path, count = line.split("\t")
    counts[path] += int(count)

for path, c in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:20]:
    print(f"{path}\t{c}")
