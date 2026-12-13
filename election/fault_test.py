"""Part II fault-tolerance test: start 5 nodes, wait until they agree on node 4,
kill -9 the leader, and measure how long the survivors take to agree on the
highest alive node. Repeats once more (kills 3 -> expects 2).
Writes election_log_before.txt / _after.txt snapshots, fault_test_result.json and
PNG renders of the log with detection lines highlighted.
Usage: python election/fault_test.py"""
import datetime, json, os, re, shutil, subprocess, sys, time
import xmlrpc.client

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from node import _Timeout, _append_locked  # noqa: E402

LOG = os.path.join(ROOT, "election_log.txt")
N, PORT = 5, 9000


def get_leader(i):
    try:
        return xmlrpc.client.ServerProxy(f"http://127.0.0.1:{PORT + i}", transport=_Timeout(0.3)).get_leader()
    except (OSError, xmlrpc.client.Error):
        return None


def wait_agree(alive, expect, limit):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < limit:
        if all(get_leader(i) == expect for i in alive):
            return time.perf_counter() - t0
        time.sleep(0.05)
    return None


def mark(msg):
    line = _append_locked(LOG, "TEST  ", f"===== {msg} =====")
    return datetime.datetime.strptime(line[:23], "%Y-%m-%d %H:%M:%S.%f")


def first_after(t, pattern):
    for line in open(LOG, encoding="utf-8"):
        m = re.match(r"(\S+ \S+) \| (.*)", line)
        if m and pattern in m[2]:
            ts = datetime.datetime.strptime(m[1], "%Y-%m-%d %H:%M:%S.%f")
            if ts >= t:
                return (ts - t).total_seconds()
    return None


def render(src, out, title, start_pat=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lines = open(src, encoding="utf-8").read().splitlines()
    if start_pat:
        lines = lines[next(i for i, l in enumerate(lines) if start_pat in l):]
    lines = lines[:70]
    fig = plt.figure(figsize=(10.5, 0.17 * len(lines) + 0.6))
    fig.patch.set_facecolor("#1e1e1e")
    fig.text(0.01, 1 - 0.12 / fig.get_figheight(), title, color="#9cdcfe", family="monospace",
             size=8.5, va="top", weight="bold")
    for k, l in enumerate(lines):
        c, w = "#d4d4d4", "normal"
        if "TEST" in l:
            c, w = "#ff6b6b", "bold"
        elif "FAILURE DETECTED" in l or "ELECTED" in l:
            c, w = "#ffd166", "bold"
        elif "MISSED HEARTBEAT" in l:
            c = "#f4a261"
        fig.text(0.01, 1 - (0.42 + 0.17 * k) / fig.get_figheight(), l, color=c, weight=w,
                 family="monospace", size=6.6, va="top")
    fig.savefig(out, dpi=150, facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"wrote {out}")


def main():
    if os.path.exists(LOG):
        os.remove(LOG)
    procs = {i: subprocess.Popen([sys.executable, os.path.join(HERE, "node.py"), "--id", str(i)],
                                 stdout=subprocess.DEVNULL) for i in range(N)}
    results = []
    try:
        alive = list(range(N))
        t = wait_agree(alive, max(alive), 15)
        assert t is not None, "cluster never agreed on a leader"
        print(f"startup: all {N} nodes agree on leader {max(alive)} after {t:.2f}s")
        time.sleep(3)  # a few normal heartbeat rounds
        shutil.copy(LOG, os.path.join(ROOT, "election_log_before.txt"))

        for victim in (4, 3):
            alive.remove(victim)
            t_kill = mark(f"KILLED leader node {victim} (kill -9) - survivors {alive}")
            procs[victim].kill()  # TerminateProcess / SIGKILL: no clean shutdown
            el = wait_agree(alive, max(alive), 10)
            det = first_after(t_kill, "FAILURE DETECTED")
            res = {"killed_leader": victim, "new_leader": max(alive), "survivors": alive[:],
                   "detection_seconds": det, "agreed_seconds": el,
                   "within_10s": el is not None and el < 10}
            results.append(res)
            print(json.dumps(res))
            assert res["within_10s"], f"no agreement on node {max(alive)} within 10 s"
            mark(f"ALL SURVIVORS AGREE: leader = node {max(alive)} ({el:.2f}s after kill)")
            time.sleep(3)
        shutil.copy(LOG, os.path.join(ROOT, "election_log_after.txt"))
    finally:
        for p in procs.values():
            p.kill()
    json.dump(results, open(os.path.join(ROOT, "fault_test_result.json"), "w"), indent=2)
    render(os.path.join(ROOT, "election_log_before.txt"), os.path.join(ROOT, "election_log_before.png"),
           "election_log.txt BEFORE the kill - startup election, everyone agrees on node 4")
    r = results[0]
    render(os.path.join(ROOT, "election_log_after.txt"), os.path.join(ROOT, "election_log_after.png"),
           f"election_log.txt AFTER killing node 4 - failure detected {r['detection_seconds']:.2f}s, "
           f"new leader agreed {r['agreed_seconds']:.2f}s after the kill", start_pat="KILLED leader node 4")


if __name__ == "__main__":
    main()
