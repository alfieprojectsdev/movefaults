import { useState } from 'react'
import { pad3, useApi } from '../lib'
import { href } from '../route'
import type { Board, BoardItem } from '../types'
import { When } from './common'
import { ReservationList, ReserveForm } from './Reservations'

// The run board (docs/project_documentation/run_board_design.md): who holds
// gps3, about until when, who is waiting (part 1), and who has said they will
// need it (part 2, reservations). Nothing here changes what runs.

const KIND: Record<string, string> = { start: 'run', run: 'run', preflight: 'preflight', redo: 'redo' }

// Free waiting time left, to the nearest hour, or in minutes under an hour.
function hours(h: number): string {
  return h >= 1 ? `about ${Math.round(h)} h` : `${Math.max(1, Math.round(h * 60))} min`
}

function What({ x }: { x: BoardItem }) {
  const days = x.days.length ? (x.days[0] === x.days[1] ? `DOY ${pad3(x.days[0])}` : `DOY ${pad3(x.days[0])}–${pad3(x.days[1])}`) : ''
  return (
    <>
      <strong>{x.owner ?? 'unknown'}</strong> · {KIND[x.kind ?? ''] ?? x.kind} {x.campaign} {x.year} {days}
    </>
  )
}

// Why nothing in the queue will start, when the worker says so; null when it will.
function stalled(b: Board): string | null {
  if (!b.worker_alive) return 'No run worker is running, so nothing waiting here will start until one is.'
  if (b.worker_state === 'halted') return 'The run worker is halted, so nothing waiting here will start until a person clears the halt.'
  if (b.worker_state === 'blocked-by-running-bpe') return 'The run worker found a BPE running without the BPE lock, so nothing waiting here will start until it has exited.'
  return null
}

function Running({ b }: { b: Board }) {
  const r = b.running
  if (!r) {
    if (b.lock_holder) return <p>The BPE lock is held by <span className="mono">{b.lock_holder}</span>, a run the service did not start, so nothing more is known about it.</p>
    return <p>Nothing is running. gps3 is free.</p>
  }
  if (r.state === 'starting') {
    return <p><What x={r} /> · taken from the queue, starting.</p>
  }
  if (r.state === 'finishing') {
    return <p><What x={r} /> · its run has ended; the worker is running the checks after it and recording the outcome.</p>
  }
  if (r.state === 'stranded') {
    return <p><What x={r} /> · taken from the queue by a worker that is no longer running, so nothing is running it.</p>
  }
  return (
    <p>
      <What x={r} />
      {!r.console && <span className="muted"> · started outside the console</span>}
      {' · '}
      {r.campaign && r.year && <a href={href.run(r.campaign, r.year, r.run ?? undefined, 'running')}>{r.done} of {r.total} days</a>}
      {' · started '}<When ts={r.started} />
      {' · '}
      {r.estimated_finish
        ? <>estimated finish <When ts={r.estimated_finish} /> <span className="muted">(from its pace so far; early on it runs late)</span></>
        : <span className="muted">no estimated finish until its first block of days is done</span>}
    </p>
  )
}

export default function RunBoard() {
  const { data: b, reload } = useApi<Board>('/api/board')
  const [reserving, setReserving] = useState(false)
  if (!b) return null
  if (!b.signed_in) return <p className="muted">Sign in to see who is using gps3 and who is waiting.</p>
  return (
    <section className="panel pad stack" aria-label="Who is using gps3">
      <h2 style={{ margin: 0, fontSize: 15 }}>Running now</h2>
      <Running b={b} />
      <h2 style={{ margin: 0, fontSize: 15 }}>Reserved ({b.reservations.length})</h2>
      <ReservationList items={b.reservations} today={b.reservation_today} maxDays={b.reservation_max_days} onChanged={reload} />
      {b.can_reserve && !reserving && (
        <div><button type="button" className="btn2 sm" onClick={() => setReserving(true)}>Reserve gps3</button></div>
      )}
      {reserving && (
        <ReserveForm today={b.reservation_today} maxDays={b.reservation_max_days} onDone={() => { setReserving(false); reload() }} onCancel={() => setReserving(false)} />
      )}
      <h2 style={{ margin: 0, fontSize: 15 }}>Waiting ({b.waiting.length})</h2>
      {b.waiting.length > 0 && stalled(b) && <div className="banner warn" role="alert">{stalled(b)}</div>}
      {b.waiting.length === 0 ? (
        <p className="muted">Nothing is waiting.</p>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 20 }}>
          {b.waiting.map((x) => (
            <li key={x.id ?? ''}>
              <What x={x} /> · queued <When ts={x.queued} /> ·{' '}
              {x.past_expiry
                ? <strong>past its expiry: dropped, not run, {x.expiry_paused ? 'when gps3 is next free' : "at the worker's next look"}</strong>
                : x.expiry_paused
                  ? <>expiry paused while {b.worker_state === 'halted' ? 'the worker is halted' : 'gps3 is busy'}{x.free_hours_left !== null && <>; {hours(x.free_hours_left)} of free time left</>}</>
                  : <>expires <When ts={x.expires} /> if still waiting</>}
            </li>
          ))}
        </ul>
      )}
      <p className="faint" style={{ fontSize: 12, margin: 0 }}>
        A request that has waited {b.max_age_hours} hours while gps3 was free is dropped without being run. Time while a run holds gps3 does not count.
      </p>
      {b.expired.length > 0 && (
        <>
          <h2 style={{ margin: 0, fontSize: 15 }}>Expired in the last 7 days ({b.expired.length})</h2>
          <ul style={{ margin: 0, paddingLeft: 20 }}>
            {b.expired.map((x) => (
              <li key={x.id ?? ''}>
                <What x={x} /> · queued <When ts={x.queued} /> · dropped <When ts={x.expired} />
              </li>
            ))}
          </ul>
          <p className="faint" style={{ fontSize: 12, margin: 0 }}>None of these ran. Queue them again if they are still wanted.</p>
        </>
      )}
    </section>
  )
}
