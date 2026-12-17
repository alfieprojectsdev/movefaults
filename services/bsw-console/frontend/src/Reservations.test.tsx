import { act, fireEvent, render, screen } from '@testing-library/react'
import RunBoard from './pages/RunBoard'
import Redo from './pages/Redo'
import { conflictOf } from './pages/Reservations'
import type { Board, Reservation } from './types'

// Run board part 2: reservations are shown, made, changed and withdrawn on the
// board, and a 409 naming someone else's turns a run button into a question.

const T = 1797170000

const res = (over: Partial<Reservation> = {}): Reservation => ({
  id: 'r-20261217T020000Z-0000abcd', owner: 'abc', from: '2026-12-20', until: '2026-12-27',
  what: 'PHSUP 2025 full year', note: 'please finish redos by Sunday', begins: T, ends: T + 8 * 86400,
  in_force: false, over: false, mine: false, can_change: false, ...over,
})

function board(over: Partial<Board> = {}): Board {
  return { signed_in: true, running: null, lock_holder: '', waiting: [], expired: [], max_age_hours: 24, worker_alive: true, worker_state: 'idle', reservations: [], can_reserve: true, reservation_today: '2026-12-17', reservation_max_days: 14, now: T, ...over }
}

type Call = { url: string; body: unknown }

function serve(routes: (url: string, body: unknown) => [number, unknown]): Call[] {
  const calls: Call[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(String(init.body)) : undefined
    if (init?.method === 'POST') calls.push({ url, body })
    const [status, out] = routes(url, body)
    return new Response(JSON.stringify(out), { status })
  }))
  return calls
}
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
afterEach(() => vi.unstubAllGlobals())

it('lists reservations, in force and coming, with the owner, dates and note', async () => {
  serve(() => [200, board({ reservations: [res({ in_force: true }), res({ id: 'r2', owner: 'def', from: '2026-12-30', until: '2026-12-30', note: '' })] })])
  render(<RunBoard />)
  await settle()
  expect(screen.getByText('Reserved (2)')).toBeTruthy()
  const items = screen.getAllByRole('listitem')
  expect(items[0].textContent).toMatch(/abc · 2026-12-20 to 2026-12-27 · PHSUP 2025 full year · please finish redos by Sunday · in force now/)
  expect(items[1].textContent).toMatch(/def · 2026-12-30 · PHSUP 2025 full year · coming/)
  expect(screen.queryByRole('button', { name: 'Withdraw' })).toBeNull()
})

it('offers change and withdraw only where the user may, and withdraws', async () => {
  const calls = serve(() => [200, board({ reservations: [res({ mine: true, can_change: true })] })])
  render(<RunBoard />)
  await settle()
  fireEvent.click(screen.getByRole('button', { name: 'Withdraw' }))
  await settle()
  expect(calls).toEqual([{ url: '/api/reservations/r-20261217T020000Z-0000abcd/withdraw', body: {} }])
})

it('makes a reservation from the form', async () => {
  const calls = serve((url) => (url === '/api/reservations' ? [201, res()] : [200, board()]))
  render(<RunBoard />)
  await settle()
  expect(screen.getByText('Nobody has reserved gps3.')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Reserve gps3' }))
  fireEvent.change(screen.getByLabelText(/For what/), { target: { value: 'PHSUP 2025 full year' } })
  fireEvent.click(screen.getByRole('button', { name: 'Reserve' }))
  await settle()
  expect(calls[0]).toEqual({ url: '/api/reservations', body: { from: '2026-12-17', until: '2026-12-23', what: 'PHSUP 2025 full year', note: '' } })
  expect(screen.queryByRole('button', { name: 'Reserve' })).toBeNull()
})

it('shows why a reservation was refused', async () => {
  serve((url) => (url === '/api/reservations' ? [422, { detail: 'A reservation is at most 14 days after its first day.' }] : [200, board()]))
  render(<RunBoard />)
  await settle()
  fireEvent.click(screen.getByRole('button', { name: 'Reserve gps3' }))
  fireEvent.change(screen.getByLabelText(/For what/), { target: { value: 'x' } })
  fireEvent.click(screen.getByRole('button', { name: 'Reserve' }))
  await settle()
  expect(screen.getByRole('alert').textContent).toMatch(/at most 14 days/)
})

it('hides the reserve button from someone who may not reserve', async () => {
  serve(() => [200, board({ can_reserve: false })])
  render(<RunBoard />)
  await settle()
  expect(screen.queryByRole('button', { name: 'Reserve gps3' })).toBeNull()
})

it('reads a reservation warning only from a 409 that names reservations', () => {
  const detail = { message: 'gps3 is reserved by abc.', reservations: [res()] }
  expect(conflictOf(409, { detail })).toEqual(detail)
  expect(conflictOf(409, { detail: 'The plan\'s checks fail.' })).toBeNull()
  expect(conflictOf(422, { detail })).toBeNull()
})

it('asks before a redo during someone else\'s reservation, and sends the ids it showed', async () => {
  const preview = { date: '2025-02-04', from: 'SOL', to: 'SUPERSEDED', files: [{ name: 'FIN.NQ0', folder: 'SOL', size: 10, written: T }], allow_header_mismatches: false }
  const r = res({ in_force: true })
  const calls = serve((url, body) => {
    if (url === '/api/redo') {
      const seen = (body as Record<string, unknown>).despite_reservations
      return seen ? [202, { queued: 'q1' }] : [409, { detail: { message: 'gps3 is reserved by abc. Confirm to queue it anyway.', reservations: [r] } }]
    }
    return [200, preview]
  })
  render(<Redo campaign="LUZON" year={2025} doy={35} lock={null} />)
  await settle()
  fireEvent.change(screen.getByLabelText(/Why is this day being redone/), { target: { value: 'wrong STA row' } })
  fireEvent.change(screen.getByLabelText(/to confirm/), { target: { value: '035' } })
  fireEvent.click(screen.getByRole('button', { name: /Move aside and queue the redo/ }))
  await settle()
  const alert = screen.getByRole('alert')
  expect(alert.textContent).toMatch(/reserved by abc/)
  expect(alert.textContent).toMatch(/please finish redos by Sunday/)
  expect(alert.textContent).toMatch(/Nothing has been queued/)
  fireEvent.click(screen.getByRole('button', { name: 'Queue it anyway' }))
  await settle()
  expect(calls[1].body).toMatchObject({ doy: 35, despite_reservations: [r.id] })
  expect(screen.getByRole('status').textContent).toMatch(/Redo queued as q1/)
  expect(screen.queryByRole('alert')).toBeNull()
})
