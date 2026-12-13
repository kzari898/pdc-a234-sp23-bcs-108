"""Part IV - CPU-only 5x5 box blur (the sequential version of the Part III kernel), the
program run on both the edge device and the cloud VM. Same maths as the GPU kernels:
clamp-to-edge, (sum + 12) // 25.
Usage: python3 blur_cpu.py image.raw out.raw [--size 4096] [--runs 5]
Prints one JSON line: machine info + compute time (median of --runs) + output md5."""
import argparse, hashlib, json, os, platform, statistics, time

import numpy as np


def blur(img):
    n, m = img.shape
    p = np.pad(img.astype(np.int32), 2, mode="edge")
    s = np.zeros((n, m), np.int32)
    for dy in range(5):
        for dx in range(5):
            s += p[dy:dy + n, dx:dx + m]
    return ((s + 12) // 25).astype(np.uint8)


def cpu_name():
    try:
        for line in open("/proc/cpuinfo"):
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    if os.name == "nt":
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0")
        return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("out")
    ap.add_argument("--size", type=int, default=4096)
    ap.add_argument("--runs", type=int, default=5)
    a = ap.parse_args()

    t = time.perf_counter()
    img = np.fromfile(a.inp, np.uint8).reshape(a.size, a.size)
    read_s = time.perf_counter() - t
    blur(img)  # warm-up
    times = []
    for _ in range(a.runs):
        t = time.perf_counter()
        out = blur(img)
        times.append(time.perf_counter() - t)
    out.tofile(a.out)
    print(json.dumps({"os": platform.platform(), "cpu": cpu_name(),
                      "cores": os.cpu_count(), "python": platform.python_version(),
                      "numpy": np.__version__, "read_seconds": round(read_s, 4),
                      "compute_seconds": round(statistics.median(times), 4),
                      "all_runs_seconds": [round(x, 4) for x in times],
                      "md5": hashlib.md5(out.tobytes()).hexdigest()}))
