// Types follow docs/API_SPECIFICATION.md (draft 2026-12-09). Field names are the wire names.

export type Role = 'lab_technician' | 'lab_admin' | 'platform_admin' | 'dentist_link'
export type Jaw = 'upper' | 'lower'
export type CaseStatus = 'queued' | 'processing' | 'ready_for_review' | 'failed' | 'dentist_approval' | 'exported'
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type ValueStatus = 'measured' | 'estimated' | 'low_confidence' | 'unavailable'
export type Vec3 = [number, number, number]

export interface User {
  user_id: string
  display_name: string
  email: string
  role: Role
  lab_id: string | null
  active?: boolean
  is_self?: boolean
}

export interface ScanMetadata {
  vertices: number
  faces: number
  extents_mm: Vec3
  units_check: 'ok' | 'suspect' | string
}

export interface Scan {
  scan_id: string
  jaw: Jaw
  format: 'stl' | 'ply' | 'obj'
  size_bytes: number
  original_name: string
  metadata: ScanMetadata | null
  download_url?: string
}

export interface JobSummary {
  job_id: string
  type: string
  status: JobStatus
  model_version?: string | null
  started_at?: string | null
  finished_at?: string | null
  error?: string | null
  scan_id?: string | null
  /** As built: segmentation progress while queued/running. */
  progress?: JobProgress | null
}

export interface JobProgress {
  stage: 'waiting_for_gpu' | 'loading_model' | 'segmenting' | 'saving' | 'done' | string
  fraction: number
  detail?: string | null
}

export interface ToothRegion {
  fdi: number
  jaw?: Jaw
  scan_id?: string
  job_id?: string
  class?: number
  size_mm?: number[] | number | null
  face_count: number
  confidence: number
  status: ValueStatus
}

export interface DesignRef { design_id: string; version: number; status: string; parent_id: string | null; created_at: string }

export interface Case {
  case_id: string
  case_number: number
  status: CaseStatus
  status_reason: string | null
  target_fdi: number
  restoration: string
  material: string
  shade: string
  created_at: string
  updated_at: string
  scans: Scan[]
  jobs: Record<string, JobSummary | undefined> & { segmentation_by_scan?: Record<string, JobSummary> }
  teeth: ToothRegion[]
  target_match: { matched: boolean; fdi: number | null } | null
  latest_design: DesignRef | null
  action?: 'open' | 'retry' | null
  retry_job_id?: string | null
  /** As built: true while any job of the case is queued or running (POST /cases/{id}/stop). */
  can_stop?: boolean
  /** ➕ API note: step 2 is enabled only after the target is confirmed (UI_SPECIFICATION §2). */
  target_confirmed?: boolean
  /** Job state machine of the Milestone 2 diagrams, derived per case (docs/DIAGRAM_CODE_MAPPING.md §6) */
  job_state?: 'QUEUED' | 'PROCESSING' | 'AWAITING_TOOTH_CONFIRMATION' | 'DESIGNED' | 'EXPORTED' | 'FAILED'
}

export interface CaseSummary {
  case_id: string
  case_number: number
  target_fdi: number
  material: string
  restoration?: string
  shade?: string
  status: CaseStatus
  status_reason: string | null
  created_at?: string
  updated_at: string
  action: 'open' | 'retry' | null
  retry_job_id: string | null
  can_stop?: boolean
}

export interface SegmentationFlags {
  base_removed: boolean
  base_faces_removed: number
  postprocess: boolean
  min_faces: number
  low: number
  smooth: boolean
  split_incisors: boolean
}

export interface Segmentation {
  job_id: string
  scan_id: string
  jaw: Jaw
  model_version: string
  seed: number
  orientation: { candidate: number; confidence: number; matrix: number[][] }
  flags: SegmentationFlags
  steps_applied?: string[]
  face_count?: number
  seconds?: number
  urls: { mesh: string; labels_raw: string; labels: string; confidence: string; excluded: string }
  teeth: ToothRegion[]
  mock?: boolean
}

export interface ModuleResult<V> {
  status: ValueStatus
  reason: string | null
  units: 'mm'
  computed_at: string
  code_version: string
  parameters?: Record<string, unknown>
  values: V
  mock?: boolean
}

export interface GumlineValues { fdi: number; loops: { points: Vec3[]; closed: boolean; length_mm: number }[]; fragments: number }
export interface MarginValues {
  design_id: string; version: number; control_points: Vec3[]; samples: Vec3[]; closed: boolean
  length_mm: number; mean_deviation_mm: number; max_deviation_mm: number; coverage: number; edited_by_user: boolean
}
export interface ContactSide {
  neighbour_fdi: number | null; min_gap_mm?: number; location?: Vec3; area_within_tolerance_mm2?: number
  tolerance_mm?: number; status: ValueStatus; reason?: string
}
export interface ContactValues { mesial: ContactSide; distal: ContactSide; distance_field_url?: string | null }
export interface InsertionValues {
  direction: Vec3; origin: Vec3; angle_to_occlusal_axis_deg: number; angle_to_long_axis_deg: number; residual_undercut_area_mm2: number
}
/** depth_field_url: float32 per original face of the target scan, mm (NaN = not on the target tooth). */
export interface UndercutValues { direction: Vec3; area_mm2: number; max_depth_mm: number; depth_field_url?: string | null; scan_id?: string }

export interface AnalysisBundle {
  /** Job of each module (as built: GET /analysis returns {module: {job, result}}). */
  jobs?: Partial<Record<'gumline' | 'margin' | 'contacts' | 'insertion' | 'undercut' | 'report', JobSummary>>
  gumline?: ModuleResult<GumlineValues>
  margin?: ModuleResult<MarginValues>
  contacts?: ModuleResult<ContactValues>
  insertion?: ModuleResult<InsertionValues>
  undercut?: ModuleResult<UndercutValues>
  report?: ModuleResult<{ html_url: string | null; json_url: string | null }>
}

export interface ReportFact {
  id: string; group?: string; label: string; value: string | number | Vec3 | null; unit?: string | null
  status: ValueStatus; reason?: string | null; metric?: string; scope?: 'full_region' | 'largest_component'
}
export interface ReportSection { title: string; paragraphs: string[]; source: 'llm' | 'template' }
export interface Report {
  case_number: number; target_fdi: number; created_at: string; model_version: string
  writer: string; sections: ReportSection[]; facts: ReportFact[]; disclaimer: string; mock?: boolean
  generation?: { mode: 'local_llm' | 'template' | 'template_fallback'; provider: string | null; model: string | null; reason: string | null
    metrics?: { duration_s: number; model_calls: number; valid_calls: number; validation_success_rate: number | null; ai_sections: number; template_sections: number } }
}

export interface Usage {
  used: number; allowance: number; plan: string; mode: 'test'
  period_start?: string; ratio?: number; warning?: string | null
  plans?: { name: string; monthly_limit: number | null; current: boolean }[]
}
export interface AuditEntry { audit_id: string; at: string; case_number: number | null; case_id: string | null; actor: string; user_id?: string | null; action: string; entity_type?: string }
export interface AuditFilters { cases: { case_id: string; case_number: number }[]; users: { user_id: string; display_name: string }[] }
export interface MaterialRule { material: string; min_thickness_mm: number | null; cement_gap_mm: number | null; contact_tol_mm: number | null; source: string }
export interface Notification { notification_id: string; text: string; read_at: string | null; created_at: string; case_id?: string }
export interface ExportFile { name: string; url: string; size: number }
export interface ExportResult { export_id: string; files: ExportFile[] }
export interface ReviewInfo { case_id: string; case_number: number; target_fdi: number; status: 'pending' | 'approved'; comments: { text: string; at: string }[] }

export interface NewCaseInput {
  files: File[]
  jaws: Jaw[]
  target_fdi: number
  restoration: string
  material: string
  shade: string
}
