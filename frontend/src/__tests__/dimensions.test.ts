import { describe, expect, it } from 'vitest'
import { dimensionOverlay, dimensionRegion, formatDimension, formatLength, mmScale, overlayVisibility } from '../workspace/dimensions'
import type { DimensionIdentity, DimensionMetric, DimensionsResult } from '../types/dimensions'

const identity: DimensionIdentity = { case_id: 'case', scan_id: 'scan', segmentation_run_id: 'seg', target_fdi: 36, label_variant: 'clean' }
const inputs = { ...identity, algorithm_version: '1', units: { status: 'unconfirmed' as const } }
const width: DimensionMetric = {
  ...inputs, metric: 'mesiodistal_width', value: 8, unit: 'native_unit',
  quality_status: 'estimated', warning_reason: null, warning_codes: [],
  axis: null, endpoints: { start: [0, 0, 0], end: [8, 0, 0] },
}
const result: DimensionsResult = {
  inputs, status: 'estimated', reason: null, processing_time_ms: 5,
  values: {
    ...inputs, jaw: 'lower', coordinate_space: 'original_scan_native', axis_reference: null, components: [],
    component_comparison: { relative_difference_threshold: 0.05, relative_differences: {}, significant_metrics: [] },
    regions: {
      full_region: { mesiodistal_width: width },
      largest_component: { mesiodistal_width: { ...width, value: 6, endpoints: { start: [1, 0, 0], end: [7, 0, 0] } } },
    },
  },
}

describe('anatomical dimensions display', () => {
  it('rejects previous case, scan, FDI, segmentation and label variant', () => {
    for (const change of [
      { case_id: 'other' }, { scan_id: 'other' }, { target_fdi: 35 },
      { segmentation_run_id: 'new' }, { label_variant: 'raw' as const },
    ]) expect(dimensionRegion(result, { ...identity, ...change }, 'full_region')).toBeNull()
    expect(dimensionRegion(result, identity, 'full_region')?.mesiodistal_width.value).toBe(8)
  })

  it('uses the chosen scope and skips unavailable or hidden spans', () => {
    const region = dimensionRegion(result, identity, 'largest_component')!
    const missingHeight = { ...width, metric: 'visible_crown_height', quality_status: 'unavailable' as const, value: null }
    const visible = dimensionOverlay({ ...region, visible_crown_height: missingHeight }, overlayVisibility(true))
    expect(visible.lines).toMatchObject([{ name: 'mesiodistal_width', start: [1, 0, 0], end: [7, 0, 0] }])
    expect(dimensionOverlay(region, overlayVisibility(false)).lines).toHaveLength(0)
  })

  it('shows squared native or physical units and distinguishes missing values from zero', () => {
    expect(formatDimension(null, 'mm')).toBe('Unavailable')
    expect(formatDimension(0, 'native_unit')).toBe('0.00 native units')
    expect(formatDimension(8, 'native_unit^2')).toBe('8.00 native units²')
    expect(formatDimension(8, 'mm^2')).toBe('8.00 mm²')
  })
})

describe('legacy geometric lengths use recorded unit evidence', () => {
  it('keeps native units when evidence is unconfirmed or missing', () => {
    expect(formatLength(11.2, { status: 'unconfirmed', millimetres_per_native_unit: null })).toBe('11.20 native units')
    expect(formatLength(0.4, undefined, 2)).toBe('0.40 native units²')
    expect(mmScale({ status: 'unconfirmed', millimetres_per_native_unit: 2 })).toBeNull()
  })
  it('converts declared and verified evidence by its scale (areas by the square)', () => {
    expect(formatLength(11.2, { status: 'declared', millimetres_per_native_unit: 0.5 })).toBe('5.60 mm')
    expect(formatLength(0.4, { status: 'verified', millimetres_per_native_unit: 2 }, 2)).toBe('1.60 mm²')
    expect(formatLength(null, { status: 'verified', millimetres_per_native_unit: 2 })).toBe('—')
  })
})
