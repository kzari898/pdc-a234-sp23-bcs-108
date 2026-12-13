"""Version 2 - TASK / PIPELINE parallelism: the data is NOT split across workers;
the STAGES are. Three processes connected by queues (producer -> consumer):

    [Parse] --q1--> [Filter/Transform] --q2--> [Aggregate] --> result

Parse reads log.txt chunk by chunk, so while chunk i is being aggregated, chunk i+1
is being filtered and chunk i+2 parsed. Every stage records (chunk, start, end) so the
overlap can be measured and drawn (pipeline_trace.csv, pipeline_gantt.png).
Usage: python pipeline/pipeline.py [--chunk 10000] [--runs 3]"""
import argparse, csv, itertools, statistics, time
from multiprocessing import Process, Queue

from common import (LOG, ROOT, aggregate, filter_transform, new_acc, parse, save_results,
                    sequential, write_summary)

DONE = None  # end-of-stream marker


def parse_stage(path, chunk, q_out, q_trace):
    trace = []
    with open(path) as f:
        for i in itertools.count():
            lines = [l.rstrip("\n") for l in itertools.islice(f, chunk)]
            if not lines:
                break
            t = time.time()
            recs = parse(lines)
            trace.append(("parse", i, t, time.time()))
            q_out.put((i, len(lines), recs))
    q_out.put(DONE)
    q_trace.put(trace)


def filter_stage(q_in, q_out, q_trace):
    trace = []
    while (item := q_in.get()) is not DONE:
        i, n, recs = item
        t = time.time()
        out = filter_transform(recs)
        trace.append(("filter", i, t, time.time()))
        q_out.put((i, n, out))
    q_out.put(DONE)
    q_trace.put(trace)


def aggregate_stage(q_in, q_result, q_trace):
    trace, acc = [], new_acc()
    while (item := q_in.get()) is not DONE:
        i, n, recs = item
        t = time.time()
        aggregate(recs, acc)
        acc["lines"] += n
        trace.append(("aggregate", i, t, time.time()))
    q_result.put(acc)
    q_trace.put(trace)


def run(chunk, path=LOG):
    q1, q2, q_res, q_trace = Queue(maxsize=8), Queue(maxsize=8), Queue(), Queue()
    procs = [Process(target=parse_stage, args=(path, chunk, q1, q_trace)),
             Process(target=filter_stage, args=(q1, q2, q_trace)),
             Process(target=aggregate_stage, args=(q2, q_res, q_trace))]
    t0 = time.perf_counter()
    for p in procs:
        p.start()
    acc = q_res.get()
    traces = [e for _ in procs for e in q_trace.get()]
    for p in procs:
        p.join()
    return time.perf_counter() - t0, acc, traces


def overlap(traces):
    """Share of the busy time during which >=2 and all 3 stages were working at once."""
    # on equal timestamps a start must come before an end
    events = sorted([(s, 1) for _, _, s, _ in traces] + [(e, -1) for _, _, _, e in traces],
                    key=lambda ev: (ev[0], -ev[1]))
    busy = {1: 0.0, 2: 0.0, 3: 0.0}
    active, last = 0, events[0][0]
    for t, d in events:
        if active:
            busy[min(active, 3)] += t - last
        active, last = active + d, t
    total = sum(busy.values())
    return (busy[2] + busy[3]) / total, busy[3] / total


def save_trace(traces, out_csv, out_png):
    t0 = min(s for _, _, s, _ in traces)
    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["stage", "chunk", "start_s", "end_s"])
        for st, i, s, e in sorted(traces, key=lambda r: r[2]):
            w.writerow([st, i, round(s - t0, 5), round(e - t0, 5)])
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    stages = ["parse", "filter", "aggregate"]
    fig, ax = plt.subplots(figsize=(8, 2.6))
    for y, st in enumerate(stages):
        bars = [(s - t0, e - s) for x, i, s, e in traces if x == st]
        ax.broken_barh(bars, (y - 0.35, 0.7), facecolors=f"C{y}", edgecolor="white", linewidth=0.3)
    ax.set(yticks=range(3), yticklabels=stages, xlabel="seconds since first stage started",
           title="Pipeline stages working on different chunks at the same time")
    ax.invert_yaxis()
    fig.tight_layout()
    fig.savefig(out_png, dpi=150)
    print(f"wrote {out_csv}, {out_png}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--chunk", type=int, default=10_000, help="lines per chunk")
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()

    sequential()  # untimed warm-up: the first run is slow while the CPU clocks up
    base_t = []
    for _ in range(a.runs):
        t = time.perf_counter()
        ref = sequential()
        base_t.append(time.perf_counter() - t)

    rows, pipe_t = [], []
    for r in range(1, a.runs + 1):
        el, acc, traces = run(a.chunk)
        assert (acc["status"], acc["per_ip"]) == (ref["status"], ref["per_ip"]), "pipeline != baseline"
        pipe_t.append(el)
        rows.append((3, r, el, acc["lines"] / el))
    rows += [(1, r, t, ref["lines"] / t) for r, t in enumerate(base_t, 1)]
    save_results("pipeline", rows)  # num_workers=1 rows are the single-process baseline

    b, p = statistics.median(base_t), statistics.median(pipe_t)
    ge2, all3 = overlap(traces)
    print(f"single-process baseline: {b:.3f} s  {ref['lines'] / b:,.0f} lines/s")
    print(f"3-stage pipeline:        {p:.3f} s  {acc['lines'] / p:,.0f} lines/s  ({b / p:.2f}x)")
    print(f"overlap: >=2 stages busy {ge2:.0%} of busy time, all 3 busy {all3:.0%}")
    for st in ("parse", "filter", "aggregate"):
        print(f"  {st:9s} total busy {sum(e - s for x, _, s, e in traces if x == st):.3f} s")
    write_summary("pipeline", 3, p, acc)
    save_trace(traces, f"{ROOT}/pipeline_trace.csv", f"{ROOT}/pipeline_gantt.png")
