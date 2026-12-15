import { pad3, useApi } from '../lib'
import { href } from '../route'
import type { Board, BoardItem } from '../types'
import { When } from './common'

// The run board, part 1 (docs/project_documentation/run_board_design.md): who
// holds gps3, about until when, and who is waiting. A display of the worker's
// records; nothing here changes what runs.

const KIND: Record<string, string> = { start: 'run', run: 'run', preflight: 'preflight', redo: 'redo' }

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
  const { data: b } = useApi<Board>('/api/board')
  if (!b) return null
  if (!b.signed_in) return <p className="muted">Sign in to see who is using gps3 and who is waiting.</p>
  return (
    <section className="panel pad stack" aria-label="Who is using gps3">
      <h2 style={{ margin: 0, fontSize: 15 }}>Running now</h2>
      <Running b={b} />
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
                ? <strong>past its expiry: dropped, not run, as soon as the current run ends</strong>
                : <>expires <When ts={x.expires} /> if still waiting</>}
            </li>
          ))}
        </ul>
      )}
      <p className="faint" style={{ fontSize: 12, margin: 0 }}>
        A request still waiting {b.max_age_hours} hours after it was queued is dropped without being run, even when it waited only because another run held gps3.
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
