# API Specification

Status: draft for approval, 2026-12-09. Legend: [F] fact, [A] assumption, [M] missing, [R] recommendation.

FastAPI, base path `/api/v1`, JSON, auth by httpOnly JWT cookie. Routers follow the controllers in the class diagram; each endpoint lists the controller method it implements. **Scope:** `core` = implemented for the POC; `stub` = exists, returns `501` or seeded read-only data (see §9).

## 1. Conventions

- IDs are UUIDs; cases also expose `case_number` (int) for display.
- Times ISO 8601 UTC.
- Errors: `{ "error": { "code": "string", "message": "human text", "details": {} } }`. Codes: `validation_error` 422, `not_found` 404, `forbidden` 403, `unauthenticated` 401, `conflict` 409, `not_in_poc` 501, `quota_exceeded` 402 (stub never returns it in the POC).
- Pagination: `?limit=50&cursor=…` on list endpoints.
- Analysis values always carry `status` ∈ {`measured`, `estimated`, `low_confidence`, `unavailable`} and `reason`.

## 2. Auth — AuthController (core)

| Method | Path | Controller method | Body / response |
|---|---|---|---|
| POST | `/auth/login` | login | `{email, password}` → `{user}` + cookie |
| POST | `/auth/logout` | logout | → 204 |
| GET | `/auth/me` | (➕ helper) | → `{user_id, display_name, email, role, lab_id}` |

## 3. Cases — CaseController (core)

| Method | Path | Method | Notes |
|---|---|---|---|
| POST | `/cases` | createCase → CaseService.validateFile, create; QuotaService.check (stub: always ok) | multipart: `files[]` (1–2), `jaws[]` (`upper`/`lower`, same order), `target_fdi`, `restoration`, `material`, `shade`. Enqueues segmentation per scan. → `201 Case` |
| GET | `/cases` | listCases | `?status=` → `[CaseSummary]` (case_number, target_fdi, material, status, status_reason, updated_at, primary action) |
| GET | `/cases/{case_id}` | getCase | → `Case` with scans, latest jobs per type, tooth regions, latest design, derived status |
| POST | `/cases/{case_id}/target` | JobController.confirmTarget → CaseService.setTarget | `{target_fdi, confirmed: true}`; writes audit "Target tooth override → n" when changed; enqueues analysis chain |
| GET | `/cases/{case_id}/scans/{scan_id}` | (➕) | → scan row + `metadata` (from metadata.json) + `download_url` |

Schemas (abridged):

```jsonc
// Case
{ "case_id": "uuid", "case_number": 1042, "status": "ready_for_review", "status_reason": null,
  "target_fdi": 36, "restoration": "single_crown", "material": "zirconia", "shade": "A1",
  "created_at": "…", "updated_at": "…",
  "scans": [{ "scan_id": "uuid", "jaw": "lower", "format": "stl", "size_bytes": 34567890,
              "original_name": "…", "metadata": { "vertices": 347577, "faces": 695206,
              "extents_mm": [70.7, 45.1, 17.5], "units_check": "ok" } }],
  "jobs": { "segmentation": JobSummary, "gumline": JobSummary, … },
  "teeth": [{ "fdi": 36, "face_count": 38731, "confidence": 0.88, "status": "measured" }],
  "target_match": { "matched": true, "fdi": 36 } }
```

## 4. Jobs — JobController (core)

| Method | Path | Method | Notes |
|---|---|---|---|
| GET | `/jobs/{job_id}` | getJob → JobQueue.find | `{job_id, type, status, model_version, started_at, finished_at, error, progress?}` |
| POST | `/jobs/{job_id}/retry` | retryJob → JobQueue.retry | → new `Job` (202) |
| GET | `/jobs/{job_id}/result` | (➕ AnalysisController) | → result JSON (§6) |
| GET | `/notifications` | listNotifications → NotificationService.listFor | → `[{notification_id, text, read_at}]` |
| POST | `/notifications/{id}/read` | (➕) | → 204 |

## 5. Segmentation outputs (core)

| Method | Path | Response |
|---|---|---|
| GET | `/cases/{case_id}/segmentation?scan_id=` | `{ job_id, model_version, seed, orientation: {candidate, confidence, matrix[3][3]}, flags: {base_removed, base_faces_removed, postprocess: true, min_faces: 100, low: 0, smooth: false, split_incisors: false}, urls: {mesh, labels_raw, labels, confidence, excluded}, teeth: [...] }` |
| GET | `/cases/{case_id}/teeth/{fdi}/mesh` | 302 to presigned STL URL |

## 6. Analysis (core, ➕ AnalysisController; can be folded into JobController)

| Method | Path | Notes |
|---|---|---|
| POST | `/cases/{case_id}/analysis` | `{modules?: ["gumline","margin","contacts","insertion","undercut","report"], options?: {labels: "clean"|"raw", insertion_direction?: [x,y,z]}}` → `202 {jobs: [...]}` |
| GET | `/cases/{case_id}/analysis` | latest result per module |

Result shapes (each wrapped in `{status, reason, inputs, parameters, units: "mm", computed_at, code_version, values}`):

```jsonc
gumline:   { "fdi": 36, "loops": [{ "points_url": "…", "closed": true, "length_mm": 31.2 }], "fragments": 1 }
margin:    { "design_id": "uuid", "version": 1, "control_points": [[x,y,z]…], "samples_url": "…",
             "closed": true, "length_mm": 30.4, "mean_deviation_mm": 0.18, "max_deviation_mm": 0.41,
             "coverage": 0.93, "edited_by_user": false }
contacts:  { "mesial": { "neighbour_fdi": 35, "min_gap_mm": 0.04, "location": [x,y,z],
                         "area_within_tolerance_mm2": 1.2, "tolerance_mm": 0.05, "status": "estimated" },
             "distal": { "neighbour_fdi": 37, "status": "unavailable", "reason": "no neighbour tooth segmented" },
             "distance_field_url": "…" }
insertion: { "direction": [x,y,z], "angle_to_occlusal_axis_deg": 6.2, "angle_to_long_axis_deg": 4.1,
             "residual_undercut_area_mm2": 0.8, "search_grid_url": "…" }
undercut:  { "direction": [x,y,z], "area_mm2": 0.8, "max_depth_mm": 0.12, "depth_field_url": "…",
             "survey_line_url": "…" }
report:    { "html_url": "…", "json_url": "…" }
```

## 7. Designs — DesignController

| Method | Path | Method | Scope |
|---|---|---|---|
| GET | `/designs/{design_id}` | getDesign | core (margin data; `mesh_key` null in POC) |
| PUT | `/designs/{design_id}/margin` | saveEdit (margin part) | core: `{control_points}` → refit + validate → new version (201); audit "Margin edited" |
| PUT | `/designs/{design_id}/crown` | saveEdit (crown params: cement gap, thickness, contact tol, occlusal height) | stub 501 |
| POST | `/designs/{design_id}/approve` | approve | stub 501 |

## 8. Exports — ExportController (core for teeth/analysis)

| Method | Path | Method | Notes |
|---|---|---|---|
| POST | `/exports` | requestExport → PipelineWorker.runExport → StlExporter | `{case_id, items: ["tooth_stl:36","all_teeth_stl","labelled_ply","analysis_json","report_html"]}` → 202 `{export_id?, job_id}`; `crown_stl` → 501 |
| GET | `/exports/{export_id}` | getDownloadLinks | → `{files: [{name, url, size}]}` |

Metadata sidecar (StlExporter.writeMetadata): case number, jaw, FDI, material, shade, restoration, insertion direction (if computed), model version, label variant, units "mm", coordinate frame "original scan", disclaimer.

## 9. Stubs (non-POC backend)

All exist so the full frontend can be wired; they return `501 {"error":{"code":"not_in_poc"}}` for writes and seeded data for reads.

| Controller | Endpoint | Behaviour |
|---|---|---|
| UsageController | `GET /usage` (getUsage) | seeded `{used: 41, allowance: 50, plan: "Starter"}`-style from usage_record count + plan seed (read is cheap and real-ish) |
| UsageController | `POST /usage/plan` (changePlan) | 501 |
| AdminController | `GET /admin/audit` (listAudit) | **core** (filters: case_id, user_id, date) |
| AdminController | `POST /admin/users`, `PATCH /admin/users/{id}` (createUser, assignRole), `DELETE` (deactivate) | **core minimal** (needed to have users); self-removal refused 409 |
| PlatformController | `GET /platform/material-rules`, `GET /platform/templates` | seeded read |
| PlatformController | `PUT /platform/material-rules` (saveMaterialRule), `POST /platform/templates` (saveTemplate), `POST /platform/labs` (createLab) | 501 |
| ReviewController ➕ | `GET /review/{token}`, `POST /review/{token}/approve`, `POST /review/{token}/comments` | 501 |
| Notes ➕ | `POST /cases/{id}/notes` | 501 |
| BillingGateway | syncSubscription, currentPlan | in-process stub, `mode="test"` |

## 10. Audit events written (AuditService.record)

`case.created`, `target.confirmed`, `target.overridden` ("Target tooth override → n"), `segmentation.completed` (actor System), `margin.detected` ("Margin detected (dev. x mm)"), `margin.edited`, `analysis.completed`, `export.created`, `user.created`, `user.role_changed`, `user.deactivated`.

## 11. As built (Phase 3–4, 2026-12-09): additions and exact shapes

These are additions to the sections above; nothing above was removed or renamed.

- **Auth**: cookie `dcad_session` (httpOnly, SameSite=Lax, 12 h). `Authorization: Bearer <jwt>` is also accepted (for scripts). `POST /auth/login` → `{user: {user_id, display_name, email, role, lab_id, active}}`. Demo users from the seed: `tech@demo.lab`, `admin@demo.lab`, `platform@demo.lab`, password `demo1234` (local only).
- **Errors**: 422 bodies carry `details.field` (`files`, `jaws`, `target_fdi`, `material`, `shade`, `restoration`) for form errors, or `details.fields` for schema errors.
- **CaseSummary** (`GET /cases`, newest activity first): `{case_id, case_number, target_fdi, material, restoration, shade, status, status_reason, created_at, updated_at, action: "open"|"retry"|null, retry_job_id}`. Dashboard "Retry" calls `POST /jobs/{retry_job_id}/retry`.
- **Case** (`GET /cases/{id}`): CaseSummary fields plus `scans[]` (with `metadata` from metadata.json, `null` until the worker has parsed the file), `jobs` (latest per type; `jobs.segmentation` = newest segmentation job, `jobs.segmentation_by_scan` = `{scan_id: JobSummary}`), `teeth[]` (`{fdi, face_count, confidence, status, jaw, scan_id, job_id}`), `target_match` (`null` before segmentation), `latest_design` (`{design_id, version, status, parent_id, created_at}` or `null`).
- **JobSummary**: `{job_id, type, status, model_version, started_at, finished_at, error, scan_id, progress}`. `progress` (segmentation, while queued/running) = `{stage: "waiting_for_gpu"|"loading_model"|"segmenting"|"saving"|"done", fraction: 0..1, detail}`.
- **Case status rule**: `failed` when the latest segmentation of a scan or the latest margin job failed (reason = job error); `exported` after a successful export; `ready_for_review` when every scan's latest segmentation succeeded and nothing is running; `processing` while something runs; otherwise `queued`.
- **Scan upload**: 1–2 files, one per jaw (`jaws[]` same order as `files[]`); the target tooth must be in an uploaded jaw. Mesh parsing (vertices, faces, extents, units check) runs in the worker; a file that cannot be read, is not in millimetres, or has fewer than 1,000 triangles fails the segmentation job with that reason.
- **Segmentation** (`GET /cases/{id}/segmentation?scan_id=`): as §5 plus `scan_id, jaw, face_count, steps_applied, seconds, segmentation_mode` (`"reference"|"fast"`, DECISIONS 2026-12-10); `teeth[]` = `{fdi, class, face_count, confidence, size_mm, status}`. Arrays: `labels.u8`/`labels_raw.u8` one uint8 class per original face (0 = gum), `confidence.f16` float16 per face, `excluded.bitmask` numpy packbits little-endian.
- **Target** (`POST /cases/{id}/target` `{target_fdi, confirmed, run_analysis=true}`) → `{changed, jobs: [JobSummary], case: Case}`. Analysis jobs are only created when that jaw's segmentation has succeeded.
- **Analysis** (`POST /cases/{id}/analysis`) → 409 before segmentation. `GET /cases/{id}/analysis` → `{gumline|margin|contacts|insertion|undercut|report: {job: JobSummary, result: <§6 shape or null>} | null}`.
- **Exports**: `POST /exports` → `{job_id, export_id: null}`; when the export job has succeeded, `GET /jobs/{job_id}/result` returns `{export_id, files: [...]}` and `GET /exports/{export_id}` the signed links.
- **Admin**: `GET /admin/users` → `[{user_id, display_name, email, role, lab_id, active, is_self}]`; `POST /admin/users` `{email, display_name, role, password}`; `GET /admin/audit?case_id=&user_id=&day=YYYY-MM-DD` → `[{audit_id, at, case_id, case_number, actor, user_id, action, entity_type}]`; `GET /admin/audit/filters` → `{cases: [{case_id, case_number}], users: [{user_id, display_name}]}`.
- **Usage**: `GET /usage` → `{used, allowance, plan, mode: "test", period_start, ratio, warning, plans: [{name, monthly_limit, current}]}`.
- **System**: `GET /system/workers` → `{gpu_workers: n|null}` so the UI can say "Queued: waiting for a GPU worker".
- **Notifications**: `GET /notifications` → `[{notification_id, text, read_at}]` for the signed-in user.
- **Viewer contract (frontend notes N1–N11, answered 2026-12-10)**:
  - N1 `segmentation.urls.mesh` is `jobs/{job_id}/seg/mesh.stl`, a binary STL written by the segmentation job with exactly the face order of `labels.u8` (the original file is used only for jobs made before this existed).
  - N2 `Case.scans[].download_url`: presigned link to the original upload, available as soon as the case exists.
  - N3 `Case.target_confirmed`: true once the target was confirmed/overridden or any analysis job exists.
  - N4 `undercut.values.depth_field_url` (+ `files.depth_field`): float32 per original face of the target scan, NaN off the analysed tooth region; `values.scan_id` names the scan. The vertex-level `depth_field {vertex_ids, depth_mm}` stays inline.
  - N5 `insertion.values.origin`: `[x,y,z]` arrow anchor 1 mm above the tooth along the direction.
  - N6 Points are inline: `margin.values.control_points` / `samples` / `candidates`, `gumline.values.loops[].points` (plus `vertex_ids`), `undercut.values.survey_line[].points`. No `*_url` for these.
  - N7 `contacts.values.{mesial,distal}.location` `[x,y,z]` (+ `target_point`, `neighbour_point`, inline `distance_field {vertex_ids, distance_mm}`).
  - N8 Report: `report.values.{html_url,json_url}`; the JSON is `{case_number, target_fdi, created_at, model_version, writer, sections: [{key, title, paragraphs[], source: "llm"|"template"}], facts: [{id, group, label, value, unit, status, reason}], disclaimer, …}`.
  - N10 `GET /review/demo` returns a seeded read of the demo lab's newest case; other tokens 404; approve/comment stay 501.
  - Margin edits: `PUT /designs/{id}/margin` returns the new design `{design_id, version, parent_id, status, margin: <result>, jobs: [job_id…]}` and re-runs insertion, undercut and report against the edited margin. The latest margin is `Case.latest_design` → `GET /designs/{id}`; `GET /cases/{id}/analysis` `margin` shows the detected (job) result.
  - Any result with `values.files` gets `values.urls` and `values.<name>_url` (signed, 15 min) when read through the API.


## As built (2026-12-15)

Where this document differs from the code, `docs/AS_BUILT.md` describes what was built: `display_units` on analysis results, report `generation` mode and metrics, object-valued `units` in export metadata (§3). Dimensions endpoints: `docs/ANATOMICAL_DIMENSIONS_API.md`.

## Milestone 2 alignment (2026-12-15)

| Route | Controller.operation | POC |
|---|---|---|
| `POST /jobs/{job_id}/confirm-target` `{target_fdi, confirmed?, run_analysis?, options?}` | JobController.confirmTarget | real; same body and answer as `POST /cases/{id}/target`, which stays |
| `GET /cases/{id}` gains `job_state` | Job state machine (derived) | real |
| `GET /auth/me`, users list: `status` | User state machine | real |
| `POST /admin/invitations`, `POST /admin/invitations/{id}/resend`, `DELETE /admin/invitations/{id}` | AdminController.inviteUser / resendInvitation / cancelInvitation | 501 |
| `POST /labs/register`, `POST /labs/confirm` | LabController.registerLab / confirmRegistration | 501 |
| `POST /invitations/{token}/accept` | InvitationController.acceptInvitation | 501 |
| `GET /platform/labs`, `POST /platform/labs/{id}/suspend`, `POST /platform/labs/{id}/reactivate` | PlatformController.listLabs / suspendLab / reactivateLab | 501 |

UsageController moved to `api/routers/usage.py` and PlatformController to `api/routers/platform.py` (same routes).
Any `NotImplementedError` (structure-only classes) is answered as 501 `not_in_poc`.
