# Decisions log

| Date | # | Question (IMPLEMENTATION_ROADMAP §5) | Answer | Effect |
|---|---|---|---|---|
| 2026-12-09 | 1 | Epoch 35 checkpoint | Uploaded: `/mnt/project-files/epoch=35-step=21104.ckpt` | Verified epoch 35 / step 21104; SHA-256 `b3f4d155b2d018a230345bf72dda191eca99ff1a70f414ecb65ec5f7c5e576de` pinned in `ai_engine/dental_ai/checkpoint.py` |
| 2026-12-09 | 2 | Sample scans | Uploaded: `1/`–`4/` upper+lower STL, `Prepared tooth/restoration_{upper,lower}.stl` | Used for parity, benchmarks and margin work |
| 2026-12-09 | 3 | DB additions A1–A4 | Approved | Migration 0002 = A1–A4 |
| 2026-12-09 | 4 | Clean-up defaults | Approved (notebook defaults, raw labels stored, steps shown) | `pipeline.Options` defaults |
| 2026-12-09 | 5 | Analysis placement in 4-step workspace | Approved | UI_SPECIFICATION §3 |
| 2026-12-09 | 6 | Drop PyTorch Geometric | Yes | Not installed |
| 2026-12-09 | 7 | Deterministic template report, no LLM? | **No: LLM-assisted report wanted** | ANALYSIS_METHODS §6 rewritten; provider question open |
| 2026-12-09 | 8 | GPU for worker | "Partially yes" | Worker supports CPU and GPU; CPU timing measured (DATA_PIPELINE §6) |
| 2026-12-09 | 9 | 1–2 scans per case with jaw selector | Yes | CaseFormPage, `POST /cases` |
| 2026-12-09 | 10 | Repository | Not now; code lives in `/mnt/project-files/dental-cad-poc/` | No Git history yet: keep the folder as the source of truth |

| 2026-12-09 | card | CPU-only workers and the slow orientation search | **GPU only for segmentation** | Segmentation tasks go to the `gpu` queue, consumed only by GPU workers; CPU workers run geometry, export and report. A case waits in "Queued" until a GPU worker is up. The orientation search is never shortened |
| 2026-12-09 | card | LLM provider for the report text | **Decide later** | Report built with the template writer plus a pluggable `ReportWriter` LLM slot (same guardrails); provider wired when chosen |

## Implementation choices made in Phase 1 (reversible)

- Checkpoint loading uses Option B (state dict into the bare network, `model.` prefix stripped), because the file was saved by Lightning 2.6.6 and has no hyper-parameters. The parity check compares it with the notebook's Lightning loading.
- Base removal: the notebook transfers labels to the base-removed mesh; the app transfers to the **original** mesh and marks removed faces as excluded (brief: preserve original mesh and face correspondence). Only matters when a flat base is detected.
- Python environment for the engine: Python 3.12, torch 2.15, Lightning 2.6.6, trimesh 5.2.3, pyfqmr 0.5.0, numpy 2.5 (current releases, close to the Colab environment that saved the checkpoint; the exact Colab versions were not recorded in the notebook).

## Implementation choices made in Phases 2–12 (reversible, 2026-12-10)

| Area | Choice | Why |
|---|---|---|
| IDs | App-made primary keys are time-ordered UUIDv7 (DB default stays `gen_random_uuid()`) | `job`, `scan`, `notification` have no creation time in the ERD; v7 ids give "latest job" without a schema change |
| Job parameters | Stored as `jobs/{job_id}/params.json` in MinIO (scan id, target, options) | ERD `job` has no parameter column; no schema change |
| Scan parsing | Synchronous checks in the API (extension, size, header); mesh parsing + `metadata.json` in a `cpu` task (`pipeline.inspect_scan`) that hands valid scans to the `gpu` queue | Bad files fail fast even with no GPU worker running |
| Case status | `failed` when the latest segmentation or the latest margin job failed; other module failures show on the module only | Matches the prototype's "Failed – margin not found" |
| Label-compatible mesh | Segmentation also writes `seg/mesh.stl` with the exact face order of the labels | The viewer colours faces by index (frontend note N1) |
| Margin ridges | Only convex ridges are margin candidates (concave valleys such as the gingival crease and the inner shoulder corner are excluded) | A finish line is the outer (convex) edge; found while testing the synthetic shoulder |
| Margin edits | Refit runs synchronously in the API with `dental_ai.analysis` (no torch); new `design` version with `parent_id`, region mesh copied | ARCHITECTURE §7 "synchronous refit" |
| Exports | `export_file.stl_key` holds the zip bundle key; a case without a margin gets design version 1 (no margin) so the export can be recorded | `export_file` must reference a design (ERD) |
| Ray casting | Embree through trimesh (`embreex`), Open3D as fallback | Faster, and Open3D needs libEGL which this sandbox lacks |
| Report | Facts sheet with ids → writer (template now; LLM slot via `PROVIDERS` + `REPORT_LLM_PROVIDER`) → guardrails (one retry, per-section template fallback) | DECISIONS #7 and the "decide later" card |
| Passwords | bcrypt directly (passlib dropped: unmaintained) | |
| Review link | `GET /review/demo` returns sample data; other review endpoints 501 | Frontend S11 needs something to load; no share links in the POC (D2 deferred) |

| 2026-12-10 | card | Margin the detector cannot find | **Start from gum line, user edits** | `margin.FALLBACK = "gum_line"`: low-confidence starting margin on the gum line, editable; the case does not fail. Curvature detection is still tried first |

## 2026-12-10 Local Docker run fixes
- MinIO images (minio/minio, minio/mc) can no longer be pulled; compose builds MinIO + mc from official GitHub source (docker/minio/Dockerfile). Rebuilding needs GitHub access; version shows DEVELOPMENT.
- frontend Docker build defaults to VITE_API_MODE=real (was mock).
- POST /cases accepts multipart `files[]`/`jaws[]` (spec, what the frontend sends) as well as `files`/`jaws`; before this the real-mode frontend got 422.
- 2026-12-10: person chose CPU segmentation on their GPU-less PC (local only). Opt-in compose profile `cpu-seg` (service worker-cpu-seg consumes the gpu queue with TORCH_DEVICE=cpu, 3 h task limit). Redis visibility_timeout raised to 6 h (BROKER_VISIBILITY_TIMEOUT_S) so long CPU runs are not redelivered.
- 2026-12-10: worker image lacked `lightning` and `torchmetrics`, which the vendored model imports at module level (they had been only in the `reference` extra), so every segmentation failed with ModuleNotFoundError. Now core deps of dental_ai and of backend[worker]. Dockerfile.worker installs heavy deps in a layer before the code COPY so code changes no longer re-download PyTorch.

## 2026-12-10 Faster CPU segmentation: SEGMENTATION_MODE=fast|reference

Person chose (thread "Speed up CPU segmentation"): make each model pass faster, keep the orientation search (all 61 passes), and keep the current configuration one switch away.

- Switch: `SEGMENTATION_MODE` (`backend/app/config.py`, `DilatedToothSegNet(..., mode=)`, `segment_scan.py --mode`). `reference` = the parity-checked computation, code path unchanged (default in code, for `worker` and `worker-gpu`). `fast` = default for the `cpu-seg` worker in `docker-compose.yml`. The mode is written into the segmentation summary (`segmentation_mode`).
- Go back to the old behaviour: add `SEGMENTATION_MODE=reference` to `.env`, then `docker compose --profile cpu-seg up -d worker-cpu-seg`. Nothing else changes (same image, same checkpoint).
- What fast mode does (`ai_engine/dental_ai/fast_cpu.py`; vendored model code untouched; same checkpoint, 16k mesh, orientation search, seed and clean-up):
  1. Zeroes the ~1.08 million epoch 35 weights that are float32 denormals (|w| < 1.2e-38), and flushes denormal activations during the pass. x86 CPUs compute with denormals ~100x slower; this alone took one pass from ~43 s to ~20 s (four 1x1 convolutions went from ~20 s to ~1 s). GPUs already treat them as zero.
  2. Rewrites the pure-PyTorch furthest-point-sampling fallback to stream through memory (coordinate planes, reused buffers, `torch.minimum`), same arithmetic order and same seeded random start: ~13 s to ~3.5 s per pass.
- Measured in the 4-core build container: one pass 43 s -> 11.5 s; scan 1 lower end to end (61 passes) about 44 min -> 11.4 min. On 3 test passes the softmax outputs were bit-identical to reference mode. Parity, scan 1 lower, seed 0, CPU: `fast` vs the notebook reference (`notebook_reference_epoch35.py`, 44.4 min) passed all six checks of `parity_check.py` (orientation matrix, raw and cleaned 16k labels, 16k confidences, labels and confidences on all 170,798 original faces identical).
- Not done: fewer sampled points (changes the input the model was trained on, so labels would change) and ONNX Runtime (the remaining time is in top-k, gather and the sampling loop, not in dense layers, so little gain expected). Skipping most of the orientation search was offered and not chosen.
- Deployed to the person's PC 2026-12-10 11:15 UTC (person's choice). Full worker rebuilds there timed out twice downloading PyTorch, so the code was layered onto the existing image with `backend/Dockerfile.worker-codeupdate` (no downloads, seconds). Backup of the previous image: `dental-cad-poc-worker:before-fast`. Roll back the image: `docker tag dental-cad-poc-worker:before-fast dental-cad-poc-worker` then `docker compose --profile cpu-seg up -d --no-build worker worker-cpu-seg`.
- 2026-12-10 PC finding: segmentation jobs on the PC were cut off after 900 s (SoftTimeLimitExceeded) although worker-cpu-seg had SEGMENTATION_TIMEOUT_S=10800: the limit applied came from the sending container (api / worker, default 900 s). Fix on the PC: `SEGMENTATION_TIMEOUT_S=10800` in `.env` (all containers). `.env.example` documents it. Measured on the PC (8 cores, ~3 used): ~37 s per pass in fast mode, ~38 min per scan.
- Progress detail "model pass N" now counts passes of the current job (was cumulative per worker process).

## 2026-12-10 Segmentation on a Kaggle GPU (thread "Run segmentation on a Kaggle GPU")

Person asked to connect the project to Kaggle so segmentation runs on a free Kaggle GPU; the app, database, Redis, MinIO and scans stay on the PC.
- Design: `kaggle/seg_server.py` (token-protected HTTP, runs `ai_engine` with the epoch 35 checkpoint) in a Kaggle notebook, reached through a Cloudflare quick tunnel (no account). The PC worker calls it (outgoing HTTPS only). Chosen over a Celery worker on Kaggle, which would have needed Redis, MinIO and PostgreSQL reachable from the internet.
- Switch: `SEGMENTATION_BACKEND=local|remote` (default local = unchanged). Fallback to local CPU when Kaggle is unreachable (`REMOTE_SEG_FALLBACK=local|fail`). URL set at runtime in Redis (`app.scripts.remote_seg set-url`).
- Kaggle uses its own CUDA build of torch (pinning 2.15 from PyPI risks a driver mismatch) and the pinned numpy/scipy/trimesh/pyfqmr/lightning versions; versions are reported by `/health` and stored in the summary. GPU uses autocast as in the notebook, so labels can differ from the CPU on a few faces; notebook cell 5 measures agreement on scan 1 lower.
- No new Python dependencies on the PC (client uses urllib), so `Dockerfile.worker-codeupdate` is enough.
- Details and the person's steps: docs/KAGGLE_GPU.md.

## 2026-12-10 Margin accuracy and margin edits (person chose "Apply both fixes" on a card)

- Margin ignores gum-line vertices above half the tooth height (`margin.GUM_MAX_HEIGHT = 0.5`): gum-labelled islands on the prep's occlusal surface pulled the fallback curve up (tooth 46 on restoration_lower: 33.57 → 31.09 mm, max deviation 1.99 → 0.44 mm). `GET /cases/{id}/analysis` now returns the newest design's margin when it is a user edit (edits were saved but the view showed the detected margin); the workspace reloads the case after Save
- Insertion direction computed on a gum-line-bounded region (no detected margin) is shown as "least undercut (arrow)" with a low-confidence badge instead of "unavailable"; reason text now "no detected margin; region bounded by the gum line" (person chose "Yes, include it" on a card).

## 2026-12-13 Git repository

- The code goes into a GitHub repository so team members can clone it. `.gitignore` keeps out `.env`, the checkpoint (`*.ckpt`), all scans (`*.stl`, `*.ply`, `*.obj`, `models/`, `samples/`), caches, `node_modules`, `dist` and `kaggle/dental_gpu_code.zip`. Teammates get the checkpoint and scans from a shared Drive folder (README "Getting started for teammates").

## 2026-12-15 Segmentation transfer and boundary refinement (person approved in the thread)

- Working base is `fabihamulla/poc_cad`. Phase 1 audit: `docs/PHASE1_AUDIT.md`.
- Approved: boundary refinement **on by default**, raw labels kept, step recorded and shown; new classes
  `BoundaryRefiner` and `MeasurementQuality` added to ARCHITECTURE §8.
- Implemented (reversible): index-tracked base removal (excluded faces are gum in every label variant),
  closest-triangle transfer with probabilities / source triangle / distance / margin, graph-cut refinement.
  Historical nearest-centroid labels are still produced (`labels_baseline.u8`) and used by the parity script.
  Details and measured comparison: `docs/SEGMENTATION_TRANSFER.md`. No new dependency (scipy max-flow).
- Not committed until the person has checked it on the PC.

## 2026-12-15 Code aligned with the Milestone 2 diagrams (person chose "Full code alignment", POC only)

- Person: "Execute C but only features included in POC and just create the classes for non poc but they shouldn't
  have functionality only structure". Mapping and before/after table: `docs/DIAGRAM_CODE_MAPPING.md`.
- Real (POC): JobController.confirmTarget (`POST /jobs/{id}/confirm-target`, old `/cases/{id}/target` kept),
  JobQueue.find/resume, AuthService.setRole/removeUser and AuditService.list moved out of the admin router,
  diagram-named classes over the existing modules (CaseService, JobQueue, PipelineWorker, Preprocessor,
  FdiNumbering, MarginDetector, InsertionDirectionFinder, UndercutAnalyzer.detect, StlExporter, ...), migration 0004
  (DATABASE_DESIGN §4), User/Lab/Design/Invitation state machines on the entities, Job state derived per case.
- Structure only (raise `NotInPocError`, API 501 `not_in_poc`): `dental_ai/crown_design/` (CrownDesigner,
  CrownGenerator, ConstraintChecker, CementGapBuilder, DimensionFitter, ContactAdjuster, OcclusionAdjuster,
  GeometryValidator, MeshRepairer), UndercutAnalyzer.blockOut, LabService, InvitationService, LabController,
  InvitationController, admin invite/resend/cancel, PlatformController lab operations, IdentityGateway,
  SignInService, RegisterLabPage, AcceptInvitationPage.
- `backend/app/worker` renamed `backend/app/pipeline` (diagram name). Celery task names are unchanged
  (`pipeline.segment`, `analysis.run_chain`, ...); the Celery command is now `celery -A app.pipeline.celery_app`, so
  worker images must be rebuilt.
- Not changed: no repository layer was added (services use the SQLAlchemy session directly); AI behaviour and
  parity unchanged (no existing AI function edited, new classes only delegate).
