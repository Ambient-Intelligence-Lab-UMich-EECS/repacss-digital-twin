import * as T from 'three/webgpu'
import { MeshBVH, acceleratedRaycast } from 'three-mesh-bvh'
import { racks } from './layout.ts'

const rackIds = new Set(racks.map(rack => rack.id))

// Image coordinates of the four outside corners, in the 800 x 600 photo frame.
export function doorCorners(camera: T.Camera, leaves: T.Object3D[]) {
  camera.updateMatrixWorld()
  const bounds = leaves.map(node => new T.Box3().setFromObject(node, true))
    .sort((a, b) => a.min.x-b.min.x)
  return ['max', 'min'].flatMap(edge => bounds.map((box, i) => {
    const p = box.getCenter(new T.Vector3())
    p.x = i ? box.max.x : box.min.x
    p.y = edge === 'max' ? box.max.y : box.min.y
    p.project(camera)
    return [(1+p.x)*400, (1-p.y)*300]
  }))
}

// The loader may put a multi-material node's extras on the parent group.
// Resolve an instance before using its equipment or hinged-door parent.
function rackOf(hit: T.Intersection) {
  for (let obj: T.Object3D | null = hit.object; obj; obj = obj.parent) {
    const meta = obj.userData
    if (meta.sensorId) return meta.sensorId as string
    const index = hit.instanceId
    const id = index === undefined ? meta.id : meta.ids?.[index]
    const parent = index === undefined ? meta.parent : meta.parents?.[index]
    if (rackIds.has(id)) return id as string
    if (rackIds.has(parent)) return parent as string
  }
  return ''
}

export function rackPicker(scene: T.Scene) {
  const ray = new T.Raycaster()
  ray.firstHitOnly = true
  scene.traverse(obj => {
    // Keep Three's instance-aware raycast. Accelerate dense movable grilles.
    if (!(obj instanceof T.Mesh) || obj instanceof T.InstancedMesh || obj.geometry.attributes.position.count < 1000) return
    obj.geometry.boundsTree ??= new MeshBVH(obj.geometry)
    obj.raycast = acceleratedRaycast
  })
  return (camera: T.Camera, cursor: T.Vector2) => {
    camera.updateWorldMatrix(true, false)
    scene.updateMatrixWorld()
    ray.setFromCamera(cursor, camera)
    const opaque: T.Mesh[] = []
    scene.traverseVisible(obj => {
      if (obj instanceof T.Mesh && obj.material.visible && !obj.material.transparent) opaque.push(obj)
    })
    const first = ray.intersectObjects(opaque, false)[0]
    return first ? rackOf(first) : ''
  }
}
