import * as T from 'three/webgpu'
import { layout, metrics, mount, type Facility, type Sensor } from './layout.ts'
import { facilityChannel } from './stream.ts'

export const sensorMetrics = {
  inletC: { ...metrics.inletC, label: 'Inlet temperature', threshold: 25, limit: 35 },
  outletC: { label: 'Outlet temperature', min: 24, max: 40, unit: '°C', threshold: 35, limit: 50 },
  powerKW: { ...metrics.powerKW, threshold: 10, limit: 20 },
  utilisation: { ...metrics.utilisation, threshold: 90, limit: 100 },
}
export const sampleRates = [10, 5, 2, 1].map(n => facilityChannel.hz / n)
export type SensorSettings = { mount: string; visible: boolean; hz: number; threshold: number }
export type SensorState = {
  settings: SensorSettings
  readings: { rack: string; value: number; alarm: boolean; color: string }[]
}

// Move south to north along the original row, without changing mounting hardware.
export function sensorMounts(sensor: Sensor) {
  const origin = mount(sensor)
  return layout.mounts.filter(m => m.kind === origin.kind && m.at[0] === origin.at[0])
    .sort((a, b) => a.at[1]-b.at[1])
}

export function strip(scene: T.Scene, sensor: Sensor) {
  const mounts = sensorMounts(sensor)
  const metric = sensorMetrics[sensor.metric]
  const key = 'repacss.sensor.' + sensor.id + '.' + sensor.metric
  function settings(input?: Partial<SensorSettings>): SensorSettings {
    const { hz, threshold } = input ?? {}
    return {
      mount: mounts.find(m => m.id === input?.mount)?.id ?? sensor.mount,
      visible: input?.visible !== false,
      hz: typeof hz === 'number' && sampleRates.includes(hz) ? hz : facilityChannel.hz,
      threshold: typeof threshold === 'number' && threshold >= metric.min && threshold <= metric.limit
        ? threshold : metric.threshold,
    }
  }
  let saved: Partial<SensorSettings> | undefined
  try { saved = JSON.parse(sessionStorage.getItem(key) ?? '{}') }
  catch { /* Storage can be unavailable or contain an older setting. */ }
  const state: SensorState = { settings: settings(saved), readings: [] }

  const group = new T.Group()
  group.name = sensor.id
  group.userData.sensorId = sensor.id
  const doorMounted = mounts[0].kind === 'rack-door'
  function place() {
    const point = mounts.find(m => m.id === state.settings.mount)!
    const [x, y, z] = point.at
    if (doorMounted) {
      const door = scene.getObjectByName(point.parent+'-door')
      if (!door) throw Error('Missing hinged mount for ' + point.id)
      // Use hinge-local coordinates even when moving to an already open door.
      door.add(group)
      group.position.set(Math.abs(door.position.x-x)+.028, z-.018, -layout.rack.width/2)
      group.rotation.set(Math.PI/2, 0, Math.PI/2, 'XZY')
    } else {
      scene.add(group)
      const above = point.kind !== 'aisle-ceiling'
      group.position.set(x, z+(above ? .018 : -.018), -y)
      group.rotation.z = above ? Math.PI : 0
    }
  }
  place()
  group.visible = state.settings.visible
  const length = sensor.pitch * sensor.racks.length
  const body = new T.Mesh(new T.BoxGeometry(.034, .018, length),
    new T.MeshStandardMaterial({ color: 0x384145, metalness: .4, roughness: .35 }))
  body.castShadow = body.receiveShadow = true
  const outline = new T.LineSegments(new T.EdgesGeometry(body.geometry), new T.LineBasicMaterial({
    color: 0x5be1c2, transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
  }))
  outline.scale.set(2.6, 4.8, 1+.06/length)
  outline.renderOrder = 10
  outline.visible = false
  group.add(body, outline)
  const dot = new T.SphereGeometry(Math.min(.022, sensor.pitch*.25), 12, 8)
  const diodes = sensor.racks.map((_, i) => {
    const marker = new T.Mesh(dot, new T.MeshBasicMaterial({ color: 0x384145, toneMapped: false }))
    marker.position.set(0, -.015, (i+.5)*sensor.pitch-length/2)
    group.add(marker)
    return marker
  })

  let last: Facility | undefined
  function sample(frame: Facility) {
    last = frame
    state.readings = sensor.racks.map((rack, i) => {
      const value = frame.racks[rack][sensor.metric] * (sensor.metric === 'utilisation' ? 100 : 1)
      const alarm = value >= state.settings.threshold
      const color = diodes[i].material.color
      const fraction = T.MathUtils.clamp((value-metric.min)/(metric.max-metric.min), 0, 1)
      if (alarm) color.set(0xff725e)
      else color.setHSL(.53-.41*fraction, .85, .55, T.SRGBColorSpace)
      return { rack, value, alarm, color: '#'+color.getHexString() }
    })
    outline.material.color.set(state.readings.some(r => r.alarm) ? 0xff725e : 0x5be1c2)
  }
  function receive(frame: Facility) {
    // The recording wraps at 24 s. A source change also starts a new sample interval.
    if (!last || frame.source !== last.source || frame.t < last.t ||
        frame.t-last.t >= 1/state.settings.hz-1e-8) sample(frame)
  }

  return Object.assign(receive, {
    group, state,
    configure(change: Partial<SensorSettings>) {
      const previous = state.settings
      state.settings = settings({ ...previous, ...change })
      if (state.settings.mount !== previous.mount) place()
      group.visible = state.settings.visible
      if (last && state.settings.threshold !== previous.threshold) sample(last)
      try { sessionStorage.setItem(key, JSON.stringify(state.settings)) }
      catch { /* Keep the in-memory controls usable if the browser blocks storage. */ }
    },
    pulse(active: boolean, now: number) {
      outline.visible = active
      if (active) outline.material.opacity = .7 + .3*Math.sin(now*.005)
    },
    // Approach the diode side. A ceiling strip must be seen from inside the aisle.
    pose(aspect: number) {
      const span = doorMounted ? length : length/aspect
      const distance = T.MathUtils.clamp(span*1.65, .65, doorMounted ? 1 : 1.95)
      const eye = group.localToWorld(new T.Vector3(doorMounted ? .12 : -.36, -distance, .05))
      return { eye, target: group.getWorldPosition(new T.Vector3()) }
    },
  })
}
