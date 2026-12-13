"""Draw the copy/compute timeline of async.cu from the Nsight Systems GPU trace
(gpu/results/async_prof_cuda_gpu_trace.csv, made on Kaggle by `nsys stats -r cuda_gpu_trace`).
Top: last repetition of the 1-stream baseline. Bottom: last repetition with 4 streams.
Usage: python gpu/plot_nsys.py"""
import csv, os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
rows = list(csv.DictReader(open(os.path.join(RES, "async_prof_cuda_gpu_trace.csv"))))
ops = [(int(r["Start (ns)"]) / 1e6, int(r["Duration (ns)"]) / 1e6, r["Strm"],
        "H2D copy" if "Host-to-Device" in r["Name"] else "D2H copy" if "Device-to-Host" in r["Name"] else "kernel")
       for r in rows]
ops.sort()
one = [o for o in ops if o[2] == ops[0][2]]  # baseline runs first, on its own stream
multi = [o for o in ops if o[2] != one[0][2]]
groups = {"1 stream (no overlap)": one[-3:], "4 streams (bands overlap)": multi[-12:]}

colors = {"H2D copy": "C0", "kernel": "C1", "D2H copy": "C2"}
fig, axes = plt.subplots(2, 1, figsize=(9, 3.6), sharex=True)
for ax, (title, g) in zip(axes, groups.items()):
    t0 = g[0][0]
    streams = sorted({o[2] for o in g}, key=int)
    for s, d, st, kind in g:
        ax.broken_barh([(s - t0, d)], (streams.index(st) - 0.35, 0.7), color=colors[kind])
    end = max(s + d for s, d, _, _ in g) - t0
    ax.set(yticks=range(len(streams)), yticklabels=[f"stream {x}" for x in streams])
    ax.set_title(f"{title}: {end:.2f} ms total", fontsize=9, loc="left")
    ax.invert_yaxis()
axes[-1].set_xlabel("ms (Nsight Systems GPU trace, Tesla T4)")
for k, c in colors.items():
    axes[1].bar(0, 0, color=c, label=k)
axes[1].legend(loc="center right", fontsize=8)
fig.tight_layout()
out = os.path.join(RES, "async_timeline.png")
fig.savefig(out, dpi=150)
print(f"wrote {out}")
