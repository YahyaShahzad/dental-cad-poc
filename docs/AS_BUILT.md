# As built: local POC (frozen 2026-12-15)

This file records what the code does after Phases 4 to 6.3. Where the planning docs (ARCHITECTURE, API_SPECIFICATION, DATABASE_DESIGN) differ, this file and the code win. Every result below was measured during Phases 4 to 6.3 (`docs/POC_VALIDATION.md`, `docs/MEASUREMENT_VALIDATION.md`, `docs/LOCAL_AI_REPORT.md`). Nothing was rerun for this document.

Diagrams (editable Mermaid, affected ones only): `docs/diagrams/`.

| Diagram | File | What changed from the supplied PNG |
|---|---|---|
| Deployment / component | `deployment-local.mmd` | CPU segmentation worker, optional isolated Ollama service, loopback ingress proxy, internal network |
| Class (report + dimensions) | `class-report-dimensions.mmd` | ReportWriter implementations, NarrativeWriter, Ollama client, validators, unit evidence and display labels |
| Sequence: report | `sequence-report.mmd` | Per-section model call, validation, retry, template fallback |
| Sequence: dimensions | `sequence-dimensions.mmd` | Dimensions job, integrity checks, display units |
| ERD delta | `erd-delta.mmd` | `job.type` allows `dimensions` (migration 0003); no new tables |

Unchanged and not redrawn: use case, activity, the remaining class layers, and the rest of the ERD.

## 1. Runtime (deployment)

Compose project `dental-cad-local-dev`: `docker-compose.local-dev.yml`, plus `docker-compose.local-frontend.yml` (serves `frontend/dist`) and optionally `docker-compose.local-report.yml` (Ollama).

| Service | Role | Network |
|---|---|---|
| frontend | nginx ingress proxy, UI build, `/api`, signed MinIO downloads; `127.0.0.1:15173` only | ingress + local |
| api | FastAPI | local |
| worker | Celery queue `cpu`: inspect, analysis chain, dimensions, report, export | local |
| worker-cpu-seg | Celery queue `gpu`, run on CPU: DilatedToothSegNet epoch 35 (`models/epoch=35-step=21104.ckpt`, SHA verified at load) | local |
| postgres, redis, minio, minio-init | state, broker, object storage | local |
| ollama (optional) | `ollama/ollama` 0.40.22 pinned by digest, `qwen2.5:3b`, models read-only, no published port, 6 GB / 6 CPU | local |

The `local` network is internal (no internet route). No remote segmentation, database, storage or LLM is used. The ARCHITECTURE §2 GPU worker and Kaggle remote path still exist in the code but are not used in this runtime.

## 2. Database

Migrations: `0001_erd_baseline` (ERD exactly), `0002_poc_additions` (A1 to A4), `0003_dimensions_job` (adds `dimensions` to the `job.type` CHECK). Dimension inputs (scan, segmentation run, label variant, unit evidence) are in `job.params`. Results are in MinIO.

## 3. API changes beyond API_SPECIFICATION §11

- Dimensions endpoints and shapes: `docs/ANATOMICAL_DIMENSIONS_API.md`.
- `GET /cases/{id}/analysis` now returns each non-report module result with `display_units` (`unconfirmed` / `declared` / `verified`). When units are unconfirmed, length-bearing reason text says "native units", not "mm". Stored values are unchanged (`services/unit_labels.py`).
- The report result carries `generation`: `mode` (`local_llm`, `template_fallback`, `template`), `reason`, per-section `sources`, and `metrics` (calls, retries, timeouts, seconds, tokens).
- In export `metadata.json` and `analysis.json`, `units` is now an object (coordinates, unit evidence, a note on legacy `*_mm` fields), replacing the fixed `"mm"`.
- Legacy module fields named `*_mm` hold native scan coordinates. The names are kept for compatibility.

## 4. Anatomical measurement engine

`ai_engine/dental_ai/analysis/dimensions.py::measure` works on the saved segmentation (labels, cleaned or raw), the original mesh with face order preserved, and the selected FDI tooth.
- Tooth frame from the arch and the tooth's principal axes. Mesio-distal, bucco-lingual and occluso-gingival extents, crown surface area and volume where closed, with endpoints for the overlays.
- Two scopes: the full labelled region and the largest connected component. Fragmentation is reported as a warning, never hidden.
- The worker checks the face-order hash, checksums or the legacy mesh, and class counts before measuring (`worker/dimensions_worker.py`).
- Units: values are in native scan units. They are shown as mm only when the unit evidence is `declared` or `verified` (with `millimetres_per_native_unit`). Unconfirmed units are never assumed to be millimetres.
- The frontend (Three.js) draws axes, endpoints, scope switch and warnings from the API result; `workspace/dimensions.ts` formats every length from `display_units`.

## 5. Local LLM report, guardrails and fallback

Pipeline (`backend/app/report/`): `facts.build` produces the facts sheet (value, unit, status, reason, scope). Then one model call per section (10 sections) through `NarrativeWriter`.
- The model sees fact ids, labels without digits, statuses and verified comparisons, never numeric values. It writes prose with `{F12}` markers only.
- `render_section` validates each sentence: no digits or number words, units, confidence words, unavailable facts not described as present, status contradictions, side/scope/metric/module tags, comparison direction, clinical terms, markup, unsupported "no issues" claims.
- The trusted renderer then inserts value, unit, status and scope, and appends recorded reasons.
- Invalid: one retry with feedback, then template text for that section only. Timeout (180 s per call): template for that section and continue. Budget 1200 s per report. Other provider errors stop model use for the rest of the report.
- Limits: num_ctx 4096, num_predict 768, 6 threads, keep_alive 2m, temperature 0 with a JSON schema (default 0.2), seed 7. The job is asynchronous (Celery `analysis.run_chain`, soft limit 30 min).
- Each section is labelled in the HTML and the UI ("local AI, fact-checked" or template). The research disclaimer is always present.
- Model licence: Qwen Research License, research and non-commercial use only.

## 6. Measured results (recorded, not rerun)

| Check | Result |
|---|---|
| Synthetic dimensions (box, cylinder, dome) | error ≤ 1e-12 % against exact mesh values; area tessellation error 1.9 % (n=16) to 0.0075 % (n=256); noise σ = 0.02 gives ≤ 1 % length, ≤ 1.2 % area error |
| Saved case 1001, full region vs largest component | MD 19.6 %, BL 21.3 %, area 66.7 % (385 fragments); raw vs clean ≤ 0.56 % |
| Case 1003 (saved) analysis chain | 1050.7 s total; geometry modules 0.2 to 6.5 s; report 1024 s, 4/10 AI sections |
| Template-only report | 7 s |
| Case 1004 fresh scan (Poseidon3D 000052 mandible, CC BY 4.0, 88,140 faces) | upload 1.3 s; CPU segmentation 1838.5 s, peak 2.33 GiB; 13 teeth (36 and 37 not detected; 46 to 48 low confidence); target 34 |
| Case 1004 analysis chain | 436 s; modules 0.2 to 2.7 s; report 425 s, 5/10 AI sections, 0 untraced numbers |
| Outputs | PDF 8 to 9 pages; JSON download; 13/13 tooth STLs; both export kinds; export zip 6.5 MB (1003); restart persistence passed (37 s) |
| Memory during report | Ollama about 2.3 to 2.5 GiB, worker about 210 to 270 MiB |
| Tests | backend 87 passed (all suites, Phase 6.1); after 6.3 the affected suites gave 80 passed; ai_engine 38 passed / 3 skipped; frontend 17 passed; typecheck clean; validator: 18 rejection cases fail for the intended reason |

## 7. Known limitations

- No physical reference measurements: dimension accuracy is shown only on synthetic shapes. Clinical accuracy is unknown.
- Scan units are unconfirmed for the test scans. Lengths are shown in native units.
- CPU segmentation takes about 30 min per scan. Teeth can be missed (36 and 37 in case 1004) with no ground-truth evaluation done.
- The 3B model writes about half the sections; the rest use the template. A report takes 7 to 17 min on CPU.
- Cases 1002 and 1003 are byte-identical duplicates. Only 3 independent scans were tested (1001, 1003, 1004).
- The UI gives no warning when the chosen target tooth was not segmented. The segment-step gum line toggle shows no length.
- Frontend builds need `VITE_API_MODE=real`, otherwise the mock app is served.
- Not a medical device. No clinical validation.

## 8. Implemented vs planned FYP features

| Implemented in the POC | Planned for the final FYP (stubs return `501 not_in_poc`, UI shows a notice) |
|---|---|
| Upload STL/PLY/OBJ, metadata, 17-class segmentation, FDI teeth, colour view | Crown design and crown repair generation |
| Gum line, margin (ridge + spline + edit), contacts, insertion direction, undercuts | Subscription, billing, templates, material-rule editing |
| Anatomical dimensions with two scopes, overlays, unit evidence | Dentist link, case notes |
| Local AI report with guardrails, template fallback, PDF/HTML/JSON | Physical-scale calibration workflow; clinical validation |
| Tooth STL, labelled PLY, analysis and report exports | GPU deployment, multi-user production hardening |
