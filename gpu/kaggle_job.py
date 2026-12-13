"""Part III Kaggle job (T4). Generates the image, compiles + runs naive/optimized/async,
verifies all outputs against a NumPy reference blur, writes kernel_metrics_<version>.json,
and collects compiler (ptxas -v) and profiler (ncu / nsys, if present) evidence.
SOURCES (file name -> text) is prepended by gpu/push_kaggle.py, because a Kaggle script
kernel uploads only one file."""
import glob, json, os, re, shutil, subprocess

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROLL, N = "SP23-BCS-108", 4096
os.chdir("/kaggle/working" if os.path.isdir("/kaggle/working") else os.getcwd())
for name, text in SOURCES.items():  # noqa: F821 (injected)
    open(name, "w").write(text)


def sh(cmd, log=None):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    out = p.stdout + p.stderr
    print(f"$ {cmd}\n{out}")
    if log:
        open(log, "w").write(f"$ {cmd}\n{out}")
    if p.returncode:
        raise RuntimeError(f"failed ({p.returncode}): {cmd}")
    return out


def tool(name):
    hits = [shutil.which(name)] + sorted(glob.glob(f"/usr/local/cuda*/bin/{name}")) + \
        sorted(glob.glob(f"/opt/nvidia/nsight*/**/{name}", recursive=True)) + \
        sorted(glob.glob(f"/usr/local/cuda*/nsight*/**/{name}", recursive=True))
    return next((h for h in hits if h and os.access(h, os.X_OK)), None)


def text_png(text, out, title):
    lines = text.rstrip().splitlines()
    fig = plt.figure(figsize=(11, 0.22 * len(lines) + 0.7))
    fig.patch.set_facecolor("#1e1e1e")
    fig.text(0.01, 0.98, title, color="#9cdcfe", family="monospace", size=9, va="top", weight="bold")
    fig.text(0.01, 0.98 - 0.3 / fig.get_figheight(), "\n".join(lines), color="#d4d4d4",
             family="monospace", size=8, va="top")
    fig.savefig(out, dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)


gpu_name = sh("nvidia-smi --query-gpu=name --format=csv,noheader").strip().splitlines()[0]
sh("nvidia-smi", "nvidia_smi.txt")
sh("nvcc --version")
sh(f"python gen_image.py {ROLL} image.raw")
img = np.fromfile("image.raw", np.uint8).reshape(N, N)

# reference: clamp-to-edge 5x5 mean, rounded, same integer formula as the kernels
p = np.pad(img.astype(np.int32), 2, mode="edge")
ref = ((sum(p[dy:dy + N, dx:dx + N] for dy in range(5) for dx in range(5)) + 12) // 25).astype(np.uint8)

diag, res = [], {}
for v in ("naive", "optimized", "async"):
    diag.append(sh(f"nvcc -O3 -arch=sm_75 -Xptxas -v -o {v} {v}.cu", f"ptxas_{v}.txt"))
    out = sh(f"./{v} image.raw out_{v}.raw {N}")
    res[v] = dict((k, float(x)) for k, x in re.findall(r"^(\w+_ms)=([\d.]+)$", out, re.M))
    res[v]["timeline"] = re.findall(r"^band=(\d) h2d=([\d.]+),([\d.]+) kernel=([\d.]+),([\d.]+) "
                                    r"d2h=([\d.]+),([\d.]+)$", out, re.M)
    got = np.fromfile(f"out_{v}.raw", np.uint8).reshape(N, N)
    bad = int((got != ref).sum())
    print(f"{v}: {bad} pixels differ from the NumPy reference")
    assert bad == 0, f"{v} output is wrong"

naive_ms = res["naive"]["kernel_ms"]
for v, r in res.items():
    m = {"roll": ROLL, "version": v, "image_size": f"{N}x{N}",
         "gpu": "T4" if "T4" in gpu_name else gpu_name,
         "kernel_ms": round(r["kernel_ms"], 4),
         "speedup_vs_naive": round(naive_ms / r["kernel_ms"], 2)}
    if v == "async":
        m["async_ms"] = round(r["async_ms"], 4)
        m["sync_ms"] = round(r["sync_ms"], 4)  # same work on one stream, for comparison
    json.dump(m, open(f"kernel_metrics_{v}.json", "w"), indent=2)
    print(json.dumps(m))

# compiler diagnostics screenshot: smem usage per kernel
ptx = "\n".join(l for d in diag for l in d.splitlines()
                if l.startswith("$") or "ptxas info" in l)
text_png(ptx, "ptxas_diagnostics.png",
         "nvcc -Xptxas -v  (smem = shared memory per block; naive uses 0, optimized/async 1296 bytes)")

# async timeline (CUDA events, last repetition)
fig, ax = plt.subplots(figsize=(9, 2.8))
for row in res["async"]["timeline"]:
    b, *t = row
    t = list(map(float, t))
    for k, (lab, c) in enumerate([("H2D copy", "C0"), ("kernel", "C1"), ("D2H copy", "C2")]):
        ax.broken_barh([(t[2 * k], t[2 * k + 1] - t[2 * k])], (int(b) - 0.35, 0.7), color=c,
                       label=lab if b == "0" else None)
ax.set(yticks=range(4), yticklabels=[f"stream {i} (band {i})" for i in range(4)], xlabel="ms",
       title=f"4 bands / 4 CUDA streams on {gpu_name}: copies overlap kernels")
ax.invert_yaxis()
ax.legend(loc="lower right", fontsize=8)
fig.tight_layout()
fig.savefig("async_timeline.png", dpi=150)

# profilers, best effort (Kaggle may not ship them or may block GPU counters)
ncu = tool("ncu")
if ncu:
    metrics = ",".join(["smsp__inst_executed_op_shared_ld.sum", "smsp__inst_executed_op_global_ld.sum",
                        "l1tex__t_bytes_pipe_lsu_mem_global_op_ld.sum", "dram__bytes_read.sum",
                        "gpu__time_duration.sum"])
    out = ""
    for v in ("naive", "optimized"):
        try:
            out += sh(f"{ncu} --metrics {metrics} -c 1 -k regex:blur ./{v} image.raw o.raw {N} 1") + "\n"
        except RuntimeError as e:
            out += f"{e}\n"
    open("ncu_metrics.txt", "w").write(out)
    text_png("\n".join(l for l in out.splitlines() if l.strip())[-3000:], "ncu_metrics.png",
             "Nsight Compute: shared vs global loads, naive vs optimized")
else:
    print("ncu not found")

nsys = tool("nsys")
if nsys:
    try:
        sh(f"{nsys} profile -o async_prof --force-overwrite true ./async image.raw o.raw {N} 3")
        sh(f"{nsys} stats -r cuda_gpu_trace -f csv -o async_prof async_prof.nsys-rep", "nsys_stats.txt")
    except RuntimeError as e:
        print(e)
else:
    print("nsys not found")

for f in ("image.raw", "o.raw", "out_naive.raw", "out_optimized.raw", "out_async.raw",
          "naive", "optimized", "async"):
    if os.path.exists(f):
        os.remove(f)
print("DONE")
