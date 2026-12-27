import { act, fireEvent, render, screen } from '@testing-library/react'
import Convert from './pages/Convert'
import ConvertJob, { teamText } from './pages/ConvertJob'
import type { Conversion, ConversionDay, ConversionList, ConversionSummary, ServerDay } from './types'

// The Convert page: what is sent, what may be decided, and that nothing is offered
// that the server would refuse. The answers' shape comes from test_conversions.py.

const T = 1798000000

const job = (over: Partial<ConversionSummary> = {}): ConversionSummary => ({
  id: 'J1', state: 'done', station: 'BATU', by: 'abc', submitted: T, finished: T + 60, outcome: 'converted',
  detail: '2 day(s) to accept, 1 held', days: 3, held: 1, accepted: 0, rejected: 0, waiting: 2, ...over,
})
const list = (over: Partial<ConversionList> = {}): ConversionList => ({
  jobs: [job()], user: 'abc', blocked_because: [], sta_files: ['LUZON', 'PHSUP'], max_bytes: 200e6, max_files: 400, ...over,
})
const day = (over: Partial<ConversionDay> = {}): ConversionDay => ({
  date: '2025-04-08', doy: 98, status: 'ok', epochs: 2880, raw_files: ['a.T02'], reasons: [], file: 'BATU0980.25o',
  team: { state: 'none', note: '', copies: [] }, decision: null, waiting: true, ...over,
})
const held = day({ date: '2025-04-10', doy: 100, status: 'held', epochs: 0, reasons: ['the date is not confirmed'], file: null, team: null, waiting: false })
const conversion = (over: Partial<Conversion> = {}): Conversion => ({
  ...job(), user: 'abc', settings: { operator: 'abc', year: null, sta: 'PHSUP', antenna_from_sta: true }, reason: '',
  raw_files: ['a.T02'], day_list: [day(), day({ date: '2025-04-09', doy: 99, file: 'BATU0990.25o' }), held],
  unread: [], log: ['done'], pending: [], answered: [], blocked_because: [], sta_files: ['LUZON', 'PHSUP'], ...over,
})

type Call = { url: string; body: any }
function serve(answers: Record<string, unknown>, onPost: () => [number, unknown] = () => [202, { queued: 'J2' }]): Call[] {
  const calls: Call[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      calls.push({ url, body: JSON.parse(String(init.body)) })
      const [status, out] = onPost()
      return new Response(JSON.stringify(out), { status })
    }
    return new Response(JSON.stringify(answers[url] ?? { rows: [] }), { status: 200 })
  }))
  return calls
}

/** What the page's XMLHttpRequest was given. */
function fakeUpload(status: number, answer: unknown) {
  const sent: { url: string; type: string; body: Blob }[] = []
  class FakeXHR {
    upload = {} as { onprogress?: (e: object) => void }
    status = 0
    responseText = ''
    onload = () => {}
    onerror = () => {}
    url = ''
    type = ''
    open(_m: string, url: string) { this.url = url }
    setRequestHeader(_k: string, v: string) { this.type = v }
    send(body: Blob) {
      sent.push({ url: this.url, type: this.type, body })
      this.status = status
      this.responseText = JSON.stringify(answer)
      setTimeout(() => (status ? this.onload() : this.onerror()), 0)
    }
  }
  vi.stubGlobal('XMLHttpRequest', FakeXHR)
  return sent
}
const text = (b: Blob) => new Promise<string>((r) => { const f = new FileReader(); f.onload = () => r(String(f.result)); f.readAsText(b) })
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 5)) })
const button = (name: RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement
afterEach(() => { vi.unstubAllGlobals(); window.location.hash = '' })

async function fill() {
  fireEvent.change(screen.getByLabelText(/Station code/), { target: { value: 'batu' } })
  fireEvent.change(screen.getByLabelText(/Check equipment against/), { target: { value: 'PHSUP' } })
  const picker = screen.getByLabelText(/Raw files/) as HTMLInputElement
  fireEvent.change(picker, { target: { files: [new File(['one'], 'a.T02', { lastModified: 5000 }), new File(['four'], 'b.T02', { lastModified: 6000 })] } })
}

it('sends the form as the first line and the files after it', async () => {
  serve({ '/api/conversions': list() })
  const sent = fakeUpload(202, { queued: 'J2' })
  render(<Convert />)
  await settle()
  expect(button(/Send and convert/).disabled).toBe(true)
  await fill()
  fireEvent.click(button(/Send and convert/))
  await settle()
  expect(sent).toHaveLength(1)
  expect([sent[0].url, sent[0].type]).toEqual(['/api/conversions', 'application/octet-stream'])
  const [line, rest] = (await text(sent[0].body)).split('\n')
  expect(JSON.parse(line)).toEqual({
    station: 'BATU', operator: 'abc', sta: 'PHSUP', antenna_from_sta: false,
    files: [{ name: 'a.T02', size: 3, modified: 5000 }, { name: 'b.T02', size: 4, modified: 6000 }],
  })
  expect(rest).toBe('onefour')
  expect(screen.getByRole('status').textContent).toMatch(/2 file\(s\) of BATU are stored on gps3 and queued/)
})

it.each([
  [422, { detail: 'APARX is not a station.' }, /APARX is not a station/],
  [0, {}, /connection broke before gps3 answered/],
])('shows why an upload was not taken (%s)', async (status, answer, said) => {
  serve({ '/api/conversions': list() })
  fakeUpload(status, answer)
  render(<Convert />)
  await settle()
  await fill()
  fireEvent.click(button(/Send and convert/))
  await settle()
  expect(screen.getByRole('alert').textContent).toMatch(said)
})

it('makes the equipment check a choice, never a silent default', async () => {
  serve({ '/api/conversions': list() })
  render(<Convert />)
  await settle()
  await fill()
  fireEvent.change(screen.getByLabelText(/Check equipment against/), { target: { value: '' } })
  expect(button(/Send and convert/).disabled).toBe(true)
  expect(screen.getByText(/Choose the station file to check/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText(/Check equipment against/), { target: { value: '-' } })
  expect(button(/Send and convert/).disabled).toBe(false)
})

it('says why nothing can be sent, and disables the form', async () => {
  serve({ '/api/conversions': list({ blocked_because: ['abc is not one of the console\'s operators'] }) })
  render(<Convert />)
  await settle()
  expect(screen.getByText(/Files can’t be sent because abc is not one/)).toBeTruthy()
  expect(screen.getByLabelText(/Raw files/).closest('fieldset')!.disabled).toBe(true)
})

it('keeps new days apart from days that would replace the team’s', async () => {
  const s = (over: Partial<ServerDay>): ServerDay => ({
    station: 'BATU', date: '2025-04-08', doy: 98, file: 'BATU0980.25o', epochs: 2880, state: 'missing', note: '',
    team: [], accepted_by: 'abc', accepted_at: T, ...over,
  })
  serve({
    '/api/conversions': list(),
    '/api/file-server': { rows: [s({}), s({ state: 'differs', file: 'BATU0990.25o', team: [{ path: '2025/BATU0990.25d.gz', same: false, epochs: 98, ours: 2880, note: '' }] })] },
  })
  render(<Convert />)
  await settle()
  expect(screen.getByText('New days (1)')).toBeTruthy()
  expect(screen.getByText(/if it already has a file for a day, don’t replace it/)).toBeTruthy()
  expect(screen.getByText('Would replace a file already there (1)')).toBeTruthy()
  const links = screen.getAllByRole('link', { name: /Download BATU/ }).map((a) => a.getAttribute('href'))
  expect(links).toEqual(['/api/file-server/BATU/missing.zip', '/api/file-server/BATU/differs.zip'])
  expect(screen.getByText('2025/BATU0990.25d.gz').parentElement!.textContent).toMatch(/98 epochs/)
})

it('accepts the chosen days only, and never offers a held one', async () => {
  const calls = serve({ '/api/conversions/J1': conversion() })
  render(<ConvertJob job="J1" />)
  await settle()
  expect(screen.queryByLabelText('Choose 2025-04-10')).toBeNull()
  expect(button(/Accept 0 day/).disabled).toBe(true)
  fireEvent.click(screen.getByLabelText('Choose 2025-04-09'))
  expect(button(/Reject 1 day/).disabled).toBe(true) // no reason yet
  fireEvent.click(button(/Accept 1 day/))
  await settle()
  expect(calls).toEqual([{ url: '/api/conversions/J1/accept', body: { dates: ['2025-04-09'], reason: '' } }])
})

it('rejects all open days with a reason', async () => {
  const calls = serve({ '/api/conversions/J1': conversion() })
  render(<ConvertJob job="J1" />)
  await settle()
  fireEvent.click(screen.getByLabelText('All days to decide on'))
  fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: 'wrong site' } })
  fireEvent.click(button(/Reject 2 day/))
  await settle()
  expect(calls).toEqual([{ url: '/api/conversions/J1/reject', body: { dates: ['2025-04-08', '2025-04-09'], reason: 'wrong site' } }])
})

it('does not offer a day already asked about, and shows a refusal by the worker', async () => {
  serve({ '/api/conversions/J1': conversion({
    pending: [{ kind: 'convert-accept', by: 'abc', dates: ['2025-04-08'] }],
    answered: [{ kind: 'convert-accept', by: 'abc', at: T, outcome: 'refused', detail: '2025-04-09 refused: already in $D/RINEX2' }],
  }) })
  render(<ConvertJob job="J1" />)
  await settle()
  expect(screen.queryByLabelText('Choose 2025-04-08')).toBeNull()
  expect(screen.getByLabelText('Choose 2025-04-09')).toBeTruthy()
  expect(screen.getByRole('status').textContent).toMatch(/asked to accept 1 day/)
  expect(screen.getByText(/already in \$D\/RINEX2/)).toBeTruthy()
})

it('converts the same files again with other settings and opens the new job', async () => {
  // Sent first by someone else: the new RINEX carries the initials of whoever converts it.
  const calls = serve({ '/api/conversions/J1': conversion({ by: 'xyz', settings: { operator: 'xyz', year: null, sta: 'PHSUP', antenna_from_sta: true } }) })
  render(<ConvertJob job="J1" />)
  await settle()
  fireEvent.change(screen.getByLabelText(/Year of the data/), { target: { value: '2018' } })
  fireEvent.click(button(/Convert again/))
  await settle()
  expect(calls).toEqual([{ url: '/api/conversions/J1/again', body: { station: 'BATU', operator: 'abc', sta: 'PHSUP', antenna_from_sta: true, year: 2018 } }])
  expect(window.location.hash).toBe('#/convert/J2')
})

it.each([
  ['PHSUP', /^Date confirmed; receiver and antenna match PHSUP\.STA$/],
  [null, /^Date confirmed; receiver and antenna not checked$/],
])('claims only the checks that were made (station file %s)', async (sta, said) => {
  serve({ '/api/conversions/J1': conversion({ settings: { operator: 'abc', year: null, sta, antenna_from_sta: null } }) })
  render(<ConvertJob job="J1" />)
  await settle()
  expect(screen.getAllByText(said)).toHaveLength(2)
  expect(screen.queryByText(/station confirmed/)).toBeNull()
  expect(screen.getByText(/Every day is written as BATU/)).toBeTruthy()
})

it('shows what an ok day passed and its notes together', async () => {
  const job = conversion({ settings: { operator: 'abc', year: null, sta: 'PHSUP', antenna_from_sta: null } })
  const note = 'CLYN201503020000A.T02 is named for CLYN, not BATU: check which station it is from'
  job.day_list = job.day_list.map((d) => (d.status === 'ok' ? { ...d, reasons: [note] } : d))
  serve({ '/api/conversions/J1': job })
  render(<ConvertJob job="J1" />)
  await settle()
  expect(screen.getAllByText(note)).toHaveLength(2)
  expect(screen.getAllByText(/^Date confirmed; receiver and antenna match PHSUP\.STA$/)).toHaveLength(2)
})

it('does not say the antenna matched when it was written from the station file', async () => {
  const job = conversion()
  const note = "antenna written from the STA file, 'TRM55971.00     NONE'; a.T02 has 'TRM41249.00     NONE'"
  job.day_list = job.day_list.map((d) => (d.status === 'ok' ? { ...d, reasons: [note] } : d))
  serve({ '/api/conversions/J1': job })
  render(<ConvertJob job="J1" />)
  await settle()
  expect(screen.getAllByText(/^Date confirmed; receiver matches PHSUP\.STA$/)).toHaveLength(2)
  expect(screen.queryByText(/receiver and antenna match/)).toBeNull()
})

it('says so when the page can no longer be refreshed', async () => {
  const answers: Record<string, unknown> = { '/api/conversions/J1': conversion() }
  serve(answers)
  render(<ConvertJob job="J1" />)
  await settle()
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === 'POST'
      ? new Response('{}', { status: 202 })
      : new Response(JSON.stringify({ detail: 'No such conversion.' }), { status: 404 })))
  fireEvent.click(screen.getByLabelText('Choose 2025-04-08'))
  fireEvent.click(button(/Accept 1 day/))
  await settle()
  expect(screen.getByText(/No such conversion/)).toBeTruthy()
  expect(screen.getByText('BATU0980.25o')).toBeTruthy()
})

it('queues one conversion when Convert again is clicked twice', async () => {
  const calls = serve({ '/api/conversions/J1': conversion() })
  render(<ConvertJob job="J1" />)
  await settle()
  fireEvent.click(button(/Convert again/))
  fireEvent.click(button(/Convert again/))
  await settle()
  expect(calls).toHaveLength(1)
})

it('says so when a decision gets no answer, and lets it be tried again', async () => {
  serve({ '/api/conversions/J1': conversion() }, () => { throw new TypeError('Failed to fetch') })
  render(<ConvertJob job="J1" />)
  await settle()
  fireEvent.click(screen.getByLabelText('Choose 2025-04-09'))
  fireEvent.click(button(/Accept 1 day/))
  await settle()
  expect(screen.getByRole('alert').textContent).toMatch(/connection to gps3 broke/)
  expect(button(/Accept 1 day/).disabled).toBe(false)
})

it('waits for a slow answer instead of asking again over it', async () => {
  vi.useFakeTimers()
  try {
    let asked = 0
    vi.stubGlobal('fetch', vi.fn(async () => {
      asked += 1
      const state = asked === 1 ? 'running' : 'done'
      if (asked > 1) await new Promise((r) => setTimeout(r, 10_000))
      return new Response(JSON.stringify(conversion({ state, day_list: [] })))
    }))
    render(<ConvertJob job="J1" />)
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(screen.getByText('BATU: Converting now')).toBeTruthy()
    // A second at a time: React puts off its effects until each act() ends.
    for (let i = 0; i < 14; i++) await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(screen.getByText('BATU: 2 day(s) to decide on')).toBeTruthy()
    expect(asked).toBe(2)
  } finally {
    vi.useRealTimers()
  }
})

it('puts the comparison with the team’s file in words', () => {
  const team = (state: 'same' | 'differs' | 'unknown', copies: object[] = []) => day({ team: { state, note: 'no disk', copies } as ConversionDay['team'] })
  expect(teamText(day())).toBe('None in gps3’s copy of the file server.')
  expect(teamText(team('same'))).toBe('Same observations as the team’s file.')
  expect(teamText(team('unknown'))).toBe('Not compared: no disk')
  expect(teamText(team('differs', [{ path: '2021/A.21d.gz', same: false, epochs: 98, ours: 2788, note: '' }])))
    .toBe('The team’s 2021/A.21d.gz has 98 epochs, this one 2,788.')
})
