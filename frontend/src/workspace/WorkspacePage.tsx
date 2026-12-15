import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { Alert, Button, ProgressBar, Spinner, useAction, useLoad, useToast } from '../components/ui'
import { ViewerCanvas, segmentationJob, useCaseScans } from '../viewer/ViewerCanvas'
import type { ViewerEngine } from '../viewer/ViewerEngine'
import { jawOfFdi } from '../lib/fdi'
import type { AnalysisBundle, Case, Vec3 } from '../types/api'
import type { DimensionIdentity, DimensionScope, UnitEvidence } from '../types/dimensions'
import { CrownStep, ExportStep, MarginStep, SegmentStep } from './StepPanels'
import { RightPanel, StatusTracker } from './RightPanel'
import { DimensionsPanel } from './DimensionsPanel'
import { dimensionOverlay, dimensionRegion, formatDimension, matchesDimensions, overlayVisibility } from './dimensions'
import { useDimensions } from './useDimensions'
import './workspace.css'

export type Step = 'segment' | 'margin' | 'crown' | 'export'
const STEPS: { key: Step; label: string }[] = [
  { key: 'segment', label: '1 · Segment' }, { key: 'margin', label: '2 · Margin' }, { key: 'crown', label: '3 · Crown' }, { key: 'export', label: '4 · Export' },
]
export type MapMode = 'none' | 'confidence' | 'undercut'

const STAGE: Record<string, string> = {
  waiting_for_gpu: 'Queued: waiting for a GPU worker', loading_model: 'Loading the model', segmenting: 'Segmenting teeth', saving: 'Saving results', done: 'Done',
}

/** S3–S6: the 4-step crown workspace (ViewerPage + CaseDetailPage + ExportPanel). */
export function WorkspacePage() {
  const { id = '' } = useParams()
  return <CaseWorkspace key={id} id={id} />
}

const EMPTY_MEASUREMENT = { on: false, distance: null as number | null, scanId: null as string | null }

function CaseWorkspace({ id }: { id: string }) {
  const [sp, setSp] = useSearchParams()
  const step = (sp.get('step') as Step) || 'segment'
  const nav = useNavigate()
  const act = useAction()
  const toast = useToast()
  const kase = useLoad(() => api.getCase(id), [id], d => {
    if (!d) return null
    if (['queued', 'processing'].includes(d.status)) return 2000
    return api.mode === 'real' ? 3500 : null
  })
  const c = kase.data
  const targetId = c?.scans.find(s => s.jaw === jawOfFdi(c.target_fdi))?.scan_id
  const segJob = c && targetId ? segmentationJob(c, targetId) : undefined
  const segDone = segJob?.status === 'succeeded'
  const analysis = useLoad<AnalysisBundle | undefined>(() => (segDone ? api.getAnalysis(id) : Promise.resolve(undefined)),
    [id, segDone, c?.target_fdi, c?.jobs.margin?.status, c?.jobs.report?.job_id, c?.jobs.report?.status])
  const { scans, error: scanError } = useCaseScans(c)
  const engine = useRef<ViewerEngine | null>(null)
  const [engineReady, setEngineReady] = useState(false)

  const [selected, setSelected] = useState<number | null>(null)
  const [mapOn, setMapOn] = useState(false)
  const [segColors, setSegColors] = useState(false)
  const [rawLabels, setRawLabels] = useState(false)
  const [gumOn, setGumOn] = useState(false)
  const [visible, setVisible] = useState({ upper: true, lower: true })
  const [measure, setMeasure] = useState(EMPTY_MEASUREMENT)
  const [editMargin, setEditMargin] = useState(false)
  const [marginDraft, setMarginDraft] = useState<Vec3[] | null>(null)
  const [marginHistory, setMarginHistory] = useState<Vec3[][]>([])
  const [scope, setScope] = useState<DimensionScope>('full_region')
  const [dimensionVisibility, setDimensionVisibility] = useState({ ...overlayVisibility(true), axes: false })
  const [isolated, setIsolated] = useState(false)
  const [dimensionBusy, setDimensionBusy] = useState(false)
  const [dimensionRevision, setDimensionRevision] = useState(0)
  const mutation = useRef(false)

  useEffect(() => { if (c && selected === null) setSelected(c.target_fdi) }, [c, selected])
  const confirmed = !!c && (c.target_confirmed ?? Object.values(analysis.data?.jobs ?? {}).some(Boolean))
  const stepEnabled = (s: Step) => s === 'segment' || (segDone && confirmed)
  const go = (s: Step) => {
    setEditMargin(false); setMeasure(EMPTY_MEASUREMENT)
    if (step === 'margin' && s !== 'margin') { setVisible({ upper: true, lower: true }); engine.current?.view('front') }
    setSp({ step: s }, { replace: true })
  }
  useEffect(() => { if (c && !stepEnabled(step) && !kase.loading) go('segment') }, [c, step, confirmed]) // eslint-disable-line

  const mapMode: MapMode = !mapOn ? 'none' : step === 'segment' ? 'confidence' : 'undercut'
  const a = analysis.data
  const targetScan = scans?.find(s => s.scanId === targetId)
  const variant = rawLabels && targetScan?.labelsRaw ? 'raw' : 'clean'
  const canCalculate = api.mode === 'real' && !!targetScan?.seg && targetScan.seg.job_id === segJob?.job_id
    && segDone && confirmed && selected !== null && selected === c?.target_fdi
  const identity: DimensionIdentity | null = canCalculate && !dimensionBusy && c && targetScan?.seg ? {
    case_id: c.case_id, scan_id: targetScan.scanId, target_fdi: c.target_fdi,
    segmentation_run_id: targetScan.seg.job_id, label_variant: variant,
  } : null
  const dimensions = useDimensions(identity, dimensionRevision, c?.jobs.dimensions?.job_id)
  const dimensionResult = dimensions.entry?.result
  const currentResult = identity && dimensionResult && dimensions.entry?.job.scan_id === identity.scan_id
    && matchesDimensions(dimensionResult.inputs, identity, false) ? dimensionResult : null
  const correctVariant = currentResult && identity && matchesDimensions(currentResult.inputs, identity)
  const result = correctVariant ? currentResult : null
  const region = identity ? dimensionRegion(result, identity, scope) : null
  const overlay = useMemo(() => region ? dimensionOverlay(region, dimensionVisibility) : undefined, [region, dimensionVisibility])
  const canIsolate = !!region && (region.connected_component_count?.value ?? 0) !== 0
  const dimensionStatus = dimensions.entry?.job.status
  let dimensionMessage = 'Calculate anatomical dimensions for the selected tooth.'
  if (dimensionBusy) dimensionMessage = 'Requesting analysis…'
  else if (!canCalculate) dimensionMessage = selected === c?.target_fdi && confirmed
    ? 'Waiting for the selected scan’s segmentation.' : 'Confirm the selected tooth to view its dimensions.'
  else if (dimensions.loading) dimensionMessage = 'Checking analysis…'
  else if (dimensionStatus === 'queued') dimensionMessage = 'Dimensions queued.'
  else if (dimensionStatus === 'running') dimensionMessage = 'Measuring the selected tooth…'
  else if (dimensionStatus === 'cancelled') dimensionMessage = dimensions.entry?.job.error === 'Stopped by the user'
    ? 'This analysis was stopped.' : 'This analysis was superseded.'
  else if (currentResult && !correctVariant) dimensionMessage = `The saved result uses ${currentResult.inputs.label_variant} labels. Calculate dimensions for ${variant} labels.`
  else if (dimensionStatus === 'failed') dimensionMessage = 'Dimensions analysis failed.'
  else if (result?.status === 'unavailable') dimensionMessage = 'Dimensions unavailable for this tooth.'
  else if (region) dimensionMessage = `FDI ${selected} · Analysis complete`
  else if (dimensions.entry && dimensionStatus === 'succeeded') dimensionMessage = 'The saved result does not match the displayed scan or selection.'

  // ---------- push state into the engine ----------
  const onReady = useCallback((e: ViewerEngine) => {
    engine.current = e
    e.onPick = p => { if (p.fdi) setSelected(p.fdi); else toast('That point is on the gum. Click a tooth to select it.') }
    e.onMeasure = (distance, _, scanId) => setMeasure(m => ({ ...m, distance, scanId }))
    e.onMeasureRejected = () => toast('Pick both ruler points on the same scan.')
    e.onMarginChange = pts => { setMarginDraft(cur => { setMarginHistory(h => [...h, cur ?? []]); return pts }) }
    setEngineReady(true)
  }, [toast])

  useLayoutEffect(() => {
    if (!engineReady) return
    engine.current!.setScans((scans ?? []).map(s => ({ id: s.scanId, jaw: s.jaw, geometry: s.geometry, labels: s.labels, excluded: s.excluded })))
  }, [engineReady, scans])
  useLayoutEffect(() => { scans?.forEach(s => engine.current?.setLabels(s.scanId, rawLabels && s.labelsRaw ? s.labelsRaw : s.labels)) }, [rawLabels, scans, engineReady])
  useLayoutEffect(() => { engine.current?.setTarget(selected) }, [selected, scans, engineReady])
  useLayoutEffect(() => {
    engine.current?.setIsolation(isolated && canIsolate && targetId && selected !== null ? { scanId: targetId, fdi: selected } : null)
  }, [isolated, canIsolate, targetId, selected, scans, engineReady])
  useLayoutEffect(() => {
    engine.current?.setDimensionOverlay(overlay && targetId ? targetId : null, overlay)
  }, [overlay, targetId, scans, engineReady])
  useEffect(() => { engine.current?.setColorMode(segColors ? 'segmentation' : 'prototype') }, [segColors, engineReady])
  useEffect(() => { engine.current?.setVisible('upper', visible.upper); engine.current?.setVisible('lower', visible.lower) }, [visible, scans, engineReady])
  useEffect(() => { engine.current?.setInteraction(editMargin ? 'edit-margin' : measure.on ? 'measure' : 'select') }, [editMargin, measure.on, engineReady])

  // colour map field
  useEffect(() => {
    const e = engine.current
    if (!e || !scans) return
    let alive = true
    if (mapMode === 'confidence') {
      const s = scans.find(x => x.jaw === (selected ? jawOfFdi(selected) : 'lower')) ?? scans[0]
      if (s?.confidence) {
        // confidence 0..1 mapped so 1 = blue (sure), 0 = red: values -0.1..0.1 in legend units
        const v = new Float32Array(s.confidence.length)
        s.confidence.forEach((x, i) => (v[i] = s.labels && s.labels[i] === 0 ? NaN : 0.1 - 0.2 * x))
        e.setScalarField({ scanId: s.scanId, values: v, min: -0.1, max: 0.1 })
      } else e.setScalarField(null)
    } else if (mapMode === 'undercut' && a?.undercut?.values.depth_field_url) {
      const scanId = a.undercut.values.scan_id ?? scans.find(x => x.jaw === jawOfFdi(c!.target_fdi))?.scanId
      fetch(a.undercut.values.depth_field_url, { credentials: 'include' }).then(r => r.arrayBuffer()).then(b => {
        if (alive && scanId) e.setScalarField({ scanId, values: new Float32Array(b), min: -0.1, max: 0.1 })
      }).catch(() => e.setScalarField(null))
    } else e.setScalarField(null)
    return () => { alive = false }
  }, [mapMode, scans, a, selected, c, engineReady])

  // close-up of the target tooth when the margin step opens (whole arch again via Views)
  useEffect(() => {
    if (step === 'margin' && scans && c) {
      // hide the opposing jaw so the prepared tooth is visible (Model list can bring it back)
      const jaw = jawOfFdi(c.target_fdi)
      setVisible({ upper: jaw === 'upper', lower: jaw === 'lower' })
      engine.current?.focusTooth(c.target_fdi)
    }
  }, [step, scans, c?.target_fdi, engineReady]) // eslint-disable-line

  // overlays per step
  const marginPts = marginDraft ?? a?.margin?.values.control_points ?? null
  useEffect(() => {
    const e = engine.current
    if (!e) return
    const showMargin = (step === 'margin' || step === 'crown') && a?.margin?.status !== 'unavailable'
    e.setMargin(showMargin ? marginPts : null, targetScan?.scanId ?? '')
    const ins = a?.insertion
    e.setArrow(step === 'margin' && ins && ins.status !== 'unavailable' ? ins.values.origin ?? null : null, ins?.values.direction)
    const gl = a?.gumline?.values.loops?.[0]?.points
    e.setGumLine(gumOn && gl ? gl : null)
    const ct = a?.contacts?.values
    e.setMarker(step === 'margin' && ct?.mesial.location ? ct.mesial.location : null, 'mesial', '#7c3aed')
    e.setMarker(step === 'margin' && ct?.distal.location ? ct.distal.location : null, 'distal', '#d97706')
  }, [step, a, marginPts, gumOn, targetScan, engineReady, scans])

  // ---------- actions ----------
  async function confirmTarget() {
    if (!c || selected === null || mutation.current) return
    const chosen = selected
    const chosenScan = scans?.find(s => s.jaw === jawOfFdi(chosen))
    await dimensionAction(async () => {
      const r = await act(() => api.confirmTarget(c.case_id, chosen, { labels: rawLabels && chosenScan?.labelsRaw ? 'raw' : 'clean' }),
        chosen === c.target_fdi ? `Target tooth ${chosen} confirmed.` : `Target changed to ${chosen}. The override is logged.`)
      if (r) { kase.setData(r); setMarginDraft(null); setMarginHistory([]); analysis.reload() }
    })
  }
  async function dimensionAction(run: () => Promise<void>) {
    if (mutation.current) return
    mutation.current = true
    setDimensionBusy(true)
    try { await run() }
    finally {
      mutation.current = false
      setDimensionRevision(v => v + 1)
      setDimensionBusy(false)
      kase.reload()
    }
  }
  function calculate(units?: UnitEvidence) {
    if (!canCalculate) return
    void dimensionAction(async () => {
      await act(() => api.runAnalysis(id, ['dimensions'], { labels: variant, unit_evidence: units }))
    })
  }
  async function saveMargin() {
    if (!c || !marginDraft) { setEditMargin(false); return }
    const r = await act(() => api.saveMargin(c.latest_design?.design_id ?? `d-${c.case_id}`, marginDraft), 'Margin saved as a new version. The edit is logged.')
    if (r) { setEditMargin(false); setMarginDraft(null); setMarginHistory([]); kase.reload(); analysis.reload() }
  }
  function undoMargin() {
    if (!marginHistory.length) { setMarginDraft(null); return }
    const prev = marginHistory[marginHistory.length - 1]
    setMarginHistory(h => h.slice(0, -1))
    setMarginDraft(prev.length ? prev : null)
  }

  if (kase.error) return <div className="page"><Alert kind="red">{kase.error.message}</Alert><p><Button onClick={() => nav('/dashboard')}>Back to dashboard</Button></p></div>
  if (!c) return <div className="workspace"><div className="ws-left" /><div className="ws-center"><div className="viewer-msg"><Spinner /></div></div><div className="ws-right" /></div>

  const progress = segJob?.progress
  const running = segJob?.status === 'queued' || segJob?.status === 'running'
  const segFailed = segJob?.status === 'failed' || segJob?.status === 'cancelled'
  const stopCase = async () => {
    if (!window.confirm(`Stop case #${c.case_number}? Running segmentation or analysis is stopped; you can retry it later.`)) return
    await act(() => api.stopCase(c.case_id), 'Case stopped. Use Retry to run it again.')
    kase.reload()
  }
  const retry = async () => {
    if (!c.retry_job_id) return
    await act(() => api.retryJob(c.retry_job_id!), 'Queued again.')
    kase.reload()
  }
  const scale = measure.scanId && measure.scanId === currentResult?.inputs.scan_id
    ? currentResult.inputs.units.millimetres_per_native_unit : null
  const manualDistance = measure.distance === null ? '—'
    : formatDimension(measure.distance * (scale ?? 1), scale || api.mode === 'mock' ? 'mm' : 'native_unit')

  return (
    <div className="workspace">
      <aside className="ws-left">
        {step === 'segment' && <SegmentStep c={c} scans={scans} selected={selected} setSelected={setSelected} confirmed={confirmed} onConfirm={confirmTarget}
          running={running} confirming={dimensionBusy} rawLabels={rawLabels} setRawLabels={setRawLabels} segColors={segColors} setSegColors={setSegColors}
          gumOn={gumOn} setGumOn={setGumOn} analysis={a} />}
        {step === 'margin' && <MarginStep c={c} analysis={a} loading={analysis.loading} editing={editMargin} dirty={!!marginDraft}
          onEdit={() => { setMeasure(EMPTY_MEASUREMENT); setEditMargin(true) }} onSave={saveMargin} onCancel={() => { setEditMargin(false); setMarginDraft(null); setMarginHistory([]) }}
          onUndo={undoMargin} canUndo={!!marginDraft} mapOn={mapOn} setMapOn={setMapOn}
          onRerun={() => dimensionAction(async () => { await act(() => api.runAnalysis(c.case_id, undefined, { labels: variant }), 'Analysis queued again.'); analysis.reload() })} />}
        {step === 'crown' && <CrownStep c={c} />}
        {step === 'export' && <ExportStep c={c} selected={selected ?? c.target_fdi} onReport={() => nav(`/cases/${c.case_id}/report`)} onExported={kase.reload} />}
      </aside>

      <section className="ws-center">
        <ViewerCanvas onReady={onReady} />
        <div className="ws-top">
          <div className={`measure-bar ${measure.on ? 'on' : ''}`}>
            <button className="measure-toggle" aria-pressed={measure.on} onClick={() => { setEditMargin(false); setMeasure(m => ({ ...EMPTY_MEASUREMENT, on: !m.on })) }}>Measure</button>
            <span className="measure-val">Manual distance: {manualDistance}</span>
            <button className="btn-link btn" onClick={() => setMeasure(EMPTY_MEASUREMENT)}>Done</button>
          </div>
          <StatusTracker status={c.status} />
          {c.can_stop && !running && <Button size="sm" onClick={stopCase} title="Stop the running analysis">Stop</Button>}
        </div>
        {(running || !scans || scanError || segFailed) && (
          <div className="viewer-msg">
            {scanError ? <Alert kind="red">{scanError}</Alert>
              : segFailed ? (
                <div className="run-card">
                  <Alert kind="red">Segmentation {segJob.status === 'cancelled' ? 'stopped' : 'failed'}: {segJob.error ?? c.status_reason ?? 'unknown error'}</Alert>
                  {c.retry_job_id && <Button onClick={retry}>Retry</Button>}
                </div>
              )
              : running ? (
                <div className="run-card">
                  <b>{STAGE[progress?.stage ?? (c.status === 'queued' ? 'waiting_for_gpu' : 'segmenting')] ?? progress?.stage}</b>
                  <ProgressBar value={progress?.fraction ?? (c.status === 'queued' ? 0 : 0.1)} />
                  <span className="caption">The case opens for review when segmentation is done.</span>
                  {c.can_stop && <Button onClick={stopCase}>Stop</Button>}
                </div>
              ) : <Spinner label="Loading scans…" />}
          </div>
        )}
        {measure.on && <div className="hint-chip">Click two points on the surface to measure.</div>}
        {editMargin && <div className="hint-chip">Drag the margin points along the tooth, then Save.</div>}
        <div className="selected-chip">Selected tooth: FDI <b>{selected ?? '—'}</b></div>
        <div className="step-bar">
          {STEPS.map(s => (
            <button key={s.key} className={`step-btn ${s.key === step ? 'active' : ''}`} disabled={!stepEnabled(s.key)}
              title={stepEnabled(s.key) ? undefined : segDone ? 'Confirm the target tooth first' : 'Available when segmentation is done'} onClick={() => go(s.key)}>{s.label}</button>
          ))}
        </div>
      </section>

      <RightPanel c={c} mapOn={mapOn} setMapOn={setMapOn} mapMode={mapMode} onView={v => engine.current?.view(v)}
        visible={visible} setVisible={setVisible} jaws={(scans ?? []).map(s => s.jaw)}
        dimensions={api.mode === 'real' && <DimensionsPanel scope={scope} setScope={setScope} message={dimensionMessage}
          error={dimensions.error ?? (result?.values ? null : result?.reason) ?? (dimensionStatus === 'failed' ? dimensions.entry?.job.error : null)}
          result={result} region={region} visibility={dimensionVisibility} setVisibility={setDimensionVisibility}
          isolated={isolated && canIsolate} setIsolated={v => { setIsolated(v); if (v && selected !== null) engine.current?.focusTooth(selected) }}
          canIsolate={canIsolate} canCalculate={canCalculate} busy={dimensionBusy} variant={variant}
          calculate={calculate} jobId={dimensions.entry?.job.job_id} units={currentResult?.inputs.units} />} />
    </div>
  )
}

export type { Case }
