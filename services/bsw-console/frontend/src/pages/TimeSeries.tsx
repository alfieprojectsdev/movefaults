import { useCallback, useEffect, useMemo, useState } from 'react'
import { useApi } from '../lib'
import type { Enu, Session, TsField, TsStation, TsSummary } from '../types'
import { defaultScale, speed, withheld } from '../vectors'
import { Place, usePlaceText } from '../places'
import VelocityField, { FieldControls, type Layer } from './VelocityField'
import { Failed, Loading } from './common'
import TsPlot, { type PlotPoint } from './TsPlot'
import OutlierDecision from './OutlierDecision'
import StationMap from './StationMap'

const mm = (v: number) => v.toFixed(2)
const rate = (v: Enu, s: Enu, c: keyof Enu) => `${mm(v[c])} ± ${mm(s[c])}`

/** Read-only: what pogf_geodetic_suite.timeseries.status returns, as it returns it. */
export default function TimeSeries({ campaign }: { campaign: string }) {
  const base = `/api/campaigns/${campaign}/time-series`
  // The reference is the viewer's choice; '' means the server's default, if any.
  const [reference, setReference] = useState('')
  const q = reference ? `?reference=${reference}` : ''
  const sum = useApi<TsSummary>(`${base}${q}`)
  const [station, setStation] = useState('')
  const placeText = usePlaceText()
  const one = useApi<TsStation>(station && station !== reference ? `${base}/${station}${q}` : null)
  const candidates = sum.data && sum.data.configured ? sum.data.all_stations ?? [] : []
  const chosen = sum.data && sum.data.configured ? sum.data.reference : null
  // A default the files do not hold is no choice: show the placeholder, so every
  // real candidate stays pickable.
  const shown = chosen && candidates.includes(chosen) ? chosen : ''
  // useApi keeps the last answer while a new URL loads, or after the URL goes
  // away. Show a station only when the answer is for this station AND this
  // reference, never an old pair under a new heading.
  const current =
    one.data && one.data.configured && one.data.available && station && one.data.station === station && one.data.reference === chosen
      ? one.data
      : null
  const currentProblem =
    one.data && one.data.configured && !one.data.available && station && one.data.station === station && one.data.reference === chosen
      ? one.data.message
      : null
  // The arrow scale someone chose; null is the automatic one.
  const [scale, setScale] = useState<number | null>(null)
  // A new reference is a new field: its arrows get the automatic scale again.
  const pickReference = (r: string) => { setReference(r); setScale(null); if (r === station) setStation('') }
  // A reference just picked is not in `shown` until its summary answers, and neither
  // list nor map knows yet: the reference as a station would never load.
  const pickStation = (s: string) => { if (s !== (reference || shown)) setStation(s) }

  // The velocity field: asked for only when switched on, and shown only when the
  // answer is for the reference now chosen (useApi keeps the last answer).
  const [showField, setShowField] = useState(false)
  const [layer, setLayer] = useState<Layer>('horizontal')
  const fieldApi = useApi<TsField>(showField && shown ? `/api/campaigns/${campaign}/velocity-field${q}` : null)
  const answered = showField && shown && fieldApi.data && fieldApi.data.configured && fieldApi.data.reference === chosen ? fieldApi.data : null
  const field = answered && answered.available ? answered : null
  // The automatic scale puts the typical drawn arrow at about 40 px.
  const auto = useMemo(() => defaultScale((field?.stations ?? []).filter((s) => !withheld(s)).map(speed)), [field])
  const pxPerMm = scale ?? auto
  const onMap = useMemo(() => (field ? { stations: field.stations, layer, pxPerMm } : null), [field, layer, pxPerMm])

  return (
    <>
      <div className="stack">
        <h1>Time series · {campaign}</h1>
        <p className="muted" style={{ maxWidth: '80ch' }}>
          East, north and up per station relative to a reference station, over every year of the campaign, with the offset-aware velocity from the timeseries package (the port of <span className="mono">vel_line_v8.m</span> verified against PHIVOLCS' output) and the offsets from the offsets catalogue. Outliers arrive flagged by the package. Click an epoch on the plot to confirm or override its flag: decisions are recorded with who made them and feed only a side-by-side fit, never the published velocity.
        </p>
      </div>
      {sum.error && <Failed error={sum.error} />}
      {!sum.data && !sum.error && <Loading what="the time series" />}
      {sum.data && !sum.data.configured && (
        <div className="banner idle" role="status"><strong>Not configured.</strong> <span>{sum.data.message}</span></div>
      )}
      {sum.data && sum.data.configured && sum.data.positions && shown && (
        <FieldControls on={showField} onToggle={() => setShowField((v) => !v)} layer={layer} onLayer={setLayer} pxPerMm={pxPerMm} onScale={setScale} />
      )}
      {sum.data && sum.data.configured && sum.data.positions && (
        <StationMap positions={sum.data.positions} distances={sum.data.distances ?? {}} reference={shown} station={station}
          warnDeg={sum.data.reference_warn_deg ?? 5} onReference={pickReference} onStation={pickStation} field={onMap} />
      )}
      {showField && shown && fieldApi.error && <Failed error={fieldApi.error} />}
      {showField && shown && !answered && !fieldApi.error && <Loading what="the velocity field" />}
      {answered && !answered.available && (
        <div className="banner warn" role="status"><strong>Cannot compute the velocity field.</strong> <span>{answered.message}</span></div>
      )}
      {field && <VelocityField field={field} campaign={campaign} query={q} station={station} warnDeg={(sum.data && sum.data.configured && sum.data.reference_warn_deg) || 5} onStation={pickStation} />}
      {candidates.length > 0 && (
        <label className="row" style={{ fontSize: 13 }}>
          Reference station
          <select aria-label="Reference station" value={shown} onChange={(e) => pickReference(e.target.value)}>
            {!shown && <option value="">Choose a reference…</option>}
            {candidates.map((s) => <option key={s} value={s}>{placeText(s)}{sum.data && sum.data.configured && s === sum.data.default_reference ? ' (default)' : ''}</option>)}
          </select>
          <span className="muted">Every series is relative to it; changing it re-fits every station.</span>
        </label>
      )}
      {sum.data && sum.data.configured && !sum.data.available && (
        <div className="banner warn" role="status"><strong>Cannot read the time series.</strong> <span>{sum.data.message}</span></div>
      )}
      {sum.data && sum.data.configured && sum.data.available && !sum.data.reference && (
        <div className="banner idle" role="status">{sum.data.message ?? 'Choose a reference station.'}</div>
      )}
      {sum.data && sum.data.configured && sum.data.available && sum.data.reference && (
        <section className="stack">
          <p style={{ fontSize: 13 }}>
            Daily final CRDs from <span className="mono">{sum.data.crd_dirs.join(', ')}</span>, relative to <span className="mono">{sum.data.reference}</span>; offsets from <span className="mono">{sum.data.offsets_path}</span>. Outlier mode: <strong>{sum.data.outlier_mode}</strong>.
          </p>
          <label className="row" style={{ fontSize: 13 }}>
            Station
            <select value={station} onChange={(e) => pickStation(e.target.value)}>
              <option value="">Choose a station…</option>
              {sum.data.stations.map((s) => <option key={s} value={s}>{placeText(s)}</option>)}
            </select>
          </label>
          {one.error && <Failed error={one.error} />}
          {station && !current && !currentProblem && !one.error && <Loading what={`${station}'s time series`} />}
          {currentProblem && <div className="banner warn" role="status">{currentProblem}</div>}
          {current && <Station key={`${current.station}-${current.reference}`} data={current} base={base} reload={one.reload} />}
        </section>
      )}
      <p className="faint" style={{ fontSize: 13 }}>Open team decision: whether a flagged outlier is excluded from the velocity fit, or only recorded. The mode above says which produced these numbers.</p>
    </>
  )
}

function Station({ data, base, reload }: { data: Extract<TsStation, { available: true }>; base: string; reload: () => void }) {
  const v = data.velocity
  const flagged = data.series.outlier.filter(Boolean).length
  const [picked, setPicked] = useState<{ index: number; point: PlotPoint } | null>(null)
  const [notice, setNotice] = useState<{ text: string; warn?: boolean } | null>(null)
  // Fetched here and not in the popup, which mounts anew for every epoch clicked.
  const session = useApi<Session>('/api/session')
  // Epochs recorded whose decision the page has not reloaded yet.
  const [recorded, setRecorded] = useState<number[]>([])
  useEffect(() => setRecorded([]), [data])
  const close = useCallback(() => setPicked(null), [])
  const fit = data.decided_fit
  const others = data.warnings.filter((w) => w !== data.reference_warning)
  return (
    <div className="stack">
      {data.reference_warning && <div className="banner warn" role="status">{data.reference_warning}.</div>}
      <TsPlot series={data.series} segments={data.segments} offsets={data.offsets} station={data.station}
        decisions={data.decisions} decidedFit={fit} selected={picked?.index ?? null}
        onPick={(index, point) => { setPicked({ index, point }); setNotice(null) }} onViewChange={close}>
        {picked !== null && data.reference && (
          <OutlierDecision key={picked.index} base={base.split('?')[0]} station={data.station} reference={data.reference}
            series={data.series} index={picked.index} point={picked.point} decisions={data.decisions} onClose={close}
            user={session.data?.user ?? null} reloading={recorded.includes(picked.index)}
            onLost={(text) => setNotice({ text, warn: true })}
            onSaved={(text, index) => {
              setNotice({ text })
              setRecorded((r) => [...r, index])
              // The reader may have moved on to another epoch while this was sent.
              setPicked((p) => (p?.index === index ? null : p))
              reload()
            }} />
        )}
      </TsPlot>
      {notice && <div className={`banner ${notice.warn ? 'warn' : 'info'}`} role="status">{notice.text}</div>}
      <section aria-labelledby="ts-vel" className="panel pad stack">
        <h2 id="ts-vel">{data.station}<Place code={data.station} /> · velocity (final segment)</h2>
        <table className="t">
          <thead><tr><th scope="col"></th><th scope="col" className="num">East</th><th scope="col" className="num">North</th><th scope="col" className="num">Up</th></tr></thead>
          <tbody>
            <tr><th scope="row">mm/yr ± 1σ</th>{(['e', 'n', 'u'] as const).map((c) => <td key={c} className="mono num" style={v.short_span ? { textDecoration: 'line-through' } : undefined}>{rate(v.velocity_mm_yr, v.sigma_mm_yr, c)}</td>)}</tr>
            {fit && fit.available && (
              <tr><th scope="row">without {fit.excluded.length} confirmed outlier{fit.excluded.length === 1 ? '' : 's'} <span className="muted">(not published)</span></th>{(['e', 'n', 'u'] as const).map((c) => <td key={c} className="mono num">{rate(fit.velocity.velocity_mm_yr, fit.velocity.sigma_mm_yr, c)}</td>)}</tr>
            )}
          </tbody>
        </table>
        <p style={{ fontSize: 13 }}>
          Span {v.span_yr.toFixed(2)} yr{v.short_span && <strong> · shorter than {data.min_span_years} yr: too little data to mean anything</strong>}
          {!v.covers_latest_epoch && <strong> · the newest epochs sit in an interval too short to fit: this is the rate before the latest event</strong>}
        </p>
        <dl className="kv">
          <dt>Reference</dt><dd>{data.reference}{data.reference && <Place code={data.reference} />}, {data.reference_distance_deg.toFixed(1)}° from {data.station}</dd>
          <dt>Outlier mode</dt><dd><strong>{data.outlier_rule.mode}</strong> ({data.outlier_rule.method}, factor {data.outlier_rule.factor}, {data.outlier_rule.scope.replace('_', ' ')}, on {data.outlier_rule.on.replace('_', ' ')}){data.outlier_rule.mode === 'record' && <span className="muted"> · flagged epochs are reported and kept in the fit</span>}</dd>
          <dt>Outliers flagged</dt><dd>{flagged} of {data.series.t.length} epochs</dd>
          <dt>Offsets catalog</dt><dd>{data.offsets_catalog ? <><span className="mono">{data.offsets_catalog.path}</span><br /><span className="mono" style={{ fontSize: 12 }}>sha256 {data.offsets_catalog.sha256}</span></> : 'none'}</dd>
        </dl>
      </section>
      <section aria-labelledby="ts-seg" className="panel scroll">
        <table className="t">
          <caption id="ts-seg" style={{ textAlign: 'left' }}>Segments, split at the catalogue's events</caption>
          <thead><tr><th scope="col" className="num">#</th><th scope="col">From</th><th scope="col">To</th><th scope="col" className="num">Epochs</th><th scope="col" className="num">In fit</th><th scope="col" className="num">Outliers</th><th scope="col" className="num">East mm/yr</th><th scope="col" className="num">North mm/yr</th><th scope="col" className="num">Up mm/yr</th></tr></thead>
          <tbody>
            {data.segments.map((s) => (
              <tr key={s.index}>
                <td className="num">{s.index}</td><td className="mono">{s.t_start.toFixed(4)}</td><td className="mono">{s.t_end.toFixed(4)}</td>
                <td className="num">{s.n_epochs}</td><td className="num">{s.n_fit}</td><td className="num">{s.n_outliers}</td>
                {(['e', 'n', 'u'] as const).map((c) => <td key={c} className="mono num">{rate(s.velocity_mm_yr, s.sigma_mm_yr, c)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      {data.offsets.length > 0 && (
        <p style={{ fontSize: 13 }}>Offsets: {data.offsets.map((o) => `${o.t.toFixed(4)} ${o.type} (${o.label})${o.within_span ? '' : ', outside the series'}`).join('; ')}</p>
      )}
      {others.length > 0 && <ul className="muted" style={{ fontSize: 13 }}>{others.map((w) => <li key={w}>{w}</li>)}</ul>}
    </div>
  )
}
