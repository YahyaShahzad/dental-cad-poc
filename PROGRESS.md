# Progress — local development

Local only: `http://127.0.0.1:15173`, compose project `dental-cad-local-dev`. No Git, no remote services.

| Phase | Status | Tests |
|---|---|---|
| 0 Inspection | done | — |
| 0.1 Backups, isolated runtime | done | — |
| 1 Anatomical dimension algorithms | done | 30 passed |
| 2 Backend and API integration | done | 65 passed |
| 3 Three.js dimension visualization | done | 15 frontend passed |
| 4 Local AI report generation | done, approved and frozen (2026-12-14) | 51 report tests passed (baseline 26); 15 frontend passed; typecheck clean |
| 5 Measurement accuracy validation | done, approved and frozen (2026-12-14) | 11 new accuracy tests + existing dimension tests: 22 passed, 1 skipped (fixture dir not set) |
| 6 End-to-end POC validation | done, partially approved (2026-12-14) | ai_engine 38 passed / 3 skipped; backend report+schema 51 passed / 5 skipped; frontend 15 passed; 5 API/worker integration suites not runnable (no httpx / test DB) |
| 6.1 Targeted corrections | done, approved (2026-12-14) | backend 87 passed / 0 skipped (all suites, isolated test image + throwaway Postgres); ai_engine saved-fixture test passed |
| 6.2 Fresh scan end to end | done, approved (2026-12-15) | no regression suites repeated; live checks only |
| 6.3 Unit consistency correction | done, approved and frozen (2026-12-15) | affected backend suites 80 passed; frontend 17 passed; typecheck clean |
| 7 Final documentation and UML | done, approved (2026-12-15) | documentation only; no tests rerun |
| 7.1 Final POC closure | **done** (2026-12-15) | no tests; live checks: real API mode, documented start command, backup SHA-256 verified |

## Phase 7.1 summary

Served UI is the `frontend/dist` build in real API mode; API health 200. The documented start command missed `DENTAL_DEV_REPORT_MODEL`; fixed in `docs/DEMO.md`, then the stack was stopped and restarted with the documented commands: all services up, healthy where checked. Final backup `C:\Users\MEHTAB\Desktop\dental-cad_FINAL_POC_BACKUP\v1.0_2026-12-15` (2.3 GB): source and docs (no node_modules or caches), both models (hashes identical to originals; checkpoint b3f4d155…), runtime volume tars taken with the stack stopped, pg_dump, image ids; `SHA256SUMS.txt` 1118 files, `sha256sum -c` passed. Original and runtime backups untouched. Diagram rendering skipped as instructed.

## Phase 7 summary

Documentation only, no code changes. Added `docs/AS_BUILT.md` (runtime, API and DB changes, measurement engine, local LLM, guardrails and fallback, recorded results, limitations, implemented vs planned), `docs/DEMO.md` (start and demo), and Mermaid sources in `docs/diagrams/` (deployment, report and dimensions classes, report and dimensions sequences, ERD delta). Added as-built pointers to ARCHITECTURE, API_SPECIFICATION and DATABASE_DESIGN. PNG diagrams outside the repo must be re-rendered from these sources by the team.

## Phase 6.3 summary

- Legacy module lengths and reason texts now display from recorded unit evidence: native scan units when unconfirmed; × scale (areas × scale²) as mm when declared/verified. Display and export only; stored artifacts unchanged.
- Files: `backend/app/services/unit_labels.py` (new), `api/routers/analysis.py`, `worker/export_worker.py`, `frontend/src/workspace/{dimensions.ts, StepPanels.tsx}`, tests `backend/tests/test_unit_labels.py` (new), `frontend/src/__tests__/dimensions.test.ts`; frontend rebuilt with `VITE_API_MODE=real`.
- Case 1004 missing 36/37 and low-confidence 46–48 recorded as unresolved segmentation findings.

## Phase 6.2 summary

- Distinct public scan (Poseidon3D 000052 mandible, CC BY 4.0, new hash) uploaded through the frontend as case 1004; one local CPU segmentation, 30 min 42 s, 2.33 GiB peak; geometry and face order preserved exactly; 13 teeth, 13 tooth STLs.
- FDI 36 and 37 not detected (46–48 low confidence), so target 34 was confirmed. Modules 0.2–2.7 s; dimensions with fragment/boundary/unit warnings; overlays match API endpoints in both scopes; local AI report 425 s (5/10 AI, 0 untraced numbers); PDF, JSON download, tooth download and both exports pass.
- Findings: missed 36/37 (cause not established); target can be unavailable after segmentation; legacy module texts say "mm" with unconfirmed units.
- Files: `samples/.phase6/{upload-scan.mjs, overlay-check.mjs, fresh/, run_1004_*.jsonl}`.

## Phase 6.1 summary

- Missing per-tooth STLs diagnosed as a data-copy gap (saved runs imported without `teeth/*.stl`). Recovered 43 files from saved scans and clean labels with the pipeline's `tooth_mesh`, integrity-checked, no inference, no overwrites; byte-identical to the pipeline output of duplicate case 1002.
- Tooth-mesh download and tooth STL export pass (1001, 1003). Browser JSON download passes with `Browser.setDownloadBehavior`.
- Integration suites now run: test image `dental-cad-poc-test:phase6` (declared test extras only), throwaway Postgres, fixtures in `samples/.phase6/fixtures`.
- 1002 = duplicate of 1003, not counted. Files: `backend/app/scripts/recover_tooth_stls.py`, `samples/.phase6/{Dockerfile.test, report-json-download.mjs, fixtures/}`.

## Phase 6 summary

- Passed on saved case 1003 (and 1001 in the browser): login, upload rejections, segmentation and FDI, target confirmation, analysis chain (geometry modules 0.2–6.5 s each), dimensions with warnings, 3D overlays and ruler (Chrome, 91 s), local AI report (1020 s, 4/10 AI sections), template fallback (7 s), report page, PDF print (8 pages), export zip (6.5 MB), persistence after full restart.
- Failed (data gap): saved segmentations have no per-tooth STL files, so tooth-mesh download and tooth STL export fail. Fix needs approval.
- Not run: valid upload with new segmentation (needs approval); browser JSON download step (harness).
- Cases 1002 and 1003 are byte-identical duplicates (file and face hashes).
- Details: `docs/POC_VALIDATION.md`; scripts in `samples/.phase6/`.

## Phase 5 summary

- Synthetic solids (box, cylinder, domed cylinder) with an explicit arch frame and cervical ring; analytic references split into `analytic_true` and `mesh_exact`.
- Mathematical correctness established: error vs `mesh_exact` ≤ 1e-12 % for all four metrics under rigid motion, scaling (L·s, A·s²), resolution and fragmentation. Tessellation lowers curved-surface area by 1.9 % (n = 16) to 0.0075 % (n = 256). Vertex noise σ = 0.02: ≤ 1 % on lengths, ≤ 1.2 % on area.
- Saved cases 1001–1003 (no inference, native units): reported as discrepancies only. 1001 full vs largest component: 19.6 % MD, 21.3 % BL, 66.7 % area (385 fragments); raw vs clean ≤ 0.56 %. 1002/1003 (same scan): raw vs clean ≤ 0.26 %.
- Anatomical and clinical accuracy: not established (no physical references). No algorithm change.
- Files: `ai_engine/scripts/validate_dimensions.py`, `ai_engine/tests/test_dimension_accuracy.py`, `backend/app/scripts/validate_saved_dimensions.py`, `docs/MEASUREMENT_VALIDATION.md`, `docs/validation/*.csv` (new).

## Phase 4 summary

- Narrative writer: one Ollama call per section; prose with `{F..}` markers only; trusted renderer inserts value, unit, status, scope and reasons; semantic validator (numbers, units, confidence claims, unavailable-as-absent, status contradictions, side/scope/metric/module mismatches, comparison direction and units, clinical conclusions). One retry, then template text for that section.
- Limits: 180 s per call, 1200 s per report, 4096-token context, 768 output tokens, 6 threads, 6 GB / 6 CPU container cap, model unloaded after 2 min.
- Runtime: Ollama 0.40.22 image and `qwen2.5:3b` (Qwen Research License), offline on the internal network.
- Real run, case 1003: 6 of 10 sections AI-written, 4 template; 15 calls, 40 % valid; 469 s; peak 2.53 GiB (Ollama), 208 MiB (worker); 0 untraced numbers.
- Report jobs are Celery jobs; the report page polls and stays responsive.

Modified: `backend/app/report/{narrative.py (new), generate.py, writer.py, ollama.py}`, `backend/app/config.py`, `backend/tests/{test_report_narrative.py (new), test_report.py}`, `frontend/src/pages/ReportPage.tsx` (fallback notice for partial reports), `frontend/src/types/api.ts`, `docker-compose.local-report.yml`, `docs/LOCAL_AI_REPORT.md`, `CLAUDE.md`. Added `models/ollama/` (model store).

Backend tests run in a throwaway offline container from `dental-cad-poc-worker:latest` with pytest from `samples/.phase4/deps` (see NEXT_TASK.md).
