import { act, render, screen } from '@testing-library/react'
import RunBoard from './pages/RunBoard'
import type { Board } from './types'

const T = 1797170000 // seconds

function board(over: Partial<Board> = {}): Board {
  return { signed_in: true, running: null, lock_holder: '', waiting: [], expired: [], max_age_hours: 24, worker_alive: true, worker_state: 'idle', reservations: [], can_reserve: false, reservation_today: '2026-12-17', reservation_max_days: 14, now: T, ...over }
}

async function show(b: Board) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(b), { status: 200 })))
  render(<RunBoard />)
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
}
afterEach(() => vi.unstubAllGlobals())

const item = { id: 'r1', kind: 'start', campaign: 'PHSUP', year: 2025, days: [1, 365], owner: 'abc', reason: '' }

it('says so when nobody is signed in', async () => {
  await show({ signed_in: false } as Board)
  expect(screen.getByText(/Sign in to see who is using gps3/)).toBeTruthy()
})

it('says gps3 is free when nothing runs or waits', async () => {
  await show(board())
  expect(screen.getByText('Nothing is running. gps3 is free.')).toBeTruthy()
  expect(screen.getByText('Nothing is waiting.')).toBeTruthy()
  expect(screen.queryByText(/Expired in the last 7 days/)).toBeNull()
})

it('names who holds the machine, progress and the estimated finish', async () => {
  await show(board({ running: { ...item, state: 'running', console: true, run: 'live1', started: T - 7200, done: 60, total: 365, estimated_finish: T + 36000 } }))
  const p = screen.getByText(/estimated finish/).closest('p')!
  expect(p.textContent).toMatch(/abc · run PHSUP 2025 DOY 001–365/)
  expect(screen.getByRole('link', { name: '60 of 365 days' }).getAttribute('href')).toBe('#/c/PHSUP/2025/run?run=live1&at=running')
})

it('says a command-line run started outside the console, and has no estimate yet', async () => {
  await show(board({ running: { ...item, id: null, kind: 'run', owner: 'gps3', state: 'running', console: false, run: 'x', started: T, done: 2, total: 365, estimated_finish: null } }))
  expect(screen.getByText(/started outside the console/)).toBeTruthy()
  expect(screen.getByText(/no estimated finish until its first block/)).toBeTruthy()
})

it('names a BPE lock holder the service did not start', async () => {
  await show(board({ lock_holder: 'pid 42 on gps3' }))
  expect(screen.getByText(/a run the service did not start/).textContent).toMatch(/pid 42 on gps3/)
})

it('lists waiting requests with their expiry, and one past it', async () => {
  await show(board({
    waiting: [
      { ...item, id: 'w1', kind: 'redo', owner: 'xyz', days: [40, 40], queued: T - 90000, expires: T - 3600, expiry_paused: false, free_hours_left: -1, past_expiry: true },
      { ...item, id: 'w2', queued: T - 60, expires: T + 86340, expiry_paused: false, free_hours_left: 23.98, past_expiry: false },
    ],
  }))
  expect(screen.getByText('Waiting (2)')).toBeTruthy()
  const [first, second] = screen.getAllByRole('listitem')
  expect(first.textContent).toMatch(/xyz · redo PHSUP 2025 DOY 040 /)
  expect(first.textContent).toMatch(/past its expiry: dropped, not run, at the worker's next look/)
  expect(second.textContent).toMatch(/expires .* if still waiting/)
})

it('says a waiting request is not ageing while gps3 is busy', async () => {
  await show(board({
    waiting: [
      { ...item, id: 'w1', queued: T - 100000, expires: null, expiry_paused: true, free_hours_left: 20.6, past_expiry: false },
      { ...item, id: 'w2', queued: T - 200000, expires: null, expiry_paused: true, free_hours_left: 0.25, past_expiry: false },
      { ...item, id: 'w3', queued: T - 300000, expires: null, expiry_paused: true, free_hours_left: -2, past_expiry: true },
    ],
  }))
  const [a, b, c] = screen.getAllByRole('listitem')
  expect(a.textContent).toMatch(/expiry paused while gps3 is busy; about 21 h of free time left/)
  expect(b.textContent).toMatch(/15 min of free time left/)
  expect(c.textContent).toMatch(/past its expiry: dropped, not run, when gps3 is next free/)
  expect(screen.getByText(/Time while a run holds gps3 does not count/)).toBeTruthy()
})

it('says the expiry is paused because the worker is halted', async () => {
  const w = { ...item, id: 'w1', queued: T - 100000, expires: null, expiry_paused: true, free_hours_left: 20, past_expiry: false }
  await show(board({ waiting: [w], worker_state: 'halted' }))
  expect(screen.getByRole('listitem').textContent).toMatch(/expiry paused while the worker is halted/)
})

it('shows requests that expired this week', async () => {
  await show(board({ expired: [{ ...item, id: 'e1', owner: 'xyz', queued: T - 200000, expired: T - 100000 }] }))
  expect(screen.getByText('Expired in the last 7 days (1)')).toBeTruthy()
  expect(screen.getByText(/None of these ran/)).toBeTruthy()
})

it('says when no worker will take the waiting requests', async () => {
  const w = { ...item, id: 'w1', queued: T - 60, expires: T + 86340, expiry_paused: false, free_hours_left: 23.98, past_expiry: false }
  await show(board({ waiting: [w], worker_state: 'halted' }))
  expect(screen.getByRole('alert').textContent).toMatch(/halted/)
})

it('says nothing about the worker when nothing waits', async () => {
  await show(board({ worker_alive: false }))
  expect(screen.queryByRole('alert')).toBeNull()
})
