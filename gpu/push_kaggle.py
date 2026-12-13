"""Bundle the .cu files + gen_image.py into kaggle_job.py and run it on a Kaggle T4.
Usage: python gpu/push_kaggle.py <kaggle-username>
Then:  kaggle kernels status <user>/pdc-a234-gpu-blur
       kaggle kernels output <user>/pdc-a234-gpu-blur -p gpu/results"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
user = sys.argv[1]
build = os.path.join(HERE, "kaggle_build")
os.makedirs(build, exist_ok=True)

files = {n: os.path.join(HERE, n) for n in ("naive.cu", "optimized.cu", "async.cu")}
files["gen_image.py"] = os.path.join(HERE, "..", "gen_image.py")
sources = {n: open(p).read() for n, p in files.items()}
job = open(os.path.join(HERE, "kaggle_job.py")).read()
open(os.path.join(build, "run_gpu.py"), "w").write(f"SOURCES = {json.dumps(sources)}\n\n{job}")

json.dump({"id": f"{user}/pdc-a234-gpu-blur", "title": "pdc-a234-gpu-blur", "code_file": "run_gpu.py",
           "language": "python", "kernel_type": "script", "is_private": True, "enable_gpu": True,
           "enable_internet": False, "dataset_sources": [], "kernel_sources": [],
           "competition_sources": []}, open(os.path.join(build, "kernel-metadata.json"), "w"), indent=2)

subprocess.run(["kaggle", "kernels", "push", "-p", build, "--accelerator", "NvidiaTeslaT4"], check=True)
