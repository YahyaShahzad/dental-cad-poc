# Architecture

Status: draft for approval, 2026-12-09. Legend: [F] fact, [A] assumption, [M] missing, [R] recommendation.

Reference: `ARCH.png` (primary) and `ALL_class_layers.png`. The layers, controllers, services, pipeline classes and gateways below are the ones in those diagrams. Additions are marked ➕ and listed in §8 for approval.

## 1. Intended application (one paragraph)

A research web application where a lab technician uploads one or two intraoral/model scans (STL/PLY/OBJ), the backend queues a Celery job that runs the existing DilatedToothSegNet (epoch 35) to label gum and 16 teeth per jaw with FDI numbers, and the technician reviews the result in a Three.js workspace. For a chosen target tooth the POC extracts the gum line, detects and lets the user edit a preparation margin, measures mesial and distal contacts, estimates an insertion direction, maps undercuts, and generates a report that marks every value as measured, estimated, low-confidence or unavailable. Teeth and results can be exported. Crown design, billing, subscriptions, templates and the dentist link appear in the UI as designed but have empty (stub) backends.

## 2. Containers

```
┌──────────┐  HTTP/JSON   ┌───────────────┐  enqueue   ┌────────┐   consume   ┌──────────────────────┐
│ frontend │ ───────────▶ │ api (FastAPI) │ ─────────▶ │ redis  │ ──────────▶ │ worker (Celery + AI) │
│ React/TS │ ◀─ signed ── │ controllers,  │            └────────┘             │ PipelineWorker,      │
│ Three.js │    URLs      │ services, ORM │                                    │ ai_engine            │
└────┬─────┘              └──────┬────────┘                                    └──────┬───────────────┘
     │  GET/PUT via signed URL   │ SQL (SQLAlchemy)                        SQL         │  get/put
     ▼                           ▼                                                     ▼
┌──────────┐              ┌──────────────┐                                    ┌──────────────┐
│  minio   │ ◀─────────── │  postgres    │ ◀──────────────────────────────────│   minio      │
└──────────┘ StorageGateway└──────────────┘                                    └──────────────┘
```

Six Compose services: `frontend` (Vite dev / nginx static), `api`, `worker`, `postgres`, `redis`, `minio` (+ one-shot `minio-init` to create the bucket). No other services. Billing gateway is an in-process stub (test mode) [R].

- `api` image: Python 3.10, FastAPI, SQLAlchemy, Alembic, boto3 (or `minio`), Celery client. **No torch.**
- `worker` image: same backend package + torch + `ai_engine`. A GPU worker (`--profile gpu`) is **required for segmentation**; the plain worker runs geometry only. Concurrency 1 per GPU (memory, BatchNorm batch rule).

## 3. Layers (mapping ARCH.png → code)

| ARCH layer | Classes (diagram) | Code location [R] |
|---|---|---|
| Presentation (boundary) | LoginPage, CaseFormPage, CaseDetailPage, ViewerPage, ExportPanel, DashboardPage, PlatformAdminPage | `frontend/src/pages/*`, `frontend/src/workspace/*` |
| API (control) | AuthController, CaseController, JobController, DesignController, ExportController, UsageController, AdminController, PlatformController | `backend/app/api/routers/{auth,cases,jobs,designs,exports,usage,admin,platform}.py` |
| Application (control) | AuthService, CaseService, QuotaService, JobQueue, AuditService, MeteringService, NotificationService | `backend/app/services/*.py` |
| AI pipeline (control) | PipelineWorker, Preprocessor, SegmentationModel, DilatedToothSegNet, FdiNumbering, MarginDetector, InsertionDirectionFinder, CrownGenerator, ConstraintChecker, MeshRepairer, StlExporter | `backend/app/pipeline/` (PipelineWorker, Celery tasks) + `ai_engine/dental_ai/*` (pure Python, no DB/HTTP); crown design classes are structure only in `ai_engine/dental_ai/crown_design/` |
| Domain (entity) | 15 entity classes | `backend/app/domain/models/*.py` |
| Gateways (boundary) | StorageGateway, BillingGateway | `backend/app/gateways/{storage,billing}.py` |

Rule: `ai_engine` never imports FastAPI, SQLAlchemy or boto3; it takes file paths / arrays and returns arrays / dicts. `PipelineWorker` does all I/O (MinIO download/upload, DB status, audit). This keeps the notebook-derived code testable on its own.

## 4. Frontend structure

```
frontend/src/
  app/            router.tsx, AuthProvider.tsx, RoleGuard.tsx (data fetching = plain fetch + hooks, no query library)
  api/            client.ts (fetch, auth header, error shape), auth.ts, cases.ts, jobs.ts, designs.ts,
                  exports.ts, usage.ts, admin.ts, platform.ts, review.ts   ← one file per controller
  styles/         tokens.css (colours, radii, spacing, fonts), global.css
  components/
    layout/       AppShell, Header, RoleBadge, RoleSwitcher(dev), Sidebar, PageTitle
    ui/           Button, Card, StatusChip, Select, Table, ProgressBar, Alert, Slider, Textarea,
                  Checkbox, Badge, Toast, EmptyState, NotInPocNotice
  pages/          LoginPage, DashboardPage, CaseFormPage, WorkspacePage (ViewerPage + CaseDetailPage),
                  UsersRolesPage, SubscriptionPage, AuditLogPage, PlatformAdminPage, DentistReviewPage,
                  ReportPage
  workspace/      StepBar, StatusTracker, MeasureBar, SelectedToothChip,
                  left/{SegmentPanel, MarginPanel, CrownPanel, ExportPanel, ScanDetails, ToothList, ContactsBlock}
                  right/{ColorMapPanel, ViewsPanel, NotePanel, ModelListPanel, DentistFeedbackPanel}
  viewer/         ViewerCanvas.tsx (React wrapper), ViewerEngine.ts, loaders.ts, labelColours.ts,
                  picking.ts, measure.ts, overlays/{GumLine, MarginEditor, InsertionArrow, DistanceMap}.ts
  hooks/          useCase, useJobPolling (CaseDetailPage.pollStatus, 2 s → 10 s backoff), useAuth
  types/          api.ts (generated from FastAPI OpenAPI with openapi-typescript)
```

Dependencies [R]: react, react-dom, react-router-dom, three, typescript, vite, vitest, @playwright/test, openapi-typescript (dev). Nothing else by default.

## 5. Backend structure

```
backend/app/
  main.py            FastAPI app, routers, CORS, error handler (uniform error shape, 501 not_in_poc)
  config.py          pydantic-settings: DB URL, Redis URL, MinIO, MODEL_CHECKPOINT, MODEL_SHA256, JWT secret
  deps.py            db session, current_user, require_role
  api/routers/       8 controllers (+ review.py for the dentist link stub ➕)
  services/          auth_service, case_service, quota_service(stub), job_queue, audit_service,
                     metering_service(stub), notification_service
  domain/models/     15 ORM classes (+ migration-0002 columns)
  schemas/           pydantic request/response models
  gateways/          storage.py (put/get/signed_url), billing.py (stub, mode="test")
  pipeline/          celery_app.py, tasks.py, pipeline_worker.py (was worker/, renamed 2026-12-15)
alembic/             0001_erd_baseline.py, 0002_poc_additions.py
```

Auth [R]: email + password (bcrypt/argon2 hash in `password_hash`), JWT access token in an httpOnly cookie, 12 h expiry; roles enforced by `require_role`. Lab scoping on every query (`lab_id` from the token).

## 6. MinIO storage workflow

Single bucket `dental-cad` [R], keys in DATA_PIPELINE §9.

1. Upload: browser `POST /cases` (multipart, ≤ 100 MB per file, 2 files max) → API streams each file to MinIO via StorageGateway.put → `scan.file_key`. [A] Streaming through the API keeps validation in CaseService.validateFile; presigned direct upload is a later optimisation.
2. Validation (synchronous, cheap): extension, size, magic bytes/ASCII header. Mesh parsing happens in the worker (it may be slow for 700k faces) and writes `metadata.json`; invalid meshes fail the job with a readable error.
3. Download: API returns short-lived (15 min) presigned GET URLs (StorageGateway.signedUrl) for meshes, label arrays and exports; the browser fetches directly from MinIO.
4. Retention: nothing is deleted automatically in the POC.

## 7. Celery job workflow

Queues: `cpu` (geometry, export, report), `gpu` (segmentation only; **no CPU fallback**, decided 2026-12-09). The UI shows "Queued: waiting for a GPU worker" when no GPU worker is connected.

```
POST /cases ─▶ CaseService.create ─▶ JobQueue.enqueue(segmentation, scan_id) for each scan
  task segment(job_id):            PipelineWorker.run
    load mesh, metadata.json → Preprocessor.clean (base removal, record) → Preprocessor.align (orientation search)
    → DilatedToothSegNet.segment (B=1, seeded) → postprocess (record) → transfer to original
    → FdiNumbering.toRegions → tooth_region rows → FdiNumbering.matches(target_fdi)
    → extract teeth STL → job succeeded → case.status = ready_for_review → NotificationService.notify
User confirms or overrides target (POST /cases/{id}/target) → AuditService.record
  → JobQueue.enqueue(analysis chain for target tooth):
    chain( gumline → group(contacts, chain(margin, insertion, undercut)) → report )
    each module = its own job row; a failed module marks only itself failed; the report runs with what succeeded
Margin edit (PUT /designs/{id}/margin) → synchronous refit (fast) → new design version → re-enqueue insertion, undercut, report
Export (POST /exports) → task export → zip bundle → export_file row → usage_record (first success only)
```

- Status: JobQueue.setStatus writes `job.status`, `started_at`, `finished_at`, `error`; case status is derived (any running → processing; segmentation ok → ready_for_review; export ok → exported; segmentation failed → failed).
- Retry: `POST /jobs/{id}/retry` (JobQueue.retry) creates a **new job row** with the same parameters; the old one stays for audit.
- Idempotency: tasks check `job.status` before running; results are written to a temp key and renamed when complete.
- Timeouts [A]: segmentation 20 min CPU / 5 min GPU; analysis modules 5 min each.
- Frontend learns about changes by polling `GET /cases/{id}` (CaseDetailPage.pollStatus). No websockets.

## 8. Additions to the supplied architecture (for approval)

| ➕ Addition | Why | Where |
|---|---|---|
| Pipeline classes `OrientationSearch`, `LabelPostprocessor`, `PredictionTransfer`, `ToothExtractor` | Notebook steps with no class in the diagram; kept inside Preprocessor / FdiNumbering if you prefer no new names | `ai_engine/dental_ai/` |
| Analysis classes `GumLineExtractor`, `ContactAnalyzer`, `UndercutAnalyzer`, `ReportGenerator`; `MarginDetector` split internally into `RidgeDetector` + `MarginSplineFitter` (MarginDetector.detect stays the public method) | Brief features 6, 7, 8, 10, 11 and the two margin stages | `ai_engine/dental_ai/analysis/` |
| `AnalysisController` routes (`/cases/{id}/analysis`, `/jobs/{id}/result`) | Starting and reading analysis jobs; could instead live in JobController | `api/routers/analysis.py` |
| `ReviewController` (dentist link) | Prototype S11; stub only | `api/routers/review.py` |
| Redis | Celery broker/result backend (selected stack) | Compose |
| `BoundaryRefiner` (inside `LabelPostprocessor`) | Geometry-aware refinement of tooth boundaries on the original mesh (graph cut); approved 2026-12-15, on by default, raw and unrefined labels kept (SEGMENTATION_TRANSFER.md §4) | `ai_engine/dental_ai/refine.py` |
| `PredictionTransfer` implemented | Closest-triangle transfer with probabilities, source triangle, distance and margin; nearest-centroid kept as baseline (SEGMENTATION_TRANSFER.md §3) | `ai_engine/dental_ai/transfer.py` |
| `MeasurementQuality` | Measurement-specific quality (segmentation, mesh, anatomy, units, stability) for the dimensions engine; approved 2026-12-15, to be built in Phase 5 of the improvement plan (PHASE1_AUDIT.md §4) | `ai_engine/dental_ai/analysis/` |

| Milestone 2 diagram classes (2026-12-15) | The Milestone 2 class diagram adds LabController, InvitationController, LabService, InvitationService, IdentityGateway, SignInService, RegisterLabPage, AcceptInvitationPage, Invitation, CrownDesigner, CementGapBuilder, DimensionFitter, ContactAdjuster, OcclusionAdjuster, GeometryValidator, UndercutAnalyzer; the coding architecture adds ExportService, MeasurementService, ReportService. Built: real for POC behaviour, structure only (NotInPocError, 501) otherwise | `docs/DIAGRAM_CODE_MAPPING.md` |

Not added: microservices, message buses, websockets, a separate model server. ➕ An LLM is called by the report task only, through `ReportWriter` (ANALYSIS_METHODS §6; provider open), with the deterministic template as fallback.

## 9. Communication and data exchange

| From → To | Protocol | Payload |
|---|---|---|
| Browser → API | HTTPS JSON (multipart for upload) | Pydantic schemas; OpenAPI → TS types |
| Browser → MinIO | HTTPS GET with presigned URL | Mesh files, `.u8`/`.f16` arrays, JSON, zip |
| API → Redis → Worker | Celery message | `{job_id}` only; worker reads everything else from DB/MinIO |
| Worker → Postgres | SQLAlchemy | job status, tooth_region, design, export_file, audit_entry, notification |
| Worker → MinIO | S3 API | result blobs |
| Worker ↔ ai_engine | Python call | numpy arrays, dataclasses |

Coordinate convention: every 3D value exchanged is in the **original scan's coordinates, mm**. The orientation matrix `M` is provided separately for camera presets.

## 10. Security and privacy (POC level)

Scans are health data even in a research setting [A]: keep MinIO private (no public bucket), presigned URLs expire, labs are isolated by `lab_id`, audit trail is append-only (no update/delete endpoints; DB role for the API has no DELETE on `audit_entry`). Use only de-identified or public (Teeth3DS) scans in the POC.


## As built (2026-12-15)

Where this document differs from the code, `docs/AS_BUILT.md` describes what was built: local Compose stack with CPU segmentation worker, optional isolated Ollama, loopback ingress proxy (§1), report guardrails (§5). Diagram sources: `docs/diagrams/`.
