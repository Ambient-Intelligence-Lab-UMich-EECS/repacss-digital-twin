import * as T from 'three/webgpu'
import { color, mix, normalWorld } from 'three/tsl'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js'
import { MeshoptDecoder } from 'meshoptimizer/decoder'
import { MeshBVH, acceleratedRaycast } from 'three-mesh-bvh'
import spec from '../../contract/parts.json'
import { makeDrop } from './drop'
import { connect, params, type Link, type State } from './stream'

declare const __CONTRACT_SHA__: string

export type Twin = {
  ready: boolean
  backend: 'WebGPU' | 'WebGL2' | 'Starting'
  lastState: State | null
  fps: number
  opening: number
  browserContacts: number
  asset: string
  hovered: string
  seed: number
}
declare global {
  interface Window { __twin: Twin }
}

export const initial: Twin = {
  ready: false, backend: 'Starting', lastState: null, fps: 0, opening: 0,
  browserContacts: 0, asset: '', hovered: '', seed: Number(params.get('seed') || 37),
}

function studio(scene: T.Scene) {
  scene.background = new T.Color(0xe6ecef)
  const key = new T.DirectionalLight(0xfff7e7, 3.1)
  key.position.set(-0.16, 0.32, 0.17)
  key.castShadow = true
  Object.assign(key.shadow.camera, {
    left: -0.19, right: 0.19, top: 0.19, bottom: -0.19, near: 0.02, far: 1,
  })
  key.shadow.camera.updateProjectionMatrix()
  key.shadow.mapSize.set(1024, 1024)
  key.shadow.bias = -0.0003
  key.shadow.normalBias = 0.0002
  const rim = new T.DirectionalLight(0xbad9ff, 2.1)
  rim.position.set(0.1, 0.15, -0.12)
  const floor = new T.Mesh(new T.PlaneGeometry(3, 3),
    new T.MeshStandardMaterial({ color: 0xbfcbd0, roughness: 1 }))
  floor.rotation.x = -Math.PI / 2
  floor.position.y = -0.0002
  floor.receiveShadow = true
  const grid = new T.GridHelper(1, 50, 0x718891, 0x91a6af)
  grid.material.transparent = true
  grid.material.opacity = 0.35
  grid.position.y = -0.0001
  scene.add(key, rim, new T.HemisphereLight(0xffffff, 0xb7c7ce, 1.75), floor, grid)
}

function parts(group: T.Group) {
  const nodes = new Map<string, T.Object3D>()
  const meshes: T.Mesh<T.BufferGeometry, T.MeshStandardMaterial | T.MeshStandardNodeMaterial>[] = []
  for (const part of spec.parts) {
    const node = group.getObjectByName(part.glb)
    const [x, y, z] = part.origin
    if (!node || node.userData.id !== part.id || node.userData.contract_sha256 !== __CONTRACT_SHA__ ||
        node.position.distanceTo(new T.Vector3(x, z, -y)) > 1e-6) {
      throw Error('Check the GLB mapping and pivot for ' + part.id)
    }
    nodes.set(part.id, node)
    node.traverse(child => {
      if (!(child instanceof T.Mesh)) return
      const base = child.material as T.MeshStandardMaterial
      if (part.id === 'crank' && base.name === 'amber') {
        const mat = new T.MeshStandardNodeMaterial()
        mat.colorNode = mix(color(0xe96810), color(0xffa829), normalWorld.y.mul(0.5).add(0.5))
        mat.roughness = base.roughness
        mat.metalness = base.metalness
        mat.aoMap = base.aoMap
        child.material = mat
      } else {
        child.material = base.clone()
      }
      child.castShadow = child.receiveShadow = true
      child.geometry.boundsTree = new MeshBVH(child.geometry)
      child.raycast = acceleratedRaycast
      child.userData.part = part.display
      meshes.push(child)
    })
  }
  return { nodes, meshes }
}

export async function start(canvas: HTMLCanvasElement, update: (state: Twin) => void,
  status: (link: Link) => void, problem: (message: string) => void) {
  const info = window.__twin = { ...initial } as Twin
  const renderer = new T.WebGPURenderer({
    canvas, antialias: true, forceWebGL: params.get('renderer') === 'webgl2',
  })
  await renderer.init()
  if ('isWebGPUBackend' in renderer.backend) info.backend = 'WebGPU'
  else if ('isWebGLBackend' in renderer.backend) info.backend = 'WebGL2'
  else throw Error('Unknown renderer backend')
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  renderer.shadowMap.enabled = true
  renderer.toneMapping = T.ACESFilmicToneMapping
  const scene = new T.Scene()
  studio(scene)
  const camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.001, 3)
  camera.position.set(0.165, 0.259, 0.33)
  camera.lookAt(0, 0.044, 0)
  function resize() {
    const width = canvas.clientWidth
    const height = Math.max(1, canvas.clientHeight)
    const aspect = width / height
    const half = Math.max(0.092, 0.119 / aspect)
    camera.left = -half * aspect
    camera.right = half * aspect
    camera.top = half
    camera.bottom = -half
    camera.updateProjectionMatrix()
    renderer.setSize(width, height, false)
  }
  resize()
  const ktx2 = new KTX2Loader().detectSupport(renderer)
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).setKTX2Loader(ktx2)
  const model = await loader.loadAsync('/assets/gripper.opt.glb')
  const { nodes, meshes } = parts(model.scene)
  scene.add(model.scene)
  info.asset = nodes.get('base')!.userData.source
  const local = await makeDrop(scene, nodes, info.seed)
  const observer = new ResizeObserver(resize)
  observer.observe(canvas)
  const ray = new T.Raycaster()
  ray.firstHitOnly = true
  const pointer = new T.Vector2()
  let pointing = false
  function move(event: PointerEvent) {
    const rect = canvas.getBoundingClientRect()
    pointer.set((event.clientX - rect.left) / rect.width * 2 - 1,
      1 - (event.clientY - rect.top) / rect.height * 2)
    pointing = true
  }
  function leave() { pointing = false }
  canvas.addEventListener('pointermove', move)
  canvas.addEventListener('pointerleave', leave)

  const drives = spec.joints.map(joint => {
    const node = nodes.get(joint.part)!
    const [x, y, z] = joint.axis
    return { joint, node, axis: new T.Vector3(x, z, -y), origin: node.position.clone() }
  })
  const left = new T.Box3()
  const right = new T.Box3()
  let next: State | null = null
  const feed = connect(state => { next = state }, status, problem)
  let last = performance.now()
  let sample = last
  let ui = 0
  let count = 0
  let request = 0
  function draw(now: number) {
    if (next) {
      for (const { joint, node, axis, origin } of drives) {
        const value = next.joints[joint.field as keyof State['joints']]
        if (joint.type === 'hinge') node.quaternion.setFromAxisAngle(axis, value)
        else node.position.copy(origin).addScaledVector(axis, value)
      }
      left.setFromObject(nodes.get('finger_left')!)
      right.setFromObject(nodes.get('finger_right')!)
      info.opening = right.min.x - left.max.x
      info.lastState = next
      next = null
    }
    info.browserContacts = local.step((now - last) / 1000)
    last = now
    if (pointing || info.hovered) {
      ray.setFromCamera(pointer, camera)
      const name = pointing ? ray.intersectObjects(meshes, false)[0]?.object.userData.part || '' : ''
      if (name !== info.hovered) {
        info.hovered = name
        for (const mesh of meshes) {
          mesh.material.emissive.setHex(mesh.userData.part === name ? 0x236b87 : 0)
        }
      }
    }
    renderer.render(scene, camera)
    info.ready = info.lastState !== null
    count++
    if (now - sample >= 500) {
      info.fps = Math.round(count * 1000 / (now - sample))
      sample = now
      count = 0
    }
    if (now - ui > 90) {
      update({ ...info })
      ui = now
    }
    request = requestAnimationFrame(draw)
  }
  request = requestAnimationFrame(draw)
  return {
    command: feed.command,
    drop: local.drop,
    dispose() {
      cancelAnimationFrame(request)
      feed.close()
      observer.disconnect()
      canvas.removeEventListener('pointermove', move)
      canvas.removeEventListener('pointerleave', leave)
      local.dispose()
      ktx2.dispose()
      scene.traverse(obj => {
        if (obj instanceof T.Mesh || obj instanceof T.GridHelper) {
          obj.geometry.dispose()
          obj.material.dispose()
        }
      })
      renderer.dispose()
    },
  }
}
