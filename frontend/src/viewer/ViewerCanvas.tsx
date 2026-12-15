import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { ViewerEngine } from './ViewerEngine'
import { api } from '../api'
import { decodeF16, loadMesh } from './meshLoader'
import type { Case, Jaw, Segmentation } from '../types/api'

/** React wrapper: owns the canvas, hands the engine to the parent once. */
export function ViewerCanvas({ onReady }: { onReady: (e: ViewerEngine) => void }) {
  const host = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const e = new ViewerEngine(host.current!)
    onReady(e)
    const win = window as Window & { __viewer?: ViewerEngine }
    win.__viewer = e // browser regression checks
    return () => {
      if (win.__viewer === e) delete win.__viewer
      e.dispose()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return <div className="viewer-canvas" ref={host} />
}

export interface LoadedScan {
  scanId: string
  jaw: Jaw
  geometry: THREE.BufferGeometry
  seg: Segmentation | null
  labels: Uint8Array | null
  labelsRaw: Uint8Array | null
  confidence: Float32Array | null
  excluded: Uint8Array | null
}

async function bin(url: string) {
  const r = await fetch(url, { credentials: 'include' })
  if (!r.ok) throw new Error(`Could not load ${url} (${r.status})`)
  return r.arrayBuffer()
}

export function segmentationJob(kase: Case, scanId: string) {
  return kase.jobs.segmentation_by_scan?.[scanId] ??
    (api.mode === 'mock' || kase.jobs.segmentation?.scan_id === scanId ? kase.jobs.segmentation : undefined)
}

/** numpy packbits(bitorder="little") → one byte per face (as built: excluded.bitmask). */
export function unpackBits(buf: ArrayBuffer, n: number): Uint8Array {
  const b = new Uint8Array(buf)
  if (b.length === n) return b // already one byte per face
  const out = new Uint8Array(n)
  for (let i = 0; i < n; i++) out[i] = (b[i >> 3] >> (i & 7)) & 1
  return out
}

/**
 * Loads every scan of a case: mesh, and, once segmentation has succeeded, labels / raw labels /
 * confidence / excluded faces. While segmentation runs only the plain mesh is shown.
 */
export function useCaseScans(kase: Case | undefined) {
  const [loaded, setLoaded] = useState<{ key: string; scans: LoadedScan[] | null; error: string | null }>()
  const key = kase ? JSON.stringify([kase.case_id, ...kase.scans.map(scan => {
    const job = segmentationJob(kase, scan.scan_id)
    return [scan.scan_id, job?.job_id, job?.status === 'succeeded']
  })]) : ''
  useEffect(() => {
    if (!kase) return
    let alive = true
    Promise.all(kase.scans.map(async s => {
      const job = segmentationJob(kase, s.scan_id)
      let seg: Segmentation | null = null
      if (job?.status === 'succeeded') {
        const candidate = await api.getSegmentation(kase.case_id, s.scan_id).catch(() => null)
        if (candidate?.job_id === job.job_id && candidate.scan_id === s.scan_id) seg = candidate
      }
      const url = seg?.urls.mesh ?? s.download_url
      if (!url) throw new Error(`No download link for the ${s.jaw} scan yet.`)
      // The segmentation artifact is exported as STL, even for PLY and OBJ uploads.
      const geometry = (await loadMesh(url, seg && !seg.mock ? 'stl' : s.format)).clone()
      const n = geometry.getAttribute('position').count / 3
      let labels: Uint8Array | null = null, labelsRaw: Uint8Array | null = null, confidence: Float32Array | null = null, excluded: Uint8Array | null = null
      if (seg) {
        const [l, lr, c, ex] = await Promise.all([bin(seg.urls.labels), bin(seg.urls.labels_raw).catch(() => null), bin(seg.urls.confidence).catch(() => null), bin(seg.urls.excluded).catch(() => null)])
        labels = new Uint8Array(l)
        if (labels.length !== n) throw new Error(`Label count (${labels.length}) does not match the ${s.jaw} mesh (${n} faces).`)
        labelsRaw = lr ? new Uint8Array(lr) : null
        if (labelsRaw && labelsRaw.length !== n) labelsRaw = null
        confidence = c ? decodeF16(c) : null
        excluded = ex ? unpackBits(ex, n) : null
      }
      return { scanId: s.scan_id, jaw: s.jaw, geometry, seg, labels, labelsRaw, confidence, excluded }
    }))
      .then(scans => alive && setLoaded({ key, scans, error: null }))
      .catch(e => alive && setLoaded({ key, scans: null, error: e instanceof Error ? e.message : String(e) }))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])
  return key && loaded?.key === key ? loaded : { scans: null, error: null }
}
