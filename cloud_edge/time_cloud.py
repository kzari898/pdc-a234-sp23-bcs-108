"""Part IV - time the same blur on the EDGE (this machine) and on a CLOUD VM over SSH
(no containers), plus the data-transfer cost the local run never pays.

Usage: python cloud_edge/time_cloud.py --edge-only
       python cloud_edge/time_cloud.py user@VM_IP --key path/to/key.pem
       python cloud_edge/time_cloud.py cs.<codespace>.main --ssh-config cs_config
Steps for the cloud run: upload image.raw + blur_cpu.py with scp (timed), run blur_cpu.py
over ssh (its own compute time + the ssh round trip are recorded), download the result
with scp (timed), and check the cloud output is byte-identical to the edge output.
Writes cloud_edge/timings.json."""
import argparse, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
IMG = os.path.join(ROOT, "image.raw")
OUT_JSON = os.path.join(HERE, "timings.json")


def timed(cmd):
    t = time.perf_counter()
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    el = time.perf_counter() - t
    if p.returncode:
        sys.exit(f"failed: {' '.join(cmd)}\n{p.stdout}{p.stderr}")
    return el, p.stdout


def last_json(text):
    return json.loads([l for l in text.splitlines() if l.startswith("{")][-1])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("target", nargs="?", help="user@host of the cloud VM")
    ap.add_argument("--key", help="SSH private key file")
    ap.add_argument("--ssh-config", help="ssh config file (e.g. from `gh codespace ssh --config`)")
    ap.add_argument("--edge-only", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(IMG):
        sys.exit("run: python gen_image.py SP23-BCS-108 image.raw  (in the repo root) first")

    res = json.load(open(OUT_JSON)) if os.path.exists(OUT_JSON) else {}
    res["input_bytes"] = os.path.getsize(IMG)

    el, out = timed([sys.executable, os.path.join(HERE, "blur_cpu.py"), IMG, os.path.join(HERE, "out_edge.raw")])
    res["edge"] = last_json(out) | {"wall_seconds": round(el, 3)}
    print("edge:", res["edge"])

    if not a.edge_only:
        if not a.target:
            sys.exit("give user@host (or --edge-only)")
        ssh = ["-o", "StrictHostKeyChecking=accept-new"] + (["-i", a.key] if a.key else []) + \
              (["-F", a.ssh_config] if a.ssh_config else [])
        # untimed setup: folder + numpy on the VM
        timed(["ssh", *ssh, a.target, "mkdir -p pdc && (python3 -c 'import numpy' 2>/dev/null || "
               "pip3 install --user numpy || sudo apt-get install -y python3-numpy)"])

        # connection set-up alone (empty command), so it can be separated from transfer time
        conn = sorted(timed(["ssh", *ssh, a.target, "true"])[0] for _ in range(3))[1]
        up, _ = timed(["scp", *ssh, IMG, os.path.join(HERE, "blur_cpu.py"), f"{a.target}:pdc/"])
        run, out = timed(["ssh", *ssh, a.target, "cd pdc && python3 blur_cpu.py image.raw out.raw"])
        down, _ = timed(["scp", *ssh, f"{a.target}:pdc/out.raw", os.path.join(HERE, "out_cloud.raw")])
        cloud = last_json(out)
        res["cloud"] = cloud | {"ssh_run_wall_seconds": round(run, 3)}
        res["transfer"] = {"connect_seconds": round(conn, 3), "upload_seconds": round(up, 3),
                           "download_seconds": round(down, 3),
                           "upload_MBps": round(res["input_bytes"] / up / 1e6, 2),
                           "upload_MBps_excl_connect": round(res["input_bytes"] / max(up - conn, 1e-3) / 1e6, 2)}
        res["cloud_total_seconds"] = round(up + run + down, 3)
        res["outputs_identical"] = cloud["md5"] == res["edge"]["md5"]
        print("cloud:", res["cloud"])
        print("transfer:", res["transfer"])
        print(f"edge compute {res['edge']['compute_seconds']}s  vs  cloud compute {cloud['compute_seconds']}s; "
              f"cloud end-to-end incl. transfers {res['cloud_total_seconds']}s; identical={res['outputs_identical']}")

    json.dump(res, open(OUT_JSON, "w"), indent=2)
    for f in ("out_edge.raw", "out_cloud.raw"):
        if os.path.exists(os.path.join(HERE, f)):
            os.remove(os.path.join(HERE, f))
    print(f"wrote {OUT_JSON}")
