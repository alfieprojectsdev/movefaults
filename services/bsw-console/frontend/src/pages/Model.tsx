import { useState } from 'react'
import { post, useApi } from '../lib'
import { usePlaceText } from '../places'
import { href } from '../route'
import type { FaultDefaults, FaultSegment, LitValue, ModelCoverage, ModelList, ModelPreview, ModelSettings, ModelSummary, TsSummary } from '../types'
import { Failed, Loading, When } from './common'
import { Blocked, usePoll } from './Convert'
import { ProfileChart } from './ModelCharts'
import { answerText } from './Reservations'

// One profile across one fault, fitted by the analysis worker. INTERIM: the method and
// its defaults wait for the team's review (docs/SETTLED.md section 3).

const BROKEN = 'The connection to gps3 broke before it answered. Load this page again to see whether the run was queued.'
export const OTHER = 'other'

export function InterimBanner({ label }: { label: string }) {
  return (
    <div className="banner warn" role="note">
      <strong>{label[0].toUpperCase() + label.slice(1)}.</strong>
      <span>The method and its default values are not the team’s settled choice yet. Don’t quote a result from here as a PHIVOLCS result.</span>
    </div>
  )
}

export const TIER = {
  'rate-and-depth': 'These stations could resolve the slip rate and the locking depth. Both are fitted.',
  'rate-only': 'These stations could resolve the slip rate but not the locking depth. The depth is held at the value given and only the rate is fitted.',
  neither: 'These stations could resolve neither the slip rate nor the locking depth. Nothing is fitted.',
} as const

const n1 = (v: number | null) => (v === null ? '—' : v.toFixed(1))

/** What the layout could resolve. The first row decides. */
export function Coverage({ rows }: { rows: ModelCoverage[] }) {
  return (
    <div className="stack">
      <p><strong>{TIER[rows[0].tier]}</strong></p>
      <details>
        <summary>How this was judged</summary>
        <div className="stack" style={{ marginTop: 8 }}>
          <p className="muted" style={{ maxWidth: '75ch', fontSize: 13 }}>
            From where the stations are and how certain their velocities are, not from the velocities themselves: the errors to expect for a fault slipping 20 mm/yr. The first row decides. Rate and depth need errors within 4 mm/yr and 7 km; the rate alone needs 6 mm/yr. A fit also needs enough stations on the profile: 7 for rate and depth, 6 for the rate alone. The test says nothing about a fault locked to only a few km.
          </p>
          <div className="scroll">
            <table className="t">
              <thead><tr><th>If locked to</th><th className="num">Rate error, mm/yr</th><th className="num">Depth error, km</th><th className="num">Stations each side</th></tr></thead>
              <tbody>
                {rows.map((c) => (
                  <tr key={c.depth}><td>{c.depth} km</td><td className="num">{n1(c.sigma_rate)}</td><td className="num">{n1(c.sigma_depth)}</td><td className="num">{c.n_left} and {c.n_right}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </details>
    </div>
  )
}

export function Withheld({ rows }: { rows: ModelPreview['withheld'] }) {
  if (!rows.length) return null
  return <p className="muted" style={{ fontSize: 13 }}>On the profile but without a usable velocity yet: {rows.map((w) => `${w.station} (${w.reason})`).join('; ')}.</p>
}

/** What the velocity field itself warns about: it applies to every run made from it. */
export function FieldNotes({ notes }: { notes: string[] }) {
  if (!notes.length) return null
  return (
    <div className="err-box">
      <strong>About these velocities</strong>
      <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>{notes.map((n) => <li key={n}>{n}</li>)}</ul>
    </div>
  )
}

export function Literature({ name, unit, v, label, read }: { name: string; unit: string; v: LitValue; label: string; read: Record<string, string> }) {
  return (
    <li>
      {name}: <strong>{v.default} {unit}</strong> ({v.low} to {v.high}), {label}. {v.source}. <span className="muted">{read[v.read]}; confidence: {v.confidence.toLowerCase()}.</span>
    </li>
  )
}

export type Form = {
  segment: string; campaign: string; reference: string; lon: string; lat: string; azimuth: string
  depth: string; low: string; high: string; halfwidth: string; reach: string; x0: string; reason: string
}

const EMPTY: Form = {
  segment: '', campaign: '', reference: '', lon: '', lat: '', azimuth: '', depth: '', low: '', high: '',
  halfwidth: '30', reach: '150', x0: '5', reason: '',
}

/** The literature values for a segment. Nothing is offered for a fault the table doesn't hold. */
export function defaultsFor(s: FaultSegment | undefined): Pick<Form, 'azimuth' | 'depth' | 'low' | 'high' | 'x0'> {
  if (!s) return { azimuth: '', depth: '', low: '', high: '', x0: '5' }
  return {
    azimuth: s.azimuth ? String(s.azimuth.default) : '',
    depth: String(s.depth.default), low: String(s.depth.low), high: String(s.depth.high),
    x0: s.x0_search.split(':')[1],
  }
}

const NUMBERS: [keyof Form, string][] = [
  ['lon', 'the longitude'], ['lat', 'the latitude'], ['azimuth', 'the profile’s direction'], ['depth', 'the locking depth'],
  ['low', 'the lowest plausible depth'], ['high', 'the highest plausible depth'], ['halfwidth', 'the half-width'],
  ['reach', 'the length'], ['x0', 'the distance from the trace'],
]

/** Why the form can't be sent yet, or null. The server checks everything again. */
export function problem(f: Form): string | null {
  if (!f.segment) return 'Choose a fault segment.'
  if (!f.campaign) return 'Choose the campaign the velocities come from.'
  if (!f.reference) return 'Choose the reference station.'
  for (const [k, what] of NUMBERS) if (!f[k].trim() || !Number.isFinite(Number(f[k]))) return `Give ${what} as a number.`
  if (!(Number(f.low) <= Number(f.depth) && Number(f.depth) <= Number(f.high))) return 'The locking depth must lie inside its range.'
  return null
}

export function settingsOf(f: Form): ModelSettings {
  return {
    azimuth_deg: Number(f.azimuth), origin_lonlat: [Number(f.lon), Number(f.lat)],
    halfwidth_km: Number(f.halfwidth), reach_km: Number(f.reach), x0_km: Number(f.x0),
    literature_depth_km: [Number(f.depth), Number(f.low), Number(f.high)],
  }
}

function SegmentNotes({ s, d }: { s: FaultSegment; d: FaultDefaults }) {
  return (
    <div className="stack" style={{ fontSize: 13, maxWidth: '85ch' }}>
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {s.azimuth && <Literature name="Profile direction" unit="°" v={s.azimuth} label={d.label} read={d.read} />}
        <Literature name="Locking depth" unit="km" v={s.depth} label={d.label} read={d.read} />
        <Literature name="Slip rate, for comparison only" unit="mm/yr" v={s.rate} label={d.label} read={d.read} />
      </ul>
      {!s.azimuth && <p>No profile direction is in the table for this segment. Use the direction of the fault trace plus 90°.</p>}
      <p>{s.expect}</p>
      <p>Velocities an earthquake biases: {s.avoid}</p>
    </div>
  )
}

export function RunForm({ list, onSent }: { list: ModelList; onSent: () => void }) {
  const placeText = usePlaceText()
  const [f, setF] = useState<Form>(EMPTY)
  const [look, setLook] = useState<ModelPreview | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const ts = useApi<TsSummary>(f.campaign ? `/api/campaigns/${f.campaign}/time-series` : null)
  const summary = ts.data && ts.data.configured && ts.data.campaign === f.campaign ? ts.data : null
  const segment = list.defaults.segments.find((s) => s.key === f.segment)
  // A preview is of the form as it was: any change to what it used takes it away.
  const set = (over: Partial<Form>) => { setF({ ...f, ...over }); setLook(null); setErr(null) }
  const field = (k: keyof Form, label: string, size = 7) => (
    <label>{label} <input value={f[k]} inputMode="decimal" size={size} onChange={(e) => set({ [k]: e.target.value })} /></label>
  )
  const why = problem(f)
  const blocked = list.blocked_because.length > 0
  const send = async (url: string, what: string): Promise<unknown> => {
    setBusy(what)
    setErr(null)
    try {
      const r = await post<{ queued?: string; detail?: unknown }>(url, {
        campaign: f.campaign, reference: f.reference, segment: f.segment, settings: settingsOf(f),
        ...(f.reason.trim() ? { reason: f.reason.trim() } : {}),
      })
      if (r.ok) return r.body
      setErr(answerText(r.status, r.body))
    } catch {
      setErr(BROKEN)
    } finally {
      setBusy(null)
    }
    return null
  }
  const check = async () => setLook((await send('/api/models/preview', 'Reading the velocities…')) as ModelPreview | null)
  const run = async () => {
    const r = (await send('/api/models', 'Sending…')) as { queued: string } | null
    if (r) window.location.hash = href.modelRun(r.queued)
    onSent()
  }
  return (
    <form className="f" onSubmit={(e) => { e.preventDefault(); check() }}>
      <fieldset disabled={busy !== null}>
        <legend>Fault and velocities</legend>
        <div className="row" style={{ alignItems: 'flex-start' }}>
          <label>
            Fault segment
            <select value={f.segment} onChange={(e) => set({ segment: e.target.value, ...defaultsFor(list.defaults.segments.find((s) => s.key === e.target.value)) })}>
              <option value="">Choose…</option>
              {list.defaults.segments.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
              <option value={OTHER}>Another fault</option>
            </select>
          </label>
          <label>
            Velocities from
            <select value={f.campaign} onChange={(e) => set({ campaign: e.target.value, reference: '' })}>
              <option value="">Choose…</option>
              {list.campaigns.map((c) => <option key={c}>{c}</option>)}
            </select>
          </label>
          <label>
            Relative to station
            <select value={f.reference} disabled={!summary} onChange={(e) => set({ reference: e.target.value })}>
              <option value="">{ts.loading ? 'Reading…' : 'Choose…'}</option>
              {(summary?.all_stations ?? []).map((c) => <option key={c} value={c}>{placeText(c)}</option>)}
            </select>
          </label>
        </div>
        {ts.error && <Failed error={ts.error} />}
        {f.campaign && !ts.loading && !ts.error && ts.data && !summary?.all_stations?.length && 'message' in ts.data && <div className="banner warn">{ts.data.message}</div>}
        <span className="muted" style={{ fontSize: 13 }}>The reference station itself is not fitted. Choose a quiet one, with a long record: its own noise goes into every other station’s error, so it changes what the stations can resolve.</span>
        {segment && <SegmentNotes s={segment} d={list.defaults} />}
        {f.segment === OTHER && <p style={{ fontSize: 13 }}>No literature values are held for another fault. Give a depth and a range you can defend: the worldwide average is 14 ± 7 km (Wright et al. 2013).</p>}
      </fieldset>
      <fieldset disabled={busy !== null}>
        <legend>Profile</legend>
        <div className="row" style={{ alignItems: 'flex-start' }}>
          {field('lon', 'Crosses the fault at longitude', 9)}
          {field('lat', 'and latitude', 9)}
          {field('azimuth', 'Direction, degrees from north')}
          {field('halfwidth', 'Half-width, km')}
          {field('reach', 'Length each side, km')}
          {field('x0', 'Fault may sit within, km')}
        </div>
        <span className="muted" style={{ fontSize: 13 }}>Every station inside the half-width and length is used. There is no way to leave one out because it fits badly.</span>
        <div className="row" style={{ alignItems: 'flex-start' }}>
          {field('depth', 'Locking depth, km')}
          {field('low', 'Lowest plausible')}
          {field('high', 'Highest plausible')}
          <label>Note (optional) <input value={f.reason} maxLength={500} size={30} onChange={(e) => setF({ ...f, reason: e.target.value })} /></label>
        </div>
        <span className="muted" style={{ fontSize: 13 }}>The locking depth is used only when the stations can’t resolve one. The fault is locked from the surface down to it.</span>
        <div className="row">
          <button type="submit" className="btn2" disabled={why !== null}>Check the stations</button>
          <span className="muted" style={{ fontSize: 13 }}>{busy ?? why ?? 'The first check of a campaign takes about 15 seconds.'}</span>
        </div>
      </fieldset>
      {look && (
        <fieldset disabled={busy !== null}>
          <legend>{look.stations.length} station(s) on this profile</legend>
          <FieldNotes notes={look.field_notes} />
          <Coverage rows={look.coverage} />
          <ProfileChart stations={look.stations} />
          <Withheld rows={look.withheld} />
          <div><button type="button" className="btn" disabled={blocked || look.coverage[0].tier === 'neither'} onClick={run}>Run the fit</button></div>
        </fieldset>
      )}
      <Blocked why={list.blocked_because} what="A fit can’t be run" />
      {err && <div className="banner warn" role="alert">{err}</div>}
    </form>
  )
}

export function stateText(j: ModelSummary): string {
  if (j.state !== 'done') return j.state === 'running' ? 'Fitting now' : 'Queued'
  if (j.outcome === 'fitted') return 'Fitted'
  if (j.outcome === 'not-resolvable') return 'Not fitted: the stations can’t resolve it'
  if (j.outcome === 'interrupted') return 'Interrupted: run it again'
  if (j.outcome === 'failed') return 'Failed'
  return 'Refused'
}

export default function Model() {
  const { data, error, loading, reload } = useApi<ModelList>('/api/models')
  usePoll(!loading && !!data?.jobs.some((j) => j.state !== 'done'), reload)
  return (
    <>
      <div className="titlebar">
        <div>
          <h1>Model a fault</h1>
          <span className="muted">Slip rate and locking depth from the velocities along one profile.</span>
        </div>
      </div>
      {error && <Failed error={error} />}
      {!data && !error && <Loading what="the model runs" />}
      {data && (
        <>
          <InterimBanner label={data.label} />
          <section className="panel pad"><RunForm list={data} onSent={reload} /></section>
          <section className="panel pad stack">
            <h2>Runs</h2>
            {!data.jobs.length ? <p className="muted">Nothing has been modelled here yet.</p> : (
              <div className="scroll">
                <table className="t">
                  <thead><tr><th>Fault</th><th>Velocities</th><th>Asked</th><th>By</th><th>State</th><th>Note</th></tr></thead>
                  <tbody>
                    {data.jobs.map((j) => (
                      <tr key={j.id}>
                        <td><a href={href.modelRun(j.id)}>{j.name}</a></td>
                        <td className="nowrap">{j.campaign}, relative to {j.reference}</td>
                        <td className="nowrap"><When ts={j.submitted} /></td>
                        <td>{j.by}</td>
                        <td title={j.detail}>{stateText(j)}</td>
                        <td>{j.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </>
  )
}
