import * as THREE from 'three'
import { Line2 } from 'three/examples/jsm/lines/Line2.js'
import { LineGeometry } from 'three/examples/jsm/lines/LineGeometry.js'
import { LineMaterial } from 'three/examples/jsm/lines/LineMaterial.js'
import { CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js'
import type { DimensionOverlaySpec } from '../workspace/dimensions'

function label(text: string, color: string, point: THREE.Vector3, name: string) {
  const el = document.createElement('span')
  el.className = `dimension-view-label dimension-view-${name}`
  el.style.borderColor = color
  el.textContent = text
  const object = new CSS2DObject(el)
  object.position.copy(point)
  return object
}

export function createDimensionOverlay(spec: DimensionOverlaySpec, radius: number) {
  const group = new THREE.Group()
  group.name = 'anatomical-dimensions'
  for (const item of spec.lines) {
    const entry = new THREE.Group()
    entry.name = item.name
    const start = new THREE.Vector3(...item.start), end = new THREE.Vector3(...item.end)
    const line = new Line2(new LineGeometry().setPositions([...item.start, ...item.end]),
      new LineMaterial({ color: item.color, linewidth: 3, depthTest: false, depthWrite: false }))
    line.renderOrder = 6
    entry.add(line)
    for (const [name, point] of [['start', start], ['end', end]] as const) {
      const dot = new THREE.Mesh(new THREE.SphereGeometry(Math.max(radius / 170, 0.1), 12, 8),
        new THREE.MeshBasicMaterial({ color: item.color, depthTest: false, depthWrite: false }))
      dot.name = name
      dot.position.copy(point)
      dot.renderOrder = 7
      entry.add(dot)
    }
    const anchor = start.clone().lerp(end, 0.65)
    const text = label(item.label, item.color, anchor, item.name)
    entry.add(text)
    group.add(entry)
  }
  const length = Math.max(radius / 12, 0.2)
  for (const axis of spec.axes) {
    const dir = new THREE.Vector3(...axis.direction).normalize()
    const origin = new THREE.Vector3(...axis.origin)
    for (const direction of axis.unsigned ? [dir, dir.clone().negate()] : [dir]) {
      const arrow = new THREE.ArrowHelper(direction, origin, length, axis.color, length * 0.25, length * 0.16)
      arrow.name = `${axis.name}-axis`
      arrow.line.geometry = arrow.line.geometry.clone()
      arrow.cone.geometry = arrow.cone.geometry.clone()
      for (const part of [arrow.line, arrow.cone]) {
        if (part.material instanceof THREE.Material) {
          part.material.depthTest = false
          part.material.depthWrite = false
        }
        part.renderOrder = 8
      }
      group.add(arrow)
    }
    group.add(label(axis.label + (axis.unsigned ? ' ±' : ''), axis.color, origin.clone().addScaledVector(dir, length), 'axis'))
  }
  return group
}

export function disposeDimensionOverlay(group: THREE.Group) {
  group.removeFromParent()
  group.traverse(object => {
    if (object instanceof CSS2DObject) object.element.remove()
    if (object instanceof THREE.Mesh || object instanceof THREE.Line) {
      object.geometry.dispose()
      if (object.material instanceof THREE.Material) object.material.dispose()
    }
  })
}

/** Keep short labels readable when their projected anchors converge during orbit. */
export function layoutDimensionLabels(layer: HTMLElement) {
  const elements = Array.from(layer.querySelectorAll<HTMLElement>('.dimension-view-label'))
    .filter(el => el.style.display !== 'none')
    .sort((a, b) => Number(a.classList.contains('dimension-view-axis')) - Number(b.classList.contains('dimension-view-axis')))
  if (!elements.length) return
  const bounds = layer.getBoundingClientRect()
  elements.forEach(el => { el.style.translate = ''; el.style.visibility = '' })
  const rects = elements.map(el => el.getBoundingClientRect())
  const occupied: { left: number; top: number; right: number; bottom: number }[] = []
  const offsets = [[0, 0], [0, -19], [0, 19], [0, -38], [0, 38], [-28, 0], [28, 0], [-28, -19], [28, 19], [0, 57], [0, -57]]
  rects.forEach((r, i) => {
    const offset = offsets.find(([x, y]) => r.left + x >= bounds.left && r.right + x <= bounds.right
      && r.top + y >= bounds.top && r.bottom + y <= bounds.bottom
      && occupied.every(o => r.right + x + 3 < o.left || r.left + x - 3 > o.right
        || r.bottom + y + 3 < o.top || r.top + y - 3 > o.bottom))
    if (!offset) {
      elements[i].style.visibility = 'hidden'
      return
    }
    const [x, y] = offset
    occupied.push({ left: r.left + x, right: r.right + x, top: r.top + y, bottom: r.bottom + y })
    if (x || y) elements[i].style.translate = `${x}px ${y}px`
  })
}
