import { useState } from 'react'
import { post } from '../lib'
import type { Reservation } from '../types'

// Run board part 2 (docs/project_documentation/run_board_design.md): notices that
// someone will need gps3. They never refuse a run. Start, Redo and Queue
// preflight answer 409 while someone else's is in force, and go ahead once the
// person has seen it and sends its id back in despite_reservations.

export const CONFIRM_FIELD = 'despite_reservations'

type Conflict = { message: string; reservations: Reservation[] }

/** The reservations a 409 names, or null if the answer is anything else. */
export function conflictOf(status: number, body: unknown): Conflict | null {
  if (status !== 409 || !body || typeof body !== 'object') return null
  const d = (body as { detail?: unknown }).detail
  if (!d || typeof d !== 'object' || !Array.isArray((d as Conflict).reservations)) return null
  return d as Conflict
}

/** An answer's text for a person: the server's reason or detail when it is text. */
export function answerText(status: number, body: { reason?: unknown; detail?: unknown }): string {
  if (typeof body.reason === 'string') return body.reason
  if (typeof body.detail === 'string') return body.detail
  return `Answered ${status}`
}

export function days(r: Pick<Reservation, 'from' | 'until'>): string {
  return r.from === r.until ? r.from : `${r.from} to ${r.until}`
}

function Line({ r }: { r: Reservation }) {
  return (
    <>
      <strong>{r.owner}</strong> · <span className="mono">{days(r)}</span> · {r.what}
      {r.note && <span className="muted"> · {r.note}</span>}
    </>
  )
}

/** Shown in place of the "queued" message when a press meets someone else's reservation. */
export function ReservedWarning({ conflict, onConfirm, onCancel }: { conflict: Conflict; onConfirm: () => void; onCancel: () => void }) {
  return (
    <div className="banner warn stack" role="alert" style={{ alignItems: 'stretch' }}>
      <strong>{conflict.message}</strong>
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {conflict.reservations.map((r) => <li key={r.id}><Line r={r} /></li>)}
      </ul>
      <span>Nothing has been queued. A reservation is a notice: you may still go ahead.</span>
      <div className="row">
        <button type="button" className="btn" onClick={onConfirm}>Queue it anyway</button>
        <button type="button" className="btn2" onClick={onCancel}>Don't queue</button>
      </div>
    </div>
  )
}

type Form = { from: string; until: string; what: string; note: string }

function addDays(iso: string, n: number): string {
  const d = new Date(`${iso}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

export function ReserveForm({ today, maxDays, initial, onDone, onCancel }: {
  today: string
  maxDays: number
  initial?: Reservation
  onDone: () => void
  onCancel?: () => void
}) {
  const [f, setF] = useState<Form>(initial ? { from: initial.from, until: initial.until, what: initial.what, note: initial.note } : { from: today, until: addDays(today, 6), what: '', note: '' })
  const [err, setErr] = useState<string | null>(null)
  const set = (k: keyof Form) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }))
  const submit = async () => {
    const r = await post<{ detail?: unknown }>(initial ? `/api/reservations/${initial.id}` : '/api/reservations', f)
    if (r.ok) {
      setErr(null)
      onDone()
    } else setErr(answerText(r.status, r.body))
  }
  return (
    <form className="f" onSubmit={(e) => { e.preventDefault(); submit() }} style={{ maxWidth: 560 }}>
      <fieldset>
        <legend>{initial ? 'Change the reservation' : 'Reserve gps3'}</legend>
        <div className="row" style={{ alignItems: 'flex-start' }}>
          <label>From <input type="date" value={f.from} min={initial ? undefined : today} onChange={set('from')} /></label>
          <label>Until <input type="date" value={f.until} min={f.from} max={f.from ? addDays(f.from, maxDays) : undefined} onChange={set('until')} /></label>
        </div>
        <span className="faint" style={{ fontSize: 12 }}>Philippine time, both days included; at most {maxDays} days after the first.</span>
        <label>For what (one line) <input value={f.what} maxLength={120} placeholder="PHSUP 2025 full year" onChange={set('what')} /></label>
        <label>Note (optional) <input value={f.note} maxLength={300} placeholder="please finish redos by Sunday" onChange={set('note')} /></label>
        <div className="row">
          <button type="submit" className="btn" disabled={!f.what.trim() || !f.from || !f.until}>{initial ? 'Save the change' : 'Reserve'}</button>
          {onCancel && <button type="button" className="btn2" onClick={onCancel}>Cancel</button>}
          {!initial && <span className="muted" style={{ fontSize: 13 }}>Every operator is emailed. Runs are not refused: others see it and are asked to confirm.</span>}
        </div>
        {err && <div className="banner warn" role="alert">{err}</div>}
      </fieldset>
    </form>
  )
}

/** The run board's list: in force, coming, and ended in the last 7 days. */
export function ReservationList({ items, today, maxDays, onChanged }: { items: Reservation[]; today: string; maxDays: number; onChanged: () => void }) {
  const [editing, setEditing] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const withdraw = async (r: Reservation) => {
    const a = await post<{ detail?: unknown }>(`/api/reservations/${r.id}/withdraw`, {})
    if (a.ok) {
      setErr(null)
      onChanged()
    } else setErr(answerText(a.status, a.body))
  }
  if (!items.length) return <p className="muted">Nobody has reserved gps3.</p>
  return (
    <>
      <ul style={{ margin: 0, paddingLeft: 20 }}>
        {items.map((r) => (
          <li key={r.id}>
            <Line r={r} />
            {' · '}
            {r.in_force ? <strong>in force now</strong> : r.over ? <span className="muted">ended</span> : <span>coming</span>}
            {r.can_change && !r.over && editing !== r.id && (
              <>
                {' '}<button type="button" className="btn2 sm" onClick={() => setEditing(r.id)}>Change</button>
                {' '}<button type="button" className="btn2 sm" onClick={() => withdraw(r)}>Withdraw</button>
              </>
            )}
            {editing === r.id && (
              <ReserveForm today={today} maxDays={maxDays} initial={r} onDone={() => { setEditing(null); onChanged() }} onCancel={() => setEditing(null)} />
            )}
          </li>
        ))}
      </ul>
      {err && <div className="banner warn" role="alert">{err}</div>}
    </>
  )
}
