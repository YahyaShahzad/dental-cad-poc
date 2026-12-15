import type { Vec3 } from '../types/api'
import type { AxisName, DimensionIdentity, DimensionMetric, DimensionsResult, DimensionScope } from '../types/dimensions'

export const SCOPES: Record<DimensionScope, string> = {
  full_region: 'Full tooth region',
  largest_component: 'Largest connected component',
}

export const LINE_METRICS = [
  { key: 'mesiodistal_width', axis: 'mesiodistal', short: 'MD', label: 'Mesiodistal width', color: '#1859ca' },
  { key: 'buccolingual_width', axis: 'buccolingual', short: 'BL', label: 'Buccolingual width', color: '#15803d' },
  { key: 'visible_crown_height', axis: 'occlusogingival', short: 'OG', label: 'Visible crown height', color: '#b94a09' },
] as const

export type LineMetricKey = typeof LINE_METRICS[number]['key']
export type OverlayVisibility = Record<LineMetricKey | 'axes', boolean>
export const overlayVisibility = (visible: boolean): OverlayVisibility => ({
  mesiodistal_width: visible, buccolingual_width: visible, visible_crown_height: visible, axes: visible,
})

export const metricLabels: Record<string, string> = {
  ...Object.fromEntries(LINE_METRICS.map(x => [x.key, x.label])),
  tooth_surface_area: 'Tooth surface area', surface_centroid: 'Surface centroid',
  connected_component_count: 'Connected components',
  mesiodistal_axis: 'Mesiodistal axis', buccolingual_axis: 'Buccolingual axis', occlusogingival_axis: 'Occlusogingival axis',
}

export function matchesDimensions(actual: DimensionIdentity, expected: DimensionIdentity, checkVariant = true): boolean {
  return actual.case_id === expected.case_id && actual.scan_id === expected.scan_id
    && actual.segmentation_run_id === expected.segmentation_run_id && actual.target_fdi === expected.target_fdi
    && (!checkVariant || actual.label_variant === expected.label_variant)
}

export function dimensionRegion(result: DimensionsResult | null, expected: DimensionIdentity, scope: DimensionScope) {
  if (!result?.values || !matchesDimensions(result.inputs, expected)
    || !matchesDimensions(result.values, expected) || result.values.coordinate_space !== 'original_scan_native'
    || result.inputs.algorithm_version !== result.values.algorithm_version) return null
  const region = result.values.regions[scope]
  return region && Object.entries(region).every(([name, metric]) => metric.metric === name
    && matchesDimensions({ ...metric, case_id: expected.case_id }, expected)
    && metric.algorithm_version === result.inputs.algorithm_version) ? region : null
}

export interface DisplayUnits { status: 'unconfirmed' | 'declared' | 'verified'; millimetres_per_native_unit: number | null }
export const MOCK_MM: DisplayUnits = { status: 'declared', millimetres_per_native_unit: 1 }

/** Millimetre scale from recorded unit evidence, or null when lengths must stay in native scan units. */
export function mmScale(units?: DisplayUnits | null) {
  return units && units.status !== 'unconfirmed' && units.millimetres_per_native_unit ? units.millimetres_per_native_unit : null
}

/** A legacy *_mm coordinate value (native scan coordinates) labelled from recorded unit evidence. */
export function formatLength(value: number | null | undefined, units?: DisplayUnits | null, power: 1 | 2 = 1, digits = 2) {
  if (value === null || value === undefined || !Number.isFinite(value)) return '—'
  const scale = mmScale(units)
  const shown = scale ? value * scale ** power : value
  return `${shown.toFixed(digits)} ${scale ? 'mm' : 'native units'}${power === 2 ? '²' : ''}`
}

export function formatUnit(unit?: string | null) {
  if (unit === 'native_unit') return 'native units'
  if (unit === 'native_unit^2' || unit === 'native_unit²') return 'native units²'
  if (unit === 'mm^2') return 'mm²'
  return unit === 'unit_vector' || unit === 'count' ? '' : unit ?? ''
}

export function formatDimension(value: DimensionMetric['value'] | string, unit?: string | null) {
  if (value === null) return 'Unavailable'
  const suffix = formatUnit(unit)
  const digits = unit === 'unit_vector' ? 3 : 2
  const text = Array.isArray(value) ? `(${value.map(v => v.toFixed(digits)).join(', ')})`
    : typeof value === 'number' && unit !== 'count' ? value.toFixed(digits) : String(value)
  return [text, suffix].filter(Boolean).join(' ')
}

const isPoint = (p: Vec3 | null | undefined): p is Vec3 => !!p && p.length === 3 && p.every(Number.isFinite)

export interface DimensionOverlaySpec {
  lines: { name: LineMetricKey; start: Vec3; end: Vec3; color: string; label: string }[]
  axes: { name: AxisName; origin: Vec3; direction: Vec3; unsigned: boolean; color: string; label: string }[]
}

export function dimensionOverlay(region: Record<string, DimensionMetric>, visible: OverlayVisibility): DimensionOverlaySpec {
  const lines: DimensionOverlaySpec['lines'] = []
  const axes: DimensionOverlaySpec['axes'] = []
  const center = region.surface_centroid?.native_point
  for (const spec of LINE_METRICS) {
    const metric = region[spec.key]
    if (visible[spec.key] && metric?.quality_status !== 'unavailable' && typeof metric?.value === 'number'
      && Number.isFinite(metric.value) && isPoint(metric.endpoints?.start) && isPoint(metric.endpoints?.end)) {
      lines.push({ name: spec.key, ...metric.endpoints, color: spec.color,
        label: `${spec.short} ${formatDimension(metric.value, metric.unit)}` })
    }
    const axisMetric = region[`${spec.axis}_axis`]
    const axis = axisMetric?.axis
    if (visible.axes && isPoint(center) && axisMetric?.quality_status !== 'unavailable'
      && axis?.name === spec.axis && isPoint(axis.direction) && Math.hypot(...axis.direction) > 0) {
      axes.push({ name: spec.axis, origin: center, direction: axis.direction,
        unsigned: axis.orientation === 'unsigned', color: spec.color, label: spec.short })
    }
  }
  return { lines, axes }
}
