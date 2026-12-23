import { useEffect, useRef, useState } from 'react'
import { pad3, size, useApi } from '../lib'
import { href } from '../route'
import type { ConversionList, ConversionSummary, ServerDay } from '../types'
import { Place } from '../places'
import { Failed, Loading, When } from './common'
import { answerText } from './Reservations'

// Raw receiver files to daily RINEX (docs/project_documentation/analysis_jobs_design.md).
// The page sends files and decisions; the analysis worker on gps3 does the work.

const POLL_MS = 3000

/** Read again every few seconds while `on`, so a job's progress shows by itself.
 * Pass on = false while an answer is on its way: reload() drops it, so an answer slower
 * than POLL_MS would never be shown. */
export function usePoll(on: boolean, reload: () => void) {
  const latest = useRef(reload)
  latest.current = reload
  useEffect(() => {
    if (!on) return
    const t = setInterval(() => latest.current(), POLL_MS)
    return () => clearInterval(t)
  }, [on])
}

export function Blocked({ why, what }: { why: string[]; what: string }) {
  if (!why.length) return null
  return (
    <div className="banner idle">
      <span>{what} because {why.join('; and ')}.</span>
    </div>
  )
}

export function outcomeText(j: ConversionSummary): string {
  if (j.state !== 'done') return j.state === 'running' ? 'Converting now' : 'Queued'
  if (j.outcome === 'converted') return j.waiting ? `${j.waiting} day(s) to decide on` : 'Decided'
  if (j.outcome === 'nothing-written') return 'No day could be written'
  if (j.outcome === 'interrupted') return 'Interrupted: convert it again'
  if (j.outcome === 'failed') return 'Failed: convert it again'
  return j.outcome === 'refused' || j.outcome === 'rejected' ? 'Refused' : (j.outcome ?? 'Unknown')
}

export type Settings = { station: string; operator: string; sta: string; antenna: boolean; year: string }

/** What the server takes: empty fields left out. */
export function settingsBody(f: Settings) {
  return {
    station: f.station.trim().toUpperCase(),
    operator: f.operator.trim(),
    ...(f.sta && f.sta !== NO_STA ? { sta: f.sta, antenna_from_sta: f.antenna } : {}),
    ...(f.year ? { year: Number(f.year) } : {}),
  }
}

const NO_STA = '-'

/** Why the settings can't be sent yet, or null. The server checks them all again. */
export function settingsProblem(f: Settings): string | null {
  if (!/^[A-Za-z0-9]{4}$/.test(f.station.trim())) return 'Give the station’s four-character code.'
  if (!f.operator.trim()) return 'Give your initials.'
  if (!f.sta) return 'Choose the station file to check the receiver and antenna against.'
  if (f.year && !/^(19[89]\d|20\d\d)$/.test(f.year)) return 'The year has four digits.'
  return null
}

export function SettingsFields({ f, set, staFiles }: { f: Settings; set: (f: Settings) => void; staFiles: string[] }) {
  return (
    <>
      <div className="row" style={{ alignItems: 'flex-start' }}>
        <label>Station code <input value={f.station} maxLength={4} size={6} placeholder="BATU" onChange={(e) => set({ ...f, station: e.target.value })} />
          {/^[A-Z0-9]{4}$/i.test(f.station.trim()) && <Place code={f.station.trim().toUpperCase()} />}</label>
        <label>Your initials <input value={f.operator} maxLength={20} size={8} onChange={(e) => set({ ...f, operator: e.target.value })} /></label>
        <label>
          Check equipment against
          <select value={f.sta} onChange={(e) => set({ ...f, sta: e.target.value })}>
            <option value="">Choose…</option>
            {staFiles.map((n) => <option key={n} value={n}>{n}.STA</option>)}
            <option value={NO_STA}>Don’t check</option>
          </select>
        </label>
        <label>Year of the data (optional) <input value={f.year} inputMode="numeric" maxLength={4} size={6} onChange={(e) => set({ ...f, year: e.target.value })} /></label>
      </div>
      {f.sta && f.sta !== NO_STA && (
        <label className="cb">
          <input type="checkbox" checked={f.antenna} onChange={(e) => set({ ...f, antenna: e.target.checked })} />
          <span>Write the station file’s antenna in the RINEX header, whatever the raw file says. Without this, a day whose antenna differs is held.</span>
        </label>
      )}
      <span className="faint" style={{ fontSize: 12 }}>Give the year only when a day was held because its date could not be confirmed, as with old receivers that write a date 1024 weeks early.</span>
    </>
  )
}

/** Send the form's line and then the files' bytes, reporting how far it is. fetch() has no upload progress. */
function send(form: object, files: File[], onProgress: (share: number) => void): Promise<{ status: number; body: { queued?: string; detail?: unknown } }> {
  const line = JSON.stringify({ ...form, files: files.map((f) => ({ name: f.name, size: f.size, modified: f.lastModified })) })
  return new Promise((resolve) => {
    const x = new XMLHttpRequest()
    x.open('POST', '/api/conversions')
    x.setRequestHeader('Content-Type', 'application/octet-stream')
    x.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    x.onload = () => {
      let body = {}
      try { body = JSON.parse(x.responseText) } catch { /* the status says enough */ }
      resolve({ status: x.status, body })
    }
    x.onerror = () => resolve({ status: 0, body: { detail: 'The connection broke before gps3 answered. Look at the list below before sending the files again.' } })
    x.send(new Blob([line, '\n', ...files], { type: 'application/octet-stream' }))
  })
}

export function UploadForm({ list, onSent }: { list: ConversionList; onSent: () => void }) {
  const [f, setF] = useState<Settings>({ station: '', operator: list.user, sta: '', antenna: false, year: '' })
  const [files, setFiles] = useState<File[]>([])
  const [share, setShare] = useState<number | null>(null)
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const total = files.reduce((n, x) => n + x.size, 0)
  const problem =
    settingsProblem(f) ??
    (!files.length ? 'Choose the raw files.'
      : files.length > list.max_files ? `At most ${list.max_files} files at a time.`
      : total > list.max_bytes ? `At most ${size(list.max_bytes)} at a time; these are ${size(total)}.`
      : null)
  const blocked = list.blocked_because.length > 0
  const submit = async () => {
    setSaid(null)
    setShare(0)
    const r = await send(settingsBody(f), files, setShare)
    setShare(null)
    if (r.status === 202) {
      setSaid({ ok: true, text: `${files.length} file(s) of ${f.station.trim().toUpperCase()} are stored on gps3 and queued.` })
      setFiles([])
      if (picker.current) picker.current.value = ''
    } else setSaid({ ok: false, text: answerText(r.status, r.body) })
    onSent()
  }
  return (
    <form className="f" onSubmit={(e) => { e.preventDefault(); submit() }}>
      <fieldset disabled={blocked || share !== null}>
        <legend>Convert raw files of one continuous station</legend>
        <label>
          Raw files (Trimble .T00 to .T02, .tgd, .dat; Leica .m00)
          <input ref={picker} type="file" multiple onChange={(e) => { setFiles([...(e.target.files ?? [])]); setSaid(null) }} />
        </label>
        <SettingsFields f={f} set={setF} staFiles={list.sta_files} />
        <div className="row">
          <button type="submit" className="btn" disabled={problem !== null}>Send and convert</button>
          <span className="muted" style={{ fontSize: 13 }}>
            {share !== null ? `Sending: ${Math.round(share * 100)}%` : (problem ?? `${files.length} file(s), ${size(total)}`)}
          </span>
        </div>
        <span className="muted" style={{ fontSize: 13 }}>gps3 keeps the raw files for good. Nothing converted is used in a run until someone accepts it.</span>
      </fieldset>
      <Blocked why={list.blocked_because} what="Files can’t be sent" />
      {said && <div className={`banner ${said.ok ? 'info' : 'warn'}`} role={said.ok ? 'status' : 'alert'}>{said.text}</div>}
    </form>
  )
}

function Jobs({ jobs }: { jobs: ConversionSummary[] }) {
  if (!jobs.length) return <p className="muted">Nothing has been converted here yet.</p>
  return (
    <div className="scroll">
      <table className="t">
        <thead><tr><th>Station</th><th>Sent</th><th>By</th><th>State</th><th className="num">Days</th><th className="num">Held</th><th className="num">Accepted</th><th className="num">Rejected</th></tr></thead>
        <tbody>
          {jobs.map((j) => (
            <tr key={j.id}>
              <td><a className="mono" href={href.conversion(j.id)}>{j.station}</a><Place code={j.station} /></td>
              <td className="nowrap"><When ts={j.submitted} /></td>
              <td>{j.by}</td>
              <td title={j.detail}>{j.waiting ? <strong>{outcomeText(j)}</strong> : outcomeText(j)}</td>
              <td className="num">{j.days || ''}</td>
              <td className="num">{j.held || ''}</td>
              <td className="num">{j.accepted || ''}</td>
              <td className="num">{j.rejected || ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const zipUrl = (station: string, state: string) => `/api/file-server/${station}/${state}.zip`

function ServerTable({ rows, state }: { rows: ServerDay[]; state: 'missing' | 'differs' }) {
  const stations = [...new Set(rows.map((r) => r.station))]
  return (
    <>
      <div className="row">
        {stations.map((s) => (
          <a key={s} className="btn2" href={zipUrl(s, state)} download>
            Download {s}: {rows.filter((r) => r.station === s).length} day(s), zip
          </a>
        ))}
      </div>
      <div className="scroll">
        <table className="t">
          <thead><tr><th>File</th><th>Day</th><th className="num">Epochs</th>{state === 'differs' && <th>On the file server</th>}<th>Accepted</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.file + r.date}>
                <td className="mono">{r.file}</td>
                <td className="nowrap">{r.date}, DOY {pad3(r.doy)}</td>
                <td className="num">{r.epochs.toLocaleString('en')}</td>
                {state === 'differs' && <td>{r.team.map((c) => <div key={c.path}><span className="mono">{c.path}</span>: {c.note || `${(c.epochs ?? 0).toLocaleString('en')} epochs`}</div>)}</td>}
                <td className="nowrap">{r.accepted_by}, <When ts={r.accepted_at} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}

/** Accepted days a person still has to put on the file server; gps3 never writes there. */
export function ForTheServer() {
  const { data, error, loading, reload } = useApi<{ rows: ServerDay[] }>('/api/file-server')
  if (error) return <Failed error={error} />
  if (!data) return <Loading what="the accepted days and the file server copy" />
  const of = (state: ServerDay['state']) => data.rows.filter((r) => r.state === state)
  const fresh = of('missing')
  const replace = of('differs')
  const broken = of('unreadable')
  return (
    <div className="stack">
      <p className="muted" style={{ maxWidth: '75ch' }}>
        gps3 can’t write to the file server. Whoever sent the raw files downloads these days and uploads them there. A day
        leaves this list once it shows in gps3’s own copy of the file server, which can be some days behind.
      </p>
      <h3 style={{ margin: 0, fontSize: 14 }}>New days ({fresh.length})</h3>
      {fresh.length > 0 && <p className="muted" style={{ maxWidth: '75ch' }}>None of these is in gps3’s copy. The file server may have been given one since: if it already has a file for a day, don’t replace it. Ask whoever keeps the file server.</p>}
      {fresh.length ? <ServerTable rows={fresh} state="missing" /> : <p className="muted">None to upload.</p>}
      <h3 style={{ margin: 0, fontSize: 14 }}>Would replace a file already there ({replace.length})</h3>
      {replace.length ? (
        <>
          <div className="banner warn">The file server already has these days, with different observations. Ask whoever keeps the file server before replacing any of them.</div>
          <ServerTable rows={replace} state="differs" />
        </>
      ) : <p className="muted">None.</p>}
      {broken.length > 0 && (
        <div className="err-box" role="alert">
          Could not be checked:
          <ul style={{ margin: 0, paddingLeft: 20 }}>{broken.map((r) => <li key={r.file + r.date}>{r.file}: {r.note}</li>)}</ul>
        </div>
      )}
      <div><button type="button" className="btn2 sm" disabled={loading} onClick={reload}>{loading ? 'Checking…' : 'Check again'}</button></div>
    </div>
  )
}

export default function Convert() {
  const { data, error, loading, reload } = useApi<ConversionList>('/api/conversions')
  usePoll(!loading && !!data?.jobs.some((j) => j.state !== 'done'), reload)
  return (
    <>
      <div className="titlebar">
        <div>
          <h1>Convert raw files to RINEX</h1>
          <span className="muted">Raw receiver files in, daily RINEX 2 files out, each checked and compared with the team’s own.</span>
        </div>
      </div>
      {error && <Failed error={error} />}
      {!data && !error && <Loading what="the conversions" />}
      {data && (
        <>
          <section className="panel pad"><UploadForm list={data} onSent={reload} /></section>
          <section className="panel pad stack"><h2>Conversions</h2><Jobs jobs={data.jobs} /></section>
          <section className="panel pad stack"><h2>To upload to the file server</h2><ForTheServer /></section>
        </>
      )}
    </>
  )
}
