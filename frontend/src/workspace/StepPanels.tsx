import { useEffect, useRef, useState } from 'react'
import { api } from '../api'
import { Button, MockNotice, NotInPoc, Spinner, ValueBadge, bytes, useAction } from '../components/ui'
import type { AnalysisBundle, Case, ContactSide, ExportFile, ValueStatus } from '../types/api'
import type { LoadedScan } from '../viewer/ViewerCanvas'
import { MOCK_MM, formatLength, mmScale, type DisplayUnits } from './dimensions'

const Check = ({ ok = true, children }: { ok?: boolean; children: React.ReactNode }) => (
  <p className={`check ${ok ? '' : 'bad'}`}><span>{ok ? '✓' : '✗'}</span><span>{children}</span></p>
)

const STEP_LABEL: Record<string, string> = {
  base_removal: 'Flat base removed before inference', connected_component_cleanup: 'Connected-component clean-up',
  smooth_probs: 'Probability smoothing', smooth_labels: 'Label smoothing', split_incisors: 'Central incisors split',
  transfer_closest_triangle: 'Labels transferred by closest simplified triangle',
  transfer_closest_triangle_excluded_to_gum: 'Labels transferred by closest simplified triangle; removed base set to gum',
  transfer_nearest_centroid_excluded_to_gum: 'Labels transferred by nearest centroid; removed base set to gum',
  boundary_refinement: 'Tooth boundaries refined on the original mesh (graph cut)',
}
const stepLabel = (s: string) => STEP_LABEL[s] ?? (s.startsWith('min_faces') ? `Regions under ${s.split('<')[1] ?? 100} faces → gum` : s.startsWith('low') ? `Low-confidence faces → gum (${s})` : s)

// ---------------------------------------------------------------- step 1
interface SegProps {
  c: Case; scans: LoadedScan[] | null; selected: number | null; setSelected: (n: number) => void
  confirmed: boolean; onConfirm: () => void; running: boolean
  confirming: boolean
  rawLabels: boolean; setRawLabels: (v: boolean) => void; segColors: boolean; setSegColors: (v: boolean) => void
  gumOn: boolean; setGumOn: (v: boolean) => void; analysis?: AnalysisBundle
}
export function SegmentStep(p: SegProps) {
  const { c, scans } = p
  const teeth = [...c.teeth].sort((a, b) => a.fdi - b.fdi)
  const matched = c.target_match?.matched
  const mock = scans?.some(s => s.seg?.mock)
  const gl = p.analysis?.gumline
  const glUnits = mock ? MOCK_MM : (gl as { display_units?: DisplayUnits } | undefined)?.display_units
  return (
    <div className="step-panel">
      <h3>1 · Segmentation &amp; target tooth</h3>
      {p.running ? <p className="muted">Segmentation is running. Results appear here when it is done.</p> : <>
        <p>{teeth.length} teeth segmented and numbered (FDI).</p>
        {c.target_match && (matched
          ? <Check>Ordered tooth <b>{c.target_fdi}</b> matched automatically</Check>
          : <Check ok={false}>Ordered tooth <b>{c.target_fdi}</b> not found. Select it in the 3D view.</Check>)}
        <label className="field" style={{ marginTop: 6 }}>
          <span className="field-label">Target tooth</span>
          <select value={p.selected ?? ''} onChange={e => p.setSelected(+e.target.value)}>
            {!teeth.some(t => t.fdi === p.selected) && p.selected !== null && <option value={p.selected}>{p.selected} (not segmented)</option>}
            {teeth.map(t => <option key={`${t.jaw}${t.fdi}`} value={t.fdi}>{t.fdi}</option>)}
          </select>
        </label>
        <p className="caption">Click a tooth in the 3D view to select or correct it. Overrides are logged.</p>
        {(!p.confirmed || p.selected !== c.target_fdi) && (
          <Button variant="primary" onClick={p.onConfirm} disabled={p.confirming || p.selected === null} style={{ marginTop: 10, width: '100%' }}>
            {p.selected === c.target_fdi ? `Confirm tooth ${p.selected}` : `Change target to ${p.selected}`}
          </Button>
        )}
        {p.confirmed && p.selected === c.target_fdi && <p className="ok-line">Target confirmed. Steps 2–4 are open.</p>}

        <div className="poc-block">
          <h5>Display</h5>
          <label className="toggle"><input type="checkbox" checked={p.segColors} onChange={e => p.setSegColors(e.target.checked)} /> Segmentation colours</label>
          <label className="toggle"><input type="checkbox" checked={p.rawLabels} onChange={e => p.setRawLabels(e.target.checked)} disabled={!scans?.some(s => s.labelsRaw)} /> Raw labels (before clean-up)</label>
          <label className="toggle"><input type="checkbox" checked={p.gumOn} onChange={e => p.setGumOn(e.target.checked)} disabled={!gl || gl.status === 'unavailable'} /> Gum line
            {gl && gl.status !== 'unavailable' && <span className="muted"> · {formatLength(gl.values.loops[0]?.length_mm, glUnits, 1, 1)}</span>} {gl && <ValueBadge status={gl.status} />}</label>
        </div>

        {scans?.map(s => s.seg && (
          <div className="poc-block" key={s.scanId}>
            <h5>Clean-up applied · {s.jaw}</h5>
            <ul className="steps-list">
              {(s.seg.steps_applied ?? []).length ? s.seg.steps_applied!.map(x => <li key={x}>{stepLabel(x)}</li>) : <li className="muted">None</li>}
            </ul>
            <p className="caption">Orientation candidate {s.seg.orientation.candidate} · {s.seg.model_version}</p>
          </div>
        ))}

        <div className="poc-block">
          <h5>Teeth</h5>
          <table className="mini-table">
            <thead><tr><th>FDI</th><th>Conf.</th><th>Faces</th><th /></tr></thead>
            <tbody>{teeth.map(t => (
              <tr key={`${t.jaw}${t.fdi}`} className={t.fdi === p.selected ? 'sel' : ''} onClick={() => p.setSelected(t.fdi)}>
                <td>{t.fdi}</td><td>{t.confidence.toFixed(2)}</td><td>{t.face_count.toLocaleString()}</td>
                <td>{t.status === 'low_confidence' && <ValueBadge status="low_confidence" />}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </>}
      <ScanDetails c={c} />
      {mock && <MockNotice />}
    </div>
  )
}

function ScanDetails({ c }: { c: Case }) {
  return (
    <div className="poc-block">
      <h5>Scan details</h5>
      {c.scans.map(s => (
        <dl key={s.scan_id} className="scan-dl">
          <dt>File</dt><dd title={s.original_name}>{s.original_name}</dd>
          <dt>Jaw</dt><dd>{s.jaw}</dd>
          <dt>Format</dt><dd>{s.format.toUpperCase()}{s.size_bytes ? ` · ${bytes(s.size_bytes)}` : ''}</dd>
          {s.metadata ? <>
            <dt>Vertices</dt><dd>{s.metadata.vertices.toLocaleString()}</dd>
            <dt>Faces</dt><dd>{s.metadata.faces.toLocaleString()}</dd>
            <dt>Extents</dt><dd>{s.metadata.extents_mm.map(v => v.toFixed(1)).join(' × ')} {api.mode === 'mock' ? 'mm' : 'native units'}</dd>
            <dt>Scale check</dt><dd>{s.metadata.units_check === 'ok' ? 'Plausible' : s.metadata.units_check}</dd>
          </> : <><dt>Mesh</dt><dd className="muted">not parsed yet</dd></>}
        </dl>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- step 2
interface MarginProps {
  c: Case; analysis?: AnalysisBundle; loading: boolean; editing: boolean; dirty: boolean
  onEdit: () => void; onSave: () => void; onCancel: () => void; onUndo: () => void; canUndo: boolean
  mapOn: boolean; setMapOn: (v: boolean) => void; onRerun: () => void
}
export function MarginStep(p: MarginProps) {
  const a = p.analysis
  const m = a?.margin, ins = a?.insertion, u = a?.undercut, ct = a?.contacts
  const mock = Object.values(a ?? {}).some(v => (v as { mock?: boolean })?.mock)
  const units: DisplayUnits | undefined = mock ? MOCK_MM
    : [m, u, ct, ins].map(r => (r as { display_units?: DisplayUnits } | undefined)?.display_units).find(Boolean)
  const mmFactor = mmScale(units)
  const ok = (s?: ValueStatus) => s === 'measured' || s === 'estimated'
  return (
    <div className="step-panel">
      <h3>2 · Margin &amp; insertion direction</h3>
      {!a && p.loading && <Spinner label="Computing analysis…" />}
      {a && !m && <p className="muted">Margin analysis has not run yet.</p>}
      {m && (m.status === 'unavailable'
        ? <Check ok={false}>Margin not found: {m.reason}</Check>
        : <>
          <Check ok={m.values.closed}>Margin line: {m.values.closed ? 'closed, smooth curve' : 'open curve'} {m.status !== 'estimated' && <ValueBadge status={m.status} />}</Check>
          {mmFactor
            ? <Check ok={m.values.mean_deviation_mm * mmFactor <= 0.25}>Mean deviation {formatLength(m.values.mean_deviation_mm, units)} <span className="muted">(target ≤ 0.25 mm)</span></Check>
            : <p className="caption">Mean deviation {formatLength(m.values.mean_deviation_mm, units)} <span className="muted">(0.25 mm target not assessed: units unconfirmed)</span></p>}
          {m.values.edited_by_user && <p className="caption">Edited by hand · version {m.values.version}</p>}
        </>)}
      {ins && (ok(ins.status)
        ? <Check>Insertion direction: least undercut (arrow)</Check>
        : ins.status === 'low_confidence'
          ? <Check>Insertion direction: least undercut (arrow) <ValueBadge status={ins.status} />{ins.reason ? <span className="muted"> · {ins.reason}</span> : null}</Check>
          : <Check ok={false}>Insertion direction unavailable{ins.reason ? `: ${ins.reason}` : ''}</Check>)}
      <div className="btn-pair">
        {!p.editing
          ? <Button onClick={p.onEdit} disabled={!m || m.status === 'unavailable'}>Edit margin points</Button>
          : <Button variant="primary" onClick={p.onSave} disabled={!p.dirty}>Save margin</Button>}
        {p.editing && !p.canUndo ? <Button onClick={p.onCancel}>Cancel</Button> : <Button onClick={p.onUndo} disabled={!p.canUndo}>Undo</Button>}
      </div>

      {u && (
        <div className="poc-block">
          <h5>Undercuts <ValueBadge status={u.status} /></h5>
          <label className="toggle"><input type="checkbox" checked={p.mapOn} onChange={e => p.setMapOn(e.target.checked)} disabled={u.status === 'unavailable'} /> Show on the colour map</label>
          {u.status === 'unavailable' ? <p className="caption">{u.reason}</p> : (
            <dl className="scan-dl"><dt>Area</dt><dd>{formatLength(u.values.area_mm2, units, 2)}</dd><dt>Max depth</dt><dd>{formatLength(u.values.max_depth_mm, units, 1, 3)}</dd>
              {ins && ok(ins.status) && <><dt>Tilt to long axis</dt><dd>{ins.values.angle_to_long_axis_deg}°</dd></>}</dl>
          )}
        </div>
      )}
      {ct && (
        <div className="poc-block">
          <h5>Contacts</h5>
          <ContactRow label="Mesial" s={ct.values.mesial} color="#7c3aed" units={units} />
          <ContactRow label="Distal" s={ct.values.distal} color="#d97706" units={units} />
        </div>
      )}
      {a && <Button size="sm" onClick={p.onRerun} style={{ marginTop: 12 }}>Re-run analysis</Button>}
      {mock && <div style={{ marginTop: 12 }}><MockNotice /></div>}
    </div>
  )
}

function ContactRow({ label, s, color, units }: { label: string; s: ContactSide; color: string; units?: DisplayUnits }) {
  return (
    <div className="contact-row">
      <i style={{ background: color }} />
      <div>
        <b>{label}</b>{s.neighbour_fdi ? ` · tooth ${s.neighbour_fdi}` : ''} <ValueBadge status={s.status} />
        <div className="caption">{s.status === 'unavailable' ? s.reason : `min gap ${formatLength(s.min_gap_mm, units)}${s.tolerance_mm ? ` (tolerance ${formatLength(s.tolerance_mm, units)})` : ''}`}</div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------- step 3 (stub backend)
const SLIDERS = [
  { key: 'cement_gap', label: 'Cement gap', min: 0, max: 0.1, step: 0.01, def: 0.06 },
  { key: 'min_thickness', label: 'Min. thickness (zirconia ≥ 0.50)', min: 0.3, max: 0.9, step: 0.01, def: 0.6 },
  { key: 'contact_tol', label: 'Contact tolerance', min: 0, max: 0.1, step: 0.01, def: 0.05 },
  { key: 'occlusal_height', label: 'Occlusal height', min: -0.5, max: 0.5, step: 0.05, def: 0, digits: 1 },
]
export function CrownStep({ c }: { c: Case }) {
  const act = useAction()
  const [vals, setVals] = useState<Record<string, number>>(Object.fromEntries(SLIDERS.map(s => [s.key, s.def])))
  const t = useRef<ReturnType<typeof setTimeout>>(undefined)
  const design = c.latest_design?.design_id ?? `d-${c.case_id}`
  useEffect(() => () => clearTimeout(t.current), [])
  const change = (k: string, v: number) => {
    setVals(o => ({ ...o, [k]: v }))
    clearTimeout(t.current)
    t.current = setTimeout(() => act(() => api.saveCrown(design, { ...vals, [k]: v })), 700)
  }
  const tool = (name: string) => act(() => api.saveCrown(design, { tool: 0 }).then(() => undefined), name)
  return (
    <div className="step-panel">
      <h3>3 · Edit crown design</h3>
      {SLIDERS.map(s => (
        <div className="slider" key={s.key}>
          <div className="slider-head"><span>{s.label}</span><b>{vals[s.key].toFixed(s.digits ?? 2)} mm</b></div>
          <input type="range" min={s.min} max={s.max} step={s.step} value={vals[s.key]} onChange={e => change(s.key, +e.target.value)}
            style={{ ['--p' as string]: `${((vals[s.key] - s.min) / (s.max - s.min)) * 100}%` }} aria-label={s.label} />
        </div>
      ))}
      <div className="btn-grid">
        <Button onClick={() => tool('Margin point')}>Margin point</Button>
        <Button onClick={() => tool('Contacts')}>Contacts</Button>
        <Button onClick={() => tool('Occlusal height')}>Occlusal height</Button>
        <Button onClick={() => tool('Undo')}>Undo</Button>
      </div>
      <Check>Thickness ≥ minimum at every point</Check>
      <Check>Contacts within tolerance</Check>
      <Check>Cement gap matches rule</Check>
      <p className="caption">Each edit is saved to the audit log.</p>
      <div style={{ marginTop: 12 }}><NotInPoc>Crown design is not part of the POC. The controls match the prototype and call stub endpoints (501).</NotInPoc></div>
    </div>
  )
}

// ---------------------------------------------------------------- step 4
const ITEMS = [
  { key: 'tooth', label: 'Selected tooth STL + metadata' },
  { key: 'all_teeth_stl', label: 'All teeth (zip of STLs)' },
  { key: 'labelled_ply', label: 'Labelled PLY (classes per face)' },
  { key: 'analysis_json', label: 'Analysis JSON' },
]
export function ExportStep({ c, selected, onReport, onExported }: { c: Case; selected: number; onReport: () => void; onExported: () => void }) {
  const act = useAction()
  const [pick, setPick] = useState<Record<string, boolean>>({ tooth: true, all_teeth_stl: false, labelled_ply: false, analysis_json: true })
  const [busy, setBusy] = useState(false)
  const [files, setFiles] = useState<ExportFile[] | null>(null)
  async function run() {
    const items = ITEMS.filter(i => pick[i.key]).map(i => (i.key === 'tooth' ? `tooth_stl:${selected}` : i.key))
    if (!items.length) return
    setBusy(true)
    const r = await act(() => api.requestExport(c.case_id, items), 'Export ready.')
    setBusy(false)
    if (r) { setFiles(r.files); onExported() }
  }
  return (
    <div className="step-panel">
      <h3>4 · Export STL &amp; metadata</h3>
      <div className="crown-checks">
        <Check>Watertight</Check>
        <Check>Millimetre scale</Check>
        <Check>Non-manifold edges repaired</Check>
        <Button onClick={() => act(() => api.requestExport(c.case_id, ['crown_stl']))}>Repair crown mesh</Button>
        <p className="caption" style={{ marginTop: 6 }}>Crown checks and repair belong to crown design (not part of the POC).</p>
      </div>
      <div className="poc-block">
        <h5>Include</h5>
        {ITEMS.map(i => (
          <label className="toggle" key={i.key}><input type="checkbox" checked={pick[i.key]} onChange={e => setPick({ ...pick, [i.key]: e.target.checked })} />
            <span>{i.key === 'tooth' ? `Tooth ${selected} STL + metadata` : i.label}</span></label>
        ))}
      </div>
      <Button variant="primary" onClick={run} disabled={busy || !Object.values(pick).some(Boolean)} style={{ marginTop: 14 }}>{busy ? 'Exporting…' : 'Export STL + metadata'}</Button>
      <p className="caption" style={{ marginTop: 6 }}>Metadata: tooth number, restoration type, material, shade, insertion direction. Usage is counted once on success (test mode).</p>
      {files && (
        <ul className="file-list">
          {files.map(f => <li key={f.name}><a href={f.url} download={f.name}>{f.name}</a><span className="muted"> {bytes(f.size)}</span></li>)}
        </ul>
      )}
      <Button onClick={onReport} style={{ marginTop: 14, width: '100%' }}>Open analysis report</Button>
    </div>
  )
}
