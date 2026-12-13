"""Version 1 - DATA parallelism: split log.txt into N byte-range chunks, each worker
process runs the whole Parse -> Filter -> Aggregate on its chunk, root merges.
Usage: python pipeline/data_parallel.py [--workers 1 2 4 8] [--runs 3]"""
import argparse, statistics, time
from multiprocessing import Pool

from common import LOG, ROOT, byte_ranges, merge, process_range, save_results, write_summary


def run(n, pool_cls=Pool, path=LOG):
    t0 = time.perf_counter()  # wall clock includes starting the workers
    with pool_cls(n) as pool:
        partials = pool.map(process_range, [(path, s, e) for s, e in byte_ranges(path, n)])
    acc = merge(partials)
    return time.perf_counter() - t0, acc


def benchmark(mode, pool_cls, workers, runs):
    rows, medians, ref = [], {}, None
    run(workers[0], pool_cls)  # untimed warm-up: the first run is slow while the CPU clocks up
    for n in workers:
        times = []
        for r in range(1, runs + 1):
            el, acc = run(n, pool_cls)
            # every N must give exactly the same answer as N=1
            assert ref is None or (acc["status"], acc["per_ip"]) == ref, f"N={n} mismatch"
            ref = ref or (acc["status"], acc["per_ip"])
            times.append(el)
            rows.append((n, r, el, acc["lines"] / el))
        medians[n] = statistics.median(times)
    save_results(mode, rows)

    base = medians[workers[0]]
    print(f"\n{mode}: workers  median_s  speedup  efficiency")
    for n in workers:
        s = base / medians[n]
        print(f"{'':{len(mode)}}  {n:7d}  {medians[n]:8.3f}  {s:7.2f}  {s / n:9.0%}")
    best = min(workers, key=medians.get)
    write_summary(mode, best, medians[best], acc)
    return medians


def plot(results, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5, 3.5))
    for label, med in results.items():
        ns = list(med)
        ax.plot(ns, [med[ns[0]] / med[n] for n in ns], "o-", label=label)
    ax.plot(ns, ns, "--", color="gray", label="ideal (linear)")
    ax.set(xlabel="workers (N)", ylabel="speedup vs N=1", xticks=ns, title="Log pipeline speedup")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out, dpi=150)
    print(f"wrote {out}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8])
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    med = benchmark("data_parallel", Pool, a.workers, a.runs)
    plot({"multiprocessing": med}, f"{ROOT}/speedup_data_parallel.png")
