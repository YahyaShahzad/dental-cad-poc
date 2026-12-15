# Dental CAD AI Analysis POC (Team SE07, UIT)

Research prototype around the trained DilatedToothSegNet (epoch 35). Not a medical device.

- Plan and specs: `docs/` (start with `REFERENCE_ANALYSIS.md`; decisions in `DECISIONS.md`; API as built in `API_SPECIFICATION.md` §11).
- Rules for contributors and coding agents: `CLAUDE.md`.
- Problems running it, or need help: `HELP.md`. Demo steps: `docs/DEMO.md`. What was built: `docs/AS_BUILT.md`.

## Getting started for teammates

1. Clone the repo: `git clone https://github.com/YahyaShahzad/dental-cad-poc.git` and `cd dental-cad-poc`.
2. Get the files that are not in Git from the team's shared Drive folder:
   - `epoch=35-step=21104.ckpt` (about 47 MB) → put it in `models/`. SHA-256 must be `b3f4d155b2d018a230345bf72dda191eca99ff1a70f414ecb65ec5f7c5e576de` (the app refuses any other checkpoint; never use epoch 39).
   - Sample scans `1/` to `4/` (`upper.stl`, `lower.stl`) and `Prepared tooth/` → put them in `samples/` (for uploading in the app).
   - Kaggle GPU only: copy `samples/1/lower.stl` to `kaggle/selftest/scan1_lower.stl`, then run `python kaggle/build_bundle.py` (see `docs/KAGGLE_GPU.md`).
3. `cp .env.example .env` and set `JWT_SECRET` to a long random string. Never commit `.env`.
4. Start it with Docker (see "Run (Docker)" below). No NVIDIA GPU: use `docker compose --profile cpu-seg up --build`.
5. Before changing code, read `CLAUDE.md` and `docs/DECISIONS.md`. Work on a branch and open a pull request.

Not in Git on purpose: `.env`, the checkpoint, all STL/PLY/OBJ scans, caches, `node_modules`, `dist`, and `kaggle/dental_gpu_code.zip` (rebuilt by `build_bundle.py`).

## Layout

| Folder | What |
|---|---|
| `frontend/` | React + TypeScript + Vite + Three.js (all screens S1–S13) |
| `backend/` | FastAPI API (`app/api`), services, ORM (`app/domain`), Alembic migrations, Celery worker (`app/pipeline`), report (`app/report`) |
| `ai_engine/` | `dental_ai`: notebook pipeline (segmentation) + `analysis/` (gum line, margin, contacts, insertion, undercut); vendored upstream model code |
| `models/` | put `epoch=35-step=21104.ckpt` here (not committed) |

## Run (Docker)

```
cp .env.example .env                 # set JWT_SECRET to a long random string
cp "<path>/epoch=35-step=21104.ckpt" models/
docker compose --profile gpu up --build   # segmentation needs the GPU worker; without it cases stay "Queued"
open http://localhost:5173           # API docs: http://localhost:8000/docs  health: /api/v1/health
```

The API container runs `alembic upgrade head` and the seed on start. Sample users (local only): `tech@demo.lab`, `admin@demo.lab`, `platform@demo.lab`, password `demo1234`.

## Pipeline

1. `POST /cases` (1–2 scans, one per jaw) → files in MinIO → `pipeline.inspect_scan` (cpu queue: parse, units check, `metadata.json`) → `pipeline.segment` (gpu queue: notebook cell 141 pipeline, epoch 35, seeded, B = 1) → labels, confidences, tooth STLs, `tooth_region` rows, notification.
2. `POST /cases/{id}/target` → analysis chain on the cpu queue: gum line → margin (ridge + spline; creates a `design`) → contacts → insertion → undercut → report.
3. `PUT /designs/{id}/margin` → refit, new design version, re-run insertion/undercut/report.
4. `POST /exports` → zip (tooth STLs, labelled PLY, analysis JSON, report) + metadata sidecar; usage recorded once.

## Tests (no Docker)

Needs PostgreSQL 16 (database `dental_cad_test`, user `dental`) and the Python packages; S3 is simulated with moto.

```
pip install -e "ai_engine[analysis,test]" -e "backend[api,worker,test]"
pytest ai_engine/tests            # FDI, features, checkpoint, synthetic geometry with known answers
pytest backend/tests              # schema vs ERD, API, worker end to end (stand-in model)
python ai_engine/scripts/parity_check.py ref.npz app.npz   # notebook vs app, same seed
```

## Run the AI engine on one scan

```
python ai_engine/scripts/segment_scan.py scan.stl lower models/epoch=35-step=21104.ckpt out.npz
```

The orientation search runs 61 model passes per scan. On a 4-core CPU one pass takes about 43 s in `reference` mode (about 44 minutes per scan) and about 11.5 s in `fast` mode (about 11.5 minutes per scan); on a GPU it should take about a minute (estimate, not measured here). Add `--mode fast` to use the fast mode.

### Segmentation mode (`SEGMENTATION_MODE`)

| Value | What | Default for |
|---|---|---|
| `reference` | The parity-checked computation, unchanged | `worker`, `worker-gpu`, scripts |
| `fast` | Same model, steps and labels; CPU speed-ups (denormal weights zeroed, faster point sampling), see `docs/DECISIONS.md` 2026-12-10 | `worker-cpu-seg` (`--profile cpu-seg`) |

Switch back to the old behaviour on the CPU worker: add `SEGMENTATION_MODE=reference` to `.env`, then `docker compose --profile cpu-seg up -d worker-cpu-seg`. Remove the line (or set `fast`) and run the same command to switch again.

## Limits

- Segmentation is the trained model as is; prepared teeth were not in its training data.
- Margin, contacts, insertion and undercut are geometric methods (docs/ANALYSIS_METHODS.md) tested on synthetic shapes with known answers; on scans they are estimates.
- The report's language-model provider is not chosen yet: reports use the template writer behind the same guardrails.
- Crown design, billing, subscriptions, templates, the dentist link and notes are UI only (API returns `501 not_in_poc`).
