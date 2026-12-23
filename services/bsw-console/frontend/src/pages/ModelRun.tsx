import { useApi } from '../lib'
import { href } from '../route'
import type { ModelFit, ModelInterval, ModelName, ModelResult, ModelRunDetail } from '../types'
import { Place } from '../places'
import { Failed, Loading, TextViewer, When } from './common'
import { usePoll } from './Convert'
import { Coverage, FieldNotes, InterimBanner, Literature, stateText, Withheld } from './Model'
import { MisfitChart, ProfileChart } from './ModelCharts'

type Fitted = Extract<ModelResult, { state: 'fitted' }>

const n1 = (v: number | null | undefined) => (v == null ? '—' : v.toFixed(1))
const range = (i: ModelInterval | undefined) => (i ? ` (${n1(i.low)} to ${n1(i.high)})` : '')
const NAMES: Record<ModelName, string> = { locked: 'Locked fault', creep: 'Creeping to the surface', none: 'No fault' }

function Row({ name, f, iv, held }: { name: string; f: ModelFit; iv?: Record<string, ModelInterval>; held?: boolean }) {
  return (
    <tr>
      <th scope="row">{name}</th>
      <td className="num nowrap">{n1(f.rate)}{range(iv?.rate)}</td>
      <td className="num nowrap">{f.depth === null ? '—' : held ? `${f.depth} held` : `${f.depth}${range(iv?.depth)}`}</td>
      <td className="num nowrap">{n1(f.x0)}{range(iv?.x0)}</td>
      <td className="num nowrap">{f.trend_fitted ? `${n1(f.trend_per_100km)}${f.trend_at_limit ? ', at its limit' : ''}` : 'none'}</td>
      <td className="num">{f.reduced_chi2.toFixed(1)}</td>
    </tr>
  )
}

function Answer({ d, r }: { d: ModelRunDetail; r: Fitted }) {
  const [depth, low, high] = d.settings.literature_depth_km
  const lit = d.defaults?.depth
  const own = !lit || lit.default !== depth || lit.low !== low || lit.high !== high
  return (
    <>
      {r.warnings.length > 0 && (
        <div className="err-box">
          <strong>Before using this</strong>
          <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>{r.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      <section className="panel pad stack">
        <h2>Fitted models</h2>
        <div className="scroll">
          <table className="t">
            <thead>
              <tr>
                <th>Model</th><th className="num">Slip rate, mm/yr</th><th className="num">Locked from surface to, km</th>
                <th className="num">Position, km</th><th className="num">Trend, mm/yr per 100 km</th><th className="num">Reduced χ²</th>
              </tr>
            </thead>
            <tbody>
              <Row name={NAMES.locked} f={r.fits.locked} iv={r.intervals.locked} held={r.depth_held} />
              {r.without_trend && <Row name={r.without_trend.trend_fitted ? 'Locked fault, with a trend' : 'Locked fault, without the trend'} f={r.without_trend} held={r.depth_held} />}
              {r.depth_ends.map((f) => <Row key={f.depth} name={`Locked fault, depth held at ${f.depth} km`} f={f} held />)}
              <Row name={NAMES.creep} f={r.fits.creep} iv={r.intervals.creep} />
              <Row name={NAMES.none} f={r.fits.none} />
            </tbody>
          </table>
        </div>
        <p className="muted" style={{ fontSize: 13, maxWidth: '90ch' }}>
          In brackets: the 95% range over resampled stations. A positive rate is left-lateral. The trend stands for strain other faults cause; it is held within ±{r.trend_limit_per_100km} mm/yr per 100 km. A reduced χ² well above 1 is a poor fit.
        </p>
        {r.depth_held && (
          <p style={{ fontSize: 13 }}>
            The depth was not fitted. {own ? 'It was typed in by whoever ran this.' : `${d.default_label}: ${lit.source}.`}
          </p>
        )}
      </section>
      <section className="panel pad stack"><h2>Velocities and models</h2><ProfileChart stations={r.stations} curve={r.curve} /></section>
      <section className="panel pad stack">
        <h2>Misfit at each locking depth</h2>
        <p className="muted" style={{ fontSize: 13, maxWidth: '90ch' }}>A flat curve means these velocities can’t tell one depth from another.</p>
        <MisfitChart m={r.misfit} held={r.depth_held ? r.fits.locked.depth : null} />
      </section>
    </>
  )
}

function Stations({ r }: { r: ModelResult }) {
  const fitted = r.state === 'fitted'
  return (
    <section className="panel pad stack">
      <h2>Stations used ({r.stations.length})</h2>
      <Withheld rows={r.withheld} />
      <div className="scroll">
        <table className="t">
          <thead><tr><th>Station</th><th className="num">Distance, km</th><th className="num">Along the fault, mm/yr</th>{fitted && <><th className="num">Off the locked model</th><th className="num">Off the creeping one</th></>}</tr></thead>
          <tbody>
            {r.stations.map((s) => (
              <tr key={s.station}>
                <th scope="row" className="mono">{s.station}<Place code={s.station} /></th>
                <td className="num">{n1(s.x_km)}</td>
                <td className="num nowrap">{n1(s.v)} ± {n1(s.sigma)}</td>
                {fitted && <><td className="num">{n1(s.residual?.locked)}</td><td className="num">{n1(s.residual?.creep)}</td></>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function ModelRun({ job }: { job: string }) {
  const { data: d, error, loading, reload } = useApi<ModelRunDetail>(`/api/models/${job}`)
  usePoll(!loading && !!d && d.state !== 'done', reload)
  if (error && !d) return <Failed error={error} />
  if (!d) return <Loading what="the model run" />
  const r = d.result
  const s = d.settings
  return (
    <>
      {error && <Failed error={error} />}
      <div className="titlebar">
        <div>
          <span className="crumb"><a href={href.model()}>Model</a> / {d.name}</span>
          <h1>{d.name}: {stateText(d)}</h1>
          <span className="muted">
            Asked by {d.by}, <When ts={d.submitted} /> · {d.campaign} velocities relative to {d.reference} · across the fault at {s.origin_lonlat[0]}, {s.origin_lonlat[1]}, direction {s.azimuth_deg}° · half-width {s.halfwidth_km} km, {s.reach_km} km each side
            {d.reason && ` · ${d.reason}`}
          </span>
        </div>
      </div>
      <InterimBanner label={d.label} />
      {d.state === 'done' && !r && <div className="banner warn"><span>{d.detail}</span></div>}
      {r && (
        <>
          <FieldNotes notes={r.field_notes} />
          {r.state === 'fitted' && <Answer d={d} r={r} />}
          <section className="panel pad stack"><h2>What the stations could resolve</h2><Coverage rows={r.coverage} /></section>
          {d.defaults && (
            <section className="panel pad stack">
              <h2>Published values, for comparison</h2>
              <ul style={{ margin: 0, paddingLeft: 20, fontSize: 13 }}>
                <Literature name="Slip rate" unit="mm/yr" v={d.defaults.rate} label={d.default_label} read={d.read} />
                <Literature name="Locking depth" unit="km" v={d.defaults.depth} label={d.default_label} read={d.read} />
              </ul>
              <p style={{ fontSize: 13 }}>{d.defaults.expect}</p>
            </section>
          )}
          <Stations r={r} />
        </>
      )}
      {d.files.length > 0 && (
        <p style={{ fontSize: 13 }}>
          Files: {d.files.map((n, i) => <span key={n}>{i > 0 && ' · '}<a href={`/api/models/${d.id}/files/${n}`} download>{n}</a></span>)}
        </p>
      )}
      {d.log.length > 0 && <details className="panel pad"><summary>What the fit printed</summary><TextViewer lines={d.log} /></details>}
    </>
  )
}
