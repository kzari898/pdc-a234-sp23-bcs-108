"""Shared Parse -> Filter/Transform -> Aggregate stages used by all three versions."""
import csv, json, os, re

ROLL = "SP23-BCS-108"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, "log.txt")
RESULTS_CSV = os.path.join(ROOT, "results.csv")

# Common Log Format: ip ident user [ts] "METHOD path PROTO" status bytes
CLF = re.compile(r'^(\S+) \S+ \S+ \[([^\]]+)\] "(\S+) (\S+) (\S+)" (\S+) (\S+)$')


def parse(lines):
    """Stage 1: raw line -> {ip, status, bytes} (None if the line does not match)."""
    out = []
    for line in lines:
        m = CLF.match(line)
        out.append({"ip": m[1], "status": m[6], "bytes": m[7]} if m else None)
    return out


def filter_transform(records):
    """Stage 2: drop malformed records, bucket status into 2xx/3xx/4xx/5xx."""
    out = []
    for r in records:
        if r is None or not r["status"].isdigit() or not r["bytes"].isdigit():
            continue
        s = int(r["status"])
        if 200 <= s < 600:
            out.append((r["ip"], f"{s // 100}xx", int(r["bytes"])))
    return out


def new_acc():
    return {"per_ip": {}, "status": {"2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0}, "lines": 0}


def aggregate(records, acc):
    """Stage 3: per-IP [requests, bytes] and per-bucket counts, accumulated into acc."""
    per_ip, status = acc["per_ip"], acc["status"]
    for ip, bucket, nbytes in records:
        e = per_ip.get(ip)
        if e is None:
            per_ip[ip] = [1, nbytes]
        else:
            e[0] += 1
            e[1] += nbytes
        status[bucket] += 1
    return acc


def merge(accs):
    total = new_acc()
    for a in accs:
        total["lines"] += a["lines"]
        for k, v in a["status"].items():
            total["status"][k] += v
        for ip, (c, b) in a["per_ip"].items():
            e = total["per_ip"].setdefault(ip, [0, 0])
            e[0] += c
            e[1] += b
    return total


def read_lines(path, start, end):
    """Lines whose first byte lies in [start, end). Works for \\n and \\r\\n files."""
    with open(path, "rb") as f:
        if start > 0:
            f.seek(start - 1)
            f.readline()  # skip to the first line that starts at or after `start`
        lines = []
        while f.tell() < end:
            line = f.readline()
            if not line:
                break
            lines.append(line.decode().rstrip("\r\n"))
    return lines


def byte_ranges(path, n):
    size = os.path.getsize(path)
    cuts = [size * i // n for i in range(n + 1)]
    return list(zip(cuts[:-1], cuts[1:]))


def process_range(args):
    """Full Parse -> Filter -> Aggregate over one byte range (one data-parallel task)."""
    path, start, end = args
    lines = read_lines(path, start, end)
    acc = aggregate(filter_transform(parse(lines)), new_acc())
    acc["lines"] = len(lines)
    return acc


def sequential(path=LOG):
    return process_range((path, 0, os.path.getsize(path)))


def top_ip(acc):
    # ties broken by IP string so every version reports the same answer
    ip, (count, _) = min(acc["per_ip"].items(), key=lambda kv: (-kv[1][0], kv[0]))
    return ip, count


def check(acc):
    assert sum(acc["status"].values()) <= acc["lines"]
    assert sum(c for c, _ in acc["per_ip"].values()) == sum(acc["status"].values())


def write_summary(mode, workers, elapsed, acc, roll=ROLL):
    check(acc)
    ip, count = top_ip(acc)
    summary = {
        "roll": roll,
        "mode": mode,
        "num_workers": workers,
        "elapsed_seconds": round(elapsed, 4),
        "total_lines": acc["lines"],
        "status_counts": acc["status"],
        "top_ip": ip,
        "top_ip_requests": count,
    }
    path = os.path.join(ROOT, f"summary_{mode}.json")
    with open(path, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"wrote {path}")
    return summary


def save_results(mode, rows):
    """Replace this mode's rows in results.csv. rows: (num_workers, run, elapsed, lines_per_sec)."""
    keep = []
    if os.path.exists(RESULTS_CSV):
        with open(RESULTS_CSV, newline="") as f:
            keep = [r for r in csv.DictReader(f) if r["mode"] != mode]
    with open(RESULTS_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, ["mode", "num_workers", "run", "elapsed_seconds", "lines_per_sec"])
        w.writeheader()
        w.writerows(keep)
        for n, run, el, lps in rows:
            w.writerow({"mode": mode, "num_workers": n, "run": run,
                        "elapsed_seconds": round(el, 4), "lines_per_sec": round(lps)})
