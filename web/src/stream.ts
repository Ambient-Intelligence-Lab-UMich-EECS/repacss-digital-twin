import spec from '../../contract/parts.json' with { type: 'json' }
import { assetUrl, facilityFile } from './assets.ts'
import { coolers, racks, layout, type Facility } from './layout.ts'

export type State = {
  t: number
  joints: { crank: number; left: number; right: number }
  contacts: { parts: string[]; depth: number }[]
  source: 'mujoco' | 'replay'
  target?: number
}
export type Link = 'Connecting' | 'Live' | 'Replay' | 'Local replay' | 'Offline'
export const params = new URLSearchParams(globalThis.location?.search)
export const maxAngle = spec.joints[0].limits[1]
const ids = spec.parts.map(p => p.id)

export function decode(line: string): State {
  const state = JSON.parse(line) as State
  if (!Number.isFinite(state.t) || !Array.isArray(state.contacts) ||
      (state.target !== undefined && !(Number.isFinite(state.target) && state.target >= 0 && state.target <= maxAngle)) ||
      !['mujoco', 'replay'].includes(state.source) || !state.joints ||
      Object.keys(state.joints).length !== spec.joints.length) throw Error('Invalid state')
  for (const contact of state.contacts) {
    if (!contact || Object.keys(contact).length !== 2 || !Number.isFinite(contact.depth) || contact.depth < 0 ||
        !Array.isArray(contact.parts) || contact.parts.length !== 2 || contact.parts[0] === contact.parts[1] ||
        !contact.parts.every(p => ids.includes(p))) throw Error('Invalid contact')
  }
  for (const { field, limits } of spec.joints) {
    const value = state.joints[field as keyof State['joints']]
    if (!Number.isFinite(value) || value < limits[0] - 1e-7 || value > limits[1] + 1e-7) {
      throw Error('Invalid joint value for ' + field)
    }
  }
  const travel = spec.coupling.radius * (1 - Math.cos(state.joints.crank))
  if ([state.joints.left, state.joints.right].some(value => Math.abs(value - travel) >= 0.00025)) {
    throw Error('Invalid slide coupling')
  }
  return state
}

export function decodeFacility(line: string): Facility {
  const f = JSON.parse(line) as Facility
  if (!Number.isFinite(f.t) || !['simulated', 'replay'].includes(f.source) ||
      !(f.target === null || (Number.isFinite(f.target) && f.target >= 0 && f.target <= maxAngle)) ||
      ![f.site.solarKW, f.site.windKW].every(Number.isFinite) ||
      layout.pod.doors.some(d => typeof f.doors[d.id] !== 'boolean')) throw Error('Invalid facility frame')
  for (const { id } of racks) {
    const r = f.racks[id]
    if (!r || ![r.inletC, r.outletC, r.powerKW, r.utilisation].every(Number.isFinite) ||
        r.utilisation < 0 || r.utilisation > 1 || typeof r.doorOpen !== 'boolean') throw Error('Invalid rack ' + id)
  }
  for (const { id } of coolers) {
    const c = f.coolers[id]
    if (!c || ![c.supplyC, c.returnC].every(Number.isFinite)) throw Error('Invalid cooler ' + id)
  }
  return f
}

type Sample = { t: number; source: string }
type Channel<S> = { stream: string; replay: string; hz: number; offset: number; parse: (line: string) => S }
export const facilityChannel = { stream: '/ws/facility', replay: facilityFile, hz: 5, offset: 0, parse: decodeFacility }

export function subscribe<S extends Sample>(channel: Channel<S>, frame: (state: S) => void,
  status: (link: Link) => void, problem: (message: string) => void) {
  let socket: WebSocket | undefined
  let stopped = false
  let fallback: AbortController | undefined
  let timeout = 0
  let retry = 0
  let delay = 500

  async function replay(signal: AbortSignal) {
    const response = await fetch(assetUrl(channel.replay), { signal })
    if (!response.ok) throw Error('Cannot load ' + channel.replay)
    const text = await response.text()
    if (signal.aborted) return
    const frames = text.trim().split('\n').map(channel.parse)
    if (frames.some((f, i) => Math.abs(f.t - (i + channel.offset) / channel.hz) > 1e-8)) {
      throw Error('Invalid replay timing')
    }
    const start = performance.now()
    const tick = () => {
      if (signal.aborted) return window.clearInterval(timer)
      const index = Math.floor((performance.now() - start) * channel.hz / 1000)
      frame({ ...frames[index % frames.length], source: 'replay' })
    }
    const timer = window.setInterval(tick, 1000 / channel.hz)
    signal.addEventListener('abort', () => window.clearInterval(timer), { once: true })
    status('Local replay')
    tick()
  }
  function local() {
    if (stopped || fallback) return
    window.clearTimeout(timeout)
    fallback = new AbortController()
    const { signal } = fallback
    status('Offline')
    replay(signal).catch(error => { if (!signal.aborted) problem(String(error)) })
  }
  function arm() {
    window.clearTimeout(timeout)
    timeout = window.setTimeout(local, 5000)
  }
  function reconnect() {
    local()
    retry = window.setTimeout(connect, delay)
    delay = Math.min(8000, delay*2)
  }
  function connect() {
    if (stopped) return
    const url = new URL(channel.stream, location.href)
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    try {
      socket = new WebSocket(url)
    } catch {
      reconnect()
      return
    }
    const current = socket
    arm()
    current.onmessage = event => {
      if (stopped || socket !== current) return
      try {
        const state = channel.parse(event.data)
        fallback?.abort()
        fallback = undefined
        delay = 500
        arm()
        status(state.source === 'replay' ? 'Replay' : 'Live')
        frame(state)
      } catch (error) {
        problem(String(error))
        local()
      }
    }
    current.onclose = () => {
      if (stopped || socket !== current) return
      socket = undefined
      window.clearTimeout(timeout)
      reconnect()
    }
  }
  if (params.get('mode') === 'replay' || document.documentElement.hasAttribute('data-replay')) local()
  else connect()
  return () => {
    stopped = true
    window.clearTimeout(timeout)
    window.clearTimeout(retry)
    fallback?.abort()
    socket?.close()
  }
}

// A replay override belongs to this offline period only.
export function doorState() {
  const overrides = new Map<string, boolean>()
  let facility: Facility | undefined
  return {
    receive(frame: Facility) {
      if (frame.source === 'simulated' && frame.target !== null) overrides.clear()
      facility = frame
    },
    local(id: string, open: boolean) { overrides.set(id, open) },
    isOpen(id: string) {
      return overrides.get(id) ?? facility?.doors[id] ?? facility?.racks[id]?.doorOpen ?? false
    },
  }
}

// Keep only the latest value while a POST is in flight, including on a failed request.
export function commands(live: () => boolean, problem: (message: string) => void, endpoint = '/cmd') {
  let pending: number | undefined
  let sending = false
  return {
    busy: () => sending,
    async command(target: number) {
      if (!live()) return
      pending = target
      if (sending) return
      sending = true
      try {
        while (pending !== undefined && live()) {
          const value = pending
          pending = undefined
          try {
            const response = await fetch(endpoint, {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ target: value }), signal: AbortSignal.timeout(2500),
            })
            if (!response.ok) throw Error('Command failed')
            problem('')
          } catch (error) { problem(String(error)) }
        }
      } finally { sending = false }
    },
  }
}
