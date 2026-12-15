# Diagram-to-code mapping (Milestone 2 diagrams vs branch v2)

Diagrams: `fyp diagrams/` in the project files (`02 Class diagrams/Complete class diagram.mdj`, 66 classes; per-UC class, sequence and object diagrams; `05 ER diagrams`; `06 State machine diagrams`; `07 Architecture and other/Coding architecture.png`).

History
- 2026-12-15, commit `f2aa8e5`: first mapping. 25 classes matched, 15 partly, 6 under another name or shape, 11 non-POC, 9 missing.
- 2026-12-15, alignment: the person chose "Full code alignment" for POC features only: *"Execute C but only features included in POC and just create the classes for non poc but they shouldn't have functionality only structure"*. This file now describes the code **after** that change.

Every one of the 66 diagram classes now has a code class with the diagram name. A class is either:

| Mark | Meaning |
|---|---|
| **Real** | Works in the POC. Where the code was already a module of functions, the diagram-named class delegates to those functions (no behaviour change) |
| **Real (stub)** | Works as designed for the POC, which is a stub by design (QuotaService always allows, BillingGateway test mode) |
| **Partly real** | Some operations work; the others are structure only |
| **Structure** | Operations exist with the diagram names and parameters but raise `NotInPocError` (a `NotImplementedError`); the API answers HTTP 501 `not_in_poc`, the UI shows "Not part of the POC" |

Facts vs assumptions: every location below was checked in the code. Where the diagram groups things differently from the prototype screens, the row says how.

## 1. Boundary classes (13)

| Diagram class | Code | Mark | Notes |
|---|---|---|---|
| LoginPage | `frontend/src/pages/LoginPage.tsx` | Partly real | Local email + password sign-in. The identity-provider steps (startSignIn, receiveToken) are not in the POC. |
| RegisterLabPage | `frontend/src/pages/RegisterLabPage.tsx`, route `/register` | Structure | Form shown, Register disabled, NotInPoc notice. |
| AcceptInvitationPage | `frontend/src/pages/AcceptInvitationPage.tsx`, route `/invitations/:token` | Structure | |
| CaseFormPage | `frontend/src/pages/CaseFormPage.tsx` | Real | |
| CaseDetailPage | `frontend/src/boundary.ts` → `workspace/WorkspacePage.tsx` (status tracker, target confirmation, retry) | Real | The prototype workspace is both CaseDetailPage and ViewerPage. |
| ViewerPage | `boundary.ts` → `workspace/WorkspacePage.tsx` + `viewer/*` (3D, margin editing) | Partly real | approveDesign is the dentist link (501). |
| ExportPanel | `boundary.ts` → `workspace/StepPanels.tsx` `ExportStep` | Real | |
| DashboardPage | `pages/DashboardPage.tsx` + `pages/AdminPages.tsx` (Users, Plan, Audit) | Partly real | Usage, audit, users and roles are real; invite/resend/cancel and changePlan are 501. |
| PlatformAdminPage | `boundary.ts` → `pages/AdminPages.tsx` `PlatformRulesPage` | Structure | Seeded reads; lab list, suspend and reactivate shown disabled. |
| StorageGateway | `backend/app/gateways/storage.py` `StorageGateway` | Real | |
| BillingGateway | `backend/app/gateways/billing.py` `BillingGateway` | Real (stub) | currentPlan real; syncSubscription 501. |
| SignInService | `backend/app/gateways/identity.py` `SignInService` | Structure | |
| IdentityGateway | `backend/app/gateways/identity.py` `IdentityGateway` | Structure | `app_user.identity_id` exists for it. |

## 2. Controllers (10), `backend/app/api/routers/`

| Diagram class | Code | Mark | Operations |
|---|---|---|---|
| AuthController | `auth.py` | Real | login, logout (+ me) |
| LabController | `labs.py` | Structure | registerLab `POST /labs/register`, confirmRegistration `POST /labs/confirm` |
| InvitationController | `invitations.py` | Structure | acceptInvitation `POST /invitations/{token}/accept` |
| CaseController | `cases.py` | Real | createCase, getCase, listCases (+ stop, scans, segmentation, tooth mesh) |
| JobController | `jobs.py` | Real | getJob, **confirmTarget `POST /jobs/{id}/confirm-target`** (new; `POST /cases/{id}/target` kept for the current UI, same code), retryJob, listNotifications |
| DesignController | `designs.py` | Partly real | getDesign, saveEdit (margin edit → new version) real; approve 501 |
| ExportController | `exports.py` | Real | requestExport, getDownloadLinks |
| UsageController | `usage.py` (moved out of `stubs.py`) | Partly real | getUsage real, changePlan 501 |
| AdminController | `admin.py` | Partly real | listAudit, assignRole, removeUser real (logic now in services); inviteUser, resendInvitation, cancelInvitation 501 |
| PlatformController | `platform.py` (moved out of `stubs.py`) | Structure | listLabs, suspendLab, reactivateLab, saveTemplate, saveMaterialRule 501; template and rule reads seeded |

## 3. Services (9), `backend/app/services/`

| Diagram class | Code | Mark | Notes |
|---|---|---|---|
| AuthService | `auth_service.py` `AuthService` | Real | authenticate, **setRole, removeUser** (moved from the admin router) |
| LabService | `lab_service.py` `LabService` | Structure | register, activate, suspend, reactivate, list |
| InvitationService | `invitation_service.py` `InvitationService` | Structure | invite, resend, cancel, accept |
| CaseService | `case_service.py` `CaseService` | Real | validateFile, create, setTarget |
| QuotaService | `quota_service.py` `QuotaService` | Real (stub) | check always allows |
| JobQueue | `job_queue.py` `JobQueue` | Real | enqueue, **resume** (new: continues after the tooth is confirmed), retry, **find** (new), setStatus |
| AuditService | `audit_service.py` `AuditService` | Real | record, **list** (moved from the admin router) |
| MeteringService | `metering_service.py` `MeteringService` | Real | recordUsage, summary |
| NotificationService | `notification_service.py` `NotificationService` | Real | notify, listFor |

## 4. AI pipeline and crown design (18)

| Diagram class | Code | Mark | Notes |
|---|---|---|---|
| PipelineWorker | `backend/app/pipeline/pipeline_worker.py` `PipelineWorker` | Real | run, resume (analysis chain), runExport, fail; modelVersion. Folder renamed from `worker/` |
| Preprocessor | `ai_engine/dental_ai/preprocess.py` `Preprocessor` | Real | clean (base removal, recorded, + 16k simplification), align (orientation search); targetFaces fixed at 16000 |
| SegmentationModel «interface» | `dental_ai/segmentation.py` `SegmentationModel` | Real | |
| DilatedToothSegNet | `dental_ai/segmentation.py` `DilatedToothSegNet` | Real | **loadCheckpoint** classmethod added (epoch 35 / step 21104 / SHA-256 checks unchanged), segment, device |
| FdiNumbering | `dental_ai/fdi.py` `FdiNumbering` | Real | toRegions, matches (+ class↔FDI mapping, unchanged) |
| MarginDetector | `dental_ai/analysis/margin/__init__.py` `MarginDetector` | Real | detect, refit |
| InsertionDirectionFinder | `dental_ai/analysis/insertion.py` `InsertionDirectionFinder` | Real | find |
| UndercutAnalyzer | `dental_ai/analysis/undercut.py` `UndercutAnalyzer` | Partly real | detect real; blockOut structure |
| StlExporter | `dental_ai/extraction.py` `StlExporter` (+ `pipeline/export_worker.py`) | Real | writeStl (teeth), writeMetadata |
| CrownDesigner | `dental_ai/crown_design/designer.py` | Structure | design |
| CrownGenerator | `crown_design/generator.py` | Structure | generate, refine |
| ConstraintChecker | `crown_design/constraints.py` | Structure | check, checkThickness |
| CementGapBuilder | `crown_design/cement_gap.py` | Structure | apply, gapMm |
| DimensionFitter | `crown_design/dimensions.py` | Structure | setBorder, setMesiodistalWidth, setBuccolingualWidth, setCrownHeight. The POC **measures** these on the natural tooth (`analysis/dimensions.py`) |
| ContactAdjuster | `crown_design/adjusters.py` | Structure | adjustContacts. The POC **measures** contacts (`analysis/contacts.py`) |
| OcclusionAdjuster | `crown_design/adjusters.py` | Structure | adjustClearance |
| GeometryValidator | `crown_design/constraints.py` | Structure | validate |
| MeshRepairer | `crown_design/repair.py` | Structure | repair, isWatertight |

## 5. Entities (16) and ER tables, `backend/app/domain/models/`

| Diagram class / table | Code | Mark | Notes |
|---|---|---|---|
| Lab / `lab` | `tenancy.py` `Lab` | Real | status pending/active/suspended (0004, A7); transitions on the entity |
| User / `app_user` | `users.py` `User` | Real | + identity_id, status (0004, A5); name = `display_name` (A1); `password_hash` and `active` kept (local sign-in) |
| Invitation / `invitation` | `users.py` `Invitation` | Structure (table real) | 0004, A6 |
| Plan, Subscription, UsageRecord | `tenancy.py` | Real | |
| Case / `dental_case` | `cases.py` `Case` | Real | + case_number (A3) |
| Scan, Job, ToothRegion, ExportFile | `cases.py` | Real | Scan + original_name (A4) |
| Design / `design` | `cases.py` `Design` | Real | status designed/approved (0004, A8) |
| AuditEntry / `audit_entry` | `users.py` | Real | + case_id, entity_id, actor_label (A2) |
| Notification | `users.py` | Real | |
| ToothTemplate, MaterialRule | `platform.py` | Real (seeded, read only) | |

The database now has the 16 tables of the ER diagram (`tests/test_schema.py::test_head_has_the_16_tables_of_the_milestone2_erd`). Remaining differences: snake_case column names (normal SQL mapping); Postgres 16 in Compose (diagram subtitle says 15).

## 6. State machines

| Machine | Code | Mark |
|---|---|---|
| Job | Derived per case: `case_service.job_state` → `job_state` in `GET /cases/{id}` with QUEUED, PROCESSING, AWAITING_TOOTH_CONFIRMATION, DESIGNED, EXPORTED, FAILED. confirmTooth = `POST /jobs/{id}/confirm-target` → JobQueue.resume | Real. The `job` table keeps one row per module (queued/running/succeeded/failed/cancelled); a stored diagram-style Job would need the pipeline redesigned |
| Design | `Design.TRANSITIONS` designed → approved; editMargin creates version + 1 (design_service, audited) | designed real; approve is the dentist link (501) |
| User | `User.TRANSITIONS`, `User.remove()`; sign-in needs status active and lab active | active → removed real; invited/pending need invitations and registration (structure) |
| Lab | `Lab.TRANSITIONS` pending → active ⇄ suspended | values and rules real; no POC operation changes them (LabService structure) |
| Invitation | `Invitation.TRANSITIONS` pending → pending/accepted/cancelled/expired | structure |

## 7. Coding architecture

| Diagram box | Code |
|---|---|
| Browser · `frontend/` | `frontend/src` (diagram-named boundary map in `src/boundary.ts`) |
| API layer · controllers | `backend/app/api/routers/` (auth, labs, invitations, cases, jobs, designs, exports, usage, admin, platform, + analysis ➕, stubs for the dentist link ➕) |
| Service layer | `backend/app/services/` incl. `export_service.ExportService`, `measurement_service.MeasurementService`, `report_service.ReportService`, `lab_service`, `invitation_service` |
| AI pipeline · `backend/app/pipeline` | `backend/app/pipeline/` (renamed from `worker/`) |
| Pure libraries · `model/`, `crown_design/` | `ai_engine/dental_ai/` (model and analysis), `ai_engine/dental_ai/crown_design/` (structure) |
| Domain · entities own their status rules | `domain/models/*` with `StatusMachine` (`TRANSITIONS`, `move_to`) |
| Infrastructure · repositories | **Not added**: services use the SQLAlchemy session directly. Adding a repository layer would touch every service without changing behaviour |
| Infrastructure · gateways | `gateways/storage.py`, `billing.py`, `identity.py` |

## 8. Code not in the diagrams (approved additions, ARCHITECTURE §8)

AnalysisController (`analysis.py`), ReviewController (dentist-link stub), analysis/dimensions/design services, unit labels, the GPU server client (`pipeline/remote_segmentation.py`), the report package (`report/`: Facts, ReportWriter, TemplateWriter, LLMReportWriter, NarrativeWriter, guardrails), and the AI helpers OrientationSearch, LabelPostprocessor, BoundaryRefiner, PredictionTransfer, ToothExtractor, GumLineExtractor, ContactAnalyzer, RidgeDetector, MarginSplineFitter, `analysis/dimensions.py`. Frontend: ReportPage, DentistReviewPage, WorkspaceLanding, AppShell, viewer engine, dimensions panel.
