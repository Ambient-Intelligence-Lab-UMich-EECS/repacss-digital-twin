import * as T from 'three/webgpu'
import { color, mix, uniform } from 'three/tsl'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js'
import { MeshBVH } from 'three-mesh-bvh'
import { MeshoptDecoder } from 'meshoptimizer/decoder'
import { assetUrl, hallFile } from './assets.ts'
import { layout, racks, fraction, type Facility, type Metric, type View } from './layout.ts'
import { addRobot, cartControls, activeRobots, sensors, strip } from './plugins.ts'
import type { SensorSettings, SensorState } from './sensors.ts'
import { makeWalker } from './navigation.ts'
import { doorCorners, rackPicker } from './picking.ts'
import { doorState, facilityChannel, params, subscribe, type Link, type State } from './stream.ts'

declare const __LAYOUT_SHA__: string
export type Twin = {
  ready: boolean
  backend: 'WebGPU' | 'WebGL2' | 'Starting'
  lastState: State | null
  lastFacility: Facility | null
  link: Link
  robotLink: Link
  fps: number
  opening: number
  browserContacts: number
  colliderX: number[]
  blockHeight: number | null
  asset: string
  seed: number
  target: number | null
  view: View
  selected: string
  sensorId: string
  sensorStates: Record<string, SensorState>
  player: { x: number; y: number; heading: number }
  metric: Metric | null
  overlay: Record<string, number>
  hovered: string
  locked: boolean
  textures: { hall: boolean; robot: boolean }
  focus: string
  doorCorners?: number[][]
}
declare global {
  interface Window { __twin: Twin }
}
export const initial: Twin = {
  ready: false, backend: 'Starting', lastState: null, lastFacility: null, fps: 0, opening: 0,
  link: 'Connecting', robotLink: 'Connecting', asset: '', seed: Number(params.get('seed') || 37),
  browserContacts: 0, colliderX: [], blockHeight: null, target: null, hovered: '', locked: false,
  view: 'orbit', selected: racks[0].id, player: { x: 0, y: -2.6, heading: 0 }, metric: null,
  sensorId: sensors[0]?.id ?? '', sensorStates: {},
  overlay: {}, textures: { hall: false, robot: false }, focus: '',
}

const point = ([x, y, z]: number[]) => new T.Vector3(x, z, -y)
const photo = params.get('camera') === 'IMG_7624'
const speed = 1.75

// S is the backward movement key for the entire Walk view, including before pointer lock.
export function sensorShortcut(event: KeyboardEvent, view: View) {
  return view !== 'walk' && event.code === 'KeyS' && !event.repeat && !event.metaKey &&
    !event.ctrlKey && !event.altKey && !event.isComposing
}

// The orbit target can be 22 m away. From inside the hall even the room
// diagonal is under 17 m. The plan looks straight down from 16 m.
export const clipping = {
  orbit: { near: .2, far: 40 },
  walk: { near: .08, far: 20 },
  robot: { near: .05, far: 20 },
  plan: { near: 10, far: 18 },
}

function lighting(scene: T.Scene, renderer: T.WebGPURenderer) {
  scene.background = new T.Color(0x171e23)
  const env = new RoomEnvironment()
  const pmrem = new T.PMREMGenerator(renderer)
  const reflection = pmrem.fromScene(env)
  scene.environment = reflection.texture
  scene.environmentIntensity = .62
  pmrem.dispose()
  env.dispose()
  const key = new T.DirectionalLight(0xfff8e8, 1.25)
  key.position.set(3, 8, 4)
  key.castShadow = true
  Object.assign(key.shadow.camera, { left: -8, right: 8, top: 8, bottom: -8, near: .2, far: 24 })
  key.shadow.camera.updateProjectionMatrix()
  key.shadow.mapSize.set(2048, 2048)
  // One shadow texel along the normal, plus a small depth offset.
  key.shadow.normalBias = 16 / key.shadow.mapSize.x
  key.shadow.bias = -.00025
  scene.add(key, new T.HemisphereLight(0xfffbf1, 0xd8cfc1, 1.4))
  for (const z of [-2.4, -.8, .8, 2.4]) {
    const led = new T.PointLight(0xfff5e2, 3.8, 4.4, 1.65)
    led.position.set(0, 2.12, z)
    scene.add(led)
  }
  return reflection
}

// The GLB contains a flat sheet of individual hexagonal rings. Rasterise the
// actual triangles once so the GPU can filter their coverage at every scale.
export function grille(geometry: T.BufferGeometry, anisotropy: number) {
  geometry.computeBoundingBox()
  const bounds = geometry.boundingBox!
  const size = bounds.getSize(new T.Vector3())
  const center = bounds.getCenter(new T.Vector3())
  const canvas = document.createElement('canvas')
  canvas.width = 1024
  canvas.height = 4096
  const ctx = canvas.getContext('2d')!
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.fillStyle = 'white'
  const position = geometry.getAttribute('position')
  const index = geometry.getIndex()
  ctx.beginPath()
  for (let i = 0; i < (index?.count ?? position.count); ++i) {
    const vertex = index?.getX(i) ?? i
    const x = (bounds.max.z - position.getZ(vertex)) * canvas.width / size.z
    const y = (bounds.max.y - position.getY(vertex)) * canvas.height / size.y
    if (i % 3 === 0) ctx.moveTo(x, y)
    else ctx.lineTo(x, y)
  }
  ctx.fill()
  const mask = new T.CanvasTexture(canvas)
  mask.anisotropy = anisotropy
  const plane = new T.PlaneGeometry(size.z, size.y).rotateY(Math.PI/2).translate(center.x, center.y, center.z)
  // Use the original openings when picking through a hinged door.
  return { plane, mask, picking: new MeshBVH(geometry) }
}

function overlays(scene: T.Scene) {
  const { width, depth, height } = layout.rack
  const geometry = new T.BoxGeometry(depth+.026, height+.012, width-.004)
  const outline = new T.LineSegments(new T.EdgesGeometry(geometry), new T.LineBasicMaterial({ color: 0x56ffda }))
  // Clear the side panels and door handles without sharing their depth.
  outline.scale.set(1.006, 1.006, (width+.006)/(width-.004))
  scene.add(outline)
  const surfaces = racks.map(rack => {
    const level = uniform(0)
    const material = new T.MeshBasicNodeMaterial()
    material.colorNode = mix(color(0x34669c), color(0xff9f49), level)
    material.transparent = true
    material.opacity = .62
    material.depthWrite = false
    material.toneMapped = false
    const box = new T.Mesh(geometry, material)
    box.position.copy(point(rack.at))
    box.position.y = height/2
    box.userData.id = rack.id
    box.updateMatrixWorld()
    scene.add(box)
    return { box, level }
  })
  return {
    apply(info: Twin) {
      const values: Record<string, number> = {}
      for (const { box, level } of surfaces) {
        const id = box.userData.id
        if (id === info.selected) outline.position.copy(box.position)
        box.visible = !!info.metric && info.view !== 'robot' && !photo
        if (info.metric && info.lastFacility) {
          level.value = fraction(info.lastFacility.racks[id], info.metric)
          values[id] = level.value
        }
      }
      outline.visible = !photo && info.view !== 'robot' && !info.sensorId
      info.overlay = values
    },
  }
}

export async function start(canvas: HTMLCanvasElement, update: (state: Twin) => void, problem: (text: string) => void,
  sensorLabel: HTMLElement) {
  const info: Twin = window.__twin = { ...initial, textures: { hall: false, robot: false } }
  const renderer = new T.WebGPURenderer({
    canvas, antialias: true, forceWebGL: params.get('renderer') === 'webgl2',
  })
  await renderer.init()
  if ('isWebGPUBackend' in renderer.backend) info.backend = 'WebGPU'
  else if ('isWebGLBackend' in renderer.backend) info.backend = 'WebGL2'
  else throw Error('Unknown renderer backend')
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFShadowMap
  renderer.toneMapping = T.ACESFilmicToneMapping
  const scene = new T.Scene()
  const reflection = lighting(scene, renderer)
  const perspective = new T.PerspectiveCamera(45, 1, clipping.orbit.near, clipping.orbit.far)
  const plan = new T.OrthographicCamera(-5, 5, 6, -6, clipping.plan.near, clipping.plan.far)
  plan.up.set(0, 0, -1)
  plan.position.set(0, 16, 0)
  plan.lookAt(0, 0, 0)
  const orbit = new OrbitControls(perspective, canvas)
  orbit.maxPolarAngle = Math.PI * .49
  orbit.minDistance = .35
  orbit.maxDistance = 22
  orbit.enableDamping = true
  const ktx2 = new KTX2Loader().detectSupport(renderer)
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).setKTX2Loader(ktx2)
  const [model, walker] = await Promise.all([loader.loadAsync(assetUrl(hallFile)), makeWalker(activeRobots)])
  const hall = model.scene
  if (hall.userData.layout_sha256 !== __LAYOUT_SHA__) throw Error('Rebuild the hall after a layout change')
  info.asset = hall.userData.source
  scene.add(hall)
  const layers: T.Object3D[] = []
  const walls: T.Object3D[] = []
  const doors: { node: T.Object3D; origin: T.Vector3; rotation: T.Quaternion; progress: number }[] = []
  const anisotropy = T.MathUtils.clamp(renderer.getMaxAnisotropy(), 1, 4)
  let perforations: ReturnType<typeof grille> | undefined
  hall.traverse(obj => {
    const { layer } = obj.userData
    if (layer === 'shell' || layer === 'overhead') layers.push(obj)
    if (layer === 'wall') walls.push(obj)
    if (layer === 'sliding' || layer === 'hinged') {
      doors.push({ node: obj, origin: obj.position.clone(), rotation: obj.quaternion.clone(), progress: 0 })
    }
    if (!(obj instanceof T.Mesh)) return
    const mat = obj.material as T.MeshStandardMaterial
    if (mat.name.startsWith('concrete')) info.textures.hall = !!mat.map && !!mat.normalMap
    for (const map of [mat.map, mat.normalMap, mat.aoMap]) {
      if (map && map.mipmaps.length > 1) map.anisotropy = anisotropy
    }
    if (mat.name === 'mesh') {
      perforations ??= grille(obj.geometry, anisotropy)
      obj.geometry = perforations.plane
      obj.raycast = perforations.picking.raycastObject3D.bind(perforations.picking, obj)
      mat.alphaMap = perforations.mask
      mat.alphaToCoverage = true
    }
    if (mat.name === 'smoke') mat.depthWrite = false
    obj.castShadow = !['tile', 'white', 'smoke', 'panel', 'strip', 'mesh'].includes(mat.name) &&
      !mat.name.startsWith('white') && !['shell', 'wall', 'overhead'].includes(obj.parent?.userData.layer ?? layer)
    obj.receiveShadow = true
  })
  if (!info.textures.hall) throw Error('KTX2 floor textures did not load')
  const heat = overlays(scene)
  const strips = new Map(sensors.map(sensor => [sensor.id, strip(scene, sensor)]))
  info.sensorStates = Object.fromEntries([...strips].map(([id, sensor]) => [id, sensor.state]))
  const carts = await Promise.all(activeRobots.map(r => addRobot(scene, loader, r, info.seed, problem)))
  const defaultCart = carts.find(c => c.robot.command === '/cmd' && c.hand) ?? carts.find(c => c.hand)
  const controls = cartControls(carts, () => info.focus)
  const pickRack = rackPicker(scene)
  const doorsState = doorState()
  const { isOpen } = doorsState
  const stop = subscribe(facilityChannel, state => {
    info.lastFacility = state
    doorsState.receive(state)
    for (const cart of carts) cart.facility(state, info.link === 'Live')
    for (const refresh of strips.values()) refresh(state)
    heat.apply(info)
  }, value => {
    info.link = value
    if (value !== 'Live' && info.lastFacility) {
      for (const cart of carts) cart.facility(info.lastFacility, false)
    }
  }, problem)

  function resize() {
    const w = Math.max(1, canvas.clientWidth)
    const h = Math.max(1, canvas.clientHeight)
    const aspect = w/h
    const half = Math.max(layout.room.size[1]/2+.3, (layout.room.size[0]/2+.3)/aspect)
    Object.assign(plan, { left: -half*aspect, right: half*aspect, top: half, bottom: -half })
    plan.updateProjectionMatrix()
    perspective.aspect = aspect
    perspective.updateProjectionMatrix()
    info.doorCorners = undefined
    renderer.setSize(w, h, false)
  }
  resize()
  const observer = new ResizeObserver(resize)
  observer.observe(canvas)
  const keys = new Set<string>()
  let yaw = 0
  let pitch = -.055
  const cursor = new T.Vector2()
  const down = new T.Vector2()
  const camera = () => info.view === 'plan' ? plan : perspective
  const publish = () => update({ ...info })
  let flight: { eye: T.Vector3; target: T.Vector3; start: number } | undefined
  let lastSensor = info.sensorId
  let closeUp = false
  orbit.addEventListener('start', () => { flight = undefined })
  function syncFocus() {
    const cart = controls.selected()
    Object.assign(info, controls.telemetry())
    info.textures.robot = !!cart?.hand?.ao
    info.ready = !!info.lastFacility && (!cart?.hand || !!info.lastState)
  }
  function view(value: View, focus = defaultCart?.robot.id || '') {
    flight = undefined
    closeUp = false
    orbit.maxPolarAngle = Math.PI * .49
    keys.clear()
    if (document.pointerLockElement === canvas) document.exitPointerLock()
    info.view = value
    if (value === 'robot') info.sensorId = ''
    info.focus = focus
    syncFocus()
    info.hovered = ''
    orbit.enabled = value === 'orbit'
    for (const object of layers) {
      object.visible = object.userData.layer === 'shell' ? value === 'walk' || value === 'robot' : value !== 'plan'
    }
    perspective.fov = photo ? layout.camera.verticalFov : value === 'walk' ? 74 : 45
    if (value !== 'plan') Object.assign(perspective, clipping[value])
    if (value === 'orbit') {
      orbit.target.set(0, 1, 0)
      perspective.position.set(6.4, 5.7, 7.6)
      orbit.update()
    } else if (value === 'robot') {
      const cart = controls.selected()!
      const base = cart.deck.getWorldPosition(new T.Vector3())
      perspective.position.copy(base).add(new T.Vector3(.165, .259, .33))
      perspective.lookAt(base.add(new T.Vector3(0, .044, 0)))
    }
    perspective.updateProjectionMatrix()
    heat.apply(info)
    publish()
  }
  view(photo ? 'walk' : params.get('view') === 'robot' && defaultCart ? 'robot' : 'orbit')
  function locateSensor(id: string) {
    const sensor = strips.get(id)
    if (!sensor) return
    if (!sensor.group.visible) sensor.configure({ visible: true })
    const eye = camera().position.clone()
    const target = info.view === 'orbit' ? orbit.target.clone() : info.view === 'plan'
      ? new T.Vector3() : perspective.getWorldDirection(new T.Vector3()).add(eye)
    if (info.view !== 'orbit') view('orbit')
    info.sensorId = lastSensor = id
    orbit.maxPolarAngle = Math.PI * .98
    closeUp = true
    flight = { eye, target, start: performance.now() }
    heat.apply(info)
    publish()
  }
  function toggleSensors() {
    if (info.view === 'robot') view('orbit')
    info.sensorId = info.sensorId ? '' : lastSensor
    if (!info.sensorId && closeUp) view('orbit')
    heat.apply(info)
    publish()
  }
  function configureSensor(change: Partial<SensorSettings>) {
    const sensor = strips.get(info.sensorId)
    if (!sensor) return
    sensor.configure(change)
    if (change.visible === false && closeUp) view('orbit')
    if ((change.mount || change.visible) && sensor.group.visible) locateSensor(info.sensorId)
    else publish()
  }
  function select(id: string) {
    if (info.sensorId) toggleSensors()
    info.selected = id
    heat.apply(info)
    publish()
  }
  function pick(event: PointerEvent) {
    const rect = canvas.getBoundingClientRect()
    if (document.pointerLockElement === canvas) cursor.set(0, 0)
    else cursor.set((event.clientX-rect.left)/rect.width*2-1, 1-(event.clientY-rect.top)/rect.height*2)
    return pickRack(camera(), cursor)
  }
  function move(event: PointerEvent) {
    if (info.view === 'robot') return
    if (document.pointerLockElement === canvas) {
      yaw -= event.movementX*.0022
      pitch = T.MathUtils.clamp(pitch-event.movementY*.0022, -1.48, 1.48)
    } else info.hovered = pick(event)
  }
  function press(event: PointerEvent) { down.set(event.clientX, event.clientY) }
  function release(event: PointerEvent) {
    if (event.button || info.view === 'robot' || down.distanceTo(new T.Vector2(event.clientX, event.clientY)) > 5) return
    const id = pick(event)
    if (strips.has(id)) return locateSensor(id)
    if (id) select(id)
    if (info.view === 'walk' && !document.pointerLockElement) {
      Promise.resolve(canvas.requestPointerLock()).catch(() => problem('Mouse look needs pointer lock. Click the view to retry.'))
    }
  }
  function keydown(event: KeyboardEvent) {
    if (!photo && strips.size && sensorShortcut(event, info.view)) {
      toggleSensors()
      return
    }
    if (info.view !== 'walk' || (event.target instanceof HTMLInputElement)) return
    keys.add(event.code)
  }
  const events = new AbortController()
  const options = { signal: events.signal }
  canvas.addEventListener('pointermove', move, options)
  canvas.addEventListener('pointerdown', press, options)
  canvas.addEventListener('pointerup', release, options)
  canvas.addEventListener('pointerleave', () => { info.hovered = '' }, options)
  window.addEventListener('keydown', keydown, options)
  window.addEventListener('keyup', event => keys.delete(event.code), options)
  window.addEventListener('blur', () => keys.clear(), options)
  document.addEventListener('pointerlockchange', () => {
    info.locked = document.pointerLockElement === canvas
    keys.clear()
  }, options)

  function walk(dt: number) {
    if (photo) {
      perspective.position.copy(point(layout.camera.eye))
      perspective.lookAt(point(layout.camera.look))
      info.doorCorners ??= doorCorners(perspective, doors.filter(d => d.node.userData.parent === 'D-N').map(d => d.node))
      return
    }
    const fwd = Number(keys.has('KeyW')) - Number(keys.has('KeyS'))
    const strafe = Number(keys.has('KeyD')) - Number(keys.has('KeyA'))
    const scale = speed*dt / Math.max(1, Math.hypot(fwd, strafe))
    const p = fwd || strafe ? walker.move((strafe*Math.cos(yaw) - fwd*Math.sin(yaw))*scale,
      -(fwd*Math.cos(yaw) + strafe*Math.sin(yaw))*scale) : walker.position()
    perspective.position.set(p.x, 1.55, p.z)
    perspective.rotation.set(pitch, yaw, 0, 'YXZ')
    info.player = { x: p.x, y: -p.z, heading: -yaw }
  }
  const centre = new T.Vector3()
  const proposed = new T.Quaternion()
  const vertical = new T.Vector3(0, 1, 0)
  function animateDoors(dt: number) {
    for (const door of doors) {
      const { node, origin, rotation } = door
      const { parent, layer } = node.userData
      const open = isOpen(parent)
      const next = T.MathUtils.clamp(door.progress+(open ? 1 : -1)*dt*1.9, 0, 1)
      if (door.progress === next) continue
      const k = T.MathUtils.smoothstep(next, 0, 1)
      if (layer === 'sliding') {
        if (!walker.slide(parent, k)) continue
        node.position.x = origin.x*(1+2*k)
      } else {
        proposed.setFromAxisAngle(vertical, -k*1.23).premultiply(rotation)
        centre.set(0, 0, -layout.rack.width/2).applyQuaternion(proposed).add(origin)
        if (!walker.hinge(parent, centre.x, centre.z, proposed)) continue
        node.quaternion.copy(proposed)
      }
      door.progress = next
    }
  }
  let last = performance.now()
  let sample = last
  let count = 0
  let ui = 0
  let request = 0
  function draw(now: number) {
    const dt = Math.min(.1, (now-last)/1000)
    last = now
    animateDoors(dt)
    const selected = strips.get(info.sensorId)
    if (flight && selected) {
      const t = T.MathUtils.smoothstep(now, flight.start, flight.start+850)
      const pose = selected.pose(perspective.aspect)
      perspective.position.lerpVectors(flight.eye, pose.eye, t)
      orbit.target.lerpVectors(flight.target, pose.target, t)
      if (t === 1) flight = undefined
    }
    if (info.view === 'orbit') orbit.update()
    if (info.view === 'walk') walk(dt)
    for (const wall of walls) {
      const { x, z } = wall.position
      wall.visible = info.view !== 'plan' && (info.view !== 'orbit' ||
        (perspective.position.x-x)*x + (perspective.position.z-z)*z < 0)
    }
    for (const cart of carts) cart.update(dt)
    for (const sensor of strips.values()) sensor.pulse(!photo && sensor === selected, now)
    syncFocus()
    renderer.render(scene, camera())
    // Project after rendering so the label follows both the camera and moving hinges.
    let showLabel = !photo && !!selected?.group.visible
    if (showLabel && selected) {
      const { x, y, z } = selected.group.getWorldPosition(centre).project(camera())
      showLabel = z >= -1 && z <= 1 && Math.abs(x) < 1 && Math.abs(y) < 1
      sensorLabel.style.left = (1+x)*50+'%'
      sensorLabel.style.top = (1-y)*50+'%'
    }
    sensorLabel.style.visibility = showLabel ? 'visible' : 'hidden'
    count++
    if (now-sample >= 500) {
      info.fps = Math.round(count*1000/(now-sample))
      sample = now
      count = 0
    }
    if (now-ui > 90) { publish(); ui = now }
    request = requestAnimationFrame(draw)
  }
  request = requestAnimationFrame(draw)
  return {
    view, select, isOpen, locateSensor, toggleSensors, configureSensor,
    overlay(value: Metric | null) { info.metric = value; heat.apply(info); publish() },
    command(value: number) {
      void controls.command(value)
      syncFocus()
      publish()
    },
    drop: controls.drop,
    async toggle(id: string) {
      const open = !isOpen(id)
      if (info.link !== 'Live' || info.lastFacility?.target === null) {
        doorsState.local(id, open)
        publish()
        return
      }
      try {
        const response = await fetch('/api/doors/'+id, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ open }), signal: AbortSignal.timeout(2500) })
        if (!response.ok) throw Error('Door command failed')
      } catch (err) { problem(String(err)) }
    },
    dispose() {
      cancelAnimationFrame(request)
      events.abort()
      stop()
      observer.disconnect()
      orbit.dispose()
      walker.dispose()
      carts.forEach(c => c.dispose())
      ktx2.dispose()
      perforations?.mask.dispose()
      reflection.dispose()
      scene.traverse(obj => {
        if (obj instanceof T.Mesh || obj instanceof T.LineSegments) {
          obj.geometry.dispose()
          obj.material.dispose()
        }
      })
      renderer.dispose()
    },
  }
}
