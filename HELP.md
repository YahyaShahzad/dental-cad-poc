# Help: running the Dental CAD POC

Start with the README section "Getting started for teammates". This page covers what to do when something goes wrong, and how to ask for help.

Research prototype only. Not a medical device. Use only de-identified or public scans.

## 1. What you need

- Docker Desktop, running ("Engine running"). Every part of the app runs in Docker; without it nothing opens.
- The checkpoint `epoch=35-step=21104.ckpt` in `models/` (from the team Drive; it is not in Git). SHA-256 must start with `b3f4d155`.
- A `.env` file made from `.env.example`, with your own long random `JWT_SECRET`. Never commit `.env`, and never paste tokens or passwords into issues or chat.

## 2. Start and sign in

```
docker compose --profile cpu-seg up --build
```

Open http://localhost:5173 and sign in as `tech@demo.lab` / `demo1234` (local demo account).

The first build downloads images and Python packages and can take 10 to 30 minutes.

## 3. How long things take

| Step | Time |
|---|---|
| Upload a scan | seconds |
| Segmentation on the CPU | about 25 to 50 min per scan |
| Segmentation on a Kaggle or Colab GPU | a few minutes |
| Analysis (gum line, margin, contacts, undercut) | about 2 to 4 min |
| Report (template) | seconds |

Only one segmentation runs at a time. Other cases show "Queued" until it finishes.

## 4. Common problems

| What you see | Why | What to do |
|---|---|---|
| Page does not open | Docker Desktop is closed or containers are stopped | Start Docker Desktop, run the start command again |
| Case stuck on "Queued" for a long time | Another scan is segmenting, or no segmentation worker is running | Wait; check `docker compose ps` shows the seg worker (`--profile cpu-seg`) |
| Case stuck on "Processing" after Docker was closed | The job was cut off mid-run | Ask a teammate to cancel and retry the job (section 6) |
| App shows sample data, not your cases | Frontend built in mock mode | Build with `VITE_API_MODE=real` |
| "Generate report" greyed out | A report for this case is already running | Wait for it; the button comes back |
| Values say "native units" and "low confidence" | Scan units unconfirmed, or the tooth label has holes or extra pieces | Set the scale under "Unit evidence" only if you know it (usually 1 mm per unit); compare "Full region" and "Largest component" |
| A tooth is missing from the segmentation | The model did not detect it | Choose another tooth; the model is fixed (no retraining) |
| Crown design screens say "Not part of the POC" | Planned for the final FYP | Expected |

## 5. Faster segmentation on a free GPU

See `docs/KAGGLE_GPU.md` (Kaggle and the Colab backup). Short version: run the Kaggle or Colab notebook, copy the tunnel address it prints, and register it:

```
docker compose exec worker-cpu-seg python -m app.scripts.remote_seg set-url <tunnel address>
```

Each new notebook session gets a new address; register it again. If the GPU disconnects, scans fall back to the CPU. Kaggle queues can be long; Colab is the backup.

## 6. Where to read more

| Topic | File |
|---|---|
| What was built, results, limits | `docs/AS_BUILT.md` |
| Demo steps | `docs/DEMO.md` |
| Measurements and their accuracy | `docs/ANATOMICAL_DIMENSIONS.md`, `docs/MEASUREMENT_VALIDATION.md` |
| API | `docs/API_SPECIFICATION.md`, `http://localhost:8000/docs` |
| Rules before changing code | `CLAUDE.md`, `docs/DECISIONS.md` |

## 7. Getting help

1. Check sections 3 and 4 above.
2. Open a GitHub issue in this repository (Issues > New issue) with:
   - what you did, what you expected, what happened;
   - the case number and step (Segment, Margin, Report, Export);
   - the output of `docker compose ps` and the last 50 lines of the relevant log, for example
     `docker compose logs --tail 50 worker-cpu-seg`.
3. Remove tokens, passwords and patient information from anything you paste. Screenshots of de-identified scans are fine.
4. To change code: work on a branch and open a pull request (see `CLAUDE.md`).
