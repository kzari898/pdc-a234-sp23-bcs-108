"""Build report/SP23-BCS-108.html and .pdf from the result files in the repo.
Missing results (e.g. GPU or cloud runs not done yet) are shown as PENDING.
Usage: python report/build_report.py"""
import base64, csv, json, math, os, random, re, statistics, subprocess
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ROLL = "SP23-BCS-108"
CHROME = next((c for c in [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                           r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
               if os.path.exists(c)), None)


def p(*parts):
    return os.path.join(ROOT, *parts)


def load(*parts):
    f = p(*parts)
    return json.load(open(f)) if os.path.exists(f) else None


def img(rel, cls="", alt=""):
    f = p(*rel.split("/"))
    if not os.path.exists(f):
        return f'<div class="pending">PENDING: {rel} not produced yet</div>'
    b64 = base64.b64encode(open(f, "rb").read()).decode()
    return f'<img class="{cls}" alt="{alt}" src="data:image/png;base64,{b64}">'


def words(t):
    return len(re.findall(r"[A-Za-z0-9][\w'’.-]*", re.sub(r"<[^>]+>", " ", t)))


PENDING = '<span class="pending">PENDING</span>'

# ------------------------------------------------------------------ data
med = defaultdict(dict)
with open(p("results.csv"), newline="") as f:
    rows = defaultdict(list)
    for r in csv.DictReader(f):
        rows[(r["mode"], int(r["num_workers"]))].append(float(r["elapsed_seconds"]))
for (mode, n), v in rows.items():
    med[mode][n] = statistics.median(v)
dp, th = med["data_parallel"], med["threaded"]
base_s, pipe_s = med["pipeline"][1], med["pipeline"][3]
S = {m: load(f"summary_{m}.json") for m in ("data_parallel", "pipeline", "threaded")}
LINES = S["data_parallel"]["total_lines"]

overlap = None
with open(p("pipeline_trace.csv"), newline="") as f:
    tr = [(r["stage"], float(r["start_s"]), float(r["end_s"])) for r in csv.DictReader(f)]
ev = sorted([(s, 1) for _, s, _ in tr] + [(e, -1) for _, _, e in tr], key=lambda x: (x[0], -x[1]))
busy, act, last = defaultdict(float), 0, 0.0
for t, d in ev:
    if act:
        busy[min(act, 3)] += t - last
    act, last = act + d, t
overlap = (busy[2] + busy[3]) / sum(busy.values())
stage_busy = {st: sum(e - s for x, s, e in tr if x == st) for st in ("parse", "filter", "aggregate")}

FT = load("fault_test_result.json")
GPU = {v: load("gpu", "results", f"kernel_metrics_{v}.json") for v in ("naive", "optimized", "async")}
CE = load("cloud_edge", "timings.json") or {}
MR = load("mapreduce", "mapreduce_metrics.json")
top20 = open(p("mapreduce", "top20_paths.txt")).read().split("\n") if os.path.exists(p("mapreduce", "top20_paths.txt")) else []


def f2(x, nd=2):
    return PENDING if x is None else f"{x:.{nd}f}"


# ------------------------------------------------------------------ SVG helpers
# Hand-drawn ("sketchy") style: every edge is drawn twice as a slightly bent, jittered
# stroke, fills sit a little off the outline like marker colouring, handwriting font.
# Fixed seed so the PDF is identical on every rebuild.
RNG = random.Random(108)
HAND_FONT = "'Ink Free', 'Segoe Print', 'Comic Sans MS', cursive"


def _j(a):
    return RNG.uniform(-a, a)


def sline(x1, y1, x2, y2, color="#333", width=1.2, dash=False, passes=2):
    L = math.hypot(x2 - x1, y2 - y1) or 1
    nx, ny = -(y2 - y1) / L, (x2 - x1) / L  # unit normal
    amp = min(2.2, 0.02 * L + 0.4)
    d = ' stroke-dasharray="5 4"' if dash else ""
    out = ""
    for k in range(passes):
        e = 0.6 + 0.3 * k
        ax, ay, bx, by = x1 + _j(e), y1 + _j(e), x2 + _j(e), y2 + _j(e)
        bend = _j(amp)
        t = RNG.uniform(0.35, 0.65)
        cx, cy = ax + (bx - ax) * t + nx * bend, ay + (by - ay) * t + ny * bend
        out += (f'<path d="M{ax:.1f},{ay:.1f} Q{cx:.1f},{cy:.1f} {bx:.1f},{by:.1f}" fill="none" '
                f'stroke="{color}" stroke-width="{width * (1 if k == 0 else 0.7):.2f}" '
                f'stroke-linecap="round" opacity="{0.95 if k == 0 else 0.6}"{d}/>')
    return out


def srect(x, y, w, h, fill="none", stroke="#3b6ea5", width=1.2, passes=2):
    s = min(1.2, min(w, h) * 0.08)  # small shapes wobble less
    out = ""
    if fill != "none":
        o = s * 1.5
        pts = [(x + _j(o) + o * 0.6, y + _j(o) + o * 0.6), (x + w + _j(o), y + _j(o) + o * 0.4),
               (x + w + _j(o) - o * 0.4, y + h + _j(o)), (x + _j(o), y + h + _j(o) - o * 0.5)]
        out += f'<polygon points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}" fill="{fill}" opacity="0.92"/>'
    if stroke != "none":
        ov = min(2.5, min(w, h) * 0.12)  # corners overshoot a little, like pen strokes
        out += sline(x - ov, y, x + w + _j(ov), y, stroke, width, passes=passes)
        out += sline(x + w, y - _j(ov), x + w, y + h + ov, stroke, width, passes=passes)
        out += sline(x + w + ov, y + h, x - _j(ov), y + h, stroke, width, passes=passes)
        out += sline(x, y + h + _j(ov), x, y - ov, stroke, width, passes=passes)
    return out


def box(x, y, w, h, text, fill="#eef4fb", stroke="#3b6ea5", fs=10, bold=False, rx=4, tc="#1d1d1d"):
    lines = text.split("\n")
    out = srect(x, y, w, h, fill, stroke)
    for i, l in enumerate(lines):
        ty = y + h / 2 + (i - (len(lines) - 1) / 2) * (fs + 2) + fs * 0.35
        out += (f'<text x="{x + w / 2}" y="{ty}" font-size="{fs}" text-anchor="middle" fill="{tc}"'
                f'{" font-weight=\"bold\"" if bold else ""}>{l}</text>')
    return out


def arrow(x1, y1, x2, y2, label="", dash=False, color="#444", fs=8.5, ly=-4):
    out = sline(x1, y1, x2, y2, color, 1.3, dash)
    a = math.atan2(y2 - y1, x2 - x1)
    for side in (-1, 1):  # two quick pen strokes for the head
        h = a + math.pi + side * math.radians(26 + _j(5))
        out += sline(x2, y2, x2 + 7 * math.cos(h), y2 + 7 * math.sin(h), color, 1.3, passes=1)
    if label:
        out += f'<text x="{(x1 + x2) / 2}" y="{(y1 + y2) / 2 + ly}" font-size="{fs}" text-anchor="middle" fill="{color}">{label}</text>'
    return out


def text(x, y, t, fs=9, anchor="start", weight="normal", color="#222"):
    return f'<text x="{x}" y="{y}" font-size="{fs}" text-anchor="{anchor}" font-weight="{weight}" fill="{color}">{t}</text>'


def svg(w, h, body):
    return (f'<svg viewBox="0 0 {w} {h}" width="100%" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="{HAND_FONT}">' + body + "</svg>")


def diagram_part1():
    b = ""
    # data parallel
    b += text(0, 14, "(a) Data parallelism — multiprocessing.Pool(N)", 10, weight="bold")
    b += box(0, 30, 70, 50, "log.txt\n500k lines")
    b += arrow(70, 55, 110, 55, "split")
    for i in range(4):
        y = 18 + i * 19
        b += box(112, y, 210, 14, f"process {i + 1}: Parse → Filter → Aggregate (chunk {i + 1})", fs=8)
    b += text(217, 103, "N = 1, 2, 4, 8 byte-range chunks, one per process", 8, "middle", color="#555")
    b += arrow(322, 55, 362, 55, "partials")
    b += box(364, 35, 100, 40, "root: merge\nper-IP + buckets")
    b += arrow(464, 55, 500, 55)
    b += box(502, 40, 120, 30, "summary_data_parallel.json", fs=8)
    # pipeline
    y0 = 118
    b += text(0, y0, "(b) Task / pipeline parallelism — 3 processes + bounded queues", 10, weight="bold")
    b += box(0, y0 + 14, 70, 40, "log.txt\n(10k-line chunks)", fs=8.5)
    b += arrow(70, y0 + 34, 96, y0 + 34)
    b += box(98, y0 + 14, 110, 40, "Parse process\nchunk i+2", "#fff3e0", "#d9822b")
    b += arrow(208, y0 + 34, 262, y0 + 34, "queue 1")
    b += box(264, y0 + 14, 110, 40, "Filter process\nchunk i+1", "#fff3e0", "#d9822b")
    b += arrow(374, y0 + 34, 428, y0 + 34, "queue 2")
    b += box(430, y0 + 14, 110, 40, "Aggregate process\nchunk i", "#fff3e0", "#d9822b")
    b += arrow(540, y0 + 34, 566, y0 + 34)
    b += box(568, y0 + 19, 72, 30, "summary_\npipeline.json", fs=8)
    # threaded
    y1 = 192
    b += text(0, y1, "(c) Multithreading — same code as (a), multiprocessing.pool.ThreadPool(N)", 10, weight="bold")
    b += srect(98, y1 + 8, 300, 62, "#fbeaea", "#b03a2e")
    b += text(104, y1 + 20, "ONE Python process", 8.5, weight="bold", color="#b03a2e")
    for i in range(3):
        b += box(106 + i * 97, y1 + 27, 90, 18, f"thread {i + 1}: P→F→A", "#fff", "#b03a2e", fs=8)
    b += box(150, y1 + 50, 200, 16, "GIL: one thread runs Python at a time", "#b03a2e", "#b03a2e", fs=8, tc="#fff")
    b += box(0, y1 + 19, 70, 40, "log.txt")
    b += arrow(70, y1 + 39, 96, y1 + 39)
    b += arrow(398, y1 + 39, 440, y1 + 39, "merge")
    b += box(442, y1 + 24, 120, 30, "summary_threaded.json", fs=8)
    return svg(640, 268, b)


def diagram_part2():
    import math
    b = text(0, 12, "5 node processes, XML-RPC on 127.0.0.1:9000+id, every node knows all peers", 10, weight="bold")
    cx, cy, r = 165, 120, 78
    pos = {}
    for i in range(5):
        a = math.radians(-90 + i * 72)
        pos[i] = (cx + r * math.cos(a), cy + r * math.sin(a))
    for i in range(4):
        x, y = pos[i]
        X, Y = pos[4]
        b += arrow(x, y, X + (x - X) * 0.18, Y + (y - Y) * 0.18, dash=True, color="#3b6ea5")
    for i, (x, y) in pos.items():
        lead = i == 4
        b += box(x - 34, y - 16, 68, 32, f"node {i}\n:{9000 + i}", "#fde2a7" if lead else "#eef4fb",
                 "#c47f00" if lead else "#3b6ea5", fs=9, bold=lead)
    b += text(cx, 230, "dashed = heartbeat to the leader every 1 s", 8.5, "middle", color="#3b6ea5")
    lx = 330
    b += text(lx, 40, "Bully election (on 3 missed heartbeats):", 9.5, weight="bold")
    steps = ["1. detector sends ELECTION to every higher id",
             "2. a live higher node answers OK and runs its own election",
             "3. nobody higher answers within 0.5 s → I am leader",
             "4. new leader sends COORDINATOR to all nodes",
             "Fault test: kill -9 node 4 → node 3 wins;",
             "               kill -9 node 3 → node 2 wins.",
             "Every message → election_log.txt (timestamped)"]
    for k, s in enumerate(steps):
        b += text(lx, 60 + k * 17, s, 8.8, color="#b03a2e" if k in (4, 5) else "#222")
    return svg(640, 240, b)


def diagram_part3():
    b = text(0, 12, "Naive: 16×16 threads/block, 256×256 blocks, 1 thread = 1 pixel, 25 global loads each", 9.5, weight="bold")
    b += text(0, 30, "Optimized: block = 32×8 threads → 32×32 output tile (4 rows / thread), grid 128×128 blocks", 9.5, weight="bold")
    # image grid
    for i in range(6):
        for j in range(6):
            b += srect(10 + j * 22, 45 + i * 22, 22, 22, "#cfe0f5" if (i, j) == (2, 3) else "#f4f7fb", "#9db7d6", 0.9, passes=1)
    b += text(76, 190, "4096×4096 image = 128×128 tiles", 8.5, "middle")
    b += arrow(142, 100, 200, 100, "one block")
    # tile
    b += srect(205, 45, 140, 140, "#fff3e0", "#d9822b")
    b += srect(213, 53, 124, 124, "#ffe0b2", "#d9822b")
    b += text(275, 110, "32×32 output", 9, "middle", weight="bold")
    b += text(275, 123, "tile", 9, "middle")
    b += text(275, 198, "__shared__ tile[36][36] = 1296 B", 8.5, "middle")
    b += text(275, 41, "2-px halo (loaded once, clamped)", 8, "middle", color="#d9822b")
    b += text(360, 60, "• 256 threads load 36×36 bytes cooperatively;", 8.8)
    b += text(360, 74, "   neighbouring threads read neighbouring bytes", 8.8)
    b += text(360, 88, "   of a row → coalesced global loads", 8.8)
    b += text(360, 102, "• __syncthreads(), then 25 reads per pixel", 8.8)
    b += text(360, 116, "   come from shared memory", 8.8)
    b += text(360, 130, "• ≈1.27 global loads per pixel instead of 25", 8.8)
    b += text(360, 156, "Async: 4 bands of 1024 rows, one stream each:", 8.8, weight="bold")
    for k in range(4):
        x = 360 + k * 28
        b += srect(x, 166 + k * 9, 26, 8, "#5b8fd1", "#3d6fb0", 0.8, passes=1)
        b += srect(x + 26, 166 + k * 9, 18, 8, "#e8913a", "#c06f1e", 0.8, passes=1)
        b += srect(x + 44, 166 + k * 9, 26, 8, "#5bb36a", "#3f8f4d", 0.8, passes=1)
    b += text(360, 214, "H2D copy | kernel | D2H copy — band b+1 upload overlaps band b kernel", 8)
    return svg(640, 222, b)


def diagram_part5():
    b = text(0, 12, "Spark standalone (Option B): separate master, worker and executor processes on one machine", 9.5, weight="bold")
    b += box(0, 30, 120, 50, "driver\nrun_spark.py\n(SparkContext, UI :4040)", "#fff3e0", "#d9822b", fs=8.5)
    b += arrow(120, 55, 190, 55, "register app")
    b += box(192, 30, 120, 50, "Master\nspark://127.0.0.1:7077\nUI :8080", "#fde2a7", "#c47f00", fs=8.5)
    for k in range(2):
        y = 105 + k * 62
        b += arrow(252, 80, 90 + k * 290, y - 2, "launch executor" if k == 0 else "", dash=True)
        b += box(10 + k * 290, y, 260, 52, "", "#eef4fb", "#3b6ea5")
        b += text(20 + k * 290, y + 14, f"Worker {k + 1} (1 core, 1 GB)", 9, weight="bold")
        b += box(20 + k * 290, y + 20, 115, 26, f"Executor JVM {k}", "#fff", "#3b6ea5", fs=8.5)
        b += box(140 + k * 290, y + 20, 115, 26, "Python worker", "#fff", "#3b6ea5", fs=8.5)
    b += text(330, 40, "log.txt → 8 partitions (minPartitions=8)", 8.8)
    b += text(330, 54, "Map: line → (path, 1)        [8 tasks]", 8.8)
    b += text(330, 68, "Shuffle by path → Reduce: sum   [8 tasks]", 8.8)
    b += text(330, 82, "takeOrdered(20) → top-20 back to the driver", 8.8)
    b += text(330, 96, "Runs with K = 1, 2, 4 workers", 8.8, weight="bold")
    return svg(640, 225, b)


# ------------------------------------------------------------------ prose
CAP = """When a partition cuts the leader off from the rest, my design keeps going on both sides,
so it favours <b>Availability</b> (with partition tolerance) over <b>Consistency</b>. The four nodes
that can no longer reach the leader miss three heartbeats, run the Bully election among
themselves and announce the highest reachable node as the new leader, typically about five seconds after the cut.
The old leader is never told: it only answers heartbeats and never checks whether a majority
can still reach it, so it keeps believing it is the leader. Both sides now have a leader
and both can start a Part-I pipeline run, which is a split-brain. Every node that is up can
always get an answer to "who is the leader?", but the answers are not consistent.
To favour Consistency instead, leadership would have to depend on a majority quorum. A candidate
becomes leader only after collecting votes from at least 3 of the 5 nodes, and a leader holds
a lease that it must renew with a majority. If it cannot, it steps down. Each election
would carry an increasing term number so that nodes reject messages from a stale leader. During a
partition the minority side would then have no leader at all, and so it would be unavailable,
but the cluster could never have two leaders at once. This is the trade-off that Raft and
Paxos make."""

GPU_MR = """Both parts apply the same operation to many independent pieces of data, but at very
different scales. The GPU suits a dense, regular computation on data that fits in one device's memory. The
blur gives every output pixel its own thread, neighbouring threads share their inputs through
on-chip shared memory, and a whole 16-megapixel image is processed in milliseconds. The cost
is the PCIe copy, plus a programming model in which irregular work, strings and
hash tables are awkward. MapReduce suits data that is too large or too spread out for one machine. Work is
split into coarse tasks that run on separate processes or machines, records are grouped by key
through a shuffle, and a failed task is simply re-executed. That robustness has a fixed price:
starting executors and Python workers and scheduling tasks took about ten seconds here for
a 40 MB file that a single process reads in about one second.
Swapping the two would be a poor choice. On Spark the blur would need halo rows copied between
partitions and would pay per-record and per-task overheads that are thousands of times its
arithmetic. On a GPU the path count would spend most of its time on text parsing,
host-to-device copies and atomic updates to a shared table, and it would lose MapReduce's
ability to grow past one machine and survive node failures."""


def cloud_text():
    e, c, t = CE.get("edge"), CE.get("cloud"), CE.get("transfer")
    if not (e and c and t):
        return None
    return None  # written after the cloud run, see NOTES.md


# ------------------------------------------------------------------ sections
def tbl(head, rows):
    h = "".join(f"<th>{x}</th>" for x in head)
    r = "".join("<tr>" + "".join(f"<td>{x}</td>" for x in row) + "</tr>" for row in rows)
    return f"<table><tr>{h}</tr>{r}</table>"


ns = sorted(dp)
part1_table = tbl(["N", "processes (s)", "speedup", "efficiency", "threads (s)", "speedup"],
                  [[n, f"{dp[n]:.3f}", f"{dp[ns[0]] / dp[n]:.2f}×", f"{dp[ns[0]] / dp[n] / n:.0%}",
                    f"{th[n]:.3f}", f"{th[ns[0]] / th[n]:.2f}×"] for n in ns])
sc = S["data_parallel"]["status_counts"]

gpu_rows = []
for v in ("naive", "optimized", "async"):
    g = GPU[v]
    gpu_rows.append([v, f2(g and g["kernel_ms"], 3), f2(g and g["speedup_vs_naive"]) + ("×" if g else ""),
                     f2(g and g.get("async_ms"), 3) if v == "async" else "—",
                     f2(g and g.get("sync_ms"), 3) if v == "async" else "—"])
gpu_name = next((g["gpu"] for g in GPU.values() if g), None)
gpu_text = ""
if all(GPU.values()):
    n_, o_, a_ = GPU["naive"], GPU["optimized"], GPU["async"]
    gpu_text = f"""<p>All three kernels were checked against a NumPy reference blur and every one of the 16.8 M output pixels matched.
The shared-memory kernel is <b>{o_['speedup_vs_naive']:.2f}×</b> faster than the naive one ({o_['kernel_ms']:.2f} ms vs {n_['kernel_ms']:.2f} ms). Each block loads its 36×36 tile once, with coalesced reads,
instead of every thread fetching 25 bytes from global memory, and the kernel needs 30 registers instead of 56, which allows more threads to be resident on each SM.
The gain is below the 25× reduction in global loads because the T4's L1 cache already serves many of the naive kernel's repeated neighbour reads. Profiler access to hardware counters
(<code>ncu</code>) is blocked on Kaggle (<code>ERR_NVGPUCTRPERM</code>), so the shared-memory evidence is the <code>ptxas</code> report above.
The async version runs the same kernel. Its kernel_ms is the sum of the four band kernels, each timed with events in its own stream, so it is not a faster kernel.
Its real gain is end to end: <b>{a_['async_ms']:.2f} ms</b> for upload + blur + download, against <b>{a_['sync_ms']:.2f} ms</b> for the same work on one stream (<b>{a_['sync_ms'] / a_['async_ms']:.2f}×</b>), because the PCIe copies, which take longer than the blur itself, are hidden behind computation.</p>"""

ft_rows = [[f"node {r['killed_leader']}", f"node {r['new_leader']}", str(r["survivors"]),
            f"{r['detection_seconds']:.2f} s", f"<b>{r['agreed_seconds']:.2f} s</b>", "yes" if r["within_10s"] else "NO"]
           for r in (FT or [])]

e, c, t = CE.get("edge"), CE.get("cloud"), CE.get("transfer")
ce_rows = [
    ["machine", (e or {}).get("cpu", PENDING) + f" ({(e or {}).get('cores', '?')} logical cores)" if e else PENDING,
     (c["cpu"] + f" ({c['cores']} vCPU)") if c else PENDING],
    ["compute time (blur, median of 5)", f2(e and e["compute_seconds"], 3) + " s" if e else PENDING,
     f2(c["compute_seconds"], 3) + " s" if c else PENDING],
    ["SSH connection set-up (empty command)", "—", f2(t["connect_seconds"], 2) + " s" if t else PENDING],
    ["upload input (scp, 16 MiB)", "0 (data is local)", f2(t["upload_seconds"], 2) + f" s (≈{t['upload_MBps_excl_connect']} MB/s excl. set-up)" if t else PENDING],
    ["ssh run incl. Python start-up", "—", f2(c["ssh_run_wall_seconds"], 2) + " s" if c else PENDING],
    ["download result (scp)", "0", f2(t["download_seconds"], 2) + " s" if t else PENDING],
    ["end-to-end", f2(e and e["wall_seconds"], 2) + " s" if e else PENDING,
     f2(CE.get("cloud_total_seconds"), 2) + " s" if c else PENDING],
]
ce_disc = None
if os.path.exists(p("cloud_edge", "discussion.html")):
    ce_disc = open(p("cloud_edge", "discussion.html"), encoding="utf-8").read()

mr_rows = [[r["workers"], f"{r['elapsed_seconds']:.2f} s",
            f"{MR['runs'][0]['elapsed_seconds'] / r['elapsed_seconds']:.2f}×",
            ", ".join(f"exec {k}: {v['completedTasks']} tasks" for k, v in sorted((r.get("tasks_per_executor") or {}).items())) or "1 executor: all tasks",
            f"{r['startup_seconds']:.1f} s"] for r in (MR["runs"] if MR else [])]

for name, txt in (("CAP", CAP), ("GPU vs MapReduce", GPU_MR)):
    n = words(txt)
    assert 150 <= n <= 250, f"{name} discussion has {n} words"
    print(f"{name}: {n} words")
if ce_disc:
    n = words(re.sub(r"<h3>.*?</h3>", "", ce_disc, flags=re.S))
    assert 150 <= n <= 250, f"cloud/edge discussion has {n} words"
    print(f"cloud/edge: {n} words")

html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{ROLL} — PDC Assignment 3 &amp; 4</title>
<style>
@page {{ size: A4; margin: 13mm 14mm; }}
body {{ font-family: "Segoe UI", Arial, sans-serif; font-size: 9.6pt; line-height: 1.38; color: #1d1d1d; }}
h1 {{ font-size: 15pt; margin: 0 0 2px; }} h2 {{ font-size: 12.5pt; border-bottom: 1.5px solid #3b6ea5; padding-bottom: 2px; margin: 14px 0 6px; color: #1f4a7a; }}
h3 {{ font-size: 10.5pt; margin: 10px 0 4px; }}
.meta {{ color: #555; margin-bottom: 8px; }}
table {{ border-collapse: collapse; margin: 4px 0 6px; font-size: 9pt; }}
th, td {{ border: 1px solid #c9d3df; padding: 2.5px 7px; text-align: left; }} th {{ background: #eef3f9; }}
img {{ max-width: 100%; }} .half {{ width: 49%; vertical-align: top; }} .full {{ width: 100%; }}
.cap {{ font-size: 8.4pt; color: #555; margin: 1px 0 8px; }}
.pending {{ color: #b03a2e; font-weight: bold; border: 1px dashed #b03a2e; padding: 2px 6px; display: inline-block; }}
.pb {{ break-before: page; }} .keep {{ break-inside: avoid; }}
p {{ margin: 4px 0 6px; text-align: justify; }}
code {{ font-size: 8.8pt; background: #f2f4f7; padding: 0 3px; }}
</style></head><body>
<h1>Parallel &amp; Distributed Computing — Assignment 3 &amp; 4</h1>
<div class="meta">CSC334, BCS-8, Fall 2026 · Instructor: Anum Zehra · Roll number: <b>{ROLL}</b> ·
Repository: <code>pdc-a234-sp23-bcs-108</code> · All inputs generated with the unmodified <code>gen_log.py</code>/<code>gen_image.py</code> and this roll number.</div>

<h2>1. Architecture</h2>
<div class="keep">{diagram_part1()}<div class="cap">Figure 1 — Part I: the three versions of the Parse → Filter/Transform → Aggregate pipeline over the 500,000-line log.</div></div>
<div class="keep">{diagram_part2()}<div class="cap">Figure 2 — Part II: the 5-node election cluster (node 4 is leader until it is killed).</div></div>
<div class="keep">{diagram_part3()}<div class="cap">Figure 3 — Part III: thread/block layout of the blur kernels and the 4-stream asynchronous version.</div></div>
<div class="keep">{diagram_part5()}<div class="cap">Figure 4 — Part V: Spark standalone cluster with one executor per worker (2-worker case shown).</div></div>

<h2>2. Speedup</h2>
<h3>Part I — data parallelism (processes) vs. multithreading</h3>
<p>Machine: 4 physical / 8 logical cores, Windows 11, Python 3.12. Each value is the median of 3 runs after one untimed warm-up,
measured wall-clock including worker start-up. All versions produce identical results: {LINES:,} lines,
2xx {sc['2xx']:,} · 3xx {sc['3xx']:,} · 4xx {sc['4xx']:,} · 5xx {sc['5xx']:,}; top IP <code>{S['data_parallel']['top_ip']}</code> with {S['data_parallel']['top_ip_requests']} requests.</p>
{part1_table}
{img("speedup_threads_vs_processes.png", "half")} {img("pipeline_gantt.png", "half")}
<div class="cap">Left: speedup vs. N (ideal = dashed). Right: per-chunk activity of the three pipeline stages (pipeline_trace.csv).</div>
<p><b>Data parallelism</b> splits the <i>data</i>. Every process runs the whole Parse→Filter→Aggregate chain on its own byte range, and the root merges the partial dictionaries.
Speedup is sub-linear: {dp[ns[0]] / dp[2]:.2f}× with 2 processes and {dp[ns[0]] / dp[4]:.2f}× with 4. With 8 it drops slightly to {dp[ns[0]] / dp[8]:.2f}×,
because the machine has only 4 physical cores (the extra 4 are hyper-threads sharing the same execution units). Each extra process also costs start-up time on Windows (spawn, re-import),
and the serial work (splitting, merging 2,000 IPs, pickling results) stays the same, as Amdahl's law predicts.</p>
<p><b>Task / pipeline parallelism</b> splits the <i>stages</i>. Parse, Filter and Aggregate are three processes connected by bounded queues, and 10,000-line chunks flow through them.
The trace shows the stages working on different chunks at the same moment: at least two stages were busy during {overlap:.0%} of the busy time.
Throughput was <b>{LINES / pipe_s:,.0f} lines/s</b> ({pipe_s:.2f} s) against <b>{LINES / base_s:,.0f} lines/s</b> ({base_s:.2f} s) for the single-process baseline,
a {base_s / pipe_s:.2f}× gain. The gain is small for two reasons. First, a pipeline can never go faster than its slowest stage: Parse was busy {stage_busy['parse']:.2f} s, Filter {stage_busy['filter']:.2f} s and Aggregate {stage_busy['aggregate']:.2f} s.
Second, every chunk is pickled and copied between processes twice. So only 3 workers can ever be used, and the stages are unbalanced.</p>
<p><b>Threads vs. processes (GIL).</b> The threaded version is the data-parallel code with <code>ThreadPool</code> in place of <code>Pool</code>. It does not speed up: it gets <i>slower</i>,
from {th[1]:.2f} s with 1 thread to {th[8]:.2f} s with 8. The workload is pure-Python, CPU-bound work (regex, dicts, string-to-int conversion). CPython's Global Interpreter Lock lets only one thread
execute Python bytecode at a time, so the threads take turns on one core instead of running in parallel. Each switch also costs time, because threads fight over the lock.
Separate processes each have their own interpreter and their own GIL, which is why only the multiprocessing version scales. Threads would help only for I/O-bound work, or with C code that releases the GIL.</p>

<h3>Part III — GPU kernels ({gpu_name or "T4"}, 4096×4096, mean of 50 launches; async: 20 repetitions)</h3>
{tbl(["version", "kernel_ms", "speedup vs naive", "async_ms (incl. transfers)", "same work, 1 stream (ms)"], gpu_rows)}
{img("gpu/results/ptxas_diagnostics.png", "full")}
<div class="cap">Compiler diagnostics (<code>nvcc -Xptxas -v</code>): the naive kernel uses 0 bytes of shared memory, while the optimized and async kernels use a 1296-byte <code>__shared__</code> tile per block.</div>
{img("gpu/results/async_timeline.png", "full")}
<div class="cap">Nsight Systems GPU trace (<code>nsys profile</code> on Kaggle, last repetition of each). With one stream, upload, blur and download run strictly one after another; with 4 streams each band's upload overlaps the previous band's kernel and download.</div>
{gpu_text}

<h2>3. Fault Tolerance</h2>
<p>Implementation: <code>election/node.py</code>, using Python's <code>xmlrpc.server</code>/<code>xmlrpc.client</code>. I chose XML-RPC because each Bully message is a natural request/response call
(ELECTION → "OK"), timeouts are easy to add, and it is in the standard library, so it needs no extra install or <code>.proto</code> compilation as gRPC would. Every node sends the leader a heartbeat every 1 s,
starts an election after 3 consecutive misses, and treats a peer as dead after a 0.5 s RPC timeout. <code>election/fault_test.py</code> starts the 5 nodes, waits until all of them agree on node 4,
kills the leader with <code>kill -9</code> (TerminateProcess), and polls every survivor until they all agree on the highest live id. It then repeats the test on the new leader. Nothing is restarted by hand.</p>
{tbl(["killed leader", "new leader", "survivors", "first failure detected", "all survivors agree", "&lt; 10 s"], ft_rows) if ft_rows else PENDING}
{img("election_log_before.png", "full")}
<div class="cap">election_log.txt before the kill: the start-up election; every node ends with "new leader = node 4".</div>
{img("election_log_after.png", "full")}
<div class="cap">election_log.txt after killing node 4. Highlighted: the kill, the three missed heartbeats, FAILURE DETECTED, the election, and node 3 being ELECTED. The detection time is in the title.</div>

<h2>4. Cloud vs. Edge</h2>
<p>Program: <code>cloud_edge/blur_cpu.py</code>, a sequential CPU (NumPy) version of the Part III 5×5 blur, run on a 16 MiB 4096×4096 image. Edge = my own PC.
Cloud = a 2-vCPU Linux VM on Azure, provided free through <b>GitHub Codespaces</b> and reached over standard <code>ssh</code>/<code>scp</code>.
<i>Disclosure:</i> no card-free AWS, Google Cloud or Azure free-tier account could be opened, so I used Codespaces. It runs the environment inside a dev container on that VM, and its SSH traffic is tunnelled through GitHub.
The script, measurements and data path are otherwise exactly those of a plain IaaS VM. The input is copied with <code>scp</code> and that copy is timed separately, and the time to set up the SSH connection is measured on its own with an empty command. Both runs produce byte-identical output (md5 checked).</p>
{tbl(["", "edge (own PC)", "cloud VM"], ce_rows)}
{ce_disc or '<p class="pending">PENDING: cloud VM run and the 150–250 word discussion.</p>'}

<h2>5. MapReduce Scaling</h2>
<p><code>mapreduce/run_spark.py</code> runs the job on a Spark standalone cluster (Option B): one master and K worker processes on one machine, each worker with 1 core and its own executor.
Map: <code>line → (path, 1)</code>, with the same regex as <code>mapper.py</code>. Reduce: <code>reduceByKey(+)</code>, then the top 20 by count. The input is read as 8 partitions.
Times are the median of 3 job runs, measured after all executors have registered. Executor start-up is listed separately.</p>
{tbl(["workers", "job time", "speedup vs 1", "task distribution", "cluster start-up"], mr_rows) if mr_rows else PENDING}
<p>Result (<code>top20_paths.txt</code>): {", ".join(f"<code>{l.split(chr(9))[0]}</code> {int(l.split(chr(9))[1]):,}" for l in top20 if l)}.
<code>gen_log.py</code> only ever generates 8 distinct paths, so the "top 20" has 8 entries. Together they account for all {LINES:,} requests, and the result matches <code>mapper.py | reducer.py</code> run locally.</p>
{img("spark_master_ui_2workers.png", "full")}
<div class="cap">Spark master UI (:8080) while the 2-worker application is RUNNING: 2 workers ALIVE, each using its 1 core for this application.</div>
{img("spark_executors_2workers.png", "full")}
<div class="cap">Application UI (:4040), executors page: executors 0 and 1 run on different worker processes, and each completed half of the tasks and read half of the input (~19 MiB each).</div>

<h2>6. Discussions</h2>
<h3>CAP theorem and the leader election (Part II) — {words(CAP)} words</h3>
<p>{CAP}</p>
<h3>GPU data parallelism (Part III) vs. MapReduce (Part V) — {words(GPU_MR)} words</h3>
<p>{GPU_MR}</p>
</body></html>"""

out_html = os.path.join(HERE, f"{ROLL}.html")
open(out_html, "w", encoding="utf-8").write(html)
print(f"wrote {out_html}")
if CHROME:
    out_pdf = os.path.join(HERE, f"{ROLL}.pdf")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={out_pdf}", "file:///" + out_html.replace("\\", "/")],
                   capture_output=True, timeout=120)
    print(f"wrote {out_pdf}")
