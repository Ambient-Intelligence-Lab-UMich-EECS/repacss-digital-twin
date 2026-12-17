// Offline regression checks. No browser, WebSocket service, or GPU.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { createRequire } from 'node:module'
import * as T from '../web/node_modules/three/build/three.webgpu.js'
import { GLTFLoader } from '../web/node_modules/three/examples/jsm/loaders/GLTFLoader.js'
import { inspect } from '../optimize/hall.mjs'
import { decode, doorState, facilityChannel, subscribe } from '../web/src/stream.ts'
import { doorCorners, rackPicker } from '../web/src/picking.ts'
import { makeWalker } from '../web/src/navigation.ts'
import { layout, racks, fraction } from '../web/src/layout.ts'

const read = path => readFileSync(new URL('../'+path, import.meta.url))
const recording = read('artifacts/facility.jsonl').toString()
const frame = facilityChannel.parse(recording.split('\n')[0])
const live = { ...frame, source: 'simulated', target: 0 }
const doors = doorState()
doors.receive(frame)
for (const id of ['D-N', 'R-A01']) doors.local(id, true)
doors.receive(frame)
for (const id of ['D-N', 'R-A01']) assert.equal(doors.isOpen(id), true)
doors.receive(live)
for (const id of ['D-N', 'R-A01']) assert.equal(doors.isOpen(id), false)
for (const { id } of racks) {
  const r = frame.racks[id]
  assert.equal(fraction(r, 'inletC'), Math.max(0, Math.min(1, (r.inletC-18)/9)))
  assert.equal(fraction(r, 'powerKW'), Math.min(1, r.powerKW/12))
  assert.ok(Math.abs(fraction(r, 'utilisation') - r.utilisation) < 1e-8)
}

// Race an obsolete response against a second fallback and exhaust the backoff.
const sockets = [], pending = [], intervals = new Map(), timers = new Map()
let serial = 0
globalThis.self = globalThis
globalThis.location = new URL('http://localhost/')
globalThis.document = { documentElement: { hasAttribute: () => false } }
globalThis.window = {
  setTimeout(fn, ms) { timers.set(++serial, { fn, ms }); return serial },
  clearTimeout(id) { timers.delete(id) },
  setInterval(fn) { intervals.set(++serial, fn); return serial },
  clearInterval(id) { intervals.delete(id) },
}
globalThis.WebSocket = class {
  constructor(url) { sockets.push(this); this.url = url }
  sendFrame(f) { this.onmessage({ data: JSON.stringify(f) }) }
  close() { this.onclose() }
}
globalThis.fetch = (_, { signal }) => new Promise(resolve => {
  pending.push({ signal, finish: () => resolve({ ok: true, text: async () => recording }) })
})
function fire(ms) {
  const [id, timer] = [...timers.entries()].find(([, t]) => t.ms === ms)
  timers.delete(id)
  timer.fn()
}
const tick = () => new Promise(resolve => setImmediate(resolve))
const samples = [], links = []
const stop = subscribe(facilityChannel, f => samples.push(f), s => links.push(s), assert.fail)
fire(5000)
sockets[0].sendFrame(live)
assert.equal(pending[0].signal.aborted, true)
fire(5000)
pending[1].finish()
await tick()
pending[0].finish()
await tick()
assert.equal(intervals.size, 1)
const obsolete = [...intervals.values()][0]
assert.equal(links.at(-1), 'Local replay')
for (const delay of [500, 1000, 2000, 4000, 8000, 8000]) {
  sockets.at(-1).close()
  assert.equal(timers.size, 1)
  fire(delay)
}
assert.equal(pending.length, 2)
sockets[0].sendFrame(live)
assert.equal(intervals.size, 1)
sockets.at(-1).sendFrame(live)
assert.equal(intervals.size, 0)
assert.equal(links.at(-1), 'Live')
sockets.at(-1).close()
pending[2].finish()
await tick()
assert.equal(intervals.size, 1)
const count = samples.length
obsolete()
assert.equal(samples.length, count)
assert.equal(intervals.size, 1)
assert.equal([...timers.values()][0].ms, 500)
stop()
assert.equal(intervals.size + timers.size, 0)

// Decode the production GLB and perturb the actual GPU attributes and mapping.
const require = createRequire(new URL('../web/package.json', import.meta.url))
const { MeshoptDecoder } = await import(require.resolve('meshoptimizer'))
const { NodeIO } = require('@gltf-transform/core')
const { ALL_EXTENSIONS } = require('@gltf-transform/extensions')
const io = new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({ 'meshopt.decoder': MeshoptDecoder })
const raw = read('artifacts/hall.opt.glb')
const doc = await io.readBinary(raw)
inspect(doc)
const batch = doc.getRoot().listNodes().find(n => n.getExtras().ids?.includes('CPU-001'))
const meta = batch.getExtras()
const i = meta.ids.indexOf('CPU-001')
const instance = batch.getExtension('EXT_mesh_gpu_instancing')
for (const [name, invalid] of [['TRANSLATION', [0, 0, 0]], ['ROTATION', [0, 1, 0, 0]], ['SCALE', [1, 2, 1]]]) {
  const attr = instance.getAttribute(name)
  const old = attr.getElement(i, [])
  attr.setElement(i, invalid)
  assert.throws(() => inspect(doc), /CPU-001/)
  attr.setElement(i, old)
}
for (const [name, invalid] of [['parents', 'R-B01'], ['units', 1]]) {
  const old = meta[name][i]
  meta[name][i] = invalid
  assert.throws(() => inspect(doc), /CPU-001/)
  meta[name][i] = old
}
batch.setTranslation([.01, 0, 0])
assert.throws(() => inspect(doc), /Moved batch/)
batch.setTranslation([0, 0, 0])
inspect(doc)

// Texture decoding is covered by client.mjs. Use real geometry for all rays and poses.
const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).setKTX2Loader({
  isKTX2Loader: true, parse(_, resolve) { resolve(new T.DataTexture()) },
})
const load = async data => (await loader.parseAsync(data.buffer.slice(data.byteOffset, data.byteOffset+data.length), '')).scene
const hall = await load(raw)
const scene = new T.Scene()
scene.add(hall)
const pick = rackPicker(scene)
const photo = new T.PerspectiveCamera(layout.camera.verticalFov, 4/3, .012, 55)
const toThree = ([x, y, z]) => new T.Vector3(x, z, -y)
photo.position.copy(toThree(layout.camera.eye))
photo.lookAt(toThree(layout.camera.look))
const corners = doorCorners(photo, hall.children.filter(node => node.userData.parent === 'D-N'))
const expected = [[567, 210], [657, 204], [563, 317], [649, 324]]
assert.equal(corners.length, 4)
corners.forEach(([x, y], i) => assert.ok(Math.hypot(x-expected[i][0], y-expected[i][1]) < 12))
const plan = new T.OrthographicCamera(-5, 5, 6, -6, .1, 40)
plan.up.set(0, 0, -1)
plan.position.set(0, 16, 0)
plan.lookAt(0, 0, 0)
const layers = hall.children.filter(node => ['shell', 'overhead', 'wall'].includes(node.userData.layer))
for (const layer of layers) layer.visible = false
for (const rack of racks) assert.equal(pick(plan, new T.Vector2(rack.at[0]/5, rack.at[1]/6)), rack.id)
for (const layer of layers) layer.visible = true
const camera = new T.PerspectiveCamera(74, 4/3, .012, 55)
camera.position.set(0, 1.55, 2.6)
const pointAt = (x, y, z) => {
  camera.lookAt(x, y, z)
  return pick(camera, new T.Vector2())
}
assert.equal(pointAt(-.6, 1.55, 1.8), '') // COOL-A01 occludes R-A03
assert.equal(pointAt(-.6, 1.55, 1.35), 'R-A03')
const leaf = hall.getObjectByName('R-A01-door')
const closed = leaf.quaternion.clone()
leaf.rotateY(-1.23)
const handle = leaf.localToWorld(new T.Vector3(.019, .571, 1.05))
assert.equal(pointAt(...handle.toArray()), 'R-A01')
leaf.quaternion.copy(closed)
const cover = new T.Group()
const blocker = new T.Mesh(new T.BoxGeometry(.01, 2, 3), new T.MeshStandardMaterial())
blocker.position.set(-.2, 1, 2.6)
cover.add(blocker)
scene.add(cover)
assert.equal(pointAt(-.6, 1.55, 1.35), '')
blocker.material.transparent = true
assert.equal(pointAt(-.6, 1.55, 1.35), 'R-A03')
blocker.material.transparent = false
cover.visible = false
assert.equal(pointAt(-.6, 1.55, 1.35), 'R-A03')

// Test a mid-swing collision and the reviewer's stationary capsule position.
for (const [x, z] of [[-.25, 2.8], [-.27, 2.68]]) {
  const walker = await makeWalker([])
  walker.move(x, z-2.6)
  function swing(angle) {
    const q = new T.Quaternion().setFromAxisAngle(new T.Vector3(0, 1, 0), -angle)
    const center = new T.Vector3(0, 0, -layout.rack.width/2).applyQuaternion(q).add(leaf.position)
    return walker.hinge('R-A01', center.x, center.z, q)
  }
  assert.equal(swing(1.23), false)
  assert.equal(swing(.1), true)
  assert.equal(swing(1.23), false)
  walker.move(-x, -1)
  assert.equal(swing(1.23), true)
  walker.dispose()
}
const walker = await makeWalker([])
assert.equal(walker.slide('D-S', 1), true)
walker.move(0, .59)
assert.equal(walker.slide('D-S', 0), false)
walker.move(0, .55)
assert.equal(walker.slide('D-S', 0), true)
walker.dispose()

// Two real gripper meshes, different live poses, isolated controls and Rapier worlds.
const first = JSON.parse(read('scene/plugins/gripper.json'))
const second = { ...first, id: 'CART-2', mount: 'GRID-0-8', stream: '/ws/robots/CART-2', command: '/api/robots/CART-2/cmd' }
globalThis.__PLUGINS__ = [first, second]
globalThis.__CONTRACT_SHA__ = createHash('sha256').update(read('contract/parts.json')).digest('hex')
const { addRobot, cartControls } = await import('../web/src/plugins.ts')
const carts = []
for (const robot of [first, second]) {
  const cart = await addRobot(scene, { loadAsync: async () => ({ scene: await load(read('artifacts/'+robot.asset)) }) },
    robot, 37, message => assert.equal(message, ''))
  const replay = read('artifacts/replay.jsonl').toString().trim().split('\n').map(decode)
  const pose = robot === first ? replay[0] : replay.find(f => f.joints.crank > 1.59999)
  sockets.at(-1).sendFrame({ ...pose, target: robot === first ? 0 : 1.6 })
  cart.facility(live, true)
  cart.update(.02)
  carts.push(cart)
}
let focus = second.id
const controls = cartControls(carts, () => focus)
assert.ok(Math.abs(controls.telemetry().opening-.000598) < .00001)
assert.equal(controls.telemetry().target, 1.6)
const posted = []
globalThis.fetch = async (path, init) => {
  posted.push([path, JSON.parse(init.body).target])
  return { ok: true }
}
controls.drop()
for (const cart of carts) cart.update(.02)
assert.ok(controls.telemetry().blockHeight > 0)
await controls.command(.42)
focus = first.id
assert.equal(controls.telemetry().target, 0)
assert.ok(Math.abs(controls.telemetry().opening-.05) < .00001)
assert.equal(controls.telemetry().blockHeight, null)
await controls.command(.73)
assert.deepEqual(posted, [[second.command, .42], ['/cmd', .73]])
for (const cart of carts) cart.dispose()
assert.equal(intervals.size+timers.size, 0)
