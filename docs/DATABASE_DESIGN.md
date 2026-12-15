# Database Design

Status: draft for approval, 2026-12-09. Legend: [F] fact, [A] assumption, [M] missing, [R] recommendation.

Reference: `ALL_erd.png` (the database-design reference). PostgreSQL 16, SQLAlchemy 2.x models, Alembic migrations.

## 1. Approach

- **Migration 0001 = the ERD exactly as drawn**: same 15 tables, same column names and types, same FKs. Nothing added, nothing renamed.
- **Migration 0002 = only the additions you approve** from §4. Each addition is tied to a conflict ID in REFERENCE_ANALYSIS.md §8.
- Large per-face data (labels, confidence, distance fields) and analysis results go to MinIO under fixed key conventions, linked through existing columns (`job_id`, `design.margin_key`, `export_file.*_key`). This avoids new tables for results [R].
- Type mapping: `uuid` → `UUID` with `DEFAULT gen_random_uuid()`; `text` → `TEXT`; `int` → `INTEGER`; `float` → `DOUBLE PRECISION`; `bool` → `BOOLEAN`; `ts` → `TIMESTAMPTZ` [A] the ERD says `ts` without zone; `date` → `DATE`.
- Status-like `text` columns get `CHECK` constraints with the values below [R] (the ERD does not list values [M]; values come from the UI).

## 2. ERD → PostgreSQL (migration 0001)

| Table | Columns (ERD) | PK | FKs (ERD) | Cardinality (ERD) |
|---|---|---|---|---|
| plan | plan_id uuid, name text, monthly_limit int, price_usd float | plan_id | | plan 1 → 0..* subscription |
| lab | lab_id uuid, name text, status text, created_at ts | lab_id | | lab 1 → 0..* subscription, app_user, audit_entry, dental_case, usage_record |
| subscription | subscription_id, lab_id, plan_id, status text, renews_on date | subscription_id | lab_id → lab, plan_id → plan | |
| app_user | user_id, lab_id, email text, password_hash text, role text, active bool | user_id | lab_id → lab | app_user 1 → 0..* audit_entry, notification, dental_case (created_by) |
| audit_entry | audit_id, lab_id, user_id, action text, entity_type text, at ts | audit_id | lab_id → lab, user_id → app_user | |
| notification | notification_id, user_id, text text, read_at ts | notification_id | user_id → app_user | |
| dental_case | case_id, lab_id, created_by, target_fdi int, restoration text, material text, shade text, status text, created_at ts | case_id | lab_id → lab, created_by → app_user | dental_case 1 → 0..* usage_record, scan, job, design |
| usage_record | usage_id, lab_id, case_id, recorded_at ts | usage_id | lab_id → lab, case_id → dental_case | |
| scan | scan_id, case_id, file_key text, format text, jaw text, size_bytes int | scan_id | case_id → dental_case | |
| job | job_id, case_id, type text, status text, model_version text, started_at ts, finished_at ts, error text | job_id | case_id → dental_case | job 1 → 0..* tooth_region |
| tooth_region | region_id, job_id, fdi int, face_count int, confidence float | region_id | job_id → job | |
| design | design_id, case_id, parent_id, version int, mesh_key text, margin_key text, status text, created_at ts | design_id | case_id → dental_case, parent_id → design | design 1 → 0..* export_file; design 0..1 → 0..* design |
| export_file | export_id, design_id, stl_key text, metadata_key text, created_at ts | export_id | design_id → design | |
| tooth_template | template_id, fdi int, mesh_key text | template_id | | |
| material_rule | rule_id, material text, min_thickness float | rule_id | | |

Nullability is not shown in the ERD [M]. Proposed: FKs `NOT NULL` except `audit_entry.user_id` (system actions), `design.parent_id` (first version) and `subscription` none; keys (`mesh_key`, `margin_key`, `stl_key`) nullable; timestamps `started_at`, `finished_at`, `read_at` nullable.

Indexes [R]: every FK; `dental_case(lab_id, created_at DESC)`; `job(case_id, type, started_at DESC)`; `audit_entry(lab_id, at DESC)`; unique `app_user(email)`; unique `design(case_id, version)`.

`scan.size_bytes` is `int` in the ERD: fine for the 100 MB upload limit (max 2.1 GB).

### Value sets (CHECK constraints) [R]

| Column | Values | Source |
|---|---|---|
| app_user.role | `lab_technician`, `lab_admin`, `platform_admin` | UI role switcher, ARCH actors |
| dental_case.status | `queued`, `processing`, `ready_for_review`, `dentist_approval`, `exported`, `failed` | Status tracker + dashboard chips |
| dental_case.restoration | `single_crown` (only value visible) | Create case form [A] |
| dental_case.material | `zirconia`, `metal`, `pfm` | Dashboard, material rules |
| dental_case.shade | VITA classical `A1`…`D4` [A] only A1 visible | Create case form |
| scan.format | `stl`, `ply`, `obj` | Upload hint |
| scan.jaw | `upper`, `lower` | Model list, notebook |
| job.type | `segmentation`, `tooth_extraction`, `gumline`, `margin`, `contacts`, `insertion`, `undercut`, `report`, `export`, `evaluation`; stubs: `crown`, `constraint_check`, `mesh_repair` | Pipeline classes + brief |
| job.status | `queued`, `running`, `succeeded`, `failed`, `cancelled` | JobQueue.setStatus |
| design.status | `draft`, `ready_for_review`, `approved`, `exported` | ViewerPage.approveDesign |
| subscription.status, lab.status | `active`, `inactive` [A] | none shown |

## 3. Class diagram → ORM mapping

| Class | ORM model (`backend/app/domain/models/`) | Notes |
|---|---|---|
| Lab | `Lab` → `lab` | |
| User | `User` → `app_user` | `check_password()` uses argon2/bcrypt via passlib |
| Plan, Subscription, UsageRecord | `Plan`, `Subscription`, `UsageRecord` | Created, read by stubs |
| Case | `Case` → `dental_case` | Python class keeps the diagram name |
| Scan, Job, ToothRegion, Design, ExportFile | same names | composition → `cascade="all, delete-orphan"` |
| AuditEntry, Notification | same names | |
| ToothTemplate, MaterialRule | same names | Read-only seed in POC |

Cardinality conflicts (C-13) are enforced in services, not the schema: `CaseService.create` requires ≥ 1 scan; `BillingGateway` stub keeps ≤ 1 active subscription per lab.

## 4. Proposed additions (migration 0002), for approval

Needed for POC features:

| # | Change | Why | Conflict |
|---|---|---|---|
| A1 | `app_user.display_name TEXT NOT NULL DEFAULT ''` | Users table, audit actor column, avatar initials | C-11 |
| A2 | `audit_entry.case_id UUID NULL → dental_case`, `audit_entry.entity_id UUID NULL`, `audit_entry.actor_label TEXT NULL` (`System`, `Dentist (link)`), `user_id` nullable | Audit log filters by case; system/dentist actors | C-04 |
| A3 | `dental_case.case_number INTEGER NOT NULL`, unique per `(lab_id, case_number)`, allocated by the service | "#1042" display | C-14 |
| A4 | `scan.original_name TEXT NULL` | File details panel | C-06 |

Everything else the POC needs lives in MinIO JSON under conventional keys (scan metadata, segmentation summary, analysis results, report).

Deferred (documented only, not built in the POC):

| # | Change | For |
|---|---|---|
| D1 | `material_rule.cement_gap`, `contact_tolerance`, `source`, `valid_from` | Templates & rules screen (C-05) |
| D2 | `share_link(link_id, case_id, token_hash, expires_at, revoked_at, created_by)` | Dentist case link (C-10) |
| D3 | `case_comment(comment_id, case_id, author_user_id NULL, author_kind, kind {note, dentist_comment, dentist_approval}, text, created_at)` | Note panel, dentist feedback (C-10) |
| D4 | `notification.case_id` | Linking notifications (C-15) |
| D5 | `tooth_template.category` | Template categories in UI (C-12) |

### Migration 0004: Milestone 2 diagram alignment (approved 2026-12-15)

The person asked for full code alignment with the Milestone 2 diagrams (`fyp diagrams/05 ER diagrams`, 16 tables, and
`06 State machine diagrams`), real for POC features and structure only for the rest.

| # | Change | Why |
|---|---|---|
| A5 | `app_user.identity_id TEXT NULL`, `app_user.status TEXT NOT NULL DEFAULT 'active'` CHECK invited/pending/active/removed; backfilled from `active` (false -> removed). `active` stays and is kept in step | ERD `app_user`, User state machine. identity_id is unused in the POC (local passwords) |
| A6 | `invitation(invitation_id, lab_id, user_id NULL, invited_by, token_hash UNIQUE, status, expires_at, created_at)`, status CHECK pending/accepted/cancelled/expired | 16th ERD table, Invitation state machine. Table only: invitations are not part of the POC |
| A7 | `lab.status` CHECK pending/active/suspended (was active/inactive; inactive -> suspended) | Lab state machine |
| A8 | `design.status` CHECK designed/approved (was draft/ready_for_review/approved/exported; all but approved -> designed). New designs are `designed` | Design state machine |

`job.status` is unchanged (queued/running/succeeded/failed/cancelled per module job). The diagram's Job states
(QUEUED, PROCESSING, AWAITING_TOOTH_CONFIRMATION, DESIGNED, EXPORTED, FAILED) describe one pipeline per case; they
are derived per case by `case_service.job_state` and returned as `job_state` in `GET /cases/{id}`.

## 5. How POC results map onto existing tables

| Result | Row | Blob |
|---|---|---|
| Segmentation | `job(type=segmentation, model_version='DilatedToothSegNet poc14 e35 s21104 sha256:…')` + one `tooth_region` per tooth (fdi, face_count, mean confidence) | `jobs/{job_id}/seg/*` |
| Tooth meshes | none (derived key) | `jobs/{job_id}/teeth/{fdi}.stl` |
| Gum line, contacts, insertion, undercut, report | `job(type=…)` with status/error | `jobs/{job_id}/result.json` (+ binary fields) |
| Margin | `job(type=margin)` + `design(version n, margin_key, mesh_key NULL, status draft)`; user edits create version n+1 with `parent_id` | `designs/{design_id}/margin.json` |
| Export bundle | `export_file(design_id, stl_key, metadata_key)` | `exports/{export_id}/…` |
| Target override, margin edit, export | `audit_entry` | none |
| Case processed (usage) | `usage_record` written once on first successful export ("Usage is counted once on success (test mode)", Lab tech 3.3) | none |

## 6. Seed data

One lab, one plan "Starter" (50 cases/month, sample), one active subscription, users: a lab technician, a lab admin, a platform admin (names from prototypes are sample values), three material rules (Zirconia 0.50, Metal 0.30, PFM 0.50 mm min thickness, "datasheet (placeholder)").


## As built (2026-12-15)

Where this document differs from the code, `docs/AS_BUILT.md` describes what was built. Migration `0003_dimensions_job` adds `dimensions` to the `job.type` CHECK; no new tables (`docs/diagrams/erd-delta.mmd`).
