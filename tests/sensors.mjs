import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import * as T from '../web/node_modules/three/build/three.webgpu.js'
import { makeWalker } from '../web/src/navigation.ts'
import { rackPicker } from '../web/src/picking.ts'
import { sensorMounts, sampleRates } from '../web/src/sensors.ts'
import { decodeFacility, facilityChannel, subscribe } from '../web/src/stream.ts'

globalThis.__PLUGINS__ = JSON.parse(readFileSync(0, 'utf8'))
const { activeRobots, sceneRobots, sensors, strip } = await import('../web/src/plugins.ts')
const { initial, sensorShortcut } = await import('../web/src/scene.ts')
assert.equal(initial.seed, 37)
assert.equal(initial.sensorId, 'TEMP-1')
const shortcut = { code: 'KeyS' }
assert.ok(sensorShortcut(shortcut, 'orbit') && sensorShortcut(shortcut, 'plan'))
assert.equal(sensorShortcut(shortcut, 'walk'), false)
for (const flag of ['repeat', 'metaKey', 'ctrlKey', 'altKey', 'isComposing']) {
  assert.equal(sensorShortcut({ ...shortcut, [flag]: true }, 'orbit'), false)
}
assert.deepEqual(activeRobots, [])
const example = sceneRobots('CART-1')
assert.deepEqual(example.map(r => [r.id, r.stream, r.command]), [['CART-1', '/ws/state', '/cmd']])
for (const robots of [activeRobots, example]) {
  const walker = await makeWalker(robots)
  assert.ok(walker.slide('D-S', 1))
  walker.move(0, 1.4)
  const { x } = walker.move(3, 0)
  assert.ok(robots.length ? x > 2 && x < 2.5 : x === 3)
  walker.dispose()
}

const recording = readFileSync('artifacts/facility.jsonl', 'utf8')
const frames = recording.trim().split('\n').map(decodeFacility)
const storage = new Map()
globalThis.sessionStorage = {
  getItem: key => storage.get(key) ?? null,
  setItem: (key, value) => storage.set(key, value),
}
const scene = new T.Scene()
const sensor = sensors.find(s => s.id === initial.sensorId)
const inlet = strip(scene, sensor)
const defaults = { visible: true, mount: 'CEILING-2', hz: 5, threshold: 25 }
assert.deepEqual(inlet.state.settings, defaults)
assert.deepEqual(sensorMounts(sensor).map(m => m.id), ['CEILING-1', 'CEILING-2', 'CEILING-3'])
for (const point of sensorMounts(sensor)) {
  inlet.configure({ mount: point.id })
  assert.equal(inlet.group.position.z, -point.at[1])
  for (const aspect of [.65, 1, 1.8]) {
    const camera = new T.PerspectiveCamera(45, aspect, .2, 40)
    const { eye, target } = inlet.pose(aspect)
    assert.ok(eye.y > 0 && eye.y < target.y && Math.abs(eye.x) < .6)
    camera.position.copy(eye)
    camera.lookAt(target)
    camera.updateMatrixWorld()
    const dots = inlet.group.children.filter(c => c.geometry.type === 'SphereGeometry')
    assert.equal(dots.length, sensor.racks.length)
    for (const diode of dots) {
      const pos = diode.getWorldPosition(new T.Vector3()).project(camera)
      assert.ok(Math.max(Math.abs(pos.x), Math.abs(pos.y), Math.abs(pos.z)) < 1)
    }
    assert.equal(rackPicker(scene)(camera, new T.Vector2()), sensor.id)
  }
}
const outline = inlet.group.children.find(c => c.isLineSegments)
inlet.pulse(true, 0)
assert.ok(outline.visible)
const opacity = outline.material.opacity
inlet.pulse(true, 300)
assert.notEqual(opacity, outline.material.opacity)
inlet.pulse(false, 310)
assert.ok(!outline.visible)

for (const hz of sampleRates) {
  inlet.configure({ hz })
  inlet(frames[0])
  const count = facilityChannel.hz/hz
  const first = inlet.state.readings
  assert.deepEqual(first.map(r => r.value), sensor.racks.map(id => frames[0].racks[id].inletC))
  for (let i = 1; i < count; i++) {
    inlet(frames[i])
    assert.equal(inlet.state.readings, first)
  }
  inlet(frames[count])
  assert.deepEqual(inlet.state.readings.map(r => r.value), sensor.racks.map(id => frames[count].racks[id].inletC))
}
inlet.configure({ hz: .5, threshold: 18 })
assert.ok(inlet.state.readings.every(r => r.alarm && r.color === '#ff725e'))
for (const diode of inlet.group.children.filter(c => c.geometry.type === 'SphereGeometry')) {
  assert.equal(diode.material.color.getHexString(), 'ff725e')
}
inlet.configure({ threshold: 35 })
assert.ok(inlet.state.readings.every(r => !r.alarm && r.color !== '#ff725e'))
inlet(frames.at(-1))
inlet(frames[0])
assert.equal(inlet.state.readings[0].value, frames[0].racks[sensor.racks[0]].inletC)
inlet({ ...frames[1], source: 'simulated' })
assert.equal(inlet.state.readings[0].value, frames[1].racks[sensor.racks[0]].inletC)

// Moving a second strip to an already-open hinge must preserve its local placement.
const doors = ['R-A01', 'R-A02'].map((id, i) => {
  const door = new T.Group()
  door.name = id+'-door'
  door.position.set(-.614, 0, 3.15-.6*i)
  scene.add(door)
  return door
})
const other = { ...sensor, id: 'TEMP-2', metric: 'outletC', mount: 'R-A01-DOOR', racks: ['R-A01'] }
const outlet = strip(scene, other)
const local = outlet.group.position.clone()
doors[1].rotateY(-1.23)
outlet.configure({ mount: 'R-A02-DOOR' })
assert.equal(outlet.group.parent, doors[1])
assert.ok(outlet.group.position.equals(local))
outlet(frames[0])
assert.equal(outlet.state.readings[0].value, frames[0].racks['R-A01'].outletC)
for (const metric of ['powerKW', 'utilisation']) {
  const meter = strip(scene, { ...other, id: metric, metric })
  meter(frames[0])
  assert.equal(meter.state.readings[0].value, frames[0].racks['R-A01'][metric]*(metric === 'utilisation' ? 100 : 1))
}

inlet.configure({ visible: false })
const restored = strip(new T.Scene(), sensor)
assert.deepEqual(restored.state.settings, { visible: false, mount: 'CEILING-3', hz: .5, threshold: 35 })
assert.equal(restored.group.visible, false)
assert.equal(restored.group.position.z, -2)
assert.equal(outlet.group.visible, true)
assert.equal(outlet.state.settings.hz, 5)
assert.equal(sensor.mount, 'CEILING-2')
for (const invalid of ['{', '{"mount":"GRID-6-0","visible":"false","hz":100,"threshold":-3}']) {
  for (const key of storage.keys()) storage.set(key, invalid)
  assert.deepEqual(strip(new T.Scene(), sensor).state.settings, defaults)
}

// Pages selects the local recording without a socket, even without a query string.
const requests = []
let now = 0, tick
globalThis.performance = { now: () => now }
globalThis.window = {
  setInterval(callback, period) { assert.equal(period, 200); tick = callback; return 1 },
  clearInterval(id) { assert.equal(id, 1); tick = undefined },
  clearTimeout() {},
}
globalThis.document = { documentElement: { hasAttribute: name => name === 'data-replay' } }
globalThis.WebSocket = class { constructor() { assert.fail('Unexpected socket') } }
globalThis.fetch = async url => {
  requests.push(url)
  return { ok: true, text: async () => recording }
}
let sample, link
const stop = subscribe(facilityChannel, f => { sample = f }, value => { link = value }, assert.fail)
await new Promise(resolve => setImmediate(resolve))
assert.deepEqual(requests, ['./assets/facility.jsonl'])
assert.equal(link, 'Local replay')
assert.deepEqual(sample, frames[0])
now = 200
tick()
assert.deepEqual(sample, frames[1])
stop()
assert.equal(tick, undefined)
