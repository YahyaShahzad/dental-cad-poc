/**
 * Mock API (VITE_API_MODE=mock, the default in development). Same interface as httpApi, seeded with the
 * prototype data, kept in localStorage. Non-POC writes throw 501 not_in_poc exactly like the backend stubs.
 * Segmentation and analysis values are geometric stand-ins flagged `mock: true` (see geometry.ts).
 */
import type { Api, AuditFilter } from '../types'
import { ApiError } from '../types'
import type {
  AnalysisBundle, AuditEntry, Case, JobProgress, CaseStatus, CaseSummary, ContactSide, ExportFile, Jaw, JobSummary,
  MaterialRule, ModuleResult, NewCaseInput, Notification, Report, ReportFact, Role, Scan, Segmentation,
  ToothRegion, User, Vec3,
} from '../../types/api'
import { loadMesh } from '../../viewer/meshLoader'
import { classToFdi, fdiToClass, jawOfFdi, neighbours } from '../../lib/fdi'
import {
  boundaryLoop, catmullRomClosed, centroids, dist, faceNormalArea, facePoints, loopLength, minDistance,
  mockSegment, resample, smoothLoop, type MockSeg,
} from './geometry'
import { encodeF16, plyLabelled, stlBinary, zip } from './files'

const KEY = 'dentalcad.mock.v2'
const SAMPLES = (import.meta.env.VITE_MOCK_SAMPLES_URL as string | undefined) ?? '/mock-samples'
const MODEL_VERSION = 'DilatedToothSegNet poc/14 epoch 35 step 21104'
const LAB = 'lab-1'
const QUEUE_MS = 3000, PROCESS_MS = 9000

interface MockCase extends Omit<Case, 'status' | 'status_reason' | 'jobs' | 'teeth' | 'target_match' | 'latest_design'> {
  sample: number | null
  sim: 'auto' | 'static'
  static_status?: CaseStatus
  static_reason?: string | null
  started_ms: number
  margin_edit?: { version: number; control_points: Vec3[] }
  exported?: boolean
  approved?: boolean
}

interface Store {
  v: 1
  cases: MockCase[]
  users: User[]
  audit: AuditEntry[]
  rules: MaterialRule[]
  notifications: Notification[]
  usage: { used: number; allowance: number; plan: string }
  session: { user_id: string; role: Role } | null
  review: { status: 'pending' | 'approved'; comments: { text: string; at: string }[] }
  seq: number
}

const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Math.random().toString(36).slice(2))
const iso = (msAgo: number) => new Date(Date.now() - msAgo).toISOString()
const MIN = 60_000, HOUR = 60 * MIN

function scansFor(sample: number, jaws: Jaw[] = ['upper', 'lower']): Scan[] {
  return jaws.map(jaw => ({
    scan_id: `s${sample}-${jaw}-${uid().slice(0, 6)}`, jaw, format: 'stl', size_bytes: 0,
    original_name: `${jaw}.stl`, metadata: null, download_url: `${SAMPLES}/${sample}/${jaw}.stl`,
  }))
}

function seed(): Store {
  const users: User[] = [
    // Same seed e-mails as the backend (API_SPECIFICATION §11); any password works in mock mode.
    { user_id: 'u-maryam', display_name: 'Maryam S.', email: 'tech@demo.lab', role: 'lab_technician', lab_id: LAB, active: true },
    { user_id: 'u-fabiha', display_name: 'Fabiha M.', email: 'admin@demo.lab', role: 'lab_admin', lab_id: LAB, active: true },
    { user_id: 'u-platform', display_name: 'Platform Admin', email: 'platform@demo.lab', role: 'platform_admin', lab_id: null, active: true },
  ]
  const mk = (n: number, fdi: number, material: string, sample: number, status: CaseStatus, ago: number, reason: string | null = null): MockCase => ({
    case_id: `c-${n}`, case_number: n, target_fdi: fdi, restoration: 'single_crown', material, shade: 'A1',
    created_at: iso(ago + 20 * MIN), updated_at: iso(ago), scans: scansFor(sample), sample, sim: 'static',
    static_status: status, static_reason: reason, started_ms: Date.now() - ago, target_confirmed: status === 'ready_for_review' || status === 'exported',
  })
  const cases = [
    mk(1042, 36, 'zirconia', 1, 'ready_for_review', 2 * MIN),
    mk(1041, 24, 'pfm', 2, 'processing', 10_000),
    mk(1040, 46, 'metal', 3, 'failed', HOUR, 'margin not found'),
    mk(1039, 11, 'zirconia', 4, 'queued', HOUR + 5 * MIN),
    mk(1038, 14, 'zirconia', 2, 'ready_for_review', 3 * HOUR),
    mk(1037, 26, 'metal', 4, 'ready_for_review', 5 * HOUR),
    mk(1036, 46, 'pfm', 1, 'ready_for_review', 26 * HOUR),
    mk(1035, 21, 'zirconia', 3, 'queued', 27 * HOUR),
  ]
  const today = new Date(); today.setHours(10, 0, 0, 0)
  const at = (h: number, m: number) => { const d = new Date(today); d.setHours(h, m); return d.toISOString() }
  return {
    v: 1, cases, users,
    audit: [
      { audit_id: 'a1', at: at(10, 42), user_id: null, case_number: 1042, case_id: 'c-1042', actor: 'System', action: 'Margin detected (dev. 0.18 mm)' },
      { audit_id: 'a2', at: at(10, 44), user_id: 'u-maryam', case_number: 1042, case_id: 'c-1042', actor: 'Maryam S.', action: 'Edit: occlusal height −0.10 mm' },
      { audit_id: 'a3', at: at(10, 45), user_id: 'u-maryam', case_number: 1042, case_id: 'c-1042', actor: 'Maryam S.', action: 'Target tooth override → 36' },
      { audit_id: 'a4', at: at(10, 50), user_id: null, case_number: 1042, case_id: 'c-1042', actor: 'Dentist (link)', action: 'Approval recorded' },
    ],
    rules: [
      { material: 'Zirconia', min_thickness_mm: 0.5, cement_gap_mm: 0.06, contact_tol_mm: 0.05, source: 'datasheet (placeholder)' },
      { material: 'Metal', min_thickness_mm: 0.3, cement_gap_mm: 0.05, contact_tol_mm: 0.05, source: 'datasheet (placeholder)' },
      { material: 'PFM', min_thickness_mm: 0.5, cement_gap_mm: 0.06, contact_tol_mm: 0.05, source: 'datasheet (placeholder)' },
    ],
    notifications: [{ notification_id: 'n1', text: 'Case #1042 is ready for review.', read_at: null, created_at: iso(2 * MIN), case_id: 'c-1042' }],
    usage: { used: 41, allowance: 50, plan: 'Starter' },
    session: { user_id: 'u-maryam', role: 'lab_technician' },
    review: { status: 'pending', comments: [] },
    seq: 1043,
  }
}

let store: Store = load()
function load(): Store {
  try {
    const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(KEY) : null
    if (raw) { const s = JSON.parse(raw); if (s.v === 1) return s }
  } catch { /* fall through */ }
  return seed()
}
function save() { try { localStorage.setItem(KEY, JSON.stringify(store)) } catch { /* quota or no storage */ } }
export function resetMock() { store = seed(); save(); segCache.clear() }

const wait = (ms = 120) => new Promise(r => setTimeout(r, ms))
const notInPoc = (what: string) => { throw new ApiError(501, 'not_in_poc', `${what} is not part of the POC.`) }

// Uploaded files live only in memory (object URLs); after a reload they are gone in mock mode.
const uploads = new Map<string, string>()

function me(): User {
  if (!store.session) throw new ApiError(401, 'unauthenticated', 'Please sign in.')
  const u = store.users.find(x => x.user_id === store.session!.user_id) ?? store.users[0]
  return { ...u, role: store.session.role }
}
function audit(c: MockCase | null, action: string, actor?: string) {
  const u = actor ? null : me()
  store.audit.push({ audit_id: uid(), at: new Date().toISOString(), case_number: c?.case_number ?? null, case_id: c?.case_id ?? null, actor: actor ?? u!.display_name, user_id: u?.user_id ?? null, action, entity_type: c ? 'case' : 'user' })
}
function findCase(id: string): MockCase {
  const c = store.cases.find(x => x.case_id === id || String(x.case_number) === id)
  if (!c) throw new ApiError(404, 'not_found', 'Case not found.')
  return c
}

function statusOf(c: MockCase): { status: CaseStatus; reason: string | null; progress: JobProgress | null } {
  if (c.exported) return { status: 'exported', reason: null, progress: null }
  if (c.sim === 'static') {
    const st = c.static_status!
    return { status: st, reason: c.static_reason ?? null, progress: st === 'processing' ? { stage: 'segmenting', fraction: 0.45 } : st === 'queued' ? { stage: 'waiting_for_gpu', fraction: 0, detail: 'Waiting for a GPU worker' } : null }
  }
  const t = Date.now() - c.started_ms
  if (t < QUEUE_MS) return { status: 'queued', reason: null, progress: { stage: 'waiting_for_gpu', fraction: 0, detail: 'Waiting for a GPU worker' } }
  if (t < QUEUE_MS + PROCESS_MS) {
    const fr = (t - QUEUE_MS) / PROCESS_MS
    return { status: 'processing', reason: null, progress: { stage: fr < 0.15 ? 'loading_model' : fr < 0.85 ? 'segmenting' : 'saving', fraction: fr } }
  }
  return { status: 'ready_for_review', reason: null, progress: null }
}

function jobsOf(c: MockCase): Case['jobs'] {
  const st = statusOf(c)
  const js: JobSummary['status'] = st.status === 'queued' ? 'queued' : st.status === 'processing' ? 'running' : st.status === 'failed' ? 'failed' : 'succeeded'
  const jobs: Case['jobs'] = {
    segmentation: { job_id: `j-${c.case_id}-seg`, type: 'segmentation', status: st.status === 'failed' ? 'succeeded' : js, model_version: MODEL_VERSION, started_at: new Date(c.started_ms).toISOString(), finished_at: js === 'succeeded' || st.status === 'failed' ? c.updated_at : null, error: null, progress: st.progress },
  }
  if (st.status === 'failed') jobs.margin = { job_id: `j-${c.case_id}-margin`, type: 'margin', status: 'failed', error: st.reason }
  jobs.segmentation_by_scan = Object.fromEntries(c.scans.map(s => [s.scan_id, { ...jobs.segmentation!, scan_id: s.scan_id }]))
  return jobs
}

const segCache = new Map<string, Promise<{ seg: MockSeg; pos: Float32Array; urls: Segmentation['urls']; teeth: ToothRegion[] }>>()

function scanUrl(s: Scan) { return uploads.get(s.scan_id) ?? s.download_url }

function segment(c: MockCase, s: Scan) {
  let p = segCache.get(s.scan_id)
  if (!p) {
    p = (async () => {
      const url = scanUrl(s)
      if (!url) throw new ApiError(404, 'not_found', 'The uploaded scan is no longer available in mock mode (files are kept in memory only). Create the case again.')
      const g = await loadMesh(url, s.format)
      const pos = g.getAttribute('position').array as Float32Array
      const seg = mockSegment(pos, s.jaw)
      const counts = new Array(17).fill(0), conf = new Array(17).fill(0)
      seg.labels.forEach((l, i) => { counts[l]++; conf[l] += seg.confidence[i] })
      const teeth: ToothRegion[] = []
      for (let k = 1; k <= 16; k++) if (counts[k] >= 100) {
        const cf = conf[k] / counts[k]
        teeth.push({ fdi: classToFdi(k, s.jaw), jaw: s.jaw, scan_id: s.scan_id, class: k, face_count: counts[k], confidence: +cf.toFixed(2), status: cf < 0.7 ? 'low_confidence' : 'estimated' })
      }
      if (!s.metadata) {
        g.computeBoundingBox(); const b = g.boundingBox!
        s.metadata = { vertices: Math.round(pos.length / 9 / 2), faces: pos.length / 9, extents_mm: [b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z].map(v => +v.toFixed(1)) as Vec3, units_check: 'ok' }
        save()
      }
      const blob = (a: ArrayBufferView) => URL.createObjectURL(new Blob([a as unknown as BlobPart]))
      const urls = { mesh: url, labels: blob(seg.labels), labels_raw: blob(seg.labels), confidence: blob(encodeF16(seg.confidence)), excluded: blob(new Uint8Array(seg.labels.length)) }
      void c
      return { seg, pos, urls, teeth }
    })()
    p.catch(() => segCache.delete(s.scan_id))
    segCache.set(s.scan_id, p)
  }
  return p
}

async function toCase(c: MockCase, withTeeth: boolean): Promise<Case> {
  const st = statusOf(c)
  const sm = summary(c)
  let teeth: ToothRegion[] = []
  if (withTeeth && st.status !== 'queued' && st.status !== 'processing') {
    for (const s of c.scans) {
      try { teeth = teeth.concat((await segment(c, s)).teeth) } catch { /* scan unavailable */ }
    }
  }
  const matched = teeth.some(t => t.fdi === c.target_fdi)
  return {
    ...sm, restoration: c.restoration, shade: c.shade, created_at: c.created_at,
    scans: c.scans.map(s => ({ ...s, download_url: scanUrl(s) })), jobs: jobsOf(c), teeth,
    target_match: teeth.length ? { matched, fdi: matched ? c.target_fdi : null } : null,
    latest_design: st.status === 'queued' || st.status === 'processing' ? null : { design_id: `d-${c.case_id}`, version: c.margin_edit?.version ?? 1, status: 'designed', parent_id: null, created_at: c.created_at },
    target_confirmed: c.target_confirmed,
  }
}

function summary(c: MockCase): CaseSummary {
  const st = statusOf(c)
  return {
    case_id: c.case_id, case_number: c.case_number, target_fdi: c.target_fdi, material: c.material, restoration: c.restoration, shade: c.shade,
    status: st.status, status_reason: st.reason, created_at: c.created_at, updated_at: c.sim === 'auto' && st.status === 'ready_for_review' ? new Date(c.started_ms + QUEUE_MS + PROCESS_MS).toISOString() : c.updated_at,
    action: st.status === 'ready_for_review' || st.status === 'exported' || st.status === 'dentist_approval' ? 'open' : st.status === 'failed' ? 'retry' : null,
    retry_job_id: st.status === 'failed' ? `j-${c.case_id}-margin` : null,
    can_stop: st.status === 'queued' || st.status === 'processing',
  }
}

function moduleResult<V>(values: V, status: ModuleResult<V>['status'] = 'estimated', reason: string | null = null, parameters: Record<string, unknown> = {}): ModuleResult<V> {
  return { status, reason, units: 'mm', computed_at: new Date().toISOString(), code_version: 'mock-0.1', parameters, values, mock: true }
}

const analysisCache = new Map<string, Promise<AnalysisBundle>>()

async function analyse(c: MockCase): Promise<AnalysisBundle> {
  const k = `${c.case_id}:${c.target_fdi}:${c.margin_edit?.version ?? 0}`
  let p = analysisCache.get(k)
  if (!p) { p = computeAnalysis(c); p.catch(() => analysisCache.delete(k)); analysisCache.set(k, p) }
  return p
}

async function computeAnalysis(c: MockCase): Promise<AnalysisBundle> {
  const jaw = jawOfFdi(c.target_fdi)
  const scan = c.scans.find(s => s.jaw === jaw)
  const none = (why: string): AnalysisBundle => ({
    gumline: moduleResult({ fdi: c.target_fdi, loops: [], fragments: 0 }, 'unavailable', why),
    margin: moduleResult({ design_id: `d-${c.case_id}`, version: 0, control_points: [], samples: [], closed: false, length_mm: 0, mean_deviation_mm: 0, max_deviation_mm: 0, coverage: 0, edited_by_user: false }, 'unavailable', why),
    contacts: moduleResult({ mesial: { neighbour_fdi: null, status: 'unavailable', reason: why }, distal: { neighbour_fdi: null, status: 'unavailable', reason: why } }, 'unavailable', why),
    insertion: moduleResult({ direction: [0, 0, 1], origin: [0, 0, 0], angle_to_occlusal_axis_deg: 0, angle_to_long_axis_deg: 0, residual_undercut_area_mm2: 0 }, 'unavailable', why),
    undercut: moduleResult({ direction: [0, 0, 1], area_mm2: 0, max_depth_mm: 0 }, 'unavailable', why),
  })
  if (!scan) return none(`no ${jaw} scan in this case`)
  const { seg, pos } = await segment(c, scan)
  const cls = fdiToClass(c.target_fdi, jaw)
  const nF = seg.labels.length
  const inside = (f: number) => seg.labels[f] === cls
  let count = 0; for (let f = 0; f < nF; f++) if (inside(f)) count++
  if (count < 100) return none(`tooth ${c.target_fdi} not found in the segmentation`)

  const gumLoop = boundaryLoop(pos, inside, f => seg.labels[f] === 0)
  const rawLoop = boundaryLoop(pos, inside)
  const smooth = smoothLoop(rawLoop, 8)
  const cp: Vec3[] = c.margin_edit?.control_points ?? resample(smooth, 16)
  const samples = catmullRomClosed(cp, 12)
  let sum = 0, mx = 0
  for (const s of samples.filter((_, i) => i % 3 === 0)) {
    let best = Infinity; for (const r of rawLoop) best = Math.min(best, dist(s, r))
    sum += best; mx = Math.max(mx, best)
  }
  const meanDev = sum / Math.ceil(samples.length / 3)

  const occl = seg.occlusal
  const pts = facePoints(pos, inside)
  const cen = pts.reduce((a, p) => [a[0] + p[0] / pts.length, a[1] + p[1] / pts.length, a[2] + p[2] / pts.length] as Vec3, [0, 0, 0] as Vec3)
  const top = Math.max(...pts.map(p => p[2] * occl[2]))
  const marginH = cp.reduce((a, p) => a + p[2] * occl[2], 0) / cp.length
  // undercut proxy: target faces above the margin whose normal points away from the insertion direction
  const depth = new Float32Array(nF).fill(NaN)
  let area = 0, maxD = 0
  for (let f = 0; f < nF; f++) {
    if (!inside(f)) continue
    const { n, area: a } = faceNormalArea(pos, f)
    const nd = n[0] * occl[0] + n[1] * occl[1] + n[2] * occl[2]
    const h = pos[f * 9 + 2] * occl[2]
    const d = nd < -0.05 && h > marginH ? Math.min(0.1, -nd * 0.12) : 0
    depth[f] = d
    if (d > 0) { area += a; maxD = Math.max(maxD, d) }
  }

  const nb = neighbours(c.target_fdi)
  const side = (fdi: number | null): ContactSide => {
    if (fdi === null) return { neighbour_fdi: null, status: 'unavailable', reason: 'no distal neighbour (last tooth in the quadrant)' }
    if (jawOfFdi(fdi) !== jaw) return { neighbour_fdi: fdi, status: 'unavailable', reason: 'neighbour is in the other jaw' }
    const k2 = fdiToClass(fdi, jaw)
    const np = facePoints(pos, f => seg.labels[f] === k2)
    if (np.length < 100) return { neighbour_fdi: fdi, status: 'unavailable', reason: 'no neighbour tooth segmented' }
    const { d, at } = minDistance(pts, np)
    return { neighbour_fdi: fdi, min_gap_mm: +d.toFixed(2), location: at, tolerance_mm: 0.05, status: 'estimated' }
  }

  // long axis = main principal direction of the tooth points (power iteration)
  const cov = [0, 0, 0, 0, 0, 0, 0, 0, 0]
  for (const p of pts) for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) cov[i * 3 + j] += (p[i] - cen[i]) * (p[j] - cen[j])
  // three principal axes by power iteration + deflation; the long axis is the one closest to the occlusal axis
  const axes: Vec3[] = []
  const M = [...cov]
  for (let a = 0; a < 3; a++) {
    let v: Vec3 = a === 0 ? [1, 0.3, 0.2] : a === 1 ? [0.2, 1, 0.3] : [0.3, 0.2, 1]
    let lam = 0
    for (let it = 0; it < 50; it++) {
      const w: Vec3 = [0, 1, 2].map(i => M[i * 3] * v[0] + M[i * 3 + 1] * v[1] + M[i * 3 + 2] * v[2]) as Vec3
      lam = Math.hypot(...w) || 1; v = w.map(x => x / lam) as Vec3
    }
    axes.push(v)
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) M[i * 3 + j] -= lam * v[i] * v[j]
  }
  const dots = axes.map(v => Math.abs(v[0] * occl[0] + v[1] * occl[1] + v[2] * occl[2]))
  const ang = Math.acos(Math.min(1, Math.max(...dots))) * 180 / Math.PI
  const depthUrl = URL.createObjectURL(new Blob([depth]))
  const origin: Vec3 = [cen[0], cen[1], top * occl[2] + 3 * occl[2]]

  return {
    gumline: moduleResult({ fdi: c.target_fdi, loops: gumLoop.length > 2 ? [{ points: gumLoop, closed: true, length_mm: +loopLength(gumLoop).toFixed(1) }] : [], fragments: gumLoop.length > 2 ? 1 : 0 }, gumLoop.length > 2 ? 'estimated' : 'unavailable', gumLoop.length > 2 ? null : 'no tooth–gum boundary found'),
    margin: moduleResult({
      design_id: `d-${c.case_id}`, version: c.margin_edit?.version ?? 1, control_points: cp, samples, closed: true,
      length_mm: +loopLength(samples).toFixed(1), mean_deviation_mm: +meanDev.toFixed(2), max_deviation_mm: +mx.toFixed(2), coverage: 1, edited_by_user: !!c.margin_edit,
    }, meanDev <= 0.25 ? 'estimated' : 'low_confidence', null, { target_mean_deviation_mm: 0.25 }),
    contacts: moduleResult({ mesial: side(nb.mesial), distal: side(nb.distal) }, 'estimated', null, { tolerance_mm: 0.05 }),
    insertion: moduleResult({ direction: occl, origin, angle_to_occlusal_axis_deg: 0, angle_to_long_axis_deg: +ang.toFixed(1), residual_undercut_area_mm2: +area.toFixed(1) }),
    undercut: moduleResult({ direction: occl, area_mm2: +area.toFixed(1), max_depth_mm: +maxD.toFixed(2), depth_field_url: depthUrl, scan_id: scan.scan_id }),
    report: moduleResult({ html_url: null, json_url: null }),
  }
}

function fmt(v: number | undefined, d = 2) { return v === undefined || Number.isNaN(v) ? null : +v.toFixed(d) }

async function report(c: MockCase): Promise<Report> {
  const kase = await toCase(c, true)
  const a = await analyse(c)
  const facts: ReportFact[] = []
  const add = (label: string, value: string | number | null, status: ReportFact['status'], unit?: string, reason?: string | null) =>
    facts.push({ id: `F${facts.length + 1}`, label, value, unit, status, reason: reason ?? null })
  add('Case', `#${c.case_number}`, 'measured')
  add('Target tooth (FDI)', c.target_fdi, 'measured')
  kase.scans.forEach(s => add(`${s.jaw} scan faces`, s.metadata?.faces ?? null, s.metadata ? 'measured' : 'unavailable', undefined, s.metadata ? null : 'metadata not available'))
  add('Teeth segmented', kase.teeth.length, 'estimated')
  const tt = kase.teeth.find(t => t.fdi === c.target_fdi)
  add(`Tooth ${c.target_fdi} mean confidence`, tt ? tt.confidence : null, tt ? tt.status : 'unavailable', undefined, tt ? null : 'tooth not found')
  const g = a.gumline!, m = a.margin!, ct = a.contacts!, ins = a.insertion!, u = a.undercut!
  add('Gum line length', g.values.loops[0]?.length_mm ?? null, g.status, 'mm', g.reason)
  add('Margin length', m.status === 'unavailable' ? null : m.values.length_mm, m.status, 'mm', m.reason)
  add('Margin mean deviation', m.status === 'unavailable' ? null : m.values.mean_deviation_mm, m.status, 'mm', m.reason)
  add('Margin max deviation', m.status === 'unavailable' ? null : m.values.max_deviation_mm, m.status, 'mm', m.reason)
  for (const k of ['mesial', 'distal'] as const) {
    const sd = ct.values[k]
    add(`${k[0].toUpperCase() + k.slice(1)} contact gap${sd.neighbour_fdi ? ` (tooth ${sd.neighbour_fdi})` : ''}`, fmt(sd.min_gap_mm), sd.status, 'mm', sd.reason)
  }
  add('Insertion angle to long axis', ins.status === 'unavailable' ? null : ins.values.angle_to_long_axis_deg, ins.status, '°', ins.reason)
  add('Undercut area', u.status === 'unavailable' ? null : u.values.area_mm2, u.status, 'mm²', u.reason)
  add('Undercut max depth', u.status === 'unavailable' ? null : u.values.max_depth_mm, u.status, 'mm', u.reason)
  const f = (label: string) => facts.find(x => x.label.startsWith(label))!
  const say = (x: ReportFact) => x.value === null ? `unavailable (${x.reason ?? 'no value'}) [${x.id}]` : `${x.value}${x.unit ? ' ' + x.unit : ''}, ${x.status.replace('_', ' ')} [${x.id}]`
  const sections = [
    { title: 'Summary', paragraphs: [`Case #${c.case_number}, target tooth ${c.target_fdi}. ${kase.teeth.length} teeth were segmented across the uploaded scan(s) [${f('Teeth segmented').id}]. All values below are mock values produced in the browser for interface testing.`] },
    { title: 'Segmentation', paragraphs: [`Target tooth ${c.target_fdi} mean confidence: ${say(f(`Tooth ${c.target_fdi}`))}.`] },
    { title: 'Margin', paragraphs: [`Margin length ${say(f('Margin length'))}; mean deviation ${say(f('Margin mean deviation'))}; max deviation ${say(f('Margin max deviation'))}.`] },
    { title: 'Contacts', paragraphs: [`Mesial: ${say(f('Mesial'))}. Distal: ${say(f('Distal'))}.`] },
    { title: 'Insertion direction and undercuts', paragraphs: [`Angle to the tooth long axis ${say(f('Insertion angle'))}. Undercut area ${say(f('Undercut area'))}, max depth ${say(f('Undercut max depth'))}.`] },
    { title: 'Limitations', paragraphs: ['Segmentation by DilatedToothSegNet (epoch 35) is a research model. Values marked estimated or low confidence need visual checking. In mock mode no model ran at all.'] },
  ].map(s => ({ ...s, source: 'template' as const }))
  return {
    case_number: c.case_number, target_fdi: c.target_fdi, created_at: new Date().toISOString(), model_version: MODEL_VERSION,
    writer: 'template writer (mock; LLM provider not chosen yet)', sections, facts, mock: true,
    disclaimer: 'Research prototype. Not a medical device. Results are not clinically validated. Text drafted with AI assistance from the measured values below.',
  }
}

export const mockApi: Api = {
  mode: 'mock',
  async login(email) {
    await wait()
    const u = store.users.find(x => x.email.toLowerCase() === email.toLowerCase() && x.active !== false)
    if (!u) throw new ApiError(401, 'unauthenticated', 'Email or password is incorrect.')
    store.session = { user_id: u.user_id, role: u.role }; save()
    void email
    return me()
  },
  async logout() { store.session = null; save() },
  async me() { await wait(30); return me() },
  async demoSetRole(role) { if (!store.session) store.session = { user_id: 'u-maryam', role }; store.session.role = role; save(); return me() },

  async listCases(status) {
    await wait()
    return store.cases.map(summary).filter(s => !status || s.status === status).sort((a, b) => b.case_number - a.case_number)
  },
  async getCase(id) { await wait(); return toCase(findCase(id), true) },
  async createCase(input: NewCaseInput, onProgress) {
    if (input.files.length < 1 || input.files.length > 2) throw new ApiError(422, 'validation_error', 'Upload one or two scan files.')
    if (new Set(input.jaws).size !== input.jaws.length) throw new ApiError(422, 'validation_error', 'Each scan needs a different jaw.')
    for (let i = 1; i <= 5; i++) { await wait(120); onProgress?.(i / 5) }
    const n = store.seq++
    const c: MockCase = {
      case_id: `c-${n}`, case_number: n, target_fdi: input.target_fdi, restoration: input.restoration, material: input.material, shade: input.shade,
      created_at: new Date().toISOString(), updated_at: new Date().toISOString(), sample: null, sim: 'auto', started_ms: Date.now(), target_confirmed: false,
      scans: input.files.map((f, i) => {
        const scan_id = `up-${uid()}`
        uploads.set(scan_id, URL.createObjectURL(f))
        return { scan_id, jaw: input.jaws[i], format: (f.name.split('.').pop() ?? 'stl').toLowerCase() as Scan['format'], size_bytes: f.size, original_name: f.name, metadata: null }
      }),
    }
    store.cases.push(c)
    audit(c, 'Case created')
    store.usage.used += 0 // usage is counted on first successful export (lab tech 3.3 caption)
    save()
    setTimeout(() => {
      store.notifications.unshift({ notification_id: uid(), text: `Case #${n} is ready for review.`, read_at: null, created_at: new Date().toISOString(), case_id: c.case_id })
      audit(c, 'Segmentation completed', 'System'); save()
    }, QUEUE_MS + PROCESS_MS)
    return toCase(c, false)
  },
  async confirmTarget(id, fdi) {
    await wait()
    const c = findCase(id)
    if (fdi !== c.target_fdi) { audit(c, `Target tooth override → ${fdi}`); c.target_fdi = fdi; c.margin_edit = undefined }
    else audit(c, `Target tooth confirmed (${fdi})`)
    c.target_confirmed = true; c.updated_at = new Date().toISOString(); save()
    return toCase(c, true)
  },

  async getJob(id) {
    const c = store.cases.find(x => id.startsWith(`j-${x.case_id}-`))
    if (!c) throw new ApiError(404, 'not_found', 'Job not found.')
    const js = jobsOf(c)
    return [js.segmentation, js.margin].find(j => j?.job_id === id) ?? js.segmentation!
  },
  async retryJob(id) {
    await wait()
    const c = store.cases.find(x => id.startsWith(`j-${x.case_id}-`))
    if (!c) throw new ApiError(404, 'not_found', 'Job not found.')
    c.sim = 'auto'; c.started_ms = Date.now(); c.static_status = undefined; c.static_reason = null; c.updated_at = new Date().toISOString()
    audit(c, 'Retry requested'); save()
    return jobsOf(c).segmentation!
  },
  async stopCase(caseId) {
    await wait()
    const c = findCase(caseId)
    const st = statusOf(c).status
    if (st !== 'queued' && st !== 'processing') throw new ApiError(409, 'conflict', 'Nothing is running or queued for this case.')
    c.sim = 'static'; c.static_status = 'failed'; c.static_reason = 'Stopped by the user'; c.updated_at = new Date().toISOString()
    audit(c, 'Stopped by the user'); save()
  },
  async listNotifications() { await wait(30); return store.notifications.filter(n => { const c = store.cases.find(x => x.case_id === n.case_id); return !c || statusOf(c).status !== 'processing' }) },
  async markNotificationRead(id) { const n = store.notifications.find(x => x.notification_id === id); if (n) { n.read_at = new Date().toISOString(); save() } },

  async getSegmentation(caseId, scanId) {
    const c = findCase(caseId)
    const s = c.scans.find(x => x.scan_id === scanId)
    if (!s) throw new ApiError(404, 'not_found', 'Scan not found.')
    const st = statusOf(c).status
    if (st === 'queued' || st === 'processing') throw new ApiError(409, 'conflict', 'Segmentation has not finished yet.')
    const r = await segment(c, s)
    return {
      job_id: `j-${c.case_id}-seg`, scan_id: s.scan_id, jaw: s.jaw, model_version: MODEL_VERSION, seed: 0, mock: true,
      orientation: { candidate: 0, confidence: 1, matrix: [[1, 0, 0], [0, 1, 0], [0, 0, 1]] },
      flags: { base_removed: false, base_faces_removed: 0, postprocess: true, min_faces: 100, low: 0, smooth: false, split_incisors: false },
      steps_applied: ['connected_component_cleanup', 'min_faces<100'],
      urls: r.urls, teeth: r.teeth,
    }
  },

  async getDimensions() { return null },
  async getDimensionsResult() { throw new ApiError(404, 'not_found', 'Anatomical dimensions require a labelled backend scan.') },
  async runAnalysis(caseId) {
    const c = findCase(caseId)
    analysisCache.forEach((_, k) => k.startsWith(c.case_id + ':') && analysisCache.delete(k))
    audit(c, 'Analysis re-run requested'); save()
    return [{ job_id: `j-${c.case_id}-analysis`, type: 'analysis', status: 'queued' }]
  },
  async getAnalysis(caseId) {
    const c = findCase(caseId)
    const st = statusOf(c).status
    if (st === 'queued' || st === 'processing') return {}
    const a = await analyse(c)
    const done = (type: string): JobSummary => ({ job_id: `j-${c.case_id}-${type}`, type, status: 'succeeded', model_version: MODEL_VERSION })
    return { ...a, jobs: { gumline: done('gumline'), margin: done('margin'), contacts: done('contacts'), insertion: done('insertion'), undercut: done('undercut') } }
  },
  async getReport(caseId) { return report(findCase(caseId)) },

  async saveMargin(designId, control_points) {
    const c = findCase(designId.replace(/^d-/, ''))
    c.margin_edit = { version: (c.margin_edit?.version ?? 1) + 1, control_points }
    audit(c, `Margin edited (version ${c.margin_edit.version})`); save()
    return (await analyse(c)).margin
  },
  async saveCrown() { await wait(); notInPoc('Crown design') },
  async approveDesign() { await wait(); notInPoc('Design approval') },

  async requestExport(caseId, items) {
    const c = findCase(caseId)
    await wait(300)
    if (items.includes('crown_stl')) notInPoc('Crown export')
    const files: ExportFile[] = []
    const push = (name: string, blob: Blob) => files.push({ name, url: URL.createObjectURL(blob), size: blob.size })
    const a = await analyse(c)
    const meta = {
      case_number: c.case_number, target_fdi: c.target_fdi, material: c.material, shade: c.shade, restoration: c.restoration,
      insertion_direction: a.insertion?.status !== 'unavailable' ? a.insertion?.values.direction : null, model_version: MODEL_VERSION,
      label_variant: 'clean', units: 'mm', coordinate_frame: 'original scan', mock: true,
      disclaimer: 'Research prototype. Not a medical device. Results are not clinically validated.',
    }
    for (const item of items) {
      if (item.startsWith('tooth_stl:')) {
        const fdi = +item.split(':')[1], jaw = jawOfFdi(fdi), s = c.scans.find(x => x.jaw === jaw)
        if (!s) throw new ApiError(422, 'validation_error', `No ${jaw} scan in this case.`)
        const { seg, pos } = await segment(c, s), k = fdiToClass(fdi, jaw)
        const faces: number[] = []; seg.labels.forEach((l, i) => l === k && faces.push(i))
        push(`case${c.case_number}_tooth${fdi}.stl`, stlBinary(pos, faces))
        push(`case${c.case_number}_tooth${fdi}.json`, new Blob([JSON.stringify({ ...meta, jaw, fdi }, null, 2)], { type: 'application/json' }))
      } else if (item === 'all_teeth_stl') {
        const entries: { name: string; blob: Blob }[] = []
        for (const s of c.scans) {
          const { seg, pos } = await segment(c, s)
          for (let k = 1; k <= 16; k++) {
            const faces: number[] = []; seg.labels.forEach((l, i) => l === k && faces.push(i))
            if (faces.length >= 100) entries.push({ name: `tooth_${classToFdi(k, s.jaw)}.stl`, blob: stlBinary(pos, faces) })
          }
        }
        entries.push({ name: 'metadata.json', blob: new Blob([JSON.stringify(meta, null, 2)]) })
        push(`case${c.case_number}_all_teeth.zip`, await zip(entries))
      } else if (item === 'labelled_ply') {
        for (const s of c.scans) { const { seg, pos } = await segment(c, s); push(`case${c.case_number}_${s.jaw}_labelled.ply`, plyLabelled(pos, seg.labels)) }
      } else if (item === 'analysis_json') {
        push(`case${c.case_number}_analysis.json`, new Blob([JSON.stringify({ meta, analysis: a }, null, 2)], { type: 'application/json' }))
      } else if (item === 'report_html') {
        push(`case${c.case_number}_report.json`, new Blob([JSON.stringify(await report(c), null, 2)], { type: 'application/json' }))
      }
    }
    if (!c.exported) { c.exported = true; store.usage.used++ }
    c.updated_at = new Date().toISOString()
    audit(c, `Export created (${items.join(', ')})`); save()
    return { export_id: uid(), files }
  },

  async saveNote() { await wait(); notInPoc('Notes') },

  async getUsage() {
    await wait()
    const u = store.usage, ratio = u.used / u.allowance
    return {
      ...u, mode: 'test', ratio, warning: ratio >= 0.8 ? `Usage has reached ${Math.floor(ratio * 10) * 10}% of your plan allowance.` : null,
      plans: [['Starter', 50], ['Professional', 200], ['Enterprise', null]].map(([name, lim]) => ({ name: name as string, monthly_limit: lim as number | null, current: name === u.plan })),
    }
  },
  async changePlan() { await wait(); notInPoc('Changing the subscription plan') },

  async listUsers() { await wait(); return store.users.filter(u => u.active !== false && u.role !== 'platform_admin').map(u => ({ ...u, is_self: u.user_id === store.session?.user_id })) },
  async createUser(input) {
    await wait()
    if (!input.display_name.trim() || !/^\S+@\S+$/.test(input.email)) throw new ApiError(422, 'validation_error', 'Name and a valid email are required.')
    if (store.users.some(u => u.email.toLowerCase() === input.email.toLowerCase())) throw new ApiError(409, 'conflict', 'A user with this email already exists.')
    const { password: _pw, ...rest } = input
    const u: User = { user_id: uid(), lab_id: LAB, active: true, ...rest }
    store.users.push(u); audit(null, `User created: ${u.display_name}`); save(); return u
  },
  async assignRole(id, role) {
    await wait()
    const u = store.users.find(x => x.user_id === id); if (!u) throw new ApiError(404, 'not_found', 'User not found.')
    u.role = role; audit(null, `Role changed: ${u.display_name} → ${role === 'lab_admin' ? 'Lab Admin' : 'Technician'}`); save(); return u
  },
  async deactivateUser(id) {
    await wait()
    if (store.session?.user_id === id) throw new ApiError(409, 'conflict', 'You cannot remove yourself.')
    const u = store.users.find(x => x.user_id === id); if (!u) throw new ApiError(404, 'not_found', 'User not found.')
    u.active = false; audit(null, `User removed: ${u.display_name}`); save()
  },
  async listAudit(f: AuditFilter = {}) {
    await wait()
    return store.audit
      .filter(e => !f.case_id || e.case_id === f.case_id)
      .filter(e => !f.user_id || e.user_id === f.user_id)
      .filter(e => !f.day || new Date(e.at).toLocaleDateString('en-CA') === f.day)
      .sort((a, b) => a.at.localeCompare(b.at))
  },
  async auditFilters() {
    await wait()
    const ids = new Set(store.audit.map(e => e.case_id).filter(Boolean))
    return {
      cases: store.cases.filter(c => ids.has(c.case_id)).sort((a, b) => b.case_number - a.case_number).map(c => ({ case_id: c.case_id, case_number: c.case_number })),
      users: store.users.filter(u => u.role !== 'platform_admin').map(u => ({ user_id: u.user_id, display_name: u.display_name })),
    }
  },
  async getWorkers() { return { gpu_workers: 1 } },

  async getMaterialRules() { await wait(); return store.rules.map(r => ({ ...r })) },
  async saveMaterialRules() { await wait(); notInPoc('Editing material rules') },
  async getTemplates() { await wait(); return ['Incisor', 'Canine', 'Premolar', 'Molar'] },
  async updateTemplates() { await wait(); notInPoc('Updating the template library') },

  async getReview() {
    await wait()
    const c = findCase('c-1042')
    return { case_id: c.case_id, case_number: c.case_number, target_fdi: c.target_fdi, status: store.review.status, comments: store.review.comments }
  },
  async approveReview() { await wait(); notInPoc('Dentist approval') },
  async commentReview() { await wait(); notInPoc('Dentist comments') },
}

// Exposed for tests.
export const __mock = { statusOf: (id: string) => statusOf(findCase(id)), centroids }
