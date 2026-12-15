import type { Api, AuditFilter } from './types'
import { ApiError } from './types'
import type { AnalysisBundle, Case, JobSummary, NewCaseInput, Role, Vec3 } from '../types/api'

/** As built: GET /cases/{id}/analysis → {module: {job, result} | null}; screens use {module: result, jobs}. */
export function normaliseAnalysis(raw: Record<string, { job: JobSummary; result: any } | null> | null | undefined): AnalysisBundle {
  const out: any = { jobs: {} }
  for (const [k, v] of Object.entries(raw ?? {})) {
    if (!v) continue
    out.jobs[k] = v.job
    if (v.result) out[k] = v.result
  }
  return out
}

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? '/api/v1'

async function call<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const init: RequestInit = { method, credentials: 'include', headers: {}, signal }
  if (body !== undefined) {
    init.body = JSON.stringify(body)
    ;(init.headers as Record<string, string>)['Content-Type'] = 'application/json'
  }
  const res = await fetch(BASE + path, init)
  return parse<T>(res)
}

async function parse<T>(res: Response): Promise<T> {
  if (res.status === 204) return undefined as T
  const text = await res.text()
  const data = text ? JSON.parse(text) : undefined
  if (!res.ok) {
    const e = data?.error ?? {}
    throw new ApiError(res.status, e.code ?? 'error', e.message ?? res.statusText, e.details ?? {})
  }
  return data as T
}

const q = (o: Record<string, string | undefined>) => {
  const p = new URLSearchParams()
  Object.entries(o).forEach(([k, v]) => v && p.set(k, v))
  const s = p.toString()
  return s ? '?' + s : ''
}

/** Real backend client: paths and bodies exactly as in docs/API_SPECIFICATION.md. */
export const httpApi: Api = {
  mode: 'real',
  login: (email, password) => call('POST', '/auth/login', { email, password }).then((r: any) => r.user ?? r),
  logout: () => call('POST', '/auth/logout'),
  me: () => call('GET', '/auth/me'),

  listCases: status => call('GET', '/cases' + q({ status })),
  getCase: id => call('GET', `/cases/${id}`),
  createCase: (input: NewCaseInput, onProgress) =>
    new Promise<Case>((resolve, reject) => {
      // XHR for upload progress (fetch has no upload progress events).
      const fd = new FormData()
      input.files.forEach(f => fd.append('files[]', f))
      input.jaws.forEach(j => fd.append('jaws[]', j))
      fd.append('target_fdi', String(input.target_fdi))
      fd.append('restoration', input.restoration)
      fd.append('material', input.material)
      fd.append('shade', input.shade)
      const xhr = new XMLHttpRequest()
      xhr.open('POST', BASE + '/cases')
      xhr.withCredentials = true
      xhr.upload.onprogress = e => e.lengthComputable && onProgress?.(e.loaded / e.total)
      xhr.onload = () => {
        const res = new Response(xhr.responseText || null, { status: xhr.status })
        parse<Case>(res).then(resolve, reject)
      }
      xhr.onerror = () => reject(new ApiError(0, 'network', 'Upload failed: network error'))
      xhr.send(fd)
    }),
  // As built: → {changed, jobs, case}
  confirmTarget: (id, target_fdi, options) =>
    call<{ case: Case }>('POST', `/cases/${id}/target`, { target_fdi, confirmed: true, run_analysis: true, options }).then(r => r.case),

  getJob: id => call('GET', `/jobs/${id}`),
  retryJob: id => call('POST', `/jobs/${id}/retry`),
  // As built: → {stopped: JobSummary[], case}
  stopCase: id => call('POST', `/cases/${id}/stop`).then(() => undefined),
  listNotifications: () => call('GET', '/notifications'),
  markNotificationRead: id => call('POST', `/notifications/${id}/read`),

  getSegmentation: (caseId, scanId) => call('GET', `/cases/${caseId}/segmentation` + q({ scan_id: scanId })),

  runAnalysis: (caseId, modules, options) => call<{ jobs: JobSummary[] }>('POST', `/cases/${caseId}/analysis`, { modules, options }).then(r => r.jobs),
  getAnalysis: caseId => call<Record<string, { job: JobSummary; result: any } | null>>('GET', `/cases/${caseId}/analysis`).then(normaliseAnalysis),
  getDimensions: (caseId, signal) => call('GET', `/cases/${caseId}/analysis/dimensions`, undefined, signal),
  getDimensionsResult: (jobId, signal) => call('GET', `/jobs/${jobId}/result`, undefined, signal),
  // API note: the spec gives report.json_url inside the analysis bundle; this helper follows that link.
  getReport: async caseId => {
    const a = normaliseAnalysis(await call('GET', `/cases/${caseId}/analysis`))
    const job = a.jobs?.report
    if (job?.status === 'queued' || job?.status === 'running')
      throw new ApiError(409, 'report_pending', job.status === 'queued' ? 'Report generation queued…' : 'Generating report…')
    if (job?.status === 'failed' || job?.status === 'cancelled')
      throw new ApiError(409, 'report_failed', job.error ?? 'Report generation did not finish.')
    const url = a?.report?.values?.json_url
    if (!url) throw new ApiError(404, 'not_found', 'No report has been generated for this case yet.')
    return parse(await fetch(url, { credentials: 'include' }))
  },

  // As built: → {design_id, version, parent_id, margin: <margin result>, jobs}
  saveMargin: (designId, control_points: Vec3[]) =>
    call<{ margin: AnalysisBundle['margin'] }>('PUT', `/designs/${designId}/margin`, { control_points }).then(r => r.margin),
  saveCrown: (designId, params) => call('PUT', `/designs/${designId}/crown`, params),
  approveDesign: designId => call('POST', `/designs/${designId}/approve`),

  requestExport: async (case_id, items) => {
    // As built: 202 {job_id, export_id: null}; when the job has succeeded GET /jobs/{job_id}/result → {export_id, files}.
    const r = await call<{ job_id: string }>('POST', '/exports', { case_id, items })
    for (let i = 0; i < 180; i++) {
      const job = await call<JobSummary>('GET', `/jobs/${r.job_id}`)
      if (job.status === 'failed') throw new ApiError(500, 'export_failed', job.error ?? 'Export failed.')
      if (job.status === 'succeeded') return call('GET', `/jobs/${r.job_id}/result`)
      await new Promise(res => setTimeout(res, 1000))
    }
    throw new ApiError(504, 'timeout', 'Export is taking longer than expected.')
  },

  saveNote: (caseId, text) => call('POST', `/cases/${caseId}/notes`, { text }),

  getUsage: () => call('GET', '/usage'),
  changePlan: plan => call('POST', '/usage/plan', { plan }),

  listUsers: () => call('GET', '/admin/users'),
  createUser: input => call('POST', '/admin/users', input),
  assignRole: (id, role: Role) => call('PATCH', `/admin/users/${id}`, { role }),
  deactivateUser: id => call('DELETE', `/admin/users/${id}`),
  listAudit: (f: AuditFilter = {}) => call('GET', '/admin/audit' + q(f as Record<string, string>)),
  auditFilters: () => call('GET', '/admin/audit/filters'),
  getWorkers: () => call('GET', '/system/workers'),

  // As built: the stub returns {material, min_thickness, cement_gap: null, contact_tolerance: null, source}
  getMaterialRules: () => call<any[]>('GET', '/platform/material-rules').then(rs => rs.map(r => ({
    material: r.material, source: r.source ?? '',
    min_thickness_mm: r.min_thickness_mm ?? r.min_thickness ?? null,
    cement_gap_mm: r.cement_gap_mm ?? r.cement_gap ?? null,
    contact_tol_mm: r.contact_tol_mm ?? r.contact_tolerance ?? null,
  }))),
  saveMaterialRules: rules => call('PUT', '/platform/material-rules', { rules }),
  // As built: the stub returns [{template_id, fdi, mesh_key}]
  getTemplates: () => call<any[]>('GET', '/platform/templates').then(ts => ts.map(t => (typeof t === 'string' ? t : `FDI ${t.fdi}`))),
  updateTemplates: () => call('POST', '/platform/templates', {}),

  getReview: token => call('GET', `/review/${token}`),
  approveReview: token => call('POST', `/review/${token}/approve`),
  commentReview: (token, text) => call('POST', `/review/${token}/comments`, { text }),
}
