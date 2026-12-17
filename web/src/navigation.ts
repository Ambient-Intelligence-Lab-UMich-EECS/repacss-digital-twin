import RAPIER from '@dimforge/rapier3d-compat'
import { layout, mount, positions, type Plugin } from './layout.ts'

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
  const doors = layout.pod.doors.map(d => ({ id: d.id, solid: obstacle(0, d.at[1], layout.pod.aisle, .06) }))
  const panels = new Map<string, RAPIER.Collider>()
  const player = world.createCollider(RAPIER.ColliderDesc.capsule(.62, .2).setTranslation(0, .9, 2.6))
  world.step()
  return {
    position: () => player.translation(),
    hinge(id: string, x: number, z: number, rotation: RAPIER.Rotation) {
      let panel = panels.get(id)
      if (!panel) {
        panel = obstacle(x, -z, .022, layout.rack.width)
        panels.set(id, panel)
      }
      panel.setTranslation({ x, y: 1, z })
      panel.setRotation(rotation)
      world.step()
    },
    doors(open: Record<string, boolean>) {
      let changed = false
      for (const { id, solid } of doors) {
        if (solid.isEnabled() === !!open[id]) {
          solid.setEnabled(!open[id])
          changed = true
        }
      }
      if (changed) world.step()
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
