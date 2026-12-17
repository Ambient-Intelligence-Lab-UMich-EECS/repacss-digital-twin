import RAPIER from '@dimforge/rapier3d-compat'
import { BoxGeometry, Mesh, MeshStandardMaterial, type Object3D } from 'three/webgpu'
import spec from '../../contract/parts.json' with { type: 'json' }

// Keep this world separate from the server. The two slides follow its poses.
export async function makeDrop(scene: Object3D, nodes: Map<string, Object3D>, seed: number) {
  await RAPIER.init()
  const world = new RAPIER.World({ x: 0, y: -9.81, z: 0 })
  world.timestep = 1 / 120
  world.lengthUnit = 0.05
  const fingers = spec.parts.slice(2).map(part => {
    const node = nodes.get(part.id)!
    const [x, y, z] = part.collision.size
    const [cx, cy, cz] = part.collision.center
    const body = world.createRigidBody(RAPIER.RigidBodyDesc.kinematicPositionBased()
      .setTranslation(node.position.x, node.position.y, node.position.z))
    const collider = world.createCollider(RAPIER.ColliderDesc.cuboid(x/2, z/2, y/2)
      .setTranslation(cx, cz, -cy), body)
    return { node, body, collider }
  })
  const mesh = new Mesh(new BoxGeometry(0.024, 0.018, 0.024),
    new MeshStandardMaterial({ color: 0x16a480, roughness: 0.4 }))
  mesh.castShadow = true
  mesh.visible = false
  scene.add(mesh)
  const block = world.createRigidBody(RAPIER.RigidBodyDesc.dynamic().setCcdEnabled(true))
  const box = world.createCollider(RAPIER.ColliderDesc.cuboid(0.012, 0.009, 0.012), block)
  block.setEnabled(false)
  let elapsed = 0
  let contacts = 0
  return {
    drop() {
      const offset = ((seed * 16807 % 2147483647) / 2147483647 - 0.5) * 0.002
      contacts = 0
      block.setEnabled(true)
      block.setTranslation({ x: offset, y: 0.162, z: fingers[0].node.position.z }, true)
      block.setRotation({ x: 0, y: 0, z: 0, w: 1 }, true)
      block.setLinvel({ x: 0, y: 0, z: 0 }, true)
      block.setAngvel({ x: 0, y: 0, z: 0 }, true)
      mesh.visible = true
    },
    step(dt: number) {
      elapsed += Math.min(dt, 0.1)
      while (elapsed >= world.timestep) {
        for (const { node, body } of fingers) body.setNextKinematicTranslation(node.position)
        world.step()
        elapsed -= world.timestep
        contacts = 0
        if (mesh.visible) {
          mesh.position.copy(block.translation())
          mesh.quaternion.copy(block.rotation())
          for (const { collider } of fingers) {
            world.contactPair(box, collider, manifold => {
              if (manifold.numSolverContacts()) contacts++
            })
          }
        }
      }
      return contacts
    },
    positions: () => fingers.map(({ collider }) => collider.translation().x),
    height: () => mesh.visible ? mesh.position.y : null,
    dispose() { world.free() },
  }
}
