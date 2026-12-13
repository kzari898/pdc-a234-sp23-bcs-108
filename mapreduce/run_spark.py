"""Part V - top-20 request paths with MapReduce on a Spark STANDALONE cluster (Option B:
one machine, but a real master process plus K separate worker processes, each running its
own executor JVM and Python workers).

For K in (1, 2, 4): start master + K workers (1 core each), run the job 3 times, record the
median; for K >= 2 also screenshot the Spark master UI (:8080) and the application's
executor page (:4040) while the application is running.
Map:    line -> (path, 1)          (same regex as mapper.py)
Reduce: reduceByKey(+) then top 20 by count (same as reducer.py)

Needs: pip install pyspark, Java 17 (JAVA_HOME or ~/tools/jdk-17*), Chrome for screenshots.
Usage: python mapreduce/run_spark.py [--workers 1 2 4]"""
import argparse, glob, json, os, re, statistics, subprocess, sys, time, urllib.request
from operator import add
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ROLL = "SP23-BCS-108"
PATTERN = re.compile(r'"[A-Z]+ (\S+) HTTP/[\d.]+"')

if not os.environ.get("JAVA_HOME"):
    jdks = sorted(glob.glob(os.path.expanduser("~/tools/jdk-17*")))
    if jdks:
        os.environ["JAVA_HOME"] = jdks[-1]
os.environ["PYSPARK_PYTHON"] = os.environ["PYSPARK_DRIVER_PYTHON"] = sys.executable
import pyspark  # noqa: E402
from pyspark.sql import SparkSession  # noqa: E402

SPARK_HOME = os.environ.setdefault("SPARK_HOME", os.path.dirname(pyspark.__file__))
CLASS = os.path.join(SPARK_HOME, "bin", "spark-class.cmd" if os.name == "nt" else "spark-class")
WORK = ROOT / "mapreduce" / ".spark-work"
CHROME = next((c for c in [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                           r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]
               if os.path.exists(c)), None)


def map_step(line):
    m = PATTERN.search(line)
    return [(m.group(1), 1)] if m else []


def job(sc, uri):
    return (sc.textFile(uri, minPartitions=8)
              .flatMap(map_step)                           # Map: (path, 1)
              .reduceByKey(add)                            # Shuffle + Reduce: sum per path
              .takeOrdered(20, key=lambda kv: (-kv[1], kv[0])))  # top 20


def start(cls, *args, log):
    return subprocess.Popen([CLASS, cls, *args], stdout=open(log, "w"), stderr=subprocess.STDOUT)


def kill(p):
    if os.name == "nt":  # spark-class.cmd spawns java: kill the whole tree
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
    else:
        p.kill()


def screenshot(url, out, height=1000):
    if not CHROME:
        print("no Chrome/Edge found, skipping screenshot")
        return
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                    f"--window-size=1400,{height}", "--virtual-time-budget=20000",
                    "--run-all-compositor-stages-before-draw",
                    f"--screenshot={out}", url], capture_output=True, timeout=60)
    print(f"wrote {out}")


def run_cluster(k, uri, runs):
    WORK.mkdir(parents=True, exist_ok=True)
    procs = [start("org.apache.spark.deploy.master.Master", "--host", "127.0.0.1", "--port", "7077",
                   "--webui-port", "8080", log=WORK / "master.log")]
    time.sleep(4)
    for w in range(k):
        procs.append(start("org.apache.spark.deploy.worker.Worker", "spark://127.0.0.1:7077",
                           "--cores", "1", "--memory", "1g", "--webui-port", str(8081 + w),
                           "--work-dir", str(WORK / f"worker{w}"), log=WORK / f"worker{w}.log"))
    try:
        t0 = time.perf_counter()
        spark = (SparkSession.builder.master("spark://127.0.0.1:7077")
                 .appName(f"top20-paths-{k}-workers")
                 .config("spark.executor.memory", "768m")
                 .config("spark.ui.port", "4040")
                 .getOrCreate())
        sc = spark.sparkContext
        sc.setLogLevel("WARN")
        while sc._jsc.sc().getExecutorMemoryStatus().size() < k + 1:  # driver + k executors
            if time.perf_counter() - t0 > 120:
                raise RuntimeError(f"only {sc._jsc.sc().getExecutorMemoryStatus().size() - 1} of {k} executors came up")
            time.sleep(0.5)
        startup = time.perf_counter() - t0

        times, top = [], None
        for _ in range(runs):
            t = time.perf_counter()
            top = job(sc, uri)
            times.append(time.perf_counter() - t)
        print(f"{k} worker(s): job times {[round(x, 2) for x in times]}, startup {startup:.1f}s")

        if k >= 2:  # evidence: one executor per worker, tasks split between them
            screenshot("http://127.0.0.1:8080/", ROOT / f"spark_master_ui_{k}workers.png", 560 + 60 * k)
            screenshot("http://127.0.0.1:4040/executors/", ROOT / f"spark_executors_{k}workers.png")
            api = f"http://127.0.0.1:4040/api/v1/applications/{sc.applicationId}"
            get = lambda p: json.load(urllib.request.urlopen(api + p))  # noqa: E731
            per_exec = {e["id"]: {"host": e["hostPort"], "completedTasks": e["completedTasks"]}
                        for e in get("/executors") if e["id"] != "driver"}
        else:
            per_exec = None
        spark.stop()
        return {"workers": k, "elapsed_seconds": round(statistics.median(times), 3),
                "all_runs_seconds": [round(x, 3) for x in times], "startup_seconds": round(startup, 2),
                "tasks_per_executor": per_exec}, top
    finally:
        for p in reversed(procs):
            kill(p)
        time.sleep(2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4])
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args()
    uri = "file:///" + (ROOT / "log.txt").as_posix().lstrip("/")  # Hadoop wants raw spaces, not %20

    results, top = [], None
    for k in a.workers:
        r, t = run_cluster(k, uri, a.runs)
        assert top is None or t == top, "different answer with a different number of workers"
        top = t
        results.append(r)

    with open(HERE / "top20_paths.txt", "w") as f:
        f.writelines(f"{p}\t{c}\n" for p, c in top)
    multi = max(results, key=lambda r: r["workers"] if r["workers"] == 2 else 0)
    metrics = {"roll": ROLL, "workers": multi["workers"], "elapsed_seconds": multi["elapsed_seconds"],
               "top_path": top[0][0], "top_count": top[0][1], "runs": results}
    json.dump(metrics, open(HERE / "mapreduce_metrics.json", "w"), indent=2)
    print(json.dumps(metrics, indent=2))
