import type { Jaw, JobSummary, ValueStatus, Vec3 } from './api'

export type LabelVariant = 'clean' | 'raw'
export type DimensionScope = 'full_region' | 'largest_component'
export type AxisName = 'mesiodistal' | 'buccolingual' | 'occlusogingival'
export type UnitStatus = 'unconfirmed' | 'declared' | 'verified'

export interface UnitEvidence {
  status: UnitStatus
  millimetres_per_native_unit?: number | null
  source?: string | null
}

export interface AnalysisOptions {
  labels?: LabelVariant
  unit_evidence?: UnitEvidence
  insertion_direction?: Vec3
}

export interface DimensionIdentity {
  case_id: string
  scan_id: string
  target_fdi: number
  segmentation_run_id: string
  label_variant: LabelVariant
}

interface Inputs extends DimensionIdentity {
  algorithm_version: string
  units: UnitEvidence
}

export interface DimensionMetric extends Omit<Inputs, 'case_id' | 'units'> {
  metric: string
  value: number | Vec3 | null
  unit: string
  axis: { name: AxisName; direction: Vec3 | null; orientation: string | null } | null
  endpoints: { start: Vec3; end: Vec3 } | null
  native_point?: Vec3 | null
  surface_support?: Record<string, Vec3> | null
  quality_status: ValueStatus
  warning_reason: string | null
  warning_codes: string[]
}

export interface DimensionsValues extends Inputs {
  jaw: Jaw
  coordinate_space: 'original_scan_native'
  axis_reference: string | null
  regions: Record<DimensionScope, Record<string, DimensionMetric>>
  components: { face_count: number; surface_area: number; unit: string; area_fraction: number; centroid_native: Vec3 }[]
  component_comparison: {
    relative_difference_threshold: number
    relative_differences: Record<string, number>
    significant_metrics: string[]
  }
}

export interface DimensionsResult {
  status: ValueStatus
  reason: string | null
  inputs: Inputs
  values: DimensionsValues | null
  processing_time_ms: number
}

export interface DimensionsAnalysis {
  job: JobSummary & { type: 'dimensions'; scan_id: string }
  result: DimensionsResult | null
}
