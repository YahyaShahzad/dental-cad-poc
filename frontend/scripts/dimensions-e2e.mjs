// Runs against saved cases in the isolated loopback stack. No browser dependencies to install.
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const [intact, fragmented, output, profile] = process.argv.slice(2)
const chrome = process.env.DENTAL_CHROME
assert(intact && fragmented && output && profile && chrome, 'Provide two case IDs, screenshot directory, browser profile and DENTAL_CHROME.')
const base = 'http://127.0.0.1:15173'
await mkdir(output, { recursive: true })
await mkdir(profile, { recursive: true })
const browser = spawn(chrome, [
  '--headless=new', '--remote-debugging-port=0', `--user-data-dir=${path.resolve(profile)}`, '--no-first-run',
  '--disable-background-networking', '--disable-component-update', '--disable-extensions',
  '--proxy-server=http://127.0.0.1:1', '--proxy-bypass-list=127.0.0.1;localhost',
  '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost',
  '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', 'about:blank',
], { windowsHide: true, stdio: 'ignore' })

async function waitFor(check, message, timeout = 80000) {
  const until = Date.now() + timeout
  let failure
  while (Date.now() < until) {
    try { const value = await check(); if (value) return value } catch (error) { failure = error }
    await delay(220)
  }
  throw new Error(message, { cause: failure })
}

let socket
try {
  const port = await waitFor(async () => (await readFile(path.join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0],
    'Browser debugging listener did not start', 15000)
  const tab = await waitFor(async () => (await (await fetch(`http://127.0.0.1:${port}/json/list`)).json())
    .find(target => target.type === 'page'), 'Browser tab unavailable', 15000)
  socket = new WebSocket(tab.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true })
    socket.addEventListener('error', reject, { once: true })
  })
  const waiting = new Map()
  const exceptions = []
  let seq = 0
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data)
    if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails.exception?.description)
    const found = waiting.get(message.id)
    if (!found) return
    waiting.delete(message.id)
    if (message.error) found.reject(new Error(message.error.message))
    else found.resolve(message.result)
  })
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++seq
    waiting.set(id, { resolve, reject })
    socket.send(JSON.stringify({ id, method, params }))
  })
  const evaluate = async (expression) => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true })
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? r.exceptionDetails.text)
    return r.result.value
  }
  const wait = (expression, message, timeout) => waitFor(() => evaluate(expression), message, timeout)
  const open = async route => {
    await send('Page.navigate', { url: base + route })
    await wait(`location.pathname === ${JSON.stringify(route.split('?')[0])} && document.readyState === 'complete'`, `Navigation failed: ${route}`)
  }
  const click = selector => evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`)
  const button = text => evaluate(`Array.from(document.querySelectorAll('button')).find(e => e.textContent.trim() === ${JSON.stringify(text)}).click()`)
  const select = (selector, value) => evaluate(`(() => {
    const input = document.querySelector(${JSON.stringify(selector)}); input.value = ${JSON.stringify(value)}
    input.dispatchEvent(new Event('change', { bubbles: true }))
  })()`)
  const fill = (selector, value) => evaluate(`(() => {
    const input = document.querySelector(${JSON.stringify(selector)})
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, ${JSON.stringify(value)})
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })()`)
  const screenshot = async name => {
    await delay(300)
    const result = await send('Page.captureScreenshot', { format: 'png', fromSurface: true })
    await writeFile(path.join(output, name + '.png'), Buffer.from(result.data, 'base64'))
  }
  const mouse = async (type, point, opts = {}) => send('Input.dispatchMouseEvent', { type, x: point[0], y: point[1], ...opts })
  const pick = async point => {
    await mouse('mousePressed', point, { button: 'left', clickCount: 1 })
    await mouse('mouseReleased', point, { button: 'left', clickCount: 1 })
  }
  const response = id => evaluate(`fetch('/api/v1/cases/${id}/analysis/dimensions').then(r => r.json())`)
  const overlay = () => evaluate(`(() => {
    const group = window.__viewer.scene.getObjectByName('anatomical-dimensions')
    if (!group) return {}
    group.updateWorldMatrix(true, true)
    return Object.fromEntries(group.children.filter(g => g.getObjectByName('start')).map(g => {
      const start = g.getObjectByName('start'), end = g.getObjectByName('end')
      return [g.name, { start: start.matrixWorld.elements.slice(12,15), end: end.matrixWorld.elements.slice(12,15) }]
    }))
  })()`)
  const present = '.dimensions-panel'
  const scope = '.dimensions-panel > label select'
  const ready = () => wait("window.__viewer?.scans.size > 0 && !document.querySelector('.viewer-msg')", 'Scans did not load')
  const measured = fdi => wait(`document.querySelector('.dimensions-panel')?.innerText.includes('FDI ${fdi} · Analysis complete')`, `Dimensions for ${fdi} did not load`)
  const assertEndpoints = async (id, region) => {
    const data = await response(id)
    assert(data?.result?.values)
    const points = await overlay()
    assert(points.mesiodistal_width && points.buccolingual_width)
    for (const [name, ends] of Object.entries(points)) assert.deepEqual(ends, data.result.values.regions[region][name].endpoints)
    return data.result.values
  }

  await send('Page.enable')
  await send('Runtime.enable')
  await send('Emulation.setDeviceMetricsOverride', { width: 1580, height: 1000, deviceScaleFactor: 1, mobile: false })
  await open('/login')
  assert.equal(await evaluate(`fetch('/api/v1/auth/login', {method:'POST',headers:{'Content-Type':'application/json'},
    body: JSON.stringify({email:'tech@demo.lab',password:'demo1234'})}).then(r=>r.status)`), 200)

  await open(`/cases/${intact}/workspace`)
  await ready()
  if (await evaluate("Array.from(document.querySelectorAll('button')).some(e => e.textContent.trim() === 'Confirm tooth 36')")) {
    await button('Confirm tooth 36')
  }
  await measured(36)
  const original = await assertEndpoints(intact, 'full_region')
  assert(original.regions.full_region.visible_crown_height.value > 0)
  assert.equal(original.units.status, 'unconfirmed')
  await button('Hide all')
  assert.deepEqual(await overlay(), {})
  await button('Show all')
  await assertEndpoints(intact, 'full_region')
  await click('[aria-label="Show mesiodistal width overlay"]')
  assert(!(await overlay()).mesiodistal_width)
  await click('[aria-label="Show mesiodistal width overlay"]')

  // The two scans coexist in the viewer. Pick both on the lower scan after
  // proving a click on the upper one cannot complete the ruler.
  const picks = await evaluate(`(() => {
    const viewer = window.__viewer, rect = viewer.renderer.domElement.getBoundingClientRect()
    const candidate = (scan, avoid = null) => {
      const attr = scan.input.geometry.getAttribute('position')
      for (let i = 0; i < attr.count; i += 301) {
        const v = viewer.controls.target.clone().fromBufferAttribute(attr,i).applyMatrix4(scan.mesh.matrixWorld).project(viewer.camera)
        const p = [rect.left + (v.x + 1) * rect.width / 2, rect.top + (1 - v.y) * rect.height / 2]
        if (p[0] < rect.left + 15 || p[0] > rect.right - 15 || p[1] < rect.top + 150 || p[1] > rect.bottom - 60
          || (avoid && Math.hypot(p[0] - avoid[0], p[1] - avoid[1]) < 20)) continue
        const hit = viewer.hitScan({clientX:p[0],clientY:p[1]})
        if (hit?.object.userData.scanId === scan.input.id) return p
      }
      return null
    }
    const byJaw = Object.fromEntries(Array.from(viewer.scans.values()).map(s => [s.input.jaw,s]))
    const lower = candidate(byJaw.lower), upper = candidate(byJaw.upper)
    return [lower, upper, candidate(byJaw.lower, lower)]
  })()`)
  assert(picks.every(Boolean), 'Visible pick points on both scans')
  await click('.measure-toggle')
  await pick(picks[0])
  await pick(picks[1])
  await wait("document.body.innerText.includes('Pick both ruler points on the same scan.')", 'Cross-scan ruler rejection')
  assert.match(await evaluate("document.querySelector('.measure-val').textContent"), /—/)
  await pick(picks[2])
  await wait(String.raw`/\d+\.\d+ native units/.test(document.querySelector('.measure-val').textContent)`, 'Manual ruler native distance')
  await button('Done')

  // Prefer the clicked tooth while an older current-result request is delayed.
  await evaluate(`(() => {
    const fetchOriginal = window.fetch
    window.fetch = async (...args) => {
      const response = await fetchOriginal(...args)
      if (typeof args[0] === 'string' && args[0].endsWith('/analysis/dimensions')) await new Promise(r => setTimeout(r, 1800))
      return response
    }
  })()`)
  await select('.ws-left select', '35')
  await wait("document.querySelector('.selected-chip b').textContent === '35' && !window.__viewer.scene.getObjectByName('anatomical-dimensions')", 'Old overlays remained on the new FDI')
  await delay(2400)
  assert.deepEqual(await overlay(), {})
  await button('Change target to 35')
  await measured(35)
  assert.equal((await response(intact)).result.inputs.target_fdi, 35)
  await select('.ws-left select', '36')
  await button('Change target to 36')
  await measured(36)
  await evaluate("Array.from(document.querySelectorAll('label')).find(e => e.textContent.includes('Isolate selected tooth')).querySelector('input').click()")
  await wait("Array.from(window.__viewer.scans.values()).some(scan => scan.isolatedFaces?.length)", 'The target was not isolated')
  const camera = await evaluate("window.__viewer.camera.position.toArray()")
  const bounds = await evaluate("(() => {const b=document.querySelector('canvas').getBoundingClientRect();return [b.x+b.width*0.55,b.y+b.height*0.55]})()")
  await mouse('mouseMoved', bounds)
  await mouse('mousePressed', bounds, { button: 'left', buttons: 1, clickCount: 1 })
  await mouse('mouseMoved', [bounds[0] + 30, bounds[1] + 18], { button: 'left', buttons: 1 })
  await mouse('mouseReleased', [bounds[0] + 30, bounds[1] + 18], { button: 'left', clickCount: 1 })
  await mouse('mouseWheel', bounds, { deltaX: 0, deltaY: -150 })
  await mouse('mousePressed', bounds, { button: 'right', buttons: 2, clickCount: 1 })
  await mouse('mouseMoved', [bounds[0] + 14, bounds[1] + 4], { button: 'right', buttons: 2 })
  await mouse('mouseReleased', [bounds[0] + 14, bounds[1] + 4], { button: 'right', clickCount: 1 })
  await delay(450)
  assert.notDeepEqual(await evaluate("window.__viewer.camera.position.toArray()"), camera)
  await assertEndpoints(intact, 'full_region')
  await evaluate("window.__viewer.focusTooth(36)")
  await screenshot('intact-fdi36-workspace')
  assert(await evaluate(`(() => {
    const marks = Array.from(document.querySelectorAll('.dimension-view-label:not(.dimension-view-axis)'))
    const rects = marks.filter(el => getComputedStyle(el).visibility === 'visible').map(el => el.getBoundingClientRect())
    return rects.length === 3 && rects.every((a, i) => rects.slice(i + 1).every(b => a.right <= b.left || a.left >= b.right || a.bottom <= b.top || a.top >= b.bottom))
  })()`), 'Three numerical labels fit without overlap')
  console.log('Intact FDI 36: confirmation, target change, stale protection, overlay alignment, isolation and manual ruler passed.')

  await open(`/cases/${fragmented}/workspace`)
  await ready()
  await measured(36)
  const full = await assertEndpoints(fragmented, 'full_region')
  assert(full.components.length > 1 && full.component_comparison.significant_metrics.length)
  assert.equal(full.regions.full_region.visible_crown_height.value, null)
  assert(!(await overlay()).visible_crown_height)
  await evaluate("window.__viewer.focusTooth(36)")
  await screenshot('fragmented-fdi36-full-region')
  await select(scope, 'largest_component')
  const largest = await assertEndpoints(fragmented, 'largest_component')
  assert(largest.regions.largest_component.mesiodistal_width.value < full.regions.full_region.mesiodistal_width.value)
  assert.match(await evaluate(`document.querySelector(${JSON.stringify(present)}).innerText`), /Scope differences/)
  await screenshot('fragmented-fdi36-largest-component')

  const toggleRaw = () => evaluate("Array.from(document.querySelectorAll('.ws-left label')).find(e => e.textContent.includes('Raw labels')).querySelector('input').click()")
  await toggleRaw()
  await wait("document.querySelector('.dimensions-panel').innerText.includes('saved result uses clean labels')", 'Wrong label variant remained on screen')
  assert.deepEqual(await overlay(), {})
  await button('Calculate dimensions')
  await measured(36)
  assert.equal((await response(fragmented)).result.inputs.label_variant, 'raw')
  await click('.dimensions-panel .dimension-actions details summary')
  await select('.dimensions-panel form select', 'declared')
  await fill('.dimensions-panel form input[type=number]', '2')
  await fill('.dimensions-panel form input:not([type])', 'Browser integration test declaration')
  await button('Apply and recalculate')
  await wait("document.querySelector('.dimension-provenance')?.textContent.includes('Declared millimetres')", 'Declared-unit result missing')
  assert.equal((await response(fragmented)).result.inputs.units.millimetres_per_native_unit, 2)
  await toggleRaw()
  await wait("document.querySelector('.dimensions-panel').innerText.includes('saved result uses raw labels')", 'Saved raw overlays were not cleared')
  await evaluate("document.querySelector('.dimensions-panel .dimension-actions details').open = true")
  await select('.dimensions-panel form select', 'unconfirmed')
  await button('Apply and recalculate')
  await wait("document.querySelector('.dimension-provenance')?.textContent.includes('Unconfirmed native units')", 'Native-unit result was not restored')
  await wait(`fetch('/api/v1/cases/${fragmented}/analysis').then(r => r.json()).then(a => a.report?.job?.status === 'succeeded')`, 'Report facts did not refresh')

  await open(`/cases/${fragmented}/report`)
  const reportSection = `document.querySelector('section[aria-label="Anatomical dimensions"]')`
  await wait(`${reportSection}?.innerText.includes('Largest connected component')`, 'Structured report facts did not load')
  assert.match(await evaluate(`${reportSection}.innerText`), /Unavailable/)
  assert.match(await evaluate(`${reportSection}.innerText`), /native units²/)
  await evaluate(`${reportSection}.scrollIntoView()`)
  await screenshot('fragmented-fdi36-report')
  await evaluate(`Array.from(${reportSection}.querySelectorAll('h3')).find(h => h.textContent === 'Largest connected component').scrollIntoView()`)
  await screenshot('fragmented-fdi36-report-largest')
  console.log('Fragmented FDI 36: scope switching, warnings, unavailable height and report passed.')
  assert.deepEqual(exceptions, [])
  socket.close()
} finally {
  socket?.close()
  browser.kill()
}
