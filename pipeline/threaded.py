"""Version 3 - MULTITHREADING: identical to data_parallel.py (same chunks, same stages,
same merge) but the N workers are threads in ONE process instead of N processes.
multiprocessing.pool.ThreadPool is the threading-based twin of multiprocessing.Pool,
so swapping the pool class is the only change.
Usage: python pipeline/threaded.py [--workers 1 2 4 8] [--runs 3]"""
import argparse, csv, statistics
from collections import defaultdict
from multiprocessing.pool import ThreadPool

from common import RESULTS_CSV, ROOT
from data_parallel import benchmark, plot

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8])
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    benchmark("threaded", ThreadPool, a.workers, a.runs)

    # side-by-side plot with the process version, from results.csv
    times = defaultdict(lambda: defaultdict(list))
    with open(RESULTS_CSV, newline="") as f:
        for r in csv.DictReader(f):
            times[r["mode"]][int(r["num_workers"])].append(float(r["elapsed_seconds"]))
    curves = {label: {n: statistics.median(v) for n, v in sorted(times[mode].items())}
              for label, mode in [("multiprocessing", "data_parallel"), ("threading", "threaded")]
              if mode in times}
    plot(curves, f"{ROOT}/speedup_threads_vs_processes.png")
