import * as T from 'three/webgpu'
import { mix, color, normalWorld } from 'three/tsl'
import type { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import spec from '../../contract/parts.json' with { type: 'json' }
import { assetUrl } from './assets.ts'
import { makeDrop } from './drop.ts'
import { mount, metrics, type Facility, type Plugin, type Robot, type Sensor } from './layout.ts'
import { commands, decode, subscribe, type Link, type State } from './stream.ts'

declare const __CONTRACT_SHA__: string
declare const __PLUGINS__: Plugin[]
export const plugins: Plugin[] = import.meta.env?.VITE_ARTIFACT_PLUGINS
  ? JSON.parse(import.meta.env.VITE_ARTIFACT_PLUGINS) : __PLUGINS__
export const robots = plugins.filter(p => p.type === 'robot')
export const sensors = plugins.filter(p => p.type === 'sensor')

function block(scene: T.Object3D, size: number[], at: number[], color: number) {
  const mesh = new T.Mesh(new T.BoxGeometry(size[0], size[1], size[2]),
    new T.MeshStandardMaterial({ color, metalness: .4, roughness: .35 }))
  mesh.position.fromArray(at)
  mesh.castShadow = mesh.receiveShadow = true
  scene.add(mesh)
  return mesh
}

export function strip(scene: T.Scene, plugin: Sensor) {
  const point = mount(plugin)
  const [x, y, z] = point.at
  const group = new T.Group()
  const above = point.kind === 'rack-top' || point.kind === 'floor-grid'
  group.position.set(x, z+(above ? .018 : -.018), -y)
  if (above) group.rotation.z = Math.PI
  if (point.kind === 'rack-door') {
    group.position.x -= Math.sign(x)*.028
    group.rotation.set(Math.PI/2, 0, -Math.sign(x)*Math.PI/2, 'XZY')
  }
  scene.add(group)
  if (point.kind === 'rack-door') {
    const door = scene.getObjectByProperty('name', point.parent+'-door')
    if (!door) throw Error('Missing hinged mount for ' + point.id)
    door.attach(group)
  }
  const length = plugin.pitch * plugin.racks.length
  block(group, [.034, .018, length], [0, 0, 0], 0x384145)
  const diodes = plugin.racks.map((id, i) => {
    const marker = block(group, [.02, .012, .034], [0, -.012, (i+.5)*plugin.pitch-length/2], 0x222222)
    return { id, marker }
  })
  return (f: Facility) => {
    for (const { id, marker } of diodes) {
      const range = plugin.metric === 'outletC' ? { min: 24, max: 40 } : metrics[plugin.metric]
      const value = f.racks[id][plugin.metric] * (plugin.metric === 'utilisation' ? 100 : 1)
      marker.material.emissive.setHSL(.47 - .43*T.MathUtils.clamp((value-range.min)/(range.max-range.min), 0, 1), .9, .5)
    }
  }
}

function cart(scene: T.Scene, robot: Robot) {
  const [x, y, z] = mount(robot).at
  const base = new T.Group()
  base.position.set(x, z, -y)
  scene.add(base)
  for (const h of [.15, robot.deck-.022]) block(base, [.72, .044, .52], [0, h, 0], 0x687579)
  for (const a of [-.31, .31]) for (const b of [-.21, .21]) {
    block(base, [.032, robot.deck-.17, .032], [a, robot.deck/2+.06, b], 0xadb8bf)
    const wheel = new T.Mesh(new T.CylinderGeometry(.065, .065, .04, 24),
      new T.MeshStandardMaterial({ color: 0x121518 }))
    wheel.rotation.z = Math.PI / 2
    wheel.position.set(a, .065, b)
    base.add(wheel)
  }
  const deck = new T.Group()
  deck.position.y = robot.deck
  base.add(deck)
  return deck
}

function gripper(group: T.Group) {
  const nodes = new Map<string, T.Object3D>()
  const pads: T.Mesh[] = []
  let ao = false
  for (const part of spec.parts) {
    const { glb } = part
    const node = group.getObjectByName(glb)
    const [x, y, z] = part.origin
    if (!node || node.userData.id !== part.id || node.userData.contract_sha256 !== __CONTRACT_SHA__ ||
        node.position.distanceTo(new T.Vector3(x, z, -y)) > 1e-6) throw Error('Stale part ' + part.id)
    nodes.set(part.id, node)
    node.traverse(child => {
      if (!(child instanceof T.Mesh)) return
      const base = child.material as T.MeshStandardMaterial
      ao ||= !!base.aoMap
      if (base.name === 'rubber') pads.push(child)
      if (part.id === 'crank' && base.name === 'amber') {
        const mat = new T.MeshStandardNodeMaterial()
        mat.colorNode = mix(color(0xe96810), color(0xffa829), normalWorld.y.mul(.5).add(.5))
        mat.roughness = base.roughness
        mat.metalness = base.metalness
        mat.aoMap = base.aoMap
        child.material = mat
      }
      child.castShadow = child.receiveShadow = true
    })
  }
  if (pads.length !== 2) throw Error('Missing rubber pads')
  if (!ao && nodes.get('base')!.userData.source !== 'contract preview') throw Error('Missing gripper AO')
  group.updateWorldMatrix(true, true)
  const bounds = pads.map(pad => new T.Box3().setFromObject(pad, true))
  const origin = group.getWorldPosition(new T.Vector3())
  for (let i = 0; i < 2; i++) {
    const part = spec.parts[2+i]
    const pad = part.solids.find(s => s.material === 'rubber')!
    const [x, y, z] = pad.center.map((v, j) => v + part.origin[j])
    const center = bounds[i].getCenter(new T.Vector3()).sub(origin)
    if (center.distanceTo(new T.Vector3(x, z, -y)) > .0002 ||
        Math.abs(bounds[i].getSize(new T.Vector3()).x - pad.size![0]) > .0002) {
      throw Error('Misaligned pad ' + part.id)
    }
  }
  return {
    nodes, ao,
    opening() {
      group.updateWorldMatrix(true, true)
      pads.forEach((pad, i) => bounds[i].setFromObject(pad, true))
      return bounds[1].min.x - bounds[0].max.x
    },
  }
}

export async function addRobot(scene: T.Scene, loader: GLTFLoader, robot: Robot, seed: number,
  problem: (message: string) => void) {
  const deck = cart(scene, robot)
  const { scene: model } = await loader.loadAsync(assetUrl(robot.asset))
  deck.add(model)
  const hand = robot.joints === 'contract/parts.json' ? gripper(model) : null
  const local = hand ? await makeDrop(deck, hand.nodes, seed) : null
  const bindings = typeof robot.joints === 'string' ? spec.joints.map(j => ({ ...j, node: j.part })) : robot.joints
  const drives = bindings.map(({ node, axis: [x, y, z], type, field }) => {
    const obj = model.getObjectByName(node)
    if (!obj) throw Error('Unknown joint node ' + node)
    return { obj, axis: new T.Vector3(x, z, -y), type, field, start: obj.position.clone(), rotation: obj.quaternion.clone() }
  })
  type Pose = { t: number; source: string; joints: Record<string, number>; target?: number }
  const parse = (line: string): Pose => {
    if (hand) return decode(line)
    const p = JSON.parse(line)
    if (!Number.isFinite(p.t) || !['mujoco', 'replay'].includes(p.source) ||
        drives.some(d => !Number.isFinite(p.joints[d.field]))) throw Error('Invalid robot pose')
    return p
  }
  let link: Link = 'Connecting'
  let pose: Pose | undefined
  let target: number | null = null
  let facilityLive = false
  const shared = robot.stream === '/ws/state'
  const endpoint = robot.command
  const writable = () => !!hand && !!endpoint && (endpoint === '/cmd') === shared &&
    link === 'Live' && (!shared || facilityLive) && target !== null
  const queue = commands(writable, problem, endpoint)
  const close = subscribe({ ...robot, parse, hz: robot.hz ?? spec.solver.stream_hz, offset: 1 },
    state => {
      pose = state
      if (!shared && !queue.busy()) target = state.target ?? state.joints.crank ?? null
    }, value => { link = value }, problem)
  let snapshot = { contacts: 0, state: null as State | null, opening: 0 }
  return {
    robot, deck, local, hand,
    link: () => link,
    facility(frame: Facility, live: boolean) {
      facilityLive = live
      if (shared && !queue.busy()) target = frame.target
    },
    command(value: number) {
      if (!writable()) return
      target = value
      return queue.command(value)
    },
    telemetry() {
      return {
        lastState: snapshot.state, opening: snapshot.opening, robotLink: link,
        browserContacts: snapshot.contacts, colliderX: local?.positions() ?? [],
        blockHeight: local?.height() ?? null, target: writable() ? target : null,
      }
    },
    update(dt: number) {
      if (pose) for (const { obj, type, start, rotation, axis, field } of drives) {
        const value = pose.joints[field]
        if (type === 'hinge') obj.quaternion.setFromAxisAngle(axis, value).multiply(rotation)
        else obj.position.copy(start).addScaledVector(axis, value)
      }
      const contacts = local?.step(dt) ?? 0
      snapshot = {
        contacts, state: hand && pose ? pose as State : null,
        opening: hand?.opening() ?? 0,
      }
      return snapshot
    },
    dispose() { link = 'Offline'; close(); local?.dispose() },
  }
}

export function cartControls(carts: Awaited<ReturnType<typeof addRobot>>[], focus: () => string) {
  const byId = new Map(carts.map(cart => [cart.robot.id, cart]))
  const selected = () => byId.get(focus())
  return {
    selected,
    command: (value: number) => selected()?.command(value),
    drop: () => selected()?.local?.drop(),
    telemetry: () => selected()?.telemetry(),
  }
}
