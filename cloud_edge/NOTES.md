# Part IV timing notes

Program: `blur_cpu.py`, a sequential NumPy 5x5 box blur (the CPU version of the Part III kernel) on the
16 MiB `image.raw` from `gen_image.py SP23-BCS-108`. Compute time = median of 5 runs after a warm-up.
All numbers are in `timings.json` (written by `time_cloud.py`).

## Edge (own laptop)
- 11th Gen Intel Core i5-1135G7 @ 2.40 GHz, 4 cores / 8 threads, Windows 11, Python 3.12, NumPy 2.5
- blur compute: ~0.40 s; no data transfer needed

## Cloud — what was actually used
No card-free AWS / Google Cloud / Azure free-tier account could be opened, so the cloud run used a
**GitHub Codespaces** machine (free personal quota): Azure VM, AMD EPYC 7763, 2 vCPU, 7 GB RAM, Ubuntu,
Python 3.14, NumPy 2.5. Disclosure: Codespaces runs the environment in a dev container on that VM and
tunnels SSH through GitHub; everything else (scp upload, ssh run, scp download) is the same as for an IaaS VM.
```
gh codespace create -R kzari898/pdc-a234-sp23-bcs-108 -b main -m basicLinux32gb
gh codespace ssh --config -c <name> > cs_config        # plain ssh/scp config
python cloud_edge/time_cloud.py cs.<name>.main --ssh-config cs_config
gh codespace delete -c <name>
```
Results (timings.json): edge compute 0.42 s; cloud compute 0.26 s (1.6x faster); SSH connection
set-up ~6.3 s per connection; upload 15.4 s (~1.8 MB/s excl. set-up); remote run over ssh 8.4 s;
download 11.2 s; cloud end-to-end ~35 s vs ~2.9 s locally. Outputs byte-identical (md5).

## Cloud with a regular free-tier IaaS VM (same script)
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
