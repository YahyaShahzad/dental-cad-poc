# CLAUDE.md — Dental CAD AI Analysis POC (Team SE07, UIT)

Research proof of concept around an existing trained **DilatedToothSegNet** model. Not a commercial CAD platform, not a medical device.

## Read first

`docs/REFERENCE_ANALYSIS.md` (what the references say, conflicts C-01…C-21), `docs/DATA_PIPELINE.md` (AI integration rules), then the doc for the area you touch: `ARCHITECTURE.md`, `API_SPECIFICATION.md`, `DATABASE_DESIGN.md`, `UI_SPECIFICATION.md`, `ANALYSIS_METHODS.md`, `IMPLEMENTATION_ROADMAP.md`.

Design references (in the project files, not in this repo): `interface-screenshots-fullscreen/*.png` (UI), `ALL_class_layers.png` (classes), `ALL_erd.png` (database), `ARCH.png` (architecture), `FYPMODEL (2).ipynb` (AI). They are the source of truth; do not redesign around them. If they conflict, document the conflict and ask.

## Scope

- POC (real backend): upload STL/PLY/OBJ, scan metadata, 17-class segmentation, colour view, FDI tooth extraction/selection, gum line, margin (ridge detection + spline + editing), mesial/distal contacts, insertion direction, undercuts, report, exports.
- Whole frontend is built as in the prototypes. Non-POC features (crown design/repair, subscription, billing, templates, material-rule edits, dentist link, notes) have **stub** endpoints returning `501 not_in_poc` or seeded reads, and the UI shows a "Not part of the POC" notice.

## Stack (do not swap)

React + TypeScript + Vite + Three.js · FastAPI · Celery + Redis · PostgreSQL (SQLAlchemy 2, Alembic) · MinIO · PyTorch · Open3D + Trimesh · Docker Compose. PyTorch Geometric is dropped (decided 2026-12-09; the model is plain PyTorch). The report uses an LLM behind `ReportWriter` with guardrails and a template fallback. Code is in Git (GitHub); the checkpoint, scans and `.env` are not committed. Decisions: `docs/DECISIONS.md`. Required extras for parity: `pyfqmr`, `scipy` (+ `lightning`, `torchmetrics` if loading via Lightning). Add nothing else without a written reason.

## AI rules (non-negotiable)

- Checkpoint: `poc/14` **epoch 35, global_step 21104** only. Verify epoch, step and SHA-256 at load; refuse anything else. Never substitute epoch 39.
- Do not train, fine-tune or change the model. Vendored upstream code (`ai_engine/dental_ai/vendor/`, commit `3c3f7c6`) is not edited.
- Input: `x` = 24 features from upstream `PreTransform` (unchanged); `pos` = `x[:, 9:12]` passed as a **separate** tensor. Never concatenate `pos` into `x`.
- 17 classes, 0 = gum, 1–16 teeth; class order and the FDI mapping in `fdi.py` are fixed (`q*10 + (9-c)` for c ≤ 8, `q*10 + (c-8)` otherwise; q = 1/2 upper, 3/4 lower).
- One scan per forward pass (B = 1): BatchNorm uses batch statistics. Seed torch before every forward pass (FPS fallback is random).
- Keep the original mesh (after `merge_vertices`) and its face order; all labels, measurements and exports are in original scanner coordinates, mm.
- Ground truth is never used in normal inference; only in `scripts/evaluate.py`.
- Prediction-changing steps (base removal, connected-component clean-up, MIN_FACES, LOW, SMOOTH, SPLIT_INCISORS, SWAP) are never enabled silently: store raw labels, record every step applied, show it in the UI and report.
- Any change to AI code must keep `scripts/parity_check.py` passing.

## Analysis and report rules

Every value has a status: `measured`, `estimated`, `low_confidence`, `unavailable` (+ reason). No invented numbers; no clinical-validity claims; report carries the research disclaimer. The LLM only sees the facts sheet; every number it writes must cite a fact and pass the guardrail check. The local report model (Ollama `qwen2.5:3b`, Qwen Research License, research use only) writes prose with `{F..}` markers only; values are inserted by the renderer and each section is semantically validated with a per-section template fallback (`docs/LOCAL_AI_REPORT.md`).

## Code layout

`frontend/` · `backend/app/{api/routers,services,domain/models,schemas,gateways,pipeline}` · `backend/alembic/` · `ai_engine/dental_ai/` (pure Python, no DB/HTTP imports) · `models/` and `samples/` are git-ignored.

Class names follow the class diagram (CaseController, CaseService, JobQueue, PipelineWorker, Preprocessor, SegmentationModel, DilatedToothSegNet, FdiNumbering, MarginDetector, InsertionDirectionFinder, StlExporter, StorageGateway, …). Do not rename, merge or drop them. New classes only as listed in ARCHITECTURE §8.

Database: migration `0001` is the ERD exactly; `0002` holds only approved additions (DATABASE_DESIGN §4). Large arrays go to MinIO, not rows.

## Commands (once Phase 0 exists)

- `docker compose up --build` — full stack; `docker compose --profile gpu up` for a GPU worker.
- `docker compose exec api alembic upgrade head` — migrate; `… python -m app.seed` — seed data.
- `pytest backend/tests ai_engine/tests` — Python tests; `npm --prefix frontend test` — Vitest; `npx --prefix frontend playwright test --trace off` — E2E.
- `python ai_engine/scripts/parity_check.py --ckpt models/poc14_epoch35_step21104.ckpt samples/*.stl` — AI parity gate.

## Working rules

- Planning docs are approved before code. Work phase by phase (IMPLEMENTATION_ROADMAP.md); each phase has tests and a done-when line.
- Do not delete, overwrite or restructure working files without reason. Do not touch the original notebook.
- Mark facts vs assumptions vs missing info in docs and PR descriptions.
- Use only de-identified or public scans. Teeth3DS+ is CC BY-NC-ND 4.0; upstream model repo has no licence file: research use only.
