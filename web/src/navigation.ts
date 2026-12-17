import RAPIER from '@dimforge/rapier3d-compat'
import { layout, mount, positions, type Plugin } from './layout.ts'

const radius = .2
const halfPanel = .023 // includes the handle
const halfLeaf = .06
const wrap = (a: number) => Math.atan2(Math.sin(a), Math.cos(a))

// The swept centre line of the hinged panel is a circular sector. Project
// onto the closest radius of that sector, including both end positions.
function clearsHinge(dx: number, dz: number, from: number, to: number) {
  const turn = wrap(to-from)
  const bearing = wrap(Math.atan2(-dx, -dz) - from - turn/2)
  const outside = Math.max(0, Math.abs(bearing)-Math.abs(turn)/2)
  const distance = Math.hypot(dx, dz)
  const along = distance*Math.cos(outside)
  const nearest = Math.max(0, Math.min(layout.rack.width, along))
  return Math.hypot(distance*Math.sin(outside), along-nearest) >= radius+halfPanel
}

export async function makeWalker(plugins: Plugin[]) {
  await RAPIER.init()
  const world = new RAPIER.World({ x: 0, y: 0, z: 0 })
  const controller = world.createCharacterController(.012)
  const [width, depth] = layout.room.size
  const obstacle = (x: number, y: number, w: number, d: number) =>
    world.createCollider(RAPIER.ColliderDesc.cuboid(w/2, 1, d/2).setTranslation(x, 1, -y))
  for (const side of [-1, 1]) {
    obstacle(side*(width+.1)/2, 0, .1, depth)
    obstacle(0, side*(depth+.1)/2, width, .1)
  }
  for (const p of positions) {
    const model = p.kind === 'rack' ? layout.rack : layout.cooler
    obstacle(p.at[0], p.at[1], model.depth, model.width)
  }
  for (const f of layout.fixtures) {
    if (f.at[2] - f.size[2]/2 < 1.8) obstacle(f.at[0], f.at[1], f.size[0], f.size[1])
  }
  for (const plugin of plugins) {
    if (plugin.type !== 'robot') continue
    const [x, y] = mount(plugin).at
    obstacle(x, y, .72, .52)
  }
  const widthLeaf = layout.pod.aisle/2
  const doors = layout.pod.doors.map(d => ({
    id: d.id, z: -d.at[1], travel: 0,
    leaves: [-1, 1].map(side => obstacle(side*widthLeaf/2, d.at[1], widthLeaf, 2*halfLeaf)),
  }))
  const panels = new Map<string, { solid: RAPIER.Collider; angle: number }>()
  const player = world.createCollider(RAPIER.ColliderDesc.capsule(.62, radius).setTranslation(0, .9, 2.6))
  world.step()
  function slide(id: string, fraction: number) {
    const door = doors.find(d => d.id === id)!
    const travel = fraction*widthLeaf
    if (door.travel === travel) return true
    const p = player.translation()
    const x = Math.abs(p.x)
    const dx = Math.max(0, Math.min(travel, door.travel)-x, x-Math.max(travel, door.travel)-widthLeaf)
    if (Math.hypot(dx, Math.max(0, Math.abs(p.z-door.z)-halfLeaf)) < radius) return false
    door.travel = travel
    door.leaves.forEach((leaf, i) => leaf.setTranslation({ x: (2*i-1)*(widthLeaf/2+travel), y: 1, z: door.z }))
    world.step()
    return true
  }
  return {
    position: () => player.translation(),
    hinge(id: string, x: number, z: number, rotation: RAPIER.Rotation) {
      const panel = panels.get(id)
      const angle = 2*Math.atan2(rotation.y, rotation.w)
      const pivotX = x+layout.rack.width/2*Math.sin(angle)
      const pivotZ = z+layout.rack.width/2*Math.cos(angle)
      const p = player.translation()
      const previous = panel?.angle ?? (pivotX > 0 ? Math.PI : 0)
      if (!clearsHinge(p.x-pivotX, p.z-pivotZ, previous, angle)) return false
      const solid = panel?.solid ?? obstacle(x, -z, halfPanel*2, layout.rack.width)
      solid.setTranslation({ x, y: 1, z })
      solid.setRotation(rotation)
      panels.set(id, { solid, angle })
      world.step()
      return true
    },
    slide,
    doors(open: Record<string, boolean>) {
      for (const { id } of doors) slide(id, open[id] ? 1 : 0)
    },
    move(x: number, z: number) {
      controller.computeColliderMovement(player, { x, y: 0, z }, undefined, undefined, c => c.handle !== player.handle)
      const delta = controller.computedMovement()
      const p = player.translation()
      player.setTranslation({ x: p.x + delta.x, y: p.y, z: p.z + delta.z })
      world.step()
      return player.translation()
    },
    dispose() { world.free() },
  }
}
