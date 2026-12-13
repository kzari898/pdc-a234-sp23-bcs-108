#!/usr/bin/env python3
# mapper.py - Map step: emit (path, 1) for every request line.
# Adapted from the Appendix C starter: also accepts any HTTP method, and skips lines
# that do not match (malformed).
import re
import sys

PATTERN = re.compile(r'"[A-Z]+ (\S+) HTTP/[\d.]+"')

for line in sys.stdin:
    m = PATTERN.search(line)
    if m:
        print(f"{m.group(1)}\t1")
