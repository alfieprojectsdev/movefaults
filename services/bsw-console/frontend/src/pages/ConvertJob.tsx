import { useState } from 'react'
import { pad3, post, useApi } from '../lib'
import { href } from '../route'
import type { Conversion, ConversionDay } from '../types'
import { Place } from '../places'
import { Failed, Loading, TextViewer, When } from './common'
import { Blocked, outcomeText, settingsBody, settingsProblem, SettingsFields, usePoll, type Settings } from './Convert'
import { answerText } from './Reservations'

// post() throws when no answer came at all.
const BROKEN = 'The connection to gps3 broke before it answered. Load this page again to see whether it was queued.'

const n = (x: number | null | undefined) => (x ?? 0).toLocaleString('en')

/** The day against the team's own file, in words. */
export function teamText(d: ConversionDay): string {
  const t = d.team
  if (!t) return ''
  if (t.state === 'none') return 'None in gps3’s copy of the file server.'
  if (t.state === 'same') return 'Same observations as the team’s file.'
  if (t.state === 'unknown') return `Not compared: ${t.note}`
  return t.copies
    .map((c) => (c.note ? `${c.path}: ${c.note}` : `The team’s ${c.path} has ${n(c.epochs)} epochs, this one ${n(c.ours)}.`))
    .join(' ')
}

/** What an ok day passed. Its notes (raw_to_rinex.py) say where a check was not made or was overruled. */
function passedText(d: ConversionDay, sta: string | null): string {
  const noted = (start: string) => d.reasons.some((r) => r.startsWith(start))
  const date = noted('no ephemerides') ? '' : 'Date confirmed; '
  if (!sta) return `${date}receiver and antenna not checked`
  // The STA file's antenna was written over a different one in the raw file.
  if (noted('antenna written from the STA file')) return `${date}receiver matches ${sta}.STA`
  return `${date}receiver and antenna match ${sta}.STA`
}

function DayState({ d }: { d: ConversionDay }) {
  if (d.decision) {
    return (
      <span title={d.decision.reason}>
        {d.decision.decision === 'accepted' ? 'Accepted' : 'Rejected'} by {d.decision.by}
        {d.decision.reason && <span className="muted">: {d.decision.reason}</span>}
      </span>
    )
  }
  if (d.waiting) return <strong>To decide</strong>
  if (d.status === 'held') return <span>Held, not written</span>
  if (d.status === 'skipped') return <span className="muted">Skipped: too few epochs to be a day</span>
  return <span className="muted">Not open for a decision</span>
}

function Days({ job, sta, days, picked, toggle }: { job: string; sta: string | null; days: ConversionDay[]; picked: Set<string>; toggle: (dates: string[], on: boolean) => void }) {
  const open = days.filter((d) => d.waiting).map((d) => d.date)
  const all = open.length > 0 && open.every((x) => picked.has(x))
  return (
    <div className="scroll">
      <table className="t">
        <thead>
          <tr>
            <th><input type="checkbox" aria-label="All days to decide on" disabled={!open.length} checked={all} onChange={(e) => toggle(open, e.target.checked)} /></th>
            <th>Day</th><th>Result</th><th className="num">Epochs</th><th>Checks</th><th>The team’s file</th><th>RINEX</th>
          </tr>
        </thead>
        <tbody>
          {days.map((d) => (
            <tr key={d.date}>
              <td>{d.waiting && <input type="checkbox" aria-label={`Choose ${d.date}`} checked={picked.has(d.date)} onChange={(e) => toggle([d.date], e.target.checked)} />}</td>
              <td className="nowrap">{d.date}, DOY {pad3(d.doy)}</td>
              <td><DayState d={d} /></td>
              <td className="num">{n(d.epochs)}</td>
              <td>
                {/* An ok day can carry notes: they are shown under the checks it passed. */}
                {d.status === 'ok' && <div>{passedText(d, sta)}</div>}
                {d.status === 'corrected' && <div>Date corrected</div>}
                {d.reasons.map((r) => <div key={r}>{r}</div>)}
              </td>
              <td>{teamText(d)}</td>
              <td>{d.file && <a className="mono" href={`/api/conversions/${job}/days/${d.date}/rinex`} download>{d.file}</a>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Decide({ c, reload }: { c: Conversion; reload: () => void }) {
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const asked = new Set(c.pending.flatMap((p) => p.dates))
  // A day already asked about stays on the page until the worker has answered.
  const days = c.day_list.map((d) => (asked.has(d.date) ? { ...d, waiting: false } : d))
  const open = new Set(days.filter((d) => d.waiting).map((d) => d.date))
  const chosen = [...picked].filter((x) => open.has(x)).sort()
  const toggle = (dates: string[], on: boolean) =>
    setPicked((was) => {
      const next = new Set(was)
      dates.forEach((x) => (on ? next.add(x) : next.delete(x)))
      return next
    })
  const go = async (what: 'accept' | 'reject') => {
    setBusy(true)
    let r
    try {
      r = await post<{ detail?: unknown }>(`/api/conversions/${c.id}/${what}`, { dates: chosen, reason: reason.trim() })
    } catch {
      setErr(BROKEN)
      return
    } finally {
      setBusy(false)
    }
    if (r.ok) {
      setErr(null)
      setPicked(new Set())
      setReason('')
    } else setErr(answerText(r.status, r.body))
    reload()
  }
  const blocked = c.blocked_because.length > 0
  return (
    <section className="panel pad stack">
      <h2>Days</h2>
      {c.pending.map((p, i) => (
        <div key={i} className="banner info" role="status">
          {p.by} asked to {p.kind === 'convert-accept' ? 'accept' : 'reject'} {p.dates.length} day(s); the worker is on it.
        </div>
      ))}
      {c.answered.map((a, i) => (
        <div key={i} className="banner warn">
          <span><When ts={a.at} />: {a.by}’s {a.kind === 'convert-accept' ? 'accept' : 'reject'} was not carried out in full. {a.detail}</span>
        </div>
      ))}
      <span className="muted" style={{ fontSize: 13 }}>Every day is written as {c.station}, the code given with the files. A day is marked if a raw file is named for another station; nothing else checks where they are from.</span>
      <Days job={c.id} sta={c.settings.sta} days={days} picked={picked} toggle={toggle} />
      {open.size > 0 && (
        <form className="f" onSubmit={(e) => e.preventDefault()}>
          <label style={{ maxWidth: 560 }}>Reason (needed to reject) <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} /></label>
          <div className="row">
            <button type="button" className="btn" disabled={blocked || busy || !chosen.length} onClick={() => go('accept')}>Accept {chosen.length} day(s)</button>
            <button type="button" className="btn2" disabled={blocked || busy || !chosen.length || !reason.trim()} onClick={() => go('reject')}>Reject {chosen.length} day(s)</button>
            <span className="muted" style={{ fontSize: 13 }}>Accepting puts a day where a run can use it. A decision can’t be changed.</span>
          </div>
        </form>
      )}
      <Blocked why={c.blocked_because} what="You can’t accept or reject" />
      {err && <div className="banner warn" role="alert">{err}</div>}
    </section>
  )
}

function Again({ c }: { c: Conversion }) {
  const [f, setF] = useState<Settings>({
    station: c.station,
    operator: c.user, // written in the RINEX header as who converted it, so not the first job's
    sta: c.settings.sta ?? '',
    antenna: !!c.settings.antenna_from_sta,
    year: c.settings.year ? String(c.settings.year) : '',
  })
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const problem = settingsProblem(f)
  const go = async () => {
    setBusy(true) // a second click would queue a second conversion
    let r
    try {
      r = await post<{ queued?: string; detail?: unknown }>(`/api/conversions/${c.id}/again`, settingsBody(f))
    } catch {
      setErr(BROKEN)
      return
    } finally {
      setBusy(false)
    }
    if (r.ok && r.body.queued) window.location.hash = href.conversion(r.body.queued)
    else setErr(answerText(r.status, r.body))
  }
  return (
    <details className="panel pad">
      <summary>Convert the same raw files again, with other settings</summary>
      <form className="f" style={{ marginTop: 12 }} onSubmit={(e) => { e.preventDefault(); go() }}>
        <SettingsFields f={f} set={setF} staFiles={c.sta_files} />
        <div className="row">
          <button type="submit" className="btn2" disabled={busy || problem !== null || c.blocked_because.length > 0}>Convert again</button>
          <span className="muted" style={{ fontSize: 13 }}>{problem ?? 'This conversion and its decisions stay as they are.'}</span>
        </div>
        {err && <div className="banner warn" role="alert">{err}</div>}
      </form>
    </details>
  )
}

export default function ConvertJob({ job }: { job: string }) {
  const { data: c, error, loading, reload } = useApi<Conversion>(`/api/conversions/${job}`)
  usePoll(!loading && !!c && (c.state !== 'done' || c.pending.length > 0), reload)
  if (error && !c) return <Failed error={error} />
  if (!c) return <Loading what="the conversion" />
  return (
    <>
      {error && <Failed error={error} />}
      <div className="titlebar">
        <div>
          <span className="crumb"><a href={href.convert()}>Convert</a> / {c.station}</span>
          <h1>{c.station}<Place code={c.station} />: {outcomeText(c)}</h1>
          <span className="muted">
            Sent by {c.by}, <When ts={c.submitted} />
            {c.raw_files.length > 0 && ` · ${c.raw_files.length} raw file(s)`}
            {` · checked against ${c.settings.sta ? `${c.settings.sta}.STA` : 'no station file'}`}
            {c.settings.year ? ` · year given: ${c.settings.year}` : ''}
          </span>
        </div>
      </div>
      {c.state === 'done' && c.outcome !== 'converted' && <div className="banner warn"><span>{c.detail}</span></div>}
      {c.day_list.length > 0 && <Decide c={c} reload={reload} />}
      {c.unread.length > 0 && (
        <section className="panel pad stack">
          <h2>Raw files that could not be used ({c.unread.length})</h2>
          <ul style={{ margin: 0, paddingLeft: 20 }}>
            {c.unread.map((u, i) => <li key={i}><span className="mono">{u.raw_files.join(', ')}</span>: {u.reasons.join('; ')}</li>)}
          </ul>
        </section>
      )}
      {c.state === 'done' && <Again key={c.id} c={c} />}
      {c.log.length > 0 && (
        <details className="panel pad">
          <summary>What the converter printed</summary>
          <TextViewer lines={c.log} />
        </details>
      )}
    </>
  )
}
