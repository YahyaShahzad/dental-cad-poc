import { useState, type FormEvent } from 'react'
import { Alert, Button, Field, ValueBadge } from '../components/ui'
import type { DimensionMetric, DimensionsResult, DimensionScope, LabelVariant, UnitEvidence, UnitStatus } from '../types/dimensions'
import { formatDimension, LINE_METRICS, metricLabels, overlayVisibility, SCOPES, type OverlayVisibility } from './dimensions'

interface Props {
  message: string
  error?: string | null
  result: DimensionsResult | null
  region: Record<string, DimensionMetric> | null
  scope: DimensionScope
  setScope: (scope: DimensionScope) => void
  visibility: OverlayVisibility
  setVisibility: (visibility: OverlayVisibility) => void
  isolated: boolean
  setIsolated: (isolated: boolean) => void
  canIsolate: boolean
  canCalculate: boolean
  busy: boolean
  variant: LabelVariant
  jobId?: string
  units?: UnitEvidence
  calculate: (units?: UnitEvidence) => void
}

const warningLabels: Record<string, string> = {
  disconnected_fragments: 'Disconnected fragments', incomplete_geometry: 'Open scan edges',
  irregular_boundary: 'Irregular boundary', ragged_boundary: 'Ragged boundary',
  units_unconfirmed: 'Unconfirmed scale', cervical_reference_unavailable: 'Cervical reference unavailable',
}

function Metric({ metric }: { metric: DimensionMetric }) {
  const warnings = metric.warning_codes.includes('cervical_reference_unavailable')
    ? ['cervical_reference_unavailable'] : metric.warning_codes.slice(0, 2)
  return <div className="dimension-metric">
    <div className="dimension-value"><b>{metricLabels[metric.metric] ?? metric.metric}</b>
      <span>{formatDimension(metric.value, metric.unit)}</span></div>
    <ValueBadge status={metric.quality_status} />
    {metric.axis?.orientation && metric.metric.endsWith('_axis') && (
      <span className="caption dimension-orientation"> {metric.axis.orientation.replaceAll('_', ' ')}</span>
    )}
    {metric.warning_reason && <details className="caption dimension-warning">
      <summary>{warnings.map(code => warningLabels[code] ?? code.replaceAll('_', ' ')).join(' · ') || 'Warning details'}</summary>
      <p>{metric.warning_reason}</p>
    </details>}
  </div>
}

export function DimensionsPanel(p: Props) {
  const comparison = p.region ? p.result?.values?.component_comparison : null
  const components = p.region ? p.result?.values?.components ?? [] : []
  const count = p.region?.connected_component_count
  return <section className="rp-section dimensions-panel" aria-label="Anatomical dimensions">
    <h4>Anatomical dimensions</h4>
    <p className="caption" role="status">{p.message}</p>
    {p.error && <Alert kind="red">{p.error}</Alert>}
    {p.canCalculate && <div className="dimension-actions">
      <Button onClick={() => p.calculate()} disabled={p.busy}>{p.busy ? 'Requesting…' : 'Calculate dimensions'}</Button>
      <UnitForm key={p.jobId ?? 'initial'} units={p.units} busy={p.busy} apply={p.calculate} />
    </div>}
    {p.region && <>
      <Field label="Measurement scope">
        <select value={p.scope} title={SCOPES[p.scope]} onChange={e => p.setScope(e.target.value as DimensionScope)}>
          <option value="full_region">{SCOPES.full_region}</option>
          <option value="largest_component">Largest component</option>
        </select>
      </Field>
      <p className="caption dimension-provenance">
        {p.units?.status === 'verified' ? 'Verified millimetres' : p.units?.status === 'declared' ? 'Declared millimetres' : 'Unconfirmed native units'}
        {' · '}{p.variant === 'raw' ? 'Raw labels' : 'Clean labels'}
        {p.units?.source && <span className="dimension-source">{p.units.source}</span>}
      </p>
      {!!comparison?.significant_metrics.length && <Alert>
        <b>Scope differences</b>
        {comparison.significant_metrics.map(key => (
          <div key={key}>{metricLabels[key] ?? key} · {Math.round(100 * comparison.relative_differences[key])}%</div>
        ))}
      </Alert>}
      {LINE_METRICS.map(m => {
        const metric = p.region?.[m.key]
        if (!metric) return null
        return <div key={m.key} className="dimension-row">
          <input type="checkbox" aria-label={`Show ${m.label.toLowerCase()} overlay`}
            style={{ accentColor: m.color }} checked={p.visibility[m.key] && !!metric.endpoints}
            disabled={metric.quality_status === 'unavailable' || !metric.endpoints}
            onChange={e => p.setVisibility({ ...p.visibility, [m.key]: e.target.checked })} />
          <Metric metric={metric} />
        </div>
      })}
      {p.region.tooth_surface_area && <Metric metric={p.region.tooth_surface_area} />}
      <div className="dimension-actions dimension-overlay-controls">
        <Button onClick={() => p.setVisibility(overlayVisibility(true))}>Show all</Button>
        <Button onClick={() => p.setVisibility(overlayVisibility(false))}>Hide all</Button>
      </div>
      <label className="toggle"><input type="checkbox" checked={p.visibility.axes} onChange={e => p.setVisibility({ ...p.visibility, axes: e.target.checked })} /> Show anatomical axes</label>
      <label className="toggle"><input type="checkbox" checked={p.isolated} disabled={!p.canIsolate} onChange={e => p.setIsolated(e.target.checked)} /> Isolate selected tooth</label>
      <details className="dimension-details">
        <summary>Centroid and anatomical axes</summary>
        {['surface_centroid', ...LINE_METRICS.map(m => `${m.axis}_axis`)].map(key => {
          const metric = p.region?.[key]
          return metric && <Metric key={key} metric={metric} />
        })}
      </details>
      <details className="dimension-details">
        <summary>Connected components{typeof count?.value === 'number' ? ` · ${count.value}` : ''}</summary>
        {count && <Metric metric={count} />}
        {!!components.length && <p className="caption">
          Largest component · {(components[0].area_fraction * 100).toFixed(1)}% of full-region surface · {components[0].face_count.toLocaleString()} faces
        </p>}
      </details>
    </>}
  </section>
}

function UnitForm({ units, busy, apply }: { units?: UnitEvidence; busy: boolean; apply: (units: UnitEvidence) => void }) {
  const [status, setStatus] = useState<UnitStatus>(units?.status ?? 'unconfirmed')
  const [scale, setScale] = useState(String(units?.millimetres_per_native_unit ?? ''))
  const [source, setSource] = useState(units?.source ?? '')
  const valid = Number.isFinite(Number(scale)) && Number(scale) > 0 && !!source.trim()
  function submit(event: FormEvent) {
    event.preventDefault()
    if (status === 'unconfirmed') apply({ status })
    else if (valid) apply({ status, millimetres_per_native_unit: Number(scale), source: source.trim() })
  }
  return <details className="dimension-details">
    <summary>Unit evidence</summary>
    <form onSubmit={submit}>
      <Field label="Physical units"><select value={status} onChange={e => setStatus(e.target.value as UnitStatus)}>
        <option value="unconfirmed">Unconfirmed native units</option>
        <option value="declared">Declared scale</option>
        <option value="verified">Verified scale</option>
      </select></Field>
      {status !== 'unconfirmed' && <>
        <Field label="Millimetres per native unit"><input type="number" step="any" value={scale} required onChange={e => setScale(e.target.value)} /></Field>
        <Field label="Evidence source"><input value={source} required onChange={e => setSource(e.target.value)} /></Field>
      </>}
      <Button type="submit" disabled={busy || (status !== 'unconfirmed' && !valid)}>Apply and recalculate</Button>
    </form>
  </details>
}
