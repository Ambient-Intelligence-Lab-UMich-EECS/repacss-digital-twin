import spec from '../../contract/parts.json'

export type State = {
  t: number
  joints: { crank: number; left: number; right: number }
  contacts: { parts: string[]; depth: number }[]
  source: 'mujoco' | 'replay'
}
export type Link = 'Connecting' | 'Live' | 'Replay' | 'Local replay' | 'Offline'
export const params = new URLSearchParams(location.search)
export const maxAngle = spec.joints[0].limits[1]

function decode(line: string): State {
  const state = JSON.parse(line) as State
  if (!Number.isFinite(state.t) || !Array.isArray(state.contacts) ||
      !['mujoco', 'replay'].includes(state.source)) throw Error('Invalid state')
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

export function connect(frame: (state: State) => void, status: (link: Link) => void,
  problem: (message: string) => void) {
  let socket: WebSocket | undefined
  let stopped = false
  let timer = 0
  let live = false
  let pending: number | undefined
  let sending = false

  async function replay() {
    const response = await fetch('/assets/replay.jsonl')
    if (!response.ok) throw Error('Cannot load the replay')
    const frames = (await response.text()).trim().split('\n').map(decode)
    if (frames.some((f, i) => Math.abs(f.t - (i + 1) / spec.solver.stream_hz) > 1e-8)) {
      throw Error('Invalid replay timing')
    }
    if (stopped) return
    status('Local replay')
    const start = performance.now()
    const tick = () => {
      const index = Math.floor((performance.now() - start) * spec.solver.stream_hz / 1000)
      frame({ ...frames[index % frames.length], source: 'replay' })
    }
    tick()
    timer = window.setInterval(tick, 1000 / spec.solver.stream_hz)
  }

  function local() {
    live = false
    if (!stopped) replay().catch(error => {
      status('Offline')
      problem(String(error))
    })
  }

  if (params.get('mode') === 'replay' || document.documentElement.hasAttribute('data-replay')) {
    local()
  } else {
    const url = new URL('/ws/state', location.href)
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    socket = new WebSocket(url)
    const timeout = window.setTimeout(() => socket?.close(), 5000)
    socket.onmessage = event => {
      window.clearTimeout(timeout)
      try {
        const state = decode(event.data)
        live = state.source === 'mujoco'
        status(live ? 'Live' : 'Replay')
        frame(state)
      } catch (error) {
        problem(String(error))
        socket?.close()
      }
    }
    socket.onclose = () => {
      window.clearTimeout(timeout)
      local()
    }
  }

  return {
    async command(target: number) {
      if (!live) return
      pending = target
      if (sending) return
      sending = true
      try {
        while (pending !== undefined && live && !stopped) {
          const value = pending
          pending = undefined
          const response = await fetch('/cmd', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ target: value }),
          })
          if (!response.ok) throw Error('Command failed')
        }
      } catch (error) {
        problem(String(error))
      } finally {
        sending = false
      }
    },
    close() {
      stopped = true
      window.clearInterval(timer)
      socket?.close()
    },
  }
}
