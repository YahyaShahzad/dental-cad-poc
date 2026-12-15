# End-to-end POC validation (Phase 6)

Date: 2026-12-14. Local stack `dental-cad-local-dev` at `http://127.0.0.1:15173`, CPU only, Ollama `qwen2.5:3b` offline. No new segmentation inference; saved segmentations reused. Scripts: `samples/.phase6/poc_e2e_api.py` (API, standard library, loopback only), `samples/.phase6/report-pdf.mjs` (Chrome, loopback only), existing `frontend/scripts/dimensions-e2e.mjs` and `samples/.phase4/report-browser.mjs`. Raw outputs: `samples/.phase6/*.jsonl`.

## Results

| Workflow step | Result | Time | Evidence |
|---|---|---|---|
| Login (demo lab technician) and session | Pass | 0.4–0.9 s | `/auth/login` 200, `/auth/me` role `lab_technician` |
| Case creation and upload validation | Pass (rejections only) | ≤ 0.13 s each | 422 for unsupported type, empty file, wrong jaw for tooth 36, missing jaw; case count unchanged (3 → 3) |
| Valid upload → scan inspection → segmentation | **Not run** | — | A valid upload queues new segmentation inference; needs approval |
| Segmentation results and FDI numbering (case 1003, lower) | Pass | 0.2 s | 14 teeth, FDI 31–37 and 41–47; model `DilatedToothSegNet poc14 e35 s21104` |
| Target tooth confirmation | Pass | 0.2 s | FDI 36 confirmed, unchanged, no jobs queued |
| Tooth mesh download (`/teeth/36/mesh`) | Pass after 6.1 recovery | 0.15 s | 200, 831,534 bytes (1003); 834,034 bytes (1001). Before recovery: 404 |
| Analysis chain, case 1003 | Pass | 1050.7 s total | gum line 0.2 s, margin 3.4 s, contacts 6.5 s, insertion 4.4 s, undercut 1.9 s, dimensions 2.5 s, report 1024.4 s |
| Module statuses and warnings | Pass | — | gum line measured; margin, contacts, insertion, dimensions low confidence; undercut estimated |
| Anatomical dimensions (native units, unconfirmed) | Pass | — | MD 12.022, BL 11.235, crown height 4.804, area 205.57 native units²; all low confidence (`irregular_boundary`, `ragged_boundary`, `units_unconfirmed`); 1 component, so both scopes are equal |
| 3D overlays (browser, Chrome) | Pass | 91 s | Intact 1003: confirmation, target change 36→35→36, stale-result protection, overlay alignment, isolation, manual ruler. Fragmented 1001: scope switching, warnings, unavailable height, report |
| Local AI report | Pass | 1020.5 s generation | `local_llm`, 4 of 10 sections AI (segmentation, dimensions, margin, contacts), 6 template (one call timeout; validation rejections); 15 calls, 26.7 % valid |
| Template fallback (Ollama stopped) | Pass | 7.0 s job, 0.1 s generation | `template_fallback`, "runtime unavailable"; same facts hash `1bd0e81f…` |
| Report page (browser) | Pass | 0.8 s load | 10 sections labelled (AI / template), disclaimer, 67 linked fact references, print button |
| PDF printing | Pass | — | Chrome print-to-PDF: 8 pages, 239,920 bytes |
| Report JSON download (browser) | Pass in 6.1 | — | `samples/.phase6/report-json-download.mjs` (browser-level `Browser.setDownloadBehavior`): `case1003_report.json`, 10 sections, 61 facts, statuses valid, titles match the page, same facts hash as the API |
| Export package (labelled PLY, analysis JSON, report HTML) | Pass | 5.3 s | Zip 6,514,868 bytes: `labelled_lower.ply`, `labelled_upper.ply`, `analysis.json`, `report.html`, `metadata.json` |
| Export of tooth STLs (`all_teeth_stl`, `tooth_stl:36`) | Pass after 6.1 recovery | 5.2–5.6 s | 1003: 29 tooth STLs (both jaws); 1001: 14 lower. Before recovery: job failed "tooth 11 was not segmented" |
| Persistence after full stack restart | Pass | 37 s to ready | Case, segmentation, analysis and latest report (facts hash unchanged) reloaded |

## Duplicate check (cases 1001–1003, lower scan)

| Case | Format | File SHA-256 (prefix) | Faces | Face-order hash (prefix) | Clean labels hash (prefix) |
|---|---|---|---|---|---|
| 1001 | PLY | a401dbc48ff72ace | 251,021 | bca3ff81023360e8 | 5c747a2c4e17f6b2 |
| 1002 | STL | 49389b94f6b5ae04 | 251,021 | c91dc07e306b989c | fe29976eb172276b |
| 1003 | STL | 49389b94f6b5ae04 | 251,021 | c91dc07e306b989c | fe29976eb172276b |

[F] 1002 and 1003 are byte-identical duplicates. [A] 1001 has the same face count in a different format and face order; it may be the same scan exported differently, so the three cases are not independent samples.

## Phase 6.1 corrections

**Diagnosis.** Every object of the saved runs for 1001 (lower) and 1003 (both jaws) has the same timestamp (14:26 on 2026-12-14): the runs were copied into the local store during setup, not produced by this pipeline, and `jobs/{job}/teeth/{fdi}.stl` was not copied. The pipeline writes those files when it segments (`pipeline_worker.py`), so code was not at fault. Case 1002 already had its files.

**Recovery (no inference).** `backend/app/scripts/recover_tooth_stls.py` (dry run by default) loads each succeeded run through the dimensions worker's integrity checks (face-order hash, legacy mesh comparison, per-class face counts against the summary), rebuilds each missing tooth with the pipeline's own `tooth_mesh` on the original scan and saved clean labels, checks face count, that every vertex is an original vertex, and an STL round trip, and never overwrites. Result: 43 files written (1001 lower 14, 1003 lower 14, 1003 upper 15), 0 refused, 7 s; a second dry run finds none missing. Independent check: the 14 recovered 1003 lower STLs are byte-identical (triangle data) to the pipeline-written STLs of duplicate case 1002.

**Integration tests.** Throwaway image `dental-cad-poc-test:phase6` = worker image + the backend's declared test extras (`pytest`, `httpx`, `moto[server]`); 30 packages added, none of the worker's packages changed. Throwaway `postgres:16` on an internal Docker network (removed after the run); moto S3 in the test process. Fixtures exported from saved data to `samples/.phase6/fixtures` (`lower` = 1003, `fragmented` = 1001); the worker tests use their stand-in model, so no segmentation inference ran.

| Suite | Before 6.1 | After 6.1 |
|---|---|---|
| `backend/tests` (all 8 files) | 51 passed, 5 skipped; 5 files not runnable | **87 passed, 0 skipped** (88.6 s) |
| `ai_engine` saved-fixture dimension test | skipped | 1 passed |

**Independent cases.** 1002 is a byte-identical duplicate of 1003 and is not counted. Independent saved scans: 1003 (STL) and 1001 (PLY). [A] 1001 has the same face count in another format and may be the same patient scan exported differently; counted as a separate label set only.

## Phase 6.2 fresh scan, end to end (case 1004)

Scan: Poseidon3D `000052_MODEL_mandible.stl` (Kubik and Spanel, Zenodo record 15608906, CC BY 4.0, public de-identified research dataset), copied to `samples/.phase6/fresh/lower.stl`; source left unchanged. SHA-256 `e8eedc93e661c4f8…`, 88,140 faces; differs from 1003 (`49389b94…`, 251,021 faces) and 1001 (`a401dbc4…`). One approved local inference; no remote inference.

| Step | Result | Time | Evidence |
|---|---|---|---|
| Upload through the frontend (Chrome, `samples/.phase6/upload-scan.mjs`) | Pass | 1.3 s | New-case form, jaw pre-filled `lower`, FDI 36 selected, redirected to dashboard; case #1004 |
| Segmentation (local CPU, epoch 35 checkpoint) | Pass | 1838.5 s (job 30 min 42 s) | 61 model passes, `fast` mode, peak worker memory 2.33 GiB; steps recorded: base removal, connected-component clean-up, min faces < 100 |
| Original geometry preservation | Pass | — | 88,140 faces in original order; face-order hash and recorded scan SHA-256 match; triangles identical to the uploaded file; one label per face |
| FDI numbering | Pass, with findings | — | 13 teeth: 31–35, 41–45 measured (confidence 0.85–0.96); 46 (0.75), 47 (0.69), 48 (0.74, 100 faces) low confidence. **FDI 36 and 37 not detected** |
| Target confirmation | Pass | 1.6 s | Requested 36 was not segmented, so FDI 34 (0.90, neighbours 33 and 35 present) was confirmed through the target endpoint; analysis queued |
| Geometric modules | Pass | 0.2–2.7 s each | gum line measured; margin low confidence (curvature coverage 26 %, start curve on gum line); contacts low confidence (mesial surfaces joined); insertion low confidence (no detected margin); undercut estimated |
| Dimensions (native units, unconfirmed) | Pass | 0.7 s | Full region: MD 7.899, BL 8.592, crown height 5.521, area 123.92 units², 7 components; largest component: BL 8.508, area 123.80 (others equal); all low confidence (`disconnected_fragments`, `irregular_boundary`, `ragged_boundary`, `units_unconfirmed`) |
| 3D overlays (Chrome, `overlay-check.mjs`) | Pass | 0.7 s render | MD, BL and crown-height overlay endpoints equal the API endpoints in both scopes after a scope switch; panel shows fragment, irregular, unconfirmed and native-unit notices |
| Local AI report | Pass | 425.2 s | `local_llm`, 5 of 10 sections AI (segmentation, margin, contacts, insertion/undercut, reliability), 16 calls, 31.2 % valid; 0 untraced numbers in AI sections |
| Report page, PDF, JSON download | Pass | 0.2 s load | Section labels shown; 67 fact links; PDF 9 pages, 249,933 bytes; JSON download 10 sections, 63 facts |
| Per-tooth STL generation and download | Pass | 0.09 s | 13 of 13 tooth STLs written by the pipeline, face counts equal to labels; `/teeth/34/mesh` 200, 190,884 bytes (= 84 + 50 × 3,816 faces) |
| Exports | Pass | 5.2–5.3 s | Teeth zip: 13 STLs + metadata, 989,272 bytes; standard zip: labelled PLY, analysis JSON, report HTML, 1,025,702 bytes |

Findings: (1) the model missed 36 and 37 on this scan and gave low confidence to 46–48 [F]; with ground truth unused in normal inference, whether these teeth are absent or misnumbered is not established [M]. (2) The case form requires a target before segmentation, so a target can be unavailable after inference; the user must reselect (worked). (3) Legacy module reason texts state "mm" (e.g. contact joined "11.2 mm") although units are unconfirmed; the report and dimensions use native units. Pre-existing, not changed.

## Phase 6.3 unit consistency

Cause: the legacy modules (gum line, margin, contacts, insertion, undercut) store native coordinate lengths under `*_mm` names and write "mm" into reason texts; the workspace panels and export metadata labelled them mm unconditionally.

Correction (display and export only; numbers, geometry and stored artifacts unchanged):
- `backend/app/services/unit_labels.py` reads the recorded unit evidence of the current dimensions result (the existing mechanism used by the report). Unconfirmed: lengths labelled native scan units. Declared or verified with a recorded scale: lengths × scale, areas × scale², labelled mm.
- `GET /cases/{id}/analysis` returns copies of module results with relabelled reason texts and `display_units`; the report result is unchanged (Phase 4 facts already convert).
- Export `metadata.json` and `analysis.json` record the evidence and a note on legacy `*_mm` fields instead of `"units": "mm"`; stored module results are exported unchanged.
- Frontend: gum line length, margin mean deviation, undercut area and depth, contact gap and tolerance use `formatLength` with that evidence. The physical 0.25 mm margin target is only assessed when a scale is recorded; otherwise "not assessed: units unconfirmed". The ruler already used the evidence (unchanged). Crown-design sliders and material rules are physical design values (non-POC) and stay in mm.

| Check | Result |
|---|---|
| Backend `test_unit_labels.py` (unconfirmed, declared ×0.5, verified ×2; areas squared; stored dict not mutated; unknown status → unconfirmed) + affected suites `test_report*`, `test_api`, `test_worker`, `test_dimensions_api` | 80 passed (isolated test image, throwaway Postgres) |
| Frontend Vitest (new `formatLength`/`mmScale` cases) and typecheck | 17 passed; typecheck clean |
| Live case 1004 (unconfirmed): analysis API | All five modules carry `display_units: unconfirmed`; no "<number> mm" in reasons (contacts: "joined … along 11.2 native scan units") |
| Live export (1004) | `metadata.json` and `analysis.json`: coordinates "native scan units", evidence unconfirmed; stored contact reason still says mm (artifact preserved); report HTML: 0 "<number> mm" |
| Live frontend (Chrome, `units-check.mjs`) | Margin step: "Mean deviation 0.09 native units (0.25 mm target not assessed: units unconfirmed)", "12.93 native units²", "0.474 native units", "min gap 0.00 native units (tolerance 0.05 native units)"; no measured value labelled mm |

Declared and verified evidence were tested in unit tests only; no live case was switched to declared units, so that development data stays unconfirmed. Observed: the segment step's gum line toggle shows no length value for case 1004 (same render condition as before the change; formatting is covered by tests). Process note: the first rebuild omitted `VITE_API_MODE=real` and briefly served the mock build; rebuilt in real mode and the frontend proxy was restarted.

## Unresolved segmentation findings (case 1004)

[F] FDI 36 and 37 were not labelled; 46 (0.75), 47 (0.69) and 48 (0.74, 100 faces, at the min-faces threshold) are low confidence. [M] Whether these teeth are absent from the scan, merged into neighbours, or misnumbered is not established: normal inference does not use ground truth, and the Poseidon3D slot-to-FDI crosswalk is unconfirmed. No correction was attempted. Analyses on 1004 used target 34.

## Failures and gaps

1. ~~Per-tooth STL files missing~~ — recovered in 6.1 (above).
2. **Report time on CPU is variable**: 469 s (Phase 4) and 1020 s here for the same case; one call hit the 180 s limit. Within the 1200 s budget, but the AI section count dropped from 6 to 4.
3. ~~Browser JSON download step~~ — verified in 6.1 with a browser-level download test.
4. ~~A valid upload through new segmentation~~ — completed in 6.2 (case 1004).
5. ~~Legacy module reason texts say "mm" with unconfirmed units~~ — display and exports corrected in 6.3.
6. Case 1004 undetected/low-confidence teeth: unresolved (above).

## Regression tests (isolated, offline throwaway containers)

| Suite | Result | Time |
|---|---|---|
| `ai_engine/tests` | 38 passed, 3 skipped | 88 s |
| `backend/tests/test_report.py`, `test_report_narrative.py`, `test_schema.py` | 51 passed, 5 skipped | 8 s |
| Frontend Vitest | 15 passed | < 1 s |

Could not run: `backend/tests/test_api.py`, `test_worker.py`, `test_health.py`, `test_remote_segmentation.py`, `test_dimensions_api.py` (need `httpx`, plus a test PostgreSQL and moto S3 server, which are not installed in the local images; installing them needs approval). Skipped: `test_schema.py` (5, needs test database), two checkpoint tests in `test_engine_fast.py` (they run segmentation inference), and the saved-fixture dimension test (`DENTAL_DIMENSIONS_FIXTURE_DIR` not set). The playwright mock-API script `frontend/scripts/e2e.mjs` was not run (mock API only).

## Side effects on development data

The overlay test changed case 1003's target to 35 and back to 36, which re-ran the analysis chains with template reports (Ollama stopped for that test). New report, export and analysis jobs were added for cases 1001 and 1003. No scans, segmentations or originals were modified.
