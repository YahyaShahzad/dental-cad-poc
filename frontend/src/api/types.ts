import type {
  AnalysisBundle, AuditEntry, AuditFilters, Case, CaseSummary, ExportResult, JobSummary, MaterialRule, NewCaseInput,
  Notification, Report, ReviewInfo, Role, Segmentation, Usage, User, Vec3,
} from '../types/api'
import type { AnalysisOptions, DimensionsAnalysis, DimensionsResult } from '../types/dimensions'

/** Error shape of API_SPECIFICATION §1: { error: { code, message, details } }. */
export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: Record<string, unknown> = {}) {
    super(message)
  }
  get notInPoc() { return this.code === 'not_in_poc' }
}

export interface AuditFilter { case_id?: string; user_id?: string; /** YYYY-MM-DD */ day?: string }

/**
 * One method per endpoint the frontend uses. Two implementations: `httpApi` (real FastAPI backend)
 * and `mockApi` (in-browser, seeded from the prototypes). Pick with VITE_API_MODE=mock|real.
 */
export interface Api {
  readonly mode: 'mock' | 'real'
  // AuthController
  login(email: string, password: string): Promise<User>
  logout(): Promise<void>
  me(): Promise<User>
  /** Demo role switcher only (VITE_DEMO_ROLE_SWITCHER). The real backend has no such endpoint. */
  demoSetRole?(role: Role): Promise<User>
  // CaseController
  listCases(status?: string): Promise<CaseSummary[]>
  getCase(caseId: string): Promise<Case>
  createCase(input: NewCaseInput, onProgress?: (fraction: number) => void): Promise<Case>
  confirmTarget(caseId: string, targetFdi: number, options?: AnalysisOptions): Promise<Case>
  // JobController
  getJob(jobId: string): Promise<JobSummary>
  retryJob(jobId: string): Promise<JobSummary>
  /** Stops the case's queued and running jobs; they can be retried. */
  stopCase(caseId: string): Promise<void>
  listNotifications(): Promise<Notification[]>
  markNotificationRead(id: string): Promise<void>
  // Segmentation outputs
  getSegmentation(caseId: string, scanId: string): Promise<Segmentation>
  // AnalysisController
  runAnalysis(caseId: string, modules?: string[], options?: AnalysisOptions): Promise<JobSummary[]>
  getAnalysis(caseId: string): Promise<AnalysisBundle>
  getDimensions(caseId: string, signal?: AbortSignal): Promise<DimensionsAnalysis | null>
  getDimensionsResult(jobId: string, signal?: AbortSignal): Promise<DimensionsResult>
  getReport(caseId: string): Promise<Report>
  // DesignController
  saveMargin(designId: string, controlPoints: Vec3[]): Promise<AnalysisBundle['margin']>
  saveCrown(designId: string, params: Record<string, number>): Promise<void>
  approveDesign(designId: string): Promise<void>
  // ExportController
  requestExport(caseId: string, items: string[]): Promise<ExportResult>
  // Notes (stub)
  saveNote(caseId: string, text: string): Promise<void>
  // UsageController
  getUsage(): Promise<Usage>
  changePlan(plan: string): Promise<void>
  // AdminController
  listUsers(): Promise<User[]>
  createUser(input: { display_name: string; email: string; role: Role; password: string }): Promise<User>
  assignRole(userId: string, role: Role): Promise<User>
  deactivateUser(userId: string): Promise<void>
  listAudit(filter?: AuditFilter): Promise<AuditEntry[]>
  auditFilters(): Promise<AuditFilters>
  // System
  getWorkers(): Promise<{ gpu_workers: number | null }>
  // PlatformController
  getMaterialRules(): Promise<MaterialRule[]>
  saveMaterialRules(rules: MaterialRule[]): Promise<void>
  getTemplates(): Promise<string[]>
  updateTemplates(): Promise<void>
  // ReviewController (stub)
  getReview(token: string): Promise<ReviewInfo>
  approveReview(token: string): Promise<void>
  commentReview(token: string, text: string): Promise<void>
}
