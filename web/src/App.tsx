import { useEffect, useRef, useState } from 'react'
import { initial, start } from './scene'
import { maxAngle, type Link } from './stream'
import './App.css'

const mm = (m: number) => (Math.max(0, m) * 1000).toFixed(2)

function App() {
  const canvas = useRef<HTMLCanvasElement>(null)
  const controls = useRef<Awaited<ReturnType<typeof start>> | null>(null)
  const [info, setInfo] = useState(initial)
  const [link, setLink] = useState<Link>('Connecting')
  const [error, setError] = useState('')
  const [target, setTarget] = useState(0)
  const [dropped, setDropped] = useState(false)
  const live = link === 'Live'
  const pose = info.lastState?.joints
  const angle = pose?.crank ?? 0

  useEffect(() => {
    let closed = false
    start(canvas.current!, setInfo, setLink, setError).then(result => {
      if (closed) result.dispose()
      else controls.current = result
    }).catch(err => setError(String(err)))
    return () => {
      closed = true
      controls.current?.dispose()
    }
  }, [])

  function command(value: number) {
    setTarget(value)
    void controls.current?.command(value)
  }

  return (
    <>
      <header>
        <div className="brand">
          <svg width="33" height="34" viewBox="0 0 34 34" fill="none" aria-hidden="true">
            <path d="M13 5H5v17h9M21 5h8v17h-9" stroke="#ff9d49" strokeWidth="5" />
            <path d="M5 29h24" stroke="white" strokeWidth="4" />
          </svg>
          <span>Motion lab</span>
        </div>
        <div className="telemetry">
          <span className={live ? 'connected' : ''} role="status" data-testid="link">
            {link === 'Local replay' ? 'WS off · Local replay' : 'WS · ' + link}
          </span>
          <span data-testid="backend">{info.backend}</span>
          <span>{info.fps} FPS</span>
        </div>
      </header>
      <main>
        <section className="viewport" aria-label="Gripper assembly">
          <canvas ref={canvas} aria-label="3D gripper" />
          <div className="sceneTitle">
            <p className="eyebrow">Parallel jaw · 01</p>
            <h1>Twin gripper</h1>
          </div>
          <div className="sceneFooter">
            <span>{info.hovered || (info.ready ? 'Point to a part to identify it' : 'Load assembly…')}</span>
            <span>{info.asset}</span>
          </div>
          {error && <p className="error" role="alert">{error}</p>}
        </section>
        <aside>
          <section className="reading">
            <p className="eyebrow">Jaw opening</p>
            <output data-testid="opening">{info.ready ? mm(info.opening) : '—'} <small>mm</small></output>
            <div className="measurement" aria-hidden="true"><b /><i /><b /></div>
          </section>
          <section className="control">
            <div className="row">
              <label htmlFor="target">Crank target</label>
              <strong>{(live ? target : angle).toFixed(2)} rad</strong>
            </div>
            <input id="target" type="range" min={0} max={maxAngle} step={0.01}
              disabled={!live} value={live ? target : angle}
              onChange={event => command(event.currentTarget.valueAsNumber)} />
            <div className="row limits"><span>Open</span><span>Closed</span></div>
            {!live && <p className="note">{link === 'Connecting' ? 'Wait for the first state.' : 'Replay controls the motion.'}</p>}
            <dl>
              <div><dt>Crank angle</dt><dd>{angle.toFixed(3)} rad</dd></div>
              <div><dt>Left slide</dt><dd>{mm(pose?.left ?? 0)} mm</dd></div>
              <div><dt>Right slide</dt><dd>{mm(pose?.right ?? 0)} mm</dd></div>
              <div><dt>MuJoCo contacts</dt><dd>{info.lastState?.contacts.length ?? 0}</dd></div>
            </dl>
          </section>
          <section className="contact">
            <div className="row"><h2>Contact test</h2><span className="badge">browser-local</span></div>
            <p className="note">Rapier counts contacts on the fingers. The block does not change the joint motion.</p>
            <button type="button" disabled={!info.ready} onClick={() => {
              controls.current?.drop()
              setDropped(true)
            }}>
              <svg width="18" height="18" viewBox="0 0 20 20" fill="none" aria-hidden="true">
                <path d="M10 1v12m-5-5 5 5 5-5M2 17h16" stroke="currentColor" strokeWidth="2" />
              </svg>
              {dropped ? 'Drop block again' : 'Drop test block'}
            </button>
            <div className="row contactCount"><span>Rapier contacts</span><strong>{info.browserContacts}</strong></div>
          </section>
        </aside>
      </main>
    </>
  )
}

export default App
