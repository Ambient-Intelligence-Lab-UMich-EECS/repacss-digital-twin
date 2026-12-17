import { useEffect, useRef, useState } from 'react'
import { initial, start, type Twin } from './scene'
import { maxAngle, params } from './stream'
import { activeRobots, sensors } from './plugins'
import { SensorPanel, SensorPeak } from './SensorPanel'
import { layout, equipment, racks, positions, metrics, type Metric, type Rack, type Facility } from './layout'
import './App.css'

type Controls = Awaited<ReturnType<typeof start>>
const mm = (m: number) => (Math.max(0, m)*1000).toFixed(2)
const number = (v?: number) => v == null ? '—' : v.toFixed(1)
const metricKeys = Object.keys(metrics) as Metric[]
const directions = { orbit: 'Orbit', walk: 'Walk', plan: 'Plan' } as const
const hints = {
  orbit: 'Drag to orbit   /   Scroll to zoom   /   Click a rack',
  plan: 'North up   /   Click a rack to inspect',
  walk: 'W A S D   Move   /   Click for mouse look   /   Esc to release',
  robot: 'Cart view   /   MuJoCo joint motion',
}
const symbols = {
  walk: 'M8 19v-4l4-4 3 2h4M9 22l4-6 3 6M5 14l3-5 5-2 2 4 3-1M14 4a1.5 1.5 0 1 1-3 0 1.5 1.5 0 1 1 3 0',
  orbit: 'M6 15c-8-5 3-10 11-7s4 9-7 8m-4-3 1 3-3 1M12 4v3m0 10v3M10 12h4',
  plan: 'M3 3h18v18H3zM3 9h7V3m4 18v-8h7M8 14h1',
  plug: 'M8 3v6m8-6v6M5 9h14v3a7 7 0 0 1-14 0zM12 19v3',
  sensor: 'M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0M12 17v-6m5-5h3m-3 4h2',
  door: 'M4 21V3h16v18M7 21V5l9-1v17l-9-1M12 13h1',
  prev: 'M15 6l-6 6 6 6', next: 'M9 6l6 6-6 6',
  help: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 5 2l-2 2v1m0 3v.1',
}
function Icon({ name }: { name: keyof typeof symbols }) {
  return <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path d={symbols[name]} stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
}

function Minimap({ info, select }: { info: Twin; select: (id: string) => void }) {
  const { x, y, heading } = info.player
  const [w, d] = layout.room.size
  return <div className="minimap">
    <svg viewBox={[-w/2-.2, -d/2-.2, w+.4, d+.4].join(' ')} aria-label="Floor plan with walker heading">
      <rect x={-w/2} y={-d/2} width={w} height={d} stroke="#566069" strokeWidth=".06" fill="none" />
      {layout.fixtures.filter(f => f.at[2] < 2).map(f => <rect key={f.id} fill="#39434c" x={f.at[0]-f.size[0]/2}
        y={-f.at[1]-f.size[1]/2} width={f.size[0]} height={f.size[1]} />)}
      {positions.map(p => {
        const model = p.kind === 'rack' ? layout.rack : layout.cooler
        return <rect key={p.id} className={p.kind} x={p.at[0]-model.depth/2} y={-p.at[1]-model.width/2}
          width={model.depth} height={model.width-.04} fill={p.id === info.selected ? '#5be1c2' : p.kind === 'rack' ? '#71818f' : '#384956'}
          onClick={() => p.kind === 'rack' && select(p.id)} />
      })}
      <g transform={`translate(${x} ${-y}) rotate(${heading*180/Math.PI})`}>
        <path d="M0 -.64 .36 .3 0 .15 -.36 .3Z" fill="white" stroke="#101416" strokeWidth=".06" />
      </g>
    </svg>
    <span>N ↑</span>
  </div>
}

function Sparkline({ series, label, unit }: { series: number[]; label: string; unit: string }) {
  const low = Math.min(...series)
  const span = Math.max(Math.max(...series)-low, .1)
  const points = series.map((v, i) => (i+60-series.length)*2+','+(26-(v-low)/span*22)).join(' ')
  return <div className="trend">
    <span>{label}</span><strong>{number(series.at(-1))} <small>{unit}</small></strong>
    <svg viewBox="0 0 120 30" preserveAspectRatio="none" aria-label={label+' trend'}>
      <path d="M0 28h120M0 15h120" stroke="var(--line)" />
      <polyline points={points} fill="none" stroke="var(--accent)" strokeWidth="1.5" />
    </svg>
  </div>
}

function Elevation({ rack }: { rack: Rack }) {
  const [hover, setHover] = useState('')
  const items = rack.elevation!
  const units = layout.rack.units
  const u = (i: number) => String(i).padStart(2, '0')
  return <div className="elevation" data-testid="elevation" data-rack={rack.id}>
    <div className="chassis" style={{ gridTemplateRows: `repeat(${units}, 1fr)` }}>
      {Array.from({ length: units }, (_, i) => <span key={i} className="slot" data-u={units-i}
        style={{ gridRow: i+1 }}><i>{i === 0 || (units-i)%5 === 0 || i === units-1 ? u(units-i) : ''}</i></span>)}
      {items.map(item => {
        const h = equipment[item.kind].heightU
        return <div key={item.id} title={item.id} onMouseEnter={() => setHover(item.id)} onMouseLeave={() => setHover('')}
          style={{ gridRow: (units-item.u-h+2)+' / span '+h }} className={'unit '+item.kind+(hover === item.id ? ' highlight' : '')} />
      })}
    </div>
    <div className="nodes">
      <div className="micro row"><span>Unit</span><span>Equipment</span></div>
      {items.slice().reverse().map(item => {
        const h = equipment[item.kind].heightU
        return <div key={item.id} onMouseEnter={() => setHover(item.id)} onMouseLeave={() => setHover('')}
          className={'node row'+(hover === item.id ? ' highlight' : '')}>
          <span>{u(item.u)}{h > 1 && '–'+u(item.u+h-1)}</span><b>{item.id}</b>
        </div>
      })}
    </div>
  </div>
}

function Summary({ frame }: { frame: Facility | null }) {
  const readings = Object.values(frame?.racks ?? {})
  const count = readings.length
  const power = readings.reduce((n, r) => n+r.powerKW, 0)
  const utilisation = readings.reduce((n, r) => n+r.utilisation, 0) / count
  const peak = Math.max(...readings.map(r => r.inletC))
  return <section className="summary" aria-label="Simulated hall and site metrics">
    {[['Rack power', power, 'kW'], ['Peak inlet', peak, '°C'], ['Mean load', utilisation*100, '%'],
      ['Site solar', frame?.site.solarKW, 'kW'], ['Site wind', frame?.site.windKW, 'kW']].map(([label, value, unit]) =>
      <div key={label}><span className="micro">{label}</span><strong>{count ? number(Number(value)) : '—'} <small>{unit}</small></strong></div>)}
  </section>
}

function Alerts({ info, controls }: { info: Twin; controls?: Controls | null }) {
  const alerts = Object.entries(info.lastFacility?.racks ?? {}).filter(([, r]) => r.inletC >= 25 || r.doorOpen)
  return <section className="alerts">
    <div className="row"><h2>Alerts</h2><span className="badge">{alerts.length}</span></div>
    {!alerts.length && <p>No open alerts</p>}
    {alerts.map(([id, r]) => <button key={id} onClick={() => controls?.select(id)}>
      <b>{id}</b><span>{r.doorOpen ? 'Door open' : 'High inlet'}</span>{number(r.inletC)} °C</button>)}
  </section>
}

function RobotPanel({ info, controls }: { info: Twin; controls?: Controls | null }) {
  const robot = activeRobots.find(r => info.focus === r.id)
  const live = info.robotLink === 'Live' && info.target !== null
  const angle = info.lastState?.joints.crank ?? 0
  const target = live ? info.target! : angle
  return <>
    <section>
      <div className="row"><h1>{robot?.label}</h1><span className="badge">{info.robotLink}</span></div>
      <p>{robot?.id} · {robot?.mount} · MuJoCo</p>
    </section>
    {robot?.joints === 'contract/parts.json' && <>
      <section>
        <div className="micro">Jaw opening</div>
        <output data-testid="opening">{mm(info.opening)} <small>mm</small></output>
        <div className="row"><label htmlFor="target">Crank target</label><b>{target.toFixed(2)} rad</b></div>
        <input id="target" type="range" min={0} max={maxAngle} step={.01} disabled={!live} value={target}
          onChange={e => controls?.command(e.currentTarget.valueAsNumber)} />
        <div className="micro row"><span>Open</span><span>Closed</span></div>
        <p>Angle {angle.toFixed(3)} rad · {info.lastState?.contacts.length ?? 0} MuJoCo contacts</p>
      </section>
      <section>
        <div className="row"><h2>Drop test</h2><span className="badge">Browser-local</span></div>
        <p>The 24 mm block falls through open jaws and rests on closed jaws. Rapier follows the MuJoCo pose.</p>
        <button className="primary" disabled={!info.ready} onClick={() => controls?.drop()}>Drop test block</button>
        <div className="row"><span>Rapier contacts</span><b>{info.browserContacts}</b></div>
      </section>
    </>}
    <section><button onClick={() => controls?.view('orbit')}><Icon name="prev" /> Back to hall</button></section>
  </>
}

function App() {
  const canvas = useRef<HTMLCanvasElement>(null)
  const sensorLabel = useRef<HTMLButtonElement>(null)
  const [controls, setControls] = useState<Controls | null>(null)
  const [info, setInfo] = useState(initial)
  const [history, setHistory] = useState<Facility[]>([])
  const [error, setError] = useState('')
  const [help, setHelp] = useState(false)
  const [sources, setSources] = useState(false)
  const frame = info.lastFacility
  const robot = info.view === 'robot'
  const sensor = sensors.find(s => s.id === info.sensorId)
  const index = racks.findIndex(r => r.id === info.selected)
  const rack = racks[index]
  const state = frame?.racks[rack.id]
  const nearest = positions.filter(p => p.kind === 'cooler' && p.at[0]*rack.at[0] > 0)
    .sort((a, b) => Math.abs(a.at[1]-rack.at[1])-Math.abs(b.at[1]-rack.at[1]))[0]
  const water = frame?.coolers[nearest.id]

  useEffect(() => {
    let closed = false
    let active: Controls | undefined
    let previous: Facility | null = null
    start(canvas.current!, next => {
      if (closed) return
      const sample = next.lastFacility
      if (sample && sample !== previous) {
        previous = sample
        setHistory(series => [...series.slice(-59), sample])
      }
      setInfo(next)
    }, setError, sensorLabel.current!).then(result => {
      if (closed) result.dispose()
      else { active = result; setControls(result) }
    }).catch(err => setError(String(err)))
    return () => { closed = true; active?.dispose() }
  }, [])

  function door(id: string, label: string) {
    const open = controls?.isOpen(id) ?? false
    return <button key={id} disabled={!info.ready} data-door={id} aria-pressed={open} onClick={() => void controls?.toggle(id)}>
      <Icon name="door" />{open ? 'Close' : 'Open'} {label}</button>
  }
  return <div className={params.get('camera') === 'IMG_7624' ? 'app photo' : 'app'}>
    <header>
      <div className="brand">
        <svg viewBox="0 0 32 32" width="32" height="32" fill="none" aria-hidden="true">
          <path d="M3 9 16 2l13 7v14l-13 7-13-7zM3 9l13 7 13-7M16 16v14M3 16l13 7 13-7" stroke="currentColor" strokeWidth="1.75"/>
        </svg>
        <strong>REPACSS</strong><span>Hall operations</span>
      </div>
      <div className="telemetry">
        <span role="status" data-testid="link" className={info.link === 'Live' ? 'on' : ''}>
          {info.link === 'Live' ? 'Live simulation' : info.link}</span>
        <b data-testid="backend">{info.backend}</b><b>{info.fps} FPS</b>
        <button title="Controls and site facts" aria-label="Help" aria-pressed={help} onClick={() => setHelp(!help)}><Icon name="help" /></button>
      </div>
    </header>
    <main>
      <div className="workspace">
        <Summary frame={frame} />
        <section className="viewport" aria-label="Hall viewport">
          <canvas ref={canvas} aria-label="REPACSS digital twin" />
          <button className="sensor-pin" ref={sensorLabel} onClick={() => controls?.locateSensor(info.sensorId)}
            title={sensor && 'Locate '+sensor.label}>
            {sensor && <><Icon name="sensor" />{sensor.id} · Peak
              <SensorPeak sensor={sensor} state={info.sensorStates[sensor.id]} /></>}
          </button>
          <nav aria-label="Camera">
            {(Object.keys(directions) as (keyof typeof directions)[]).map(v =>
              <button key={v} disabled={!info.ready} aria-pressed={info.view === v} data-view={v} onClick={() => controls?.view(v)}>
                <Icon name={v}/>{directions[v]}</button>)}
          </nav>
          <div className="doorbar">{layout.pod.doors.map(d => door(d.id, d.id === 'D-S' ? 'south' : 'north'))}</div>
          {!robot && <Minimap info={info} select={id => controls?.select(id)} />}
          {info.locked && <i className="crosshair" />}
          {info.hovered && !robot && <div className="hover">{info.hovered}</div>}
          <div className="hint">{hints[info.view]}</div>
          {!info.ready && !error && <div className="loading">Loading hall…</div>}
          {error && <p role="alert" className="error">{error}</p>}
          {help && <section className="help">
            <div className="row"><h2>Explore the hall</h2><button onClick={() => setHelp(false)}>Close</button></div>
            <p>Orbit with the left mouse button. Pan with the right button. Use the wheel to zoom. Select a rack in any hall view.</p>
            <p>In Walk, use W A S D to move. Click to lock the pointer. Aim and click to select. Press Esc to release.</p>
            <p>Open Sensors with S outside Walk. Select a strip to see its readings up close. Choose Orbit to return to the hall.</p>
            <p>{layout.site.name}. Published site capacities include {layout.site.solarKW} kW solar, {layout.site.windKW} kW wind,
              {' '}{layout.site.dieselKW} kW diesel and {layout.site.batteryKW} kW battery. All readings are simulated.</p>
            <p>{info.asset} · Estimated {layout.room.size.join(' × ')} m hall · {layout.pod.aisle} m aisle · {racks.length} racks</p>
          </section>}
        </section>
        <div className="toolbar">
          <div className="segment" aria-label="Metric overlay">
            <button aria-pressed={!info.metric} onClick={() => controls?.overlay(null)}>Natural</button>
            {metricKeys.map(k => <button key={k} data-metric={k} aria-pressed={info.metric === k}
              onClick={() => controls?.overlay(k)}>{metrics[k].label}</button>)}
          </div>
          {sensors.length > 0 && <button className="sensor-toggle" aria-label="Sensors"
            aria-pressed={!!sensor} aria-keyshortcuts={info.view === 'walk' ? undefined : 'S'}
            disabled={!controls} onClick={() => controls?.toggleSensors()}>
            <Icon name="sensor" />Sensors{info.view !== 'walk' && <kbd>S</kbd>}
          </button>}
          {info.metric ? <div className="legend">
            <span data-limit="min">{metrics[info.metric].min}</span>
            <span>{Array.from({ length: 12 }, (_, i) => <i key={i} style={{ backgroundColor:
              `color-mix(in srgb-linear, #34669c, #ff9f49 ${i*100/11}%)` }} />)}</span>
            <span data-limit="max">{metrics[info.metric].max} {metrics[info.metric].unit}</span></div> : <span className="micro">{info.asset}</span>}
        </div>
        {activeRobots.length > 0 && <div className="plugins">
          <span className="micro">Plug-ins</span>
          {activeRobots.map(r => <button key={r.id} aria-pressed={robot && info.focus === r.id}
            disabled={!info.ready} onClick={() => controls?.view('robot', r.id)}><Icon name="plug" />{r.label}</button>)}
        </div>}
      </div>
      <aside>
        {robot ? <RobotPanel info={info} controls={controls} /> : sensor
          ? <SensorPanel info={info} controls={controls} /> : <>
          <section>
            <div className="row">
              <div><div className="micro">Pod 01 / Rack</div><h1 data-testid="rack-id">{rack.id}</h1></div>
              <div className="segment">
                {([-1, 1] as const).map(dir => <button key={dir} aria-label={dir < 0 ? 'Previous rack' : 'Next rack'}
                  onClick={() => controls?.select(racks[(index+dir+racks.length)%racks.length].id)}><Icon name={dir < 0 ? 'prev' : 'next'}/></button>)}
              </div>
            </div>
            <div className="row model"><span>{layout.rack.model}</span><span className="badge">Inferred</span></div>
            <div className="trends">
              <Sparkline series={history.map(f => f.racks[rack.id].inletC)} label="Inlet" unit="°C" />
              <Sparkline series={history.map(f => f.racks[rack.id].powerKW)} label="Power" unit="kW" />
            </div>
            <div className="row readings"><span>Outlet <b>{number(state?.outletC)} °C</b></span>
              <span>Load <b>{state ? Math.round(state.utilisation*100) : '—'}%</b></span>{door(rack.id, 'door')}</div>
          </section>
          <section>
            <div className="row"><h2>Elevation · {layout.rack.units}U</h2><button className="badge" aria-expanded={sources}
              onClick={() => setSources(!sources)}>Estimated plan {sources ? '−' : '+'}</button></div>
            {sources && <div className="evidence">
              <span className="badge published">Published</span>
              <p>110 CPU · 8 GPU · 9 storage · 3 login. All nodes use 2U chassis. The switches are S5248-ON and S5232-ON.</p>
              <span className="badge">Inferred models</span>
              <p>{layout.rack.model} · {layout.cooler.model} · {layout.pod.model}. The chassis appearance and all U positions are estimates.</p>
            </div>}
            <Elevation rack={rack}/>
            <div className="row"><span>2U per server</span><span className="badge published">Published</span></div>
          </section>
          <section>
            <div className="row"><h2>{nearest.id}</h2><span className="badge">Nearest cooler</span></div>
            <div className="row readings"><span>Supply <b>{number(water?.supplyC)} °C</b></span>
              <span>Return <b>{number(water?.returnC)} °C</b></span></div>
          </section>
          <Alerts info={info} controls={controls}/>
        </>}
      </aside>
    </main>
  </div>
}

export default App
