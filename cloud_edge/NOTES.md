# Part IV timing notes

Program: `blur_cpu.py`, a sequential NumPy 5x5 box blur (the CPU version of the Part III kernel) on the
16 MiB `image.raw` from `gen_image.py SP23-BCS-108`. Compute time = median of 5 runs after a warm-up.
All numbers are in `timings.json` (written by `time_cloud.py`).

## Edge (own laptop)
- 11th Gen Intel Core i5-1135G7 @ 2.40 GHz, 4 cores / 8 threads, Windows 11, Python 3.12, NumPy 2.5
- blur compute: ~0.40 s; no data transfer needed

## Cloud (free-tier IaaS VM, plain SSH, no containers)
1. Create a free-tier Linux VM (AWS EC2 t2.micro/t3.micro, GCP e2-micro or Azure B1s) running Ubuntu,
   allow SSH (port 22), download the key file.
2. From the repo root on the laptop:
   `python cloud_edge/time_cloud.py ubuntu@<VM-PUBLIC-IP> --key <path-to-key.pem>`
   This installs NumPy on the VM if needed (not timed), then times:
   - `scp` upload of image.raw + blur_cpu.py (the data-transfer cost)
   - the remote run over `ssh` (blur compute time is measured on the VM itself)
   - `scp` download of the result
   and checks that the cloud output is byte-identical to the edge output (md5).
3. Stop or delete the VM afterwards so the free tier is not used up.
