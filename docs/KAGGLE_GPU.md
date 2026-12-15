# Segmentation on a free Kaggle GPU

Added 2026-12-10. Only **segmentation** moves to Kaggle. The app, PostgreSQL, Redis, MinIO and the scans stay on the PC.
When Kaggle is off, scans are segmented on the PC's CPU as before (fast mode, about 40 min per scan).

## How it works

```
PC (Docker)                                                    Kaggle notebook (GPU T4)
worker-cpu-seg  --HTTPS + secret token-->  Cloudflare quick tunnel  -->  kaggle/seg_server.py
  (gpu queue)   <--labels per face-------                                ai_engine + epoch 35 checkpoint
```

- The PC's segmentation worker (`worker-cpu-seg`) still takes every job from the `gpu` queue. With
  `SEGMENTATION_BACKEND=remote` it loads the scan, sends the mesh (vertices + faces) to Kaggle, polls for progress,
  and gets back the labels, confidences and summary. Saving to MinIO, the database, teeth STLs, audit and
  notifications all happen on the PC exactly as before.
- The PC opens only **outgoing** connections. Nothing on the PC (Postgres, Redis, MinIO, the app) is exposed.
- Kaggle side: the tunnel address is public but every request needs the secret token
  (`Authorization: Bearer ...`, at least 32 characters, compared in constant time). Traffic is HTTPS.
- Checks on every result: the server must run the approved checkpoint (epoch 35, step 21104, SHA-256
  `b3f4d155b2d0...`, verified when the server starts and again by the PC on every answer), and the face hash of the
  mesh it labelled must equal the PC's mesh, so labels line up with the original face order.
- Fallback: if Kaggle cannot be reached at the start of a job, or drops during it, the job runs on the PC CPU
  (`REMOTE_SEG_FALLBACK=local`, default). Set `REMOTE_SEG_FALLBACK=fail` to fail the job with a reason instead.
- Same code and checkpoint: Kaggle runs this repository's `ai_engine` (default `Options`, reference mode) and the
  same `.ckpt`. On a GPU the model runs with CUDA mixed precision (`torch.autocast`, as in the notebook), so a few
  faces near tooth borders can differ from the CPU result. Notebook cell 5 measures this on sample scan 1 (lower):
  it prints the share of faces with the same label as the PC CPU result, and the teeth found by each.
- The segmentation summary records `segmentation_backend` (`remote` or `local`), the device and the GPU name.

## Kaggle limits (checked 2026-12-10, they change)

- GPU: **T4 x2** is the only GPU option (the P100 was retired on 15 Sep 2026, and PyTorch 2.15 no longer supports it).
- About **30 GPU hours a week** (Kaggle: "30 hours or sometimes higher depending on demand"), shown in your Kaggle
  settings; resets weekly. A session lasts at most **12 hours**. An idle interactive session is stopped (reported as 20
  to 60 minutes); the last notebook cell keeps running, but keep the tab open.
- Internet access in notebooks needs a **phone-verified** Kaggle account.
- In busy times Kaggle may queue you before the GPU starts.
- GPU time counts while the session is on, even when no scan is being segmented: stop the session when done.

## One-time setup (you do these; about 15 minutes)

1. **Kaggle account and phone**: sign in at kaggle.com, then Settings (your picture, top right) > Phone verification.
2. **Make the shared token** on the PC, in PowerShell:
   ```powershell
   $b = New-Object byte[] 36; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b) -replace '[+/=]', ''
   ```
   Copy the result (about 46 letters and digits). It goes in two places (steps 3 and 5). Do not share it.
3. **PC `.env`** (`D:\Dental-cad-poc\.env`): add these lines (paste your token):
   ```
   SEGMENTATION_BACKEND=remote
   REMOTE_SEG_TOKEN=<your token>
   REMOTE_SEG_FALLBACK=local
   ```
   Keep `SEGMENTATION_TIMEOUT_S=10800` (the CPU fallback still needs it).
4. **Kaggle dataset** (the code and the checkpoint): kaggle.com > Create > New Dataset, title `dental-cad-gpu`,
   keep it **Private**, and upload these two files from the PC:
   - `D:\Dental-cad-poc\kaggle\dental_gpu_code.zip`
   - `D:\Dental-cad-poc\models\epoch=35-step=21104.ckpt`
   Click Create. (Kaggle may unpack the zip; the notebook handles both.)
5. **Kaggle notebook**: kaggle.com > Create > New Notebook > File > Import Notebook, choose
   `D:\Dental-cad-poc\kaggle\dental_cad_gpu_segmentation.ipynb`. In the right-hand panel:
   - Session options > Accelerator: **GPU T4 x2**; Internet: **On**.
   - Input > Add Input > Your Work > Datasets > `dental-cad-gpu`.
   - Add-ons (top menu) > Secrets > Add Secret: label `REMOTE_SEG_TOKEN`, value = your token; tick it for this notebook.
   - File > Save Version is optional; the interactive session is what runs the server.
6. **Update the PC worker** (code only, no PyTorch download), in PowerShell in `D:\Dental-cad-poc`:
   ```powershell
   docker build -f backend/Dockerfile.worker-codeupdate -t dental-cad-poc-worker .
   docker compose --profile cpu-seg up -d --no-build worker worker-cpu-seg
   ```
   This restarts the workers: wait until no scan is segmenting.

## Every time you want GPU segmentation

1. Open the notebook on Kaggle, check Accelerator = GPU T4 x2 and Internet = On, then **Run All**.
2. After about 3 to 5 minutes cell 6 prints a block like:
   ```
   Tunnel address: https://some-random-words.trycloudflare.com
   docker compose exec worker-cpu-seg python -m app.scripts.remote_seg set-url https://some-random-words.trycloudflare.com
   ```
   Run that `docker compose exec ...` line in PowerShell in `D:\Dental-cad-poc`. It checks the server (token,
   epoch 35 model) and prints `READY: Tesla T4 ...` and `Saved.` No restart is needed.
3. Upload scans as usual. The case page shows "remote GPU: model pass N of about 61".
4. When done: Kaggle > Run > **Stop session** (saves GPU hours). Optionally on the PC:
   `docker compose exec worker-cpu-seg python -m app.scripts.remote_seg clear`.
   If you forget, the PC notices the tunnel is gone and segments on its CPU.

Check the state any time: `docker compose exec worker-cpu-seg python -m app.scripts.remote_seg status`.

## Switch it off

Set `SEGMENTATION_BACKEND=local` in `.env` (or delete the line), then
`docker compose --profile cpu-seg up -d --no-build worker-cpu-seg`. Everything runs on the PC CPU as before.

## Backup GPU: Google Colab (added 2026-12-15)

Use when Kaggle has no GPU (long queue). Same server, checks, self-test and tunnel; only the notebook differs.
The PC holds one GPU address at a time: switch by running `set-url` with the address of whichever notebook is up.
No automatic Kaggle/Colab switching; if the GPU drops, jobs fall back to the PC CPU (with `REMOTE_SEG_FALLBACK=local`).
Colab is another external service (Google): only de-identified scans, and only with approval.

One-time setup:
1. Google Drive: create the folder **My Drive/dental-cad-gpu** and upload `kaggle/dental_gpu_code.zip` and
   `models/epoch=35-step=21104.ckpt`.
2. colab.research.google.com > File > Upload notebook > `kaggle/dental_cad_colab_segmentation.ipynb`.
3. Secrets (key icon, left bar): add `REMOTE_SEG_TOKEN` (same token as the PC) and turn on **Notebook access**.

Each time:
1. Runtime > Change runtime type > **T4 GPU**, then Runtime > **Run all**; allow Drive access.
2. Cell 6 prints the tunnel address and the command. In the local dev stack (with `docker-compose.local-gpu.yml` applied) run:
   `docker compose -p dental-cad-local-dev exec worker-cpu-seg python -m app.scripts.remote_seg set-url <address>`
3. When done: Runtime > Disconnect and delete runtime.

Colab limits (free tier, not published exactly): GPU not guaranteed; idle disconnect after about 90 min; sessions
up to about 12 h; daily usage caps. Regenerate the notebook after editing the Kaggle cells:
`py -3 kaggle/make_colab_notebook.py`.

## Files

- `kaggle/seg_server.py`: the GPU server (standard library HTTP; ai_engine does the work).
- `kaggle/make_notebook.py` writes `kaggle/dental_cad_gpu_segmentation.ipynb`; `kaggle/make_colab_notebook.py` writes the Colab version `kaggle/dental_cad_colab_segmentation.ipynb` from the same cells.
- `kaggle/build_bundle.py` writes `kaggle/dental_gpu_code.zip` (ai_engine, seg_server.py, self-test scan + CPU labels).
- `backend/app/pipeline/remote_segmentation.py`: PC-side client and checks; `backend/app/scripts/remote_seg.py`: set-url / status / clear.
- Settings: `SEGMENTATION_BACKEND`, `REMOTE_SEG_URL`, `REMOTE_SEG_TOKEN`, `REMOTE_SEG_FALLBACK` (`backend/app/config.py`, `.env.example`).

## Facts, assumptions, open points

- Fact: the PC's requests go out through HTTPS only; Kaggle never connects to the PC.
- Assumption: Kaggle sessions keep a running cell alive; if Kaggle stops an idle session, jobs fall back to the PC.
- Open: GPU-vs-CPU agreement is measured by notebook cell 5 on the first run; record the number in docs/POC_RESULTS.md.
- Data: the scans sent are de-identified research scans; Kaggle processes them in memory and the server drops them
  after the result is fetched (results after 1 hour at most).
