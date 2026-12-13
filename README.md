# PDC Assignment 3 & 4 — SP23-BCS-108

CSC334 Parallel and Distributed Computing, Fall 2026. Every input is generated from the roll
number with the unmodified `gen_log.py` / `gen_image.py`, so results can be regenerated:

```
python gen_log.py SP23-BCS-108 log.txt        # 500,000-line access log (Parts I, V)
python gen_image.py SP23-BCS-108 image.raw    # 4096x4096 8-bit image (Parts III, IV)
```
`log.txt` and `image.raw` are not committed (generated, 40 MB / 16 MB).

## Part I — Parallel log-processing pipeline (`pipeline/`)
```
python pipeline/data_parallel.py   # data parallelism: N = 1,2,4,8 processes, byte-range chunks, merge on root
python pipeline/pipeline.py        # task/pipeline parallelism: Parse | Filter | Aggregate processes + queues
python pipeline/threaded.py        # data_parallel.py with threads instead of processes (GIL)
```
| output | what |
|---|---|
| `summary_data_parallel.json`, `summary_pipeline.json`, `summary_threaded.json` | required summaries |
| `results.csv` | every timed run (mode, num_workers, run, elapsed_seconds, lines_per_sec); `pipeline` rows with num_workers=1 are the single-process baseline |
| `speedup_data_parallel.png`, `speedup_threads_vs_processes.png` | speedup plots |
| `pipeline_trace.csv`, `pipeline_gantt.png` | per-chunk start/end of every stage — shows the stages overlap |

Each configuration runs 3 times after one untimed warm-up; the median is reported. Every version asserts it produces exactly the same counts as the sequential run.

## Part II — Bully leader election over XML-RPC (`election/`)
```
python election/node.py --id 0      # ... --id 4, one terminal each (port 9000+id)
python election/fault_test.py       # automated: start 5, kill -9 leader 4, then leader 3
```
XML-RPC (`xmlrpc.server` / `xmlrpc.client`, standard library) was used: request/response RPC with timeouts maps directly onto ELECTION→OK and COORDINATOR, and needs no extra install or code generation (unlike gRPC). Heartbeat every 1 s, election after 3 misses, 0.5 s RPC timeout.
Outputs: `election_log.txt` (every message, timestamped, all nodes), `election_log_before.txt/.png`, `election_log_after.txt/.png`, `fault_test_result.json`.

## Part III — CUDA 5x5 box blur (`gpu/`)
`naive.cu` (global memory only), `optimized.cu` (32x32 shared-memory tile + 2-px halo, coalesced loads), `async.cu` (4 bands x 4 CUDA streams, pinned memory, copy/compute overlap).
Run on a Kaggle T4: `python gpu/push_kaggle.py <kaggle-user>` bundles the sources into `gpu/kaggle_job.py` and runs it; it compiles with `nvcc -O3 -arch=sm_75 -Xptxas -v`, verifies every output pixel against a NumPy reference, and writes `kernel_metrics_<version>.json`, `ptxas_diagnostics.png`, `async_timeline.png` (and Nsight output where available). Results are downloaded to `gpu/results/`.

## Part IV — Cloud vs edge (`cloud_edge/`)
`blur_cpu.py` is the CPU (NumPy) version of the same blur. `time_cloud.py` times it on this machine (edge), then on a free-tier VM over plain SSH: scp upload (timed), remote run, scp download (timed), and checks both outputs are identical.
```
python cloud_edge/time_cloud.py --edge-only
python cloud_edge/time_cloud.py ubuntu@<VM-IP> --key <key.pem>
```
The cloud run used a GitHub Codespaces VM over SSH (`--ssh-config`); see `cloud_edge/NOTES.md` for why and how.
Results: `cloud_edge/timings.json`; discussion text: `cloud_edge/discussion.html`.

## Part V — MapReduce top-20 paths (`mapreduce/`)
`mapper.py` / `reducer.py` (adapted Appendix C starter; local check: `python mapreduce/mapper.py < log.txt | python mapreduce/reducer.py`).
`run_spark.py` runs the same map → reduceByKey → top-20 on a Spark standalone cluster (Option B: 1 master + K worker processes on one machine, 1 core each) for K = 1, 2, 4:
```
pip install pyspark      # + Java 17 (JAVA_HOME)
python mapreduce/run_spark.py
```
Outputs: `mapreduce/mapreduce_metrics.json`, `mapreduce/top20_paths.txt`, `spark_master_ui_*workers.png`, `spark_executors_*workers.png`.
Note: `gen_log.py` only ever produces 8 distinct paths, so the "top 20" list has 8 entries.

## Report
`report/build_report.py` builds `report/SP23-BCS-108.pdf` from the result files above.
