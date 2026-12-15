import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { CSS2DRenderer } from 'three/examples/jsm/renderers/CSS2DRenderer.js'
import type { Jaw, Vec3 } from '../types/api'
import { classToFdi } from '../lib/fdi'
import type { DimensionOverlaySpec } from '../workspace/dimensions'
import { createDimensionOverlay, disposeDimensionOverlay, layoutDimensionLabels } from './DimensionOverlays'

/**
 * Imperative Three.js engine behind <ViewerCanvas> (UI_SPECIFICATION §4). One mesh per scan, non-indexed so
 * each face has its own three vertices and can carry its own colour. React talks to it through methods only.
 */

export type ColorMode = 'prototype' | 'segmentation'
export type Interaction = 'select' | 'measure' | 'edit-margin'
export type ViewName = 'front' | 'top' | 'left' | 'right' | 'bottom' | 'reset'

export interface ScanInput { id: string; jaw: Jaw; geometry: THREE.BufferGeometry; labels?: Uint8Array | null; excluded?: Uint8Array | null }
export interface ScalarField { scanId: string; values: Float32Array; min: number; max: number }

// Prototype palette (sampled from lab tech 3*.png)
const GUM = new THREE.Color('#a85a55')
const TOOTH = new THREE.Color('#d9d2c1')
const TARGET = new THREE.Color('#b9a679')
const EXCLUDED = new THREE.Color('#8b8f96')
const UNLOADED = new THREE.Color('#cfc9bd')

/** 17 distinct colours: gum + teeth (Turbo-like ramp as in the notebook, gum #ecd5d0). */
export const SEG_COLORS: THREE.Color[] = [new THREE.Color('#ecd5d0'), ...Array.from({ length: 16 }, (_, i) => turbo((i + 0.5) / 16))]
function turbo(t: number): THREE.Color {
  const r = 0.1357 + t * (4.5974 - t * (42.3277 - t * (130.5887 - t * (150.5666 - t * 58.1375))))
  const g = 0.0914 + t * (2.1856 + t * (4.8052 - t * (14.0195 - t * (4.2109 + t * 2.7747))))
  const b = 0.1067 + t * (12.5925 - t * (60.1097 - t * (109.0745 - t * (88.5066 - t * 26.8183))))
  return new THREE.Color(Math.min(1, Math.max(0, r)), Math.min(1, Math.max(0, g)), Math.min(1, Math.max(0, b)))
}
/** Colour-map ramp of the prototype legend: blue → cyan → green → yellow → red. */
export function rainbow(t: number, out = new THREE.Color()): THREE.Color {
  t = Math.min(1, Math.max(0, t))
  return out.setHSL((1 - t) * 0.667, 1, 0.5)
}

interface ScanObj {
  input: ScanInput
  mesh: THREE.Mesh
  colors: THREE.BufferAttribute
  isolatedFaces?: number[]
}

export interface PickResult { scanId: string; jaw: Jaw; face: number; label: number | null; fdi: number | null; point: Vec3 }

export class ViewerEngine {
  readonly renderer: THREE.WebGLRenderer
  readonly scene = new THREE.Scene()
  readonly camera = new THREE.PerspectiveCamera(30, 1, 0.1, 5000)
  readonly controls: OrbitControls
  private annotations = new CSS2DRenderer()
  private scans = new Map<string, ScanObj>()
  private requestedVisible = { upper: true, lower: true }
  private isolation: { scanId: string; fdi: number } | null = null
  private dimensionOverlay: THREE.Group | null = null
  private root = new THREE.Group()
  private overlays = new THREE.Group()
  private frame = { center: new THREE.Vector3(), radius: 40, up: new THREE.Vector3(0, 0, 1), front: new THREE.Vector3(0, -1, 0) }
  private raf = 0
  private ro: ResizeObserver
  private raycaster = new THREE.Raycaster()
  private colorMode: ColorMode = 'prototype'
  private targetFdi: number | null = null
  private scalar: ScalarField | null = null
  private interaction: Interaction = 'select'
  private measurePts: THREE.Vector3[] = []
  private measureScanId: string | null = null
  private measureObj = new THREE.Group()
  private margin = { points: [] as THREE.Vector3[], tube: null as THREE.Mesh | null, handles: [] as THREE.Mesh[], dragging: -1, scanId: '' }
  private dirty = true

  onPick?: (p: PickResult) => void
  onMeasure?: (distance: number | null, points: number, scanId: string | null) => void
  onMeasureRejected?: () => void
  onMarginChange?: (points: Vec3[]) => void

  constructor(private host: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true })
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio))
    this.renderer.setClearColor('#f1f5f9')
    this.renderer.outputColorSpace = THREE.SRGBColorSpace
    host.appendChild(this.renderer.domElement)
    this.annotations.domElement.className = 'dimension-annotations'
    host.appendChild(this.annotations.domElement)
    this.controls = new OrbitControls(this.camera, this.renderer.domElement)
    this.controls.enableDamping = true
    this.controls.addEventListener('change', () => (this.dirty = true))
    this.scene.add(this.root, this.overlays, this.measureObj)
    this.scene.add(new THREE.HemisphereLight('#ffffff', '#8a8178', 1.4))
    const key = new THREE.DirectionalLight('#ffffff', 1.6); key.position.set(0.3, -1, 0.8); this.camera.add(key)
    const fill = new THREE.DirectionalLight('#ffffff', 0.6); fill.position.set(-1, 0.5, 0.3); this.camera.add(fill)
    this.scene.add(this.camera)
    this.ro = new ResizeObserver(() => this.resize())
    this.ro.observe(host)
    this.resize()
    const el = this.renderer.domElement
    el.addEventListener('pointerdown', this.onDown)
    el.addEventListener('pointermove', this.onMove)
    el.addEventListener('pointerup', this.onUp)
    const loop = () => {
      this.raf = requestAnimationFrame(loop)
      if (this.controls.update() || this.dirty) {
        this.renderer.render(this.scene, this.camera)
        this.annotations.render(this.scene, this.camera)
        layoutDimensionLabels(this.annotations.domElement)
        this.dirty = false
      }
    }
    loop()
  }

  dispose() {
    cancelAnimationFrame(this.raf)
    this.ro.disconnect()
    this.controls.dispose()
    this.setDimensionOverlay(null)
    this.setIsolation(null)
    this.onMeasure = undefined
    this.clearMeasure()
    this.scans.forEach(s => (s.mesh.material as THREE.Material).dispose())
    this.renderer.dispose()
    this.renderer.domElement.remove()
    this.annotations.domElement.remove()
  }

  private resize() {
    const w = this.host.clientWidth || 1, h = this.host.clientHeight || 1
    this.renderer.setSize(w, h, false)
    this.annotations.setSize(w, h)
    this.renderer.domElement.style.width = '100%'; this.renderer.domElement.style.height = '100%'
    this.camera.aspect = w / h
    this.camera.updateProjectionMatrix()
    this.dirty = true
  }

  /** Replaces the displayed scans. Frame (centre, front, up) comes from the arch shape (or `orientation`). */
  setScans(list: ScanInput[], orientation?: { front: Vec3; up: Vec3 }) {
    this.setDimensionOverlay(null)
    this.setIsolation(null)
    this.clearMeasure()
    this.scans.forEach(s => { this.root.remove(s.mesh); (s.mesh.material as THREE.Material).dispose() })
    this.scans.clear()
    const box = new THREE.Box3()
    for (const input of list) {
      const g = input.geometry
      const n = g.getAttribute('position').count
      const colors = new THREE.BufferAttribute(new Float32Array(n * 3), 3)
      g.setAttribute('color', colors)
      const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.55, metalness: 0.02, side: THREE.DoubleSide })
      const mesh = new THREE.Mesh(g, mat)
      mesh.userData.scanId = input.id
      this.root.add(mesh)
      this.scans.set(input.id, { input, mesh, colors })
      g.computeBoundingBox(); box.union(g.boundingBox!)
    }
    box.getCenter(this.frame.center)
    this.frame.radius = box.getSize(new THREE.Vector3()).length() / 2 || 40
    if (orientation) { this.frame.front.set(...orientation.front); this.frame.up.set(...orientation.up) }
    else this.frame.front.copy(guessFront(list))
    this.recolor()
    this.updateVisibility()
    this.view('front')
  }

  setLabels(scanId: string, labels: Uint8Array | null, excluded?: Uint8Array | null) {
    const s = this.scans.get(scanId); if (!s) return
    if (s.input.labels === labels && excluded === undefined) return
    s.input.labels = labels; s.input.excluded = excluded ?? s.input.excluded
    if (this.isolation?.scanId === scanId) this.applyIsolation()
    this.recolor()
  }

  setColorMode(m: ColorMode) { this.colorMode = m; this.recolor() }
  setTarget(fdi: number | null) { this.targetFdi = fdi; this.recolor() }
  setScalarField(f: ScalarField | null) { this.scalar = f; this.recolor() }
  setVisible(jaw: Jaw, v: boolean) { this.requestedVisible[jaw] = v; this.updateVisibility() }

  setIsolation(selection: { scanId: string; fdi: number } | null) {
    if (selection?.scanId === this.isolation?.scanId && selection?.fdi === this.isolation?.fdi) return
    this.isolation = selection
    this.applyIsolation()
  }

  private applyIsolation() {
    for (const s of this.scans.values()) {
      if (s.isolatedFaces) {
        s.mesh.geometry.dispose()
        s.mesh.geometry = s.input.geometry
        s.isolatedFaces = undefined
      }
    }
    const selection = this.isolation
    const scan = selection && this.scans.get(selection.scanId)
    if (selection && scan?.input.labels) {
      const faces: number[] = []
      const cls = classOf(selection.fdi, scan.input.jaw)
      scan.input.labels.forEach((label, i) => { if (label === cls) faces.push(i) })
      if (faces.length) {
        const isolated = new THREE.BufferGeometry()
        for (const [name, attribute] of Object.entries(scan.input.geometry.attributes)) isolated.setAttribute(name, attribute)
        isolated.setIndex(faces.flatMap(i => [3 * i, 3 * i + 1, 3 * i + 2]))
        scan.mesh.geometry = isolated
        scan.isolatedFaces = faces
      }
    }
    this.updateVisibility()
  }

  private updateVisibility() {
    const active = this.isolation && this.scans.get(this.isolation.scanId)?.isolatedFaces
    for (const s of this.scans.values()) s.mesh.visible = this.requestedVisible[s.input.jaw] && (!active || !!s.isolatedFaces)
    this.dirty = true
  }

  private recolor() {
    const tmp = new THREE.Color()
    this.scans.forEach(s => {
      const { labels, excluded, jaw } = s.input
      const arr = s.colors.array as Float32Array
      const nF = arr.length / 9
      const field = this.scalar?.scanId === s.input.id ? this.scalar : null
      const targetClass = this.targetFdi === null ? -1 : classOf(this.targetFdi, jaw)
      for (let f = 0; f < nF; f++) {
        const l = labels ? labels[f] : -1
        let c: THREE.Color
        if (excluded && excluded[f]) c = EXCLUDED
        else if (field && !Number.isNaN(field.values[f])) c = rainbow((field.values[f] - field.min) / (field.max - field.min || 1), tmp)
        else if (l < 0) c = UNLOADED
        else if (this.colorMode === 'segmentation') c = SEG_COLORS[l] ?? TOOTH
        else c = l === 0 ? GUM : l === targetClass ? TARGET : TOOTH
        for (let k = 0; k < 3; k++) { arr[f * 9 + k * 3] = c.r; arr[f * 9 + k * 3 + 1] = c.g; arr[f * 9 + k * 3 + 2] = c.b }
      }
      s.colors.needsUpdate = true
    })
    this.dirty = true
  }

  view(name: ViewName) {
    const { center, radius, up, front } = this.frame
    const side = new THREE.Vector3().crossVectors(up, front).normalize()
    const d = radius * 3.6
    const dir = new THREE.Vector3()
    let camUp = up.clone()
    switch (name) {
      case 'front': case 'reset': dir.copy(front); break
      case 'top': dir.copy(up); camUp = front.clone().negate(); break
      case 'bottom': dir.copy(up).negate(); camUp = front.clone(); break
      case 'left': dir.copy(side); break
      case 'right': dir.copy(side).negate(); break
    }
    this.setCameraUp(camUp)
    this.camera.position.copy(center).addScaledVector(dir, d)
    this.controls.target.copy(center)
    this.camera.near = d / 100; this.camera.far = d * 10
    this.camera.updateProjectionMatrix()
    this.controls.update()
    this.dirty = true
  }

  /**
   * OrbitControls takes its orbit axis from camera.up once, in its constructor. Changing camera.up later
   * without updating that cached rotation makes dragging rotate around the wrong axis (felt as inverted).
   */
  private setCameraUp(v: THREE.Vector3) {
    this.camera.up.copy(v).normalize()
    const c = this.controls as unknown as { _quat: THREE.Quaternion; _quatInverse: THREE.Quaternion }
    c._quat.setFromUnitVectors(this.camera.up, new THREE.Vector3(0, 1, 0))
    c._quatInverse.copy(c._quat).invert()
  }

  /** Close-up of one tooth from its buccal side (used when the margin step opens). Returns false if not found. */
  focusTooth(fdi: number): boolean {
    let sx = 0, sy = 0, sz = 0, n = 0, occl = 1
    this.scans.forEach(s => {
      const cls = classOf(fdi, s.input.jaw)
      if (cls < 0 || !s.input.labels) return
      occl = s.input.jaw === 'lower' ? 1 : -1 // crowns point +up (lower) / -up (upper) in the display frame
      const p = s.input.geometry.getAttribute('position').array as Float32Array
      s.input.labels.forEach((l, f) => { if (l === cls) { sx += p[f * 9]; sy += p[f * 9 + 1]; sz += p[f * 9 + 2]; n++ } })
    })
    if (!n) return false
    const c = new THREE.Vector3(sx / n, sy / n, sz / n)
    const { up, center, radius } = this.frame
    const out = c.clone().sub(center); out.addScaledVector(up, -out.dot(up))
    if (out.lengthSq() < 1e-6) out.copy(this.frame.front)
    out.normalize().addScaledVector(up, 0.8 * occl).normalize()
    const d = radius * 1.25
    this.setCameraUp(up.clone().multiplyScalar(occl))
    this.camera.position.copy(c).addScaledVector(out, d)
    this.controls.target.copy(c)
    this.camera.near = d / 100; this.camera.far = d * 20
    this.camera.updateProjectionMatrix(); this.controls.update(); this.dirty = true
    return true
  }

  setInteraction(m: Interaction) {
    this.interaction = m
    if (m !== 'measure') this.clearMeasure()
    this.margin.handles.forEach(h => (h.visible = m === 'edit-margin'))
    this.dirty = true
  }

  clearMeasure() {
    this.measurePts = []
    this.measureScanId = null
    this.measureObj.traverse(o => {
      if (o instanceof THREE.Mesh || o instanceof THREE.Line) {
        o.geometry.dispose()
        if (o.material instanceof THREE.Material) o.material.dispose()
      }
    })
    this.measureObj.clear()
    this.onMeasure?.(null, 0, null)
    this.dirty = true
  }

  // ---------- overlays ----------
  setDimensionOverlay(scanId: string | null, spec?: DimensionOverlaySpec) {
    if (this.dimensionOverlay) disposeDimensionOverlay(this.dimensionOverlay)
    this.dimensionOverlay = null
    const scan = scanId && this.scans.get(scanId)
    if (scan && spec && (spec.lines.length || spec.axes.length)) {
      // Endpoint and axis coordinates are native to this precise scan.
      this.dimensionOverlay = createDimensionOverlay(spec, this.frame.radius)
      scan.mesh.add(this.dimensionOverlay)
    }
    this.dirty = true
  }
  setGumLine(points: Vec3[] | null) {
    this.removeOverlay('gum')
    if (!points || points.length < 2) return
    const g = new THREE.BufferGeometry().setFromPoints([...points, points[0]].map(p => new THREE.Vector3(...p)))
    const line = new THREE.Line(g, new THREE.LineBasicMaterial({ color: '#2b3a4a', depthTest: false, transparent: true, opacity: 0.9 }))
    line.name = 'gum'; line.renderOrder = 2
    this.overlays.add(line); this.dirty = true
  }

  /** Margin as the prototype's red tube; control points become draggable handles in edit mode. */
  setMargin(controlPoints: Vec3[] | null, scanId: string) {
    this.removeOverlay('margin')
    this.margin.handles.forEach(h => this.overlays.remove(h))
    this.margin.handles = []
    this.margin.points = (controlPoints ?? []).map(p => new THREE.Vector3(...p))
    this.margin.scanId = scanId
    if (this.margin.points.length < 3) return
    this.rebuildTube()
    const hg = new THREE.SphereGeometry(Math.max(0.18, this.frame.radius / 220), 16, 12)
    this.margin.points.forEach((p, i) => {
      const h = new THREE.Mesh(hg, new THREE.MeshBasicMaterial({ color: '#ffffff', depthTest: false }))
      const ring = new THREE.Mesh(new THREE.SphereGeometry(Math.max(0.26, this.frame.radius / 160), 16, 12), new THREE.MeshBasicMaterial({ color: '#e03131', depthTest: false }))
      h.add(ring); ring.renderOrder = 3; h.renderOrder = 4
      h.position.copy(p); h.userData.handle = i; h.visible = this.interaction === 'edit-margin'
      this.margin.handles.push(h); this.overlays.add(h)
    })
    this.dirty = true
  }

  private rebuildTube() {
    this.removeOverlay('margin')
    const curve = new THREE.CatmullRomCurve3(this.margin.points, true, 'centripetal')
    const tube = new THREE.Mesh(
      new THREE.TubeGeometry(curve, this.margin.points.length * 12, Math.max(0.09, this.frame.radius / 420), 8, true),
      new THREE.MeshBasicMaterial({ color: '#e03131', depthTest: true }),
    )
    tube.name = 'margin'; tube.renderOrder = 2
    this.margin.tube = tube
    this.overlays.add(tube); this.dirty = true
  }

  setArrow(origin: Vec3 | null, dir?: Vec3) {
    this.removeOverlay('arrow')
    if (!origin || !dir) return
    const len = this.frame.radius * 0.2
    const a = new THREE.ArrowHelper(new THREE.Vector3(...dir).normalize(), new THREE.Vector3(...origin), len, '#0a8792', len * 0.28, len * 0.14)
    a.name = 'arrow'
    a.traverse(o => { const m = (o as THREE.Mesh).material as THREE.Material | undefined; if (m) { m.depthTest = false; m.transparent = true } o.renderOrder = 5 })
    this.overlays.add(a); this.dirty = true
  }

  setMarker(point: Vec3 | null, name = 'marker', color = '#0a8792') {
    this.removeOverlay(name)
    if (!point) return
    const m = new THREE.Mesh(new THREE.SphereGeometry(Math.max(0.3, this.frame.radius / 120), 16, 12), new THREE.MeshBasicMaterial({ color, depthTest: false }))
    m.position.set(...point); m.name = name; m.renderOrder = 5
    this.overlays.add(m); this.dirty = true
  }

  private removeOverlay(name: string) {
    const o = this.overlays.getObjectByName(name)
    if (o) { this.overlays.remove(o); o.traverse(x => { const m = x as THREE.Mesh; m.geometry?.dispose?.() }) }
    this.dirty = true
  }

  snapshot(): string { this.renderer.render(this.scene, this.camera); return this.renderer.domElement.toDataURL('image/png') }

  // ---------- pointer handling ----------
  private downAt: { x: number; y: number } | null = null

  private ndc(e: PointerEvent) {
    const r = this.renderer.domElement.getBoundingClientRect()
    return new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1)
  }

  private hitScan(e: PointerEvent, onlyScan?: string) {
    this.raycaster.setFromCamera(this.ndc(e), this.camera)
    const targets = [...this.scans.values()].filter(s => s.mesh.visible && (!onlyScan || s.input.id === onlyScan)).map(s => s.mesh)
    return this.raycaster.intersectObjects(targets, false)[0]
  }

  private onDown = (e: PointerEvent) => {
    this.downAt = { x: e.clientX, y: e.clientY }
    if (this.interaction === 'edit-margin' && this.margin.handles.length) {
      this.raycaster.setFromCamera(this.ndc(e), this.camera)
      const h = this.raycaster.intersectObjects(this.margin.handles, true)[0]
      if (h) {
        let o: THREE.Object3D | null = h.object
        while (o && o.userData.handle === undefined) o = o.parent
        this.margin.dragging = o ? (o.userData.handle as number) : -1
        if (this.margin.dragging >= 0) { this.controls.enabled = false; this.renderer.domElement.setPointerCapture(e.pointerId) }
      }
    }
  }

  private onMove = (e: PointerEvent) => {
    const i = this.margin.dragging
    if (i < 0) return
    const hit = this.hitScan(e, this.margin.scanId)
    if (!hit) return
    this.margin.points[i].copy(hit.point)
    this.margin.handles[i].position.copy(hit.point)
    this.rebuildTube()
  }

  private onUp = (e: PointerEvent) => {
    if (this.margin.dragging >= 0) {
      this.margin.dragging = -1
      this.controls.enabled = true
      this.onMarginChange?.(this.margin.points.map(p => [p.x, p.y, p.z] as Vec3))
      return
    }
    const moved = this.downAt ? Math.hypot(e.clientX - this.downAt.x, e.clientY - this.downAt.y) : 99
    if (moved > 4 || e.button !== 0) return
    const hit = this.hitScan(e)
    if (!hit || hit.faceIndex == null) return
    const s = this.scans.get(hit.object.userData.scanId as string)!
    if (this.interaction === 'measure') {
      if (this.measurePts.length >= 2) this.clearMeasure()
      if (this.measureScanId !== null && this.measureScanId !== s.input.id) {
        this.onMeasureRejected?.()
        return
      }
      this.measureScanId = s.input.id
      this.measurePts.push(hit.point.clone())
      const m = new THREE.Mesh(new THREE.SphereGeometry(Math.max(0.25, this.frame.radius / 150), 12, 10), new THREE.MeshBasicMaterial({ color: '#0a8792', depthTest: false }))
      m.position.copy(hit.point); m.renderOrder = 5; this.measureObj.add(m)
      if (this.measurePts.length === 2) {
        const l = new THREE.Line(new THREE.BufferGeometry().setFromPoints(this.measurePts), new THREE.LineBasicMaterial({ color: '#0a8792', depthTest: false }))
        l.renderOrder = 5; this.measureObj.add(l)
      }
      const native = this.measurePts.map(point => s.mesh.worldToLocal(point.clone()))
      this.onMeasure?.(native.length === 2 ? native[0].distanceTo(native[1]) : null, native.length, s.input.id)
      this.dirty = true
      return
    }
    if (this.interaction === 'select') {
      const face = s.isolatedFaces?.[hit.faceIndex] ?? hit.faceIndex
      const label = s.input.labels ? s.input.labels[face] : null
      this.onPick?.({
        scanId: s.input.id, jaw: s.input.jaw, face, label,
        fdi: label && label > 0 ? classToFdi(label, s.input.jaw) : null, point: [hit.point.x, hit.point.y, hit.point.z],
      })
    }
  }
}

function classOf(fdi: number, jaw: Jaw): number {
  const q = Math.floor(fdi / 10), n = fdi % 10
  if (jaw === 'upper' && (q === 1 || q === 2)) return q === 1 ? 9 - n : 8 + n
  if (jaw === 'lower' && (q === 3 || q === 4)) return q === 3 ? 9 - n : 8 + n
  return -1
}

/** Front of the arch: the y-side where the central strip of crown-height faces reaches the bounding box (incisors). */
function guessFront(list: ScanInput[]): THREE.Vector3 {
  const s = list.find(x => x.jaw === 'lower') ?? list[0]
  if (!s) return new THREE.Vector3(0, -1, 0)
  const p = s.geometry.getAttribute('position').array as Float32Array
  const b = s.geometry.boundingBox!
  const cx = (b.min.x + b.max.x) / 2, w = b.max.x - b.min.x
  const sign = s.jaw === 'lower' ? 1 : -1
  const hmin = sign > 0 ? b.min.z : -b.max.z, hmax = sign > 0 ? b.max.z : -b.min.z
  let lo = Infinity, hi = -Infinity
  for (let i = 0; i < p.length; i += 9) {
    if (Math.abs(p[i] - cx) < 0.08 * w && sign * p[i + 2] > hmin + 0.5 * (hmax - hmin)) { lo = Math.min(lo, p[i + 1]); hi = Math.max(hi, p[i + 1]) }
  }
  return new THREE.Vector3(0, b.max.y - hi < lo - b.min.y ? 1 : -1, 0)
}
