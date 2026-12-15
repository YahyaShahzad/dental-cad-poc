# Diagram-to-code mapping (Milestone 2 diagrams vs branch v2)

Date: 2026-12-15. Code: `yahyashahzad/dental-cad-poc` branch `v2`, commit `a3e22a2`.
Diagrams: `fyp diagrams/` in the project files (README.txt; `02 Class diagrams/Complete class diagram.mdj` with 66 classes; per-UC class, sequence and object diagrams; `05 ER diagrams`; `06 State machine diagrams`; `07 Architecture and other/Coding architecture.png`).

The diagrams are authoritative (CLAUDE.md). This document only records where each diagram element lives in the code and where they disagree. Nothing in the code was changed. Section 7 lists proposed alignments, which need approval first.

## How to read this

Status per diagram class:

| Mark | Meaning |
|---|---|
| ✅ Match | Same name, same role; operations present (maybe under snake_case names) |
| 🟡 Partial | Exists, but some operations or attributes are missing or behave differently |
| 🔁 Different name / shape | The behaviour exists under another name, or as a module of functions instead of a class, or split across files |
| ⛔ Non-POC stub | Outside POC scope by the scope rule; endpoint returns `501 not_in_poc` or nothing exists yet, UI shows "Not part of the POC" |
| ❌ Missing | In the diagram, in POC-relevant flow, and not in the code |

Facts vs assumptions: every row was checked against the file named. Where the match is a judgement (for example "DimensionFitter is closest to `dimensions.py`"), the row says so. Python uses snake_case, so `validateFile` ↔ `validate_file` counts as the same operation.

Note on module vs class: many diagram «control» classes are implemented as Python modules of functions (for example `case_service.py`), not as `class CaseService`. The behaviour and the name match; only the form differs. These are marked ✅ or 🔁 with "(module)".

## 1. Boundary classes (13)

| Diagram class | Operations in diagram | Code | Status | Notes |
|---|---|---|---|---|
| LoginPage | startSignIn, receiveToken, storeSession, showError | `frontend/src/pages/LoginPage.tsx`; session in `frontend/src/app/session.tsx` | 🟡 Partial | Code is an email + password form against `POST /auth/login` (httpOnly cookie). The diagram expects an external identity provider (`idToken`). No `receiveToken` step. |
| RegisterLabPage | submitRegistration, showVerifyNotice, showError | none | ❌ Missing | No route or page. Not in the Milestone 1 prototypes. |
| AcceptInvitationPage | openInvitation, redirectToIdentityProvider, completeInvitation, showError | none | ❌ Missing | Invitations do not exist in the code (see Invitation). |
| CaseFormPage | selectScan, submitOrder, showFileError, showQuotaError | `frontend/src/pages/CaseFormPage.tsx` | ✅ Match | Quota error path exists but QuotaService always allows (stub). |
| CaseDetailPage | openCase, pollStatus, showStatus, showTeethForConfirmation, confirmTarget, retryProcessing, showNotifications | split: `workspace/WorkspacePage.tsx` (open, poll), `workspace/RightPanel.tsx` `StatusTracker` (status, retry), `workspace/StepPanels.tsx` `SegmentStep` (teeth, confirm target), `components/layout/AppShell.tsx` (notifications) | 🔁 Different shape | No single "case detail" page; the prototype workspace screen combines case detail and viewer. |
| ViewerPage | openDesign, showDesign, editMargin, approveDesign, showWarnings | `workspace/WorkspacePage.tsx` + `viewer/ViewerCanvas.tsx`, `viewer/ViewerEngine.ts`; margin editing in `StepPanels.tsx` `MarginStep` | 🟡 Partial | approveDesign calls `POST /designs/{id}/approve`, which returns 501 (non-POC). |
| ExportPanel | requestExport, showProgress, downloadFiles | `workspace/StepPanels.tsx` `ExportStep` | 🔁 Different name | Same behaviour; a component inside the workspace. |
| DashboardPage | openUsage, showUsage, openAuditLog, showAuditLog, manageUsers, inviteUser, resendInvitation, cancelInvitation, removeUser, assignRole, changePlan | split: `pages/DashboardPage.tsx` (case list), `pages/AdminPages.tsx` `UsersPage`, `PlanPage`, `AuditPage` | 🔁 Different shape | Diagram puts all lab-admin screens on one class; code has four pages. invite/resend/cancel are missing (users are created directly with a password). |
| PlatformAdminPage | listLabs, suspendLab, reactivateLab, uploadTemplate, saveMaterialRule | `pages/AdminPages.tsx` `PlatformRulesPage` | ⛔ Non-POC stub | Shows templates and material rules read-only with the "Not part of the POC" notice. No lab list, suspend or reactivate. |
| StorageGateway | put, get, signedUrl | `backend/app/gateways/storage.py` `StorageGateway` | ✅ Match | Also put_json, copy, download, exists, size, ensure_bucket. |
| BillingGateway | syncSubscription, currentPlan | `backend/app/gateways/billing.py` (module: `sync_subscription`, `current_plan`, `MODE="test"`) | ✅ Match (module) | Stub in test mode, as designed. |
| SignInService (external) | showSignIn, authenticate, sendVerificationEmail, sendInvitationEmail | none | ❌ Missing | Replaced by local password auth (`services/passwords.py`, `services/auth_service.py`). No e-mail sending. |
| IdentityGateway | registerAccount, inviteAccount, verifyToken | none | ❌ Missing | Same reason. `auth_service.read_token` verifies the app's own JWT, not a provider idToken. |

## 2. Control classes: controllers (10)

| Diagram class | Operations | Code | Status | Notes |
|---|---|---|---|---|
| AuthController | login, logout | `backend/app/api/routers/auth.py` (`login`, `logout`, `me`) | ✅ Match | |
| LabController | registerLab, confirmRegistration | none (`POST /platform/labs` in `stubs.py` returns 501) | ❌ Missing | |
| InvitationController | acceptInvitation | none | ❌ Missing | |
| CaseController | createCase, getCase, listCases | `routers/cases.py` (`create_case`, `get_case`, `list_cases`) | ✅ Match | Code also has `confirm_target`, `stop_case`, `get_scan`, `get_segmentation`, `get_tooth_mesh`. |
| JobController | getJob, confirmTarget, retryJob, listNotifications | `routers/jobs.py` (`get_job`, `retry_job`, `list_notifications`, `mark_read`, `job_result`) | 🟡 Partial | **confirmTarget lives in CaseController** (`POST /cases/{id}/target`), not here. UC04 sequence calls `JobController.confirmTarget(caseId, fdi)`. |
| DesignController | getDesign, saveEdit, approve | `routers/designs.py` (`get_design`, `save_margin`, `approve`, `save_crown`) | 🟡 Partial | saveEdit = `save_margin`. approve and save_crown return 501. |
| ExportController | requestExport, getDownloadLinks | `routers/exports.py` (`request_export`, `get_download_links`) | ✅ Match | |
| UsageController | getUsage, changePlan | `routers/stubs.py` (`get_usage`, `change_plan`) | ⛔ Non-POC stub | No `usage.py` file; ARCHITECTURE §5 planned one. |
| AdminController | listAudit, inviteUser, resendInvitation, cancelInvitation, removeUser, assignRole | `routers/admin.py` (`list_audit`, `audit_filters`, `list_users`, `create_user`, `assign_role`, `deactivate`) | 🟡 Partial | removeUser = `deactivate`. inviteUser is replaced by `create_user` (direct create with password). resend/cancel missing. Business logic (role change, deactivate, audit query) is written in the router rather than in a service. |
| PlatformController | listLabs, suspendLab, reactivateLab, saveTemplate, saveMaterialRule | `routers/stubs.py` (`templates`, `material_rules`, `save_template`, `save_material_rule`, `create_lab`) | ⛔ Non-POC stub | Reads are seeded; writes return 501. listLabs, suspend, reactivate missing. |

## 3. Control classes: services (9)

| Diagram class | Operations | Code | Status | Notes |
|---|---|---|---|---|
| AuthService | authenticate, setRole, removeUser | `services/auth_service.py` (`login`, `issue_token`, `read_token`) | 🟡 Partial | authenticate = `login`. setRole and removeUser are done inline in `routers/admin.py`. |
| LabService | register, activate, suspend, reactivate, list | none | ❌ Missing | |
| InvitationService | invite, resend, cancel, accept | none | ❌ Missing | |
| CaseService | validateFile, create, setTarget | `services/case_service.py` (module: `validate_file`, `create`, `set_target`, plus `derive_status`, `refresh_status`, `detail`, `summary`, `regions_for`, `lock_case`) | ✅ Match (module) | |
| QuotaService | check | `services/quota_service.py` (`check` always returns True) | ✅ Match (stub) | |
| JobQueue | enqueue, resume, retry, find, setStatus | `services/job_queue.py` (module: `create`, `enqueue`, `retry`, `set_status`, `latest`, `stop_case`, `is_cancelled`) | 🟡 Partial | find ≈ `latest` / `deps.load_job`. **No `resume`**: after the target is confirmed, `analysis_service.start` creates new jobs instead of resuming a paused one. |
| AuditService | record, list | `services/audit_service.py` (`record`) | 🟡 Partial | list is a query inside `routers/admin.py` `list_audit`. |
| MeteringService | recordUsage, summary | `services/metering_service.py` (`record_once`, `usage`) | ✅ Match (module) | |
| NotificationService | notify, listFor | `services/notification_service.py` (`notify_lab`, `list_for`) | ✅ Match (module) | |

## 4. Control classes: AI pipeline and crown design (18)

| Diagram class | Operations | Code | Status | Notes |
|---|---|---|---|---|
| PipelineWorker | run, resume, runExport, fail; attr modelVersion | `backend/app/worker/pipeline_worker.py` (`run_job`, `segment`, `inspect_scan`, `fail`); resume ≈ `worker/analysis_worker.py` `run_chain`; runExport = `worker/export_worker.py` `run`; Celery entry points in `worker/tasks.py` | 🔁 Different shape | One diagram class is spread over three worker modules. modelVersion comes from `ai_engine/dental_ai/checkpoint.py` `LoadedModel.version`. |
| Preprocessor | clean, align; attr targetFaces | `ai_engine/dental_ai/preprocess.py` (`remove_base`, `simplify16k` → clean, 16k faces) and `orientation.py` (`search` → align) | 🔁 Different shape (module) | Base removal is a prediction-changing step and is recorded, per the AI rules. |
| SegmentationModel «interface» | segment | `ai_engine/dental_ai/segmentation.py` `SegmentationModel` (Protocol) | ✅ Match | |
| DilatedToothSegNet | loadCheckpoint, segment; attrs checkpointPath, device | `segmentation.py` `DilatedToothSegNet`; loading in `checkpoint.py` `load_checkpoint` (epoch 35 / step 21104 / SHA-256 check) | ✅ Match | loadCheckpoint is a module function, not a method. Network code itself is the vendored upstream class. |
| FdiNumbering | toRegions, matches | `ai_engine/dental_ai/fdi.py` (`class_to_fdi`, `fdi_to_class`, `jaw_of_fdi`, `neighbours`); regions built in `pipeline_worker.segment` (ToothRegion rows) and `extraction.tooth_table` | 🔁 Different shape (module) | matches (target tooth present?) is done by `case_service.regions_for` / the UI; no single function. |
| MarginDetector | detect | `ai_engine/dental_ai/analysis/margin/__init__.py` `detect` (+ `ridge.py`, `spline.py`, `refit`) | ✅ Match (module) | Split into RidgeDetector + MarginSplineFitter internally (ARCHITECTURE §8). |
| InsertionDirectionFinder | find | `analysis/insertion.py` `find` | ✅ Match (module) | |
| UndercutAnalyzer | detect, blockOut | `analysis/undercut.py` `analyse` (detect), `shadowed_faces`, `depth_field` | 🟡 Partial | detect exists as `analyse`. blockOut is crown design (non-POC). |
| CrownDesigner | design | none | ⛔ Non-POC | UC3.1 orchestrator for the 13 crown steps. |
| CrownGenerator | generate, refine | none (job type `crown` reserved; `PUT /designs/{id}/crown` → 501) | ⛔ Non-POC | |
| ConstraintChecker | check, checkThickness | none (job type `constraint_check` reserved) | ⛔ Non-POC | MaterialRule table exists, seeded. |
| CementGapBuilder | apply; attr gapMm | none | ⛔ Non-POC | |
| DimensionFitter | setBorder, setMesiodistalWidth, setBuccolingualWidth, setCrownHeight | closest: `analysis/dimensions.py` `measure` (+ `services/dimensions_service.py`, `worker/dimensions_worker.py`) | 🟡 Partial (judgement) | Code **measures** mesiodistal width, buccolingual width and crown height of the existing tooth. It does not **set** them on a crown mesh. The measured values are the natural inputs to these setters. |
| ContactAdjuster | adjustContacts | closest: `analysis/contacts.py` `analyse` (measures mesial/distal contacts) | ⛔ Non-POC (adjust) / measurement exists | Code measures contacts; adjusting a crown is non-POC. |
| OcclusionAdjuster | adjustClearance | none | ⛔ Non-POC | |
| GeometryValidator | validate | none | ⛔ Non-POC | |
| MeshRepairer | repair, isWatertight | none (job type `mesh_repair` reserved). Only `trimesh merge_vertices` at load in `io.load_scan` | ⛔ Non-POC | |
| StlExporter | writeStl, writeMetadata | `ai_engine/dental_ai/extraction.py` `export_tooth` + `worker/export_worker.py` `run`, `labelled_ply` (metadata JSON with disclaimer) | 🟡 Partial | Exports tooth STLs, labelled PLY and metadata, not a crown STL (no crown in POC). |

## 5. Entity classes (16) and ER tables

Tables are in `backend/app/domain/models/*.py` and migrations `0001_erd_baseline.py` (old ERD), `0002_poc_additions.py` (A1-A4), `0003_dimensions_job.py` (job type `dimensions`). The new ER diagram has **16 tables**; the code has **15**.

| Diagram class / table | Code | Status | Column differences (diagram → code) |
|---|---|---|---|
| Lab / `lab` | `tenancy.py` `Lab` | 🟡 | status values differ (see §6). |
| User / `app_user` | `users.py` `User` | 🟡 | **identityId missing**; **name** → `display_name` (A1); **status (text) missing**, code has `active` boolean; code adds `password_hash` (local auth). |
| Invitation / `invitation` | none | ❌ Missing | Whole table missing (invitationId, labId, userId, invitedBy, tokenHash, status, expiresAt, createdAt). |
| Plan / `plan` | `tenancy.py` `Plan` | ✅ | |
| Subscription / `subscription` | `tenancy.py` `Subscription` | ✅ | status values `active/inactive` (diagram gives none). |
| UsageRecord / `usage_record` | `tenancy.py` `UsageRecord` | ✅ | |
| Case / `dental_case` | `cases.py` `Case` | ✅ | + `case_number` (A3). |
| Scan / `scan` | `cases.py` `Scan` | ✅ | + `original_name` (A4). |
| Job / `job` | `cases.py` `Job` | ✅ columns, 🟡 status | Status values differ (§6). Code type list: segmentation, tooth_extraction, gumline, margin, contacts, insertion, undercut, report, export, evaluation, crown, constraint_check, mesh_repair, dimensions. |
| ToothRegion / `tooth_region` | `cases.py` `ToothRegion` | ✅ | |
| Design / `design` | `cases.py` `Design` | ✅ columns, 🟡 status | parentId self-link present. |
| ExportFile / `export_file` | `cases.py` `ExportFile` | ✅ | |
| AuditEntry / `audit_entry` | `users.py` `AuditEntry` | ✅ | + `case_id`, `entity_id`, `actor_label` (A2). |
| Notification / `notification` | `users.py` `Notification` | ✅ | |
| ToothTemplate / `tooth_template` | `platform.py` `ToothTemplate` | ✅ | seeded read only. |
| MaterialRule / `material_rule` | `platform.py` `MaterialRule` | ✅ | seeded read only. |

Other ER notes: diagram uses camelCase logical names (`labId`), code uses snake_case (`lab_id`), which is the normal SQL mapping. The ER subtitle says PostgreSQL 15; `docker-compose.yml` runs `postgres:16`.

## 6. State machines vs status values

| Machine | Diagram states and triggers | Code | Status |
|---|---|---|---|
| Job (`job.status`) | QUEUED → PROCESSING → {AWAITING_TOOTH_CONFIRMATION ⇄ PROCESSING, DESIGNED, EXPORTED, FAILED}; triggers enqueue, run, confirmTooth | `JOB_STATUS = queued, running, succeeded, failed, cancelled` (`domain/models/base.py`). One job row per module (segmentation, margin, ...). Transitions in `services/job_queue.py` `set_status`, `stop_case`, `retry`. | 🟡 Different model. Mapping: QUEUED=queued, PROCESSING=running, FAILED=failed (+cancelled = stopped by user). **AWAITING_TOOTH_CONFIRMATION has no job state**: segmentation ends `succeeded`, the UI asks for the tooth, and `POST /cases/{id}/target` starts new analysis jobs. DESIGNED and EXPORTED are not job states; they appear at case level as `ready_for_review` and `exported` (`case_service.derive_status`). |
| Design (`design.status`) | DESIGNED ⇄ APPROVED; editMargin creates version + 1; approve records audit | `DESIGN_STATUS = draft, ready_for_review, approved, exported`. Code only ever writes `draft`. Margin edit creates version + 1 and records audit (`design_service.save_margin_edit`) ✅. approve → 501. | 🟡 Names differ (DESIGNED ≈ draft); APPROVED transition not implemented (non-POC). |
| User (`app_user.status`) | invited, pending, active, removed; inviteUser, registerLab, email verified, acceptInvitation, resend, cancel, removeUser | no status column; `active` boolean. removeUser → `active=False` (`admin.deactivate`). | 🟡/❌ Only active/removed exist. invited and pending need invitations and registration. |
| Lab (`lab.status`) | pending → active ⇄ suspended | `ACTIVE_STATUS = active, inactive`; seeded labs are active; no transitions coded. | ❌ Values differ (inactive vs suspended; no pending); no transitions. |
| Invitation (`invitation.status`) | pending, accepted, cancelled, expired | none | ❌ Missing. |

Case status (`queued, processing, ready_for_review, dentist_approval, exported, failed`) has no state machine in the Milestone 2 set; it comes from the prototype screens.

## 7. Coding architecture diagram vs code layout

| Diagram layer / box | Code | Status | Notes |
|---|---|---|---|
| Browser · `frontend/` (React + TS, Three.js viewer) | `frontend/src/{pages,workspace,viewer,components,api}` | ✅ | |
| API layer · `backend/app/api` controllers (Auth, Case, Job, Design, Export, Usage, Admin, Lab, Invitation, Platform) | `backend/app/api/routers/{auth,cases,jobs,designs,exports,admin,analysis,stubs}.py` | 🟡 | Usage and Platform live in `stubs.py`; Lab and Invitation missing; `analysis.py` (AnalysisController) is an approved addition not drawn. |
| Service layer · AuthService, CaseService, QuotaService, MeteringService, AuditService, NotificationService, LabService, InvitationService, ExportService, MeasurementService, ReportService | `backend/app/services/*`; report in `backend/app/report/*` | 🟡 | ExportService ✅ (`export_service.py`). MeasurementService ≈ `analysis_service.py` + `dimensions_service.py`. ReportService ≈ `backend/app/report/` package (Facts, ReportWriter, TemplateWriter, LLMReportWriter, NarrativeWriter, guardrails) run by `analysis_worker.run_report`. LabService, InvitationService missing. |
| AI pipeline · `backend/app/pipeline` (Celery worker), PipelineWorker + stages | `backend/app/worker/` | 🔁 | **Folder name differs** (`worker`, not `pipeline`). |
| Pure libraries · `model/` (network + checkpoint), `crown_design/` (13 steps) | `ai_engine/dental_ai/` (segmentation, checkpoint, vendor, analysis) | 🔁 / ⛔ | Model code is in `ai_engine/dental_ai`, not `model/`. `crown_design/` does not exist (non-POC). |
| Domain · entities "own their status rules" | `backend/app/domain/models/*` | 🟡 | Status rules are in services (`case_service.derive_status`, `job_queue.set_status`), not on the entity classes. |
| Infrastructure · Repositories (SQLAlchemy) | none as a layer | 🟡 | Services and routers query the ORM session directly; there are no repository classes. |
| Infrastructure · Gateways (Identity, Billing, Storage) | `backend/app/gateways/{storage,billing}.py` | 🟡 | IdentityGateway missing. |
| Data stores · PostgreSQL 15 (16 tables), MinIO | Postgres 16 (15 tables), MinIO | 🟡 | |
| External · Billing Service (test mode), Identity provider | billing stub; no identity provider | 🟡 | |

## 8. Code classes and modules not in any diagram (reverse list)

Most of these are already approved additions in ARCHITECTURE §8; they are simply not drawn in the Milestone 2 diagrams.

Backend
- `api/routers/analysis.py` (AnalysisController ➕), `api/routers/stubs.py` review routes (ReviewController ➕, dentist link), `api/deps.py`, `config.py` `Settings`.
- `services/analysis_service.py`, `services/dimensions_service.py`, `services/design_service.py`, `services/unit_labels.py`, `services/passwords.py`.
- `worker/analysis_worker.py` (`Context`, module runners `run_gumline`, `run_margin`, `run_contacts`, `run_insertion`, `run_undercut`, `run_report`, `run_chain`), `worker/dimensions_worker.py`, `worker/export_worker.py`, `worker/remote_segmentation.py` (`RemoteClient`, GPU server client), `worker/celery_app.py`, `worker/tasks.py`.
- `report/` package: `Facts`, `ReportWriter`, `TemplateWriter`, `LLMReportWriter`, `NarrativeWriter`, `Ollama`, `guardrails.InvalidDraft`.
- `schemas/dimensions.py` (pydantic response models), `scripts/` (seed, remote_seg, recovery and validation scripts).

AI engine (`ai_engine/dental_ai/`)
- `checkpoint.py` (`LoadedModel`, `CheckpointError`), `io.py` (`Scan`, `load_scan`), `pipeline.py` (`Options`, `SegResult`, `run_segmentation`), `fast_cpu.py`.
- ARCHITECTURE §8 additions: `orientation.py` (OrientationSearch ➕), `postprocess.py` (LabelPostprocessor ➕), `refine.py` (BoundaryRefiner ➕), `transfer.py` (PredictionTransfer ➕), `extraction.py` (ToothExtractor ➕), `analysis/gumline.py` (GumLineExtractor ➕), `analysis/contacts.py` (ContactAnalyzer ➕), `analysis/margin/ridge.py` (RidgeDetector ➕), `analysis/margin/spline.py` (MarginSplineFitter ➕), `analysis/common.py` (`Arch`, `RayCaster`), `analysis/dimensions.py` (`UnitEvidence`, measurement engine).
- MeasurementQuality ➕ (approved) is not built yet.

Frontend
- `pages/ReportPage.tsx`, `pages/DentistReviewPage.tsx`, `pages/WorkspaceLanding.tsx`.
- `components/layout/AppShell.tsx`, `ErrorBoundary.tsx`, `components/ui/*`, `viewer/ViewerEngine.ts`, `viewer/meshLoader.ts`, `viewer/DimensionOverlays.ts`, `workspace/DimensionsPanel.tsx`, `workspace/RightPanel.tsx`, `api/*` (http + mock API).

## 9. Summary counts (66 diagram classes)

| | Boundary (13) | Controllers (10) | Services (9) | AI / crown (18) | Entities (16) | Total (66) |
|---|---|---|---|---|---|---|
| ✅ Match | 3 | 3 | 4 | 4 | 11 | 25 |
| 🟡 Partial | 2 | 3 | 3 | 3 | 4 | 15 |
| 🔁 Different name / shape | 3 | 0 | 0 | 3 | 0 | 6 |
| ⛔ Non-POC stub | 1 | 2 | 0 | 8 | 0 | 11 |
| ❌ Missing | 4 | 2 | 2 | 0 | 1 | 9 |

Job and Design count as partial because their status values differ from the state machines.

The ❌ group is one theme: **lab registration, invitations and an external identity provider** (RegisterLabPage, AcceptInvitationPage, SignInService, IdentityGateway, LabController, InvitationController, LabService, InvitationService, Invitation, plus User.identityId/status and the User, Lab and Invitation state machines). The ⛔ group is crown design (UC3.1) and platform administration, which are outside the POC by the scope rule.

## 10. Proposed alignments (not done; need approval)

Behaviour-free changes (low risk, no AI code touched):
1. Move confirm-target to JobController: add `POST /jobs/{id}/confirm-target` in `routers/jobs.py` that calls the same `case_service.set_target` + `analysis_service.start`; keep the old case route as an alias.
2. Add `JobQueue.find` and `JobQueue.resume` names in `job_queue.py` (resume = start the post-confirmation chain), so the UC04 sequence reads true.
3. Move business logic out of `routers/admin.py` into services: `auth_service.set_role`, `auth_service.remove_user`, `audit_service.list`.
4. Add thin class facades with the diagram names over the existing modules (CaseService, JobQueue, Preprocessor, FdiNumbering, MarginDetector, InsertionDirectionFinder, UndercutAnalyzer, StlExporter, PipelineWorker), each delegating to the current functions. AI facades must keep `parity_check.py` passing.
5. Rename `ExportPanel`/`CaseDetailPage`/`ViewerPage` only as component aliases (no file moves), or record in the report that the prototype workspace merges them.

Changes that touch the database or scope (need an explicit yes):
6. Migration `0004`: `invitation` table, `app_user.identity_id` and `app_user.status` (invited/pending/active/removed), lab status `pending/active/suspended`, job status `awaiting_tooth_confirmation`, design status `designed/approved`. Changes CHECK constraints and existing data.
7. Lab registration and invitation flow (LabController, InvitationController, LabService, InvitationService, RegisterLabPage, AcceptInvitationPage) as 501 stubs with the "Not part of the POC" notice, or as real code.
8. Folder rename `backend/app/worker` → `backend/app/pipeline` (touches imports, Celery config, Docker and the Colab bundle). Recommend changing the diagram label instead.

Diagram-side corrections (if the diagrams are to describe the POC as built):
9. Coding architecture: `backend/app/worker`, `ai_engine/dental_ai` instead of `model/`, PostgreSQL 16, mark `crown_design/` and identity provider as not in POC.
10. Job state machine: either add the per-module job model (queued/running/succeeded/failed/cancelled) or note that DESIGNED/EXPORTED are case-level states.
