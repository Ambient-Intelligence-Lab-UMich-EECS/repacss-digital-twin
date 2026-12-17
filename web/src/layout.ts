import source from '../../scene/layout.json' with { type: 'json' }

export type View = 'walk' | 'orbit' | 'plan' | 'robot'
export type Metric = 'inletC' | 'powerKW' | 'utilisation'
export type RackState = { inletC: number; outletC: number; powerKW: number; utilisation: number; doorOpen: boolean }
export type Facility = {
  t: number
  source: 'simulated' | 'replay'
  target: number | null
  site: { solarKW: number; windKW: number }
  racks: Record<string, RackState>
  coolers: Record<string, { supplyC: number; returnC: number }>
  doors: Record<string, boolean>
}
export type Sensor = {
  id: string; type: 'sensor'; label: string; mount: string
  pitch: number; racks: string[]; metric: Metric | 'outletC'
}
export type Robot = {
  id: string; type: 'robot'; label: string; mount: string; deck: number
  optIn?: boolean
  asset: string; stream: string; replay: string; command?: string
  joints: 'contract/parts.json' | { node: string; axis: number[]; type: 'hinge' | 'slide'; field: string }[]
  hz?: number
}
export type Plugin = Sensor | Robot
export const layout = source
export const positions = layout.rows.flatMap(row => row.positions)
export const racks = positions.filter(p => p.kind === 'rack' && p.elevation)
export const coolers = positions.filter(p => p.kind === 'cooler')
export type Rack = typeof racks[number]
export const equipment: Record<string, { heightU: number; status: string; source: string }> = layout.equipment
export const metrics = {
  inletC: { label: 'Inlet', min: 18, max: 27, unit: '°C' },
  powerKW: { label: 'Power', min: 0, max: 12, unit: 'kW' },
  utilisation: { label: 'Utilisation', min: 0, max: 100, unit: '%' },
}
export function fraction(rack: RackState, metric: Metric) {
  const { min, max } = metrics[metric]
  const reading = rack[metric] * (metric === 'utilisation' ? 100 : 1)
  return Math.max(0, Math.min(1, (reading - min) / (max - min)))
}
export function mount(plugin: Plugin) {
  const point = layout.mounts.find(m => m.id === plugin.mount)
  if (!point) throw Error('Unknown mount ' + plugin.mount)
  return point
}
