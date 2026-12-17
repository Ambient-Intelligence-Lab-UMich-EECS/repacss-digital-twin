// Run in Node. No renderer, DOM or external services.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { runInNewContext } from 'node:vm'
import * as T from '../web/node_modules/three/build/three.webgpu.js'
import { GLTFLoader } from '../web/node_modules/three/examples/jsm/loaders/GLTFLoader.js'
import { commands, decode, decodeFacility, subscribe } from '../web/src/stream.ts'
import { makeWalker } from '../web/src/navigation.ts'
import { makeDrop } from '../web/src/drop.ts'
import { layout, racks, positions } from '../web/src/layout.ts'

const require = createRequire(new URL('../web/package.json', import.meta.url))
const { MeshoptDecoder } = await import(require.resolve('meshoptimizer'))
const read = path => readFileSync(new URL('../' + path, import.meta.url))
const rows = file => read('artifacts/' + file).toString().trim().split('\n')
const replay = rows('replay.jsonl').map(decode)
const frames = rows('facility.jsonl').map(decodeFacility)
assert.equal(frames[0].racks[racks[0].id].doorOpen, false)
for (const contacts of [[{}], [{ parts: ['base', 'ghost'], depth: 0 }],
  [{ parts: ['base', 'crank'], depth: -1 }], [{ parts: ['base', 'crank'], depth: false }]]) {
  assert.throws(() => decode(JSON.stringify({ ...replay[0], contacts })))
}
assert.throws(() => decode(JSON.stringify({ ...replay[0], joints: { crank: false, left: 0, right: 0 } })))

// Decode the actual meshopt GLBs with Three. Feed its Basis WASM transcoder directly in Node.
const path = 'web/node_modules/three/examples/jsm/libs/basis/basis_transcoder.'
const factory = runInNewContext(read(path+'js').toString()+'\nBASIS', { require, process, __dirname: '.', console })
const basis = await factory({ wasmBinary: read(path+'wasm') })
basis.initializeBasis()
globalThis.self = globalThis
const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).setKTX2Loader({
  isKTX2Loader: true,
  parse(buffer, resolve) {
    const file = new basis.KTX2File(new Uint8Array(buffer))
    assert.ok(file.isValid() && file.startTranscoding())
    const pixels = new Uint8Array(file.getImageTranscodedSizeInBytes(0, 0, 0, 13))
    assert.ok(file.transcodeImage(pixels, 0, 0, 0, 13, 0, -1, -1))
    resolve(new T.DataTexture(pixels, file.getWidth(), file.getHeight()))
    file.close()
    file.delete()
  },
})
async function load(name) {
  const raw = read('artifacts/'+name+'.opt.glb')
  return (await loader.parseAsync(raw.buffer.slice(raw.byteOffset, raw.byteOffset+raw.byteLength), '')).scene
}
// Check the shared 4:3 camera against the approximate end-door corners in IMG_7624.
const up = ([x, y, z]) => new T.Vector3(x, z, -y)
const camera = new T.PerspectiveCamera(layout.camera.verticalFov, 4/3, .012, 55)
camera.position.copy(up(layout.camera.eye))
camera.lookAt(up(layout.camera.look))
camera.updateMatrixWorld()
const end = layout.pod.doors.find(d => d.id === 'D-N').at[1]
for (const [side, z, x, y] of [[-1,2.2,567,210], [1,2.2,657,204], [-1,0,563,317], [1,0,649,324]]) {
  const p = up([side*layout.pod.aisle/2, end, z]).project(camera)
  assert.ok(Math.hypot(400*(1+p.x)-x, 300*(1-p.y)-y) < 12)
}
const hall = await load('hall')
assert.ok(hall.userData.layout_sha256)
const floor = hall.children.find(child => child.userData.part === 'floor')
assert.ok(floor.material.map && floor.material.normalMap)
assert.equal(hall.children.filter(child => child.userData.layer === 'hinged').length, 18)
assert.equal(hall.children.filter(child => child.userData.layer === 'sliding').length, 4)
for (const p of positions) {
  const group = hall.children.find(child => child.userData.ids?.includes(p.id))
  const index = group.userData.ids.indexOf(p.id)
  const mesh = group.isInstancedMesh ? group : group.children[0]
  const matrix = new T.Matrix4()
  mesh.getMatrixAt(index, matrix)
  const [x,y,z] = p.at
  assert.ok(new T.Vector3().setFromMatrixPosition(matrix).distanceTo(new T.Vector3(x,z,-y)) < 1e-5)
}
const model = await load('gripper')
const parts = new Map(model.children.map(c => [c.name, c]))
for (const id of ['finger_left', 'finger_right']) {
  assert.ok(parts.get(id).children.some(c => c.material.name === 'rubber' && c.material.aoMap))
}

const walk = await makeWalker([])
const start = walk.position()
for (let i = 0; i < 100; i++) walk.move(0, -.05)
assert.ok(Math.abs(start.z - walk.position().z - 5) < .001)
assert.ok(Math.abs(walk.move(2, 0).x - .388) < .002)
assert.ok(walk.move(0, -3).z > -3)
walk.doors({ 'D-N': true })
assert.ok(Math.abs(walk.move(0, -10).z + 5.668) < .003) // roll-up door
assert.ok(Math.abs(walk.move(10, 0).x - 4.788) < .003) // east wall
walk.dispose()

const drop = await makeDrop(new T.Group(), parts, 37)
function trial() {
  drop.drop()
  let count
  for (let i = 0; i < 60; i++) count = drop.step(1/120)
  return count
}
assert.equal(trial(), 0)
assert.ok(drop.height() < 0)
parts.get('finger_left').position.x += .0247
parts.get('finger_right').position.x -= .0247
assert.ok(trial() > 0 && drop.height() > .09)
assert.ok(Math.abs(drop.positions()[0] + .0093) < .0001)
drop.dispose()

const posted = []
let reject
globalThis.fetch = async (_, init) => {
  posted.push(JSON.parse(init.body).target)
  assert.ok(init.signal instanceof AbortSignal)
  if (posted.length === 1) return new Promise((_, fail) => { reject = fail })
  return { ok: true }
}
const queue = commands(() => true, () => {})
const first = queue.command(.1)
await queue.command(.2)
await queue.command(1.6)
reject(Error('test request failure'))
await first
assert.deepEqual(posted, [.1, 1.6])
assert.equal(queue.busy(), false)

let socket, timer = 0
const timers = new Map()
globalThis.window = {
  setTimeout(fn) { timers.set(++timer, fn); return timer },
  clearTimeout(id) { timers.delete(id) },
  clearInterval() {},
}
globalThis.document = { documentElement: { hasAttribute: () => false } }
globalThis.location = new URL('http://localhost/')
globalThis.WebSocket = class {
  constructor() { socket = this }
  close() { this.onclose() }
}
globalThis.fetch = () => new Promise(() => {})
const status = []
const stop = subscribe({ stream: '/ws/state', parse: decode }, () => {}, s => status.push(s), assert.fail)
socket.onmessage({ data: JSON.stringify(replay[0]) })
socket.onmessage({ data: JSON.stringify(replay[1]) })
assert.equal(timer, 3)
assert.equal(timers.size, 1)
assert.equal(status.at(-1), 'Live')
timers.get(timer)()
assert.equal(status.at(-1), 'Offline')
stop()

// Run the actual gripper plug-in on its offset cart and measure the two pad meshes.
globalThis.__PLUGINS__ = ['gripper', 'inlet'].map(name => JSON.parse(read('scene/plugins/'+name+'.json')))
const { createHash } = await import('node:crypto')
globalThis.__CONTRACT_SHA__ = createHash('sha256').update(read('contract/parts.json')).digest('hex')
const { addRobot, robots, strip, sensors } = await import('../web/src/plugins.ts')
const world = new T.Scene()
world.add(hall)
const plugin = await addRobot(world, { loadAsync: async () => ({ scene: await load('gripper') }) },
  robots[0], 37, assert.fail)
for (const i of [0, 98, 175]) {
  const frame = replay[i]
  socket.onmessage({ data: JSON.stringify(frame) })
  const result = plugin.update(.02)
  assert.ok(Math.abs(result.opening-(.05-frame.joints.left-frame.joints.right)) < .00001)
}
const door = hall.getObjectByName('R-A01-door')
const children = door.children.length
strip(world, { ...sensors[0], mount: 'R-A01-DOOR', racks: ['R-A01'] })(frames[0])
assert.equal(door.children.length, children + 1)
plugin.dispose()
