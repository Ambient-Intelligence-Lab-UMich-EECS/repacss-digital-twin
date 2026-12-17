import type { Sensor } from './layout'
import { sensors } from './plugins'
import type { start, Twin } from './scene'
import { sampleRates, sensorMetrics, sensorMounts, type SensorState } from './sensors'

// Keep the recorded precision so a value just below the alarm cannot round up to it.
function reading(sensor: Sensor, value: number) {
  return value.toFixed(sensor.metric === 'powerKW' ? 3 : 2)+' '+sensorMetrics[sensor.metric].unit
}

export function SensorPeak({ sensor, state }: { sensor: Sensor; state?: SensorState }) {
  if (!state?.readings.length) return <b>—</b>
  const value = Math.max(...state.readings.map(r => r.value))
  return <b className={value >= state.settings.threshold ? 'alarm' : ''}>
    {reading(sensor, value)}
  </b>
}

export function SensorPanel({ info, controls }: { info: Twin; controls: Awaited<ReturnType<typeof start>> | null }) {
  const sensor = sensors.find(s => s.id === info.sensorId)!
  const state = info.sensorStates[sensor.id]
  const { unit, min, limit } = sensorMetrics[sensor.metric]
  const mounts = sensorMounts(sensor)
  const settings = state?.settings
  const alarms = state?.readings.filter(r => r.alarm).length ?? 0
  return <div id="sensor-panel">
    <section>
      <div className="row">
        <h1>Sensors</h1>
        <button onClick={() => controls?.toggleSensors()} disabled={!controls}>Rack inspector</button>
      </div>
      <p>Select a sensor to fly to its mount.</p>
      {sensors.map(s => {
        const current = info.sensorStates[s.id]
        const hidden = current?.settings.visible === false
        return <button key={s.id} className="sensor-entry" data-sensor={s.id}
          aria-pressed={s.id === sensor.id} disabled={!info.ready} onClick={() => controls?.locateSensor(s.id)}>
          <span className="row"><strong>{s.label}</strong><span>{hidden ? 'Show & locate' : 'Locate'} ↗</span></span>
          <span className="row"><b>{s.id} · {current?.settings.mount ?? s.mount}</b></span>
          <span className="row">{sensorMetrics[s.metric].label} sensor
            <span>Peak <SensorPeak sensor={s} state={current} /></span>
          </span>
        </button>
      })}
    </section>
    {settings && <>
      <section className="sensor-controls">
        <div className="row">
          <h2>{sensor.id} settings</h2>
          <button aria-pressed={settings.visible} onClick={() => controls?.configureSensor({ visible: !settings.visible })}>
            {settings.visible ? 'Hide in 3D' : 'Show in 3D'}
          </button>
        </div>
        <div className="row">
          <label htmlFor="sensor-position">Aisle position</label><b>{settings.mount}</b>
        </div>
        <input id="sensor-position" type="range" min={0} max={mounts.length-1} step={1} disabled={mounts.length < 2}
          value={mounts.findIndex(m => m.id === settings.mount)} aria-valuetext={settings.mount}
          onChange={e => controls?.configureSensor({ mount: mounts[e.currentTarget.valueAsNumber].id })} />
        <div className="micro row"><span>South</span><span>North</span></div>
        <div className="row"><span id="sample-label">Sample rate</span></div>
        <div className="segment" role="group" aria-labelledby="sample-label">
          {sampleRates.map(hz => <button key={hz} aria-pressed={hz === settings.hz}
            onClick={() => controls?.configureSensor({ hz })}>{hz} Hz</button>)}
        </div>
        <div className="row">
          <label htmlFor="sensor-alarm">Alarm threshold</label><b>{settings.threshold} {unit}</b>
        </div>
        <input id="sensor-alarm" type="range" min={min} max={limit} step={.5} value={settings.threshold}
          aria-valuetext={settings.threshold+' '+unit}
          onChange={e => controls?.configureSensor({ threshold: e.currentTarget.valueAsNumber })} />
        <div className="micro row"><span>{min} {unit}</span><span>{limit} {unit}</span></div>
      </section>
      <section>
        <div className="row">
          <h2>Strip readings</h2>
          <span className={'badge '+(alarms ? 'alarm' : 'published')}>
            {alarms ? alarms+' at or above limit' : 'No alarms'}
          </span>
        </div>
        <div className="sensor-readings">
          {state.readings.map(({ rack, value, color, alarm }, i) =>
            <button key={i} title={'Inspect '+rack} onClick={() => controls?.select(rack)}>
              <i style={{ backgroundColor: color }} />{rack}
              <b className={alarm ? 'alarm' : ''}>{alarm && '! '}{reading(sensor, value)}</b>
            </button>)}
        </div>
        <p>Readings are simulated. Settings last for this tab.</p>
      </section>
    </>}
  </div>
}
