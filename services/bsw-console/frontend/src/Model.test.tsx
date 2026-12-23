import { act, fireEvent, render, screen } from '@testing-library/react'
import Model, { problem, type Form } from './pages/Model'
import { path, ticks } from './pages/ModelCharts'
import ModelRun from './pages/ModelRun'
import type { FaultSegment, ModelCoverage, ModelFit, ModelList, ModelPreview, ModelResult, ModelRunDetail } from './types'

// The Model page: that it says it is interim, sends what was typed, offers a run only
// where the stations allow one, and shows a held depth as held. The answers' shape
// comes from test_modelling.py.

const lit = (d: number, low: number, high: number) => ({ default: d, low, high, source: 'Some et al. 2020', read: 'F', confidence: 'Low' })
const masbate: FaultSegment = {
  key: 'masbate', name: 'Masbate', azimuth: lit(50, 40, 60), depth: lit(15, 10, 25), rate: lit(33, 20, 40),
  x0_search: '-5:5:0.5', expect: 'Shallow creep.', avoid: '2020-07 to about 2022.',
}
const list = (over: Partial<ModelList> = {}): ModelList => ({
  label: 'interim, pending team review', jobs: [], user: 'abc', blocked_because: [], campaigns: ['PHSUP'],
  defaults: { label: 'literature, not fitted', read: { F: 'full text read' }, depth_search: '1:40:1', segments: [masbate, { ...masbate, key: 'guinayangan', name: 'Guinayangan', azimuth: null }] },
  ...over,
})
const cover = (tier: ModelCoverage['tier']): ModelCoverage[] => [{ depth: 20, tier, sigma_rate: 3, sigma_depth: null, n_left: 4, n_right: 5 }]
const stations = [-60, -10, 8, 70].map((x_km, i) => ({ station: `S00${i}`, x_km, v: x_km / 5, sigma: 1, residual: { none: 1, creep: 2, locked: 0.4 } }))
const preview = (tier: ModelCoverage['tier']): ModelPreview => ({ stations, withheld: [{ station: 'LATE', reason: 'only 0.2 yr' }], coverage: cover(tier), field_notes: ['the CRD files use more than one geodetic datum'] })
const TS = { configured: true, available: true, campaign: 'PHSUP', reference: null, all_stations: ['PIMO', 'S000'], stations: [] }

type Call = { url: string; body: any }
function serve(answers: Record<string, unknown>, posts: Record<string, [number, unknown]> = {}): Call[] {
  const calls: Call[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === 'POST') {
      calls.push({ url, body: JSON.parse(String(init.body)) })
      const [status, out] = posts[url]
      return new Response(JSON.stringify(out), { status })
    }
    return new Response(JSON.stringify(answers[url]), { status: 200 })
  }))
  return calls
}
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 5)) })
const button = (name: RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement
const type = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
afterEach(() => { vi.unstubAllGlobals(); window.location.hash = '' })

async function fill() {
  type(/Fault segment/, 'masbate')
  type(/Velocities from/, 'PHSUP')
  await settle()
  type(/Relative to station/, 'PIMO')
  type(/at longitude/, '123.75')
  type(/and latitude/, '12.25')
}
const open = async (tier: ModelCoverage['tier'], over: Partial<ModelList> = {}) => {
  const calls = serve({ '/api/models': list(over), '/api/campaigns/PHSUP/time-series': TS },
    { '/api/models/preview': [200, preview(tier)], '/api/models': [202, { queued: 'J9' }] })
  render(<Model />)
  await settle()
  await fill()
  fireEvent.click(button(/Check the stations/))
  await settle()
  return calls
}

it('says it is interim, and names each default’s source as literature', async () => {
  await open('rate-only')
  expect(screen.getByRole('note').textContent).toMatch(/Interim, pending team review/)
  const items = screen.getAllByRole('listitem').map((x) => x.textContent)
  expect(items[1]).toMatch(/Locking depth: 15 km \(10 to 25\), literature, not fitted\. Some et al\. 2020/)
})

it('sends what was typed, after the stations were checked', async () => {
  const calls = await open('rate-only')
  expect(screen.getByText(/The depth is held at the value given/)).toBeTruthy()
  expect(screen.getByText(/LATE \(only 0.2 yr\)/)).toBeTruthy()
  expect(screen.getByText(/more than one geodetic datum/)).toBeTruthy()
  fireEvent.click(button(/Run the fit/))
  await settle()
  expect(calls.map((c) => c.url)).toEqual(['/api/models/preview', '/api/models'])
  expect(calls[1].body).toEqual({
    campaign: 'PHSUP', reference: 'PIMO', segment: 'masbate',
    settings: { azimuth_deg: 50, origin_lonlat: [123.75, 12.25], halfwidth_km: 30, reach_km: 150, x0_km: 5, literature_depth_km: [15, 10, 25] },
  })
  expect(window.location.hash).toBe('#/model/J9')
})

it('offers no fit where the stations resolve nothing', async () => {
  await open('neither')
  expect(button(/Run the fit/).disabled).toBe(true)
})

it('offers no fit to someone who may not run one, but still shows the check', async () => {
  await open('rate-and-depth', { blocked_because: ['xyz is not one of the console’s operators'] })
  expect(button(/Run the fit/).disabled).toBe(true)
  expect(screen.getByText(/A fit can’t be run because xyz/)).toBeTruthy()
})

it('takes the check away when anything it used changes', async () => {
  await open('rate-and-depth')
  type(/Half-width/, '60')
  expect(screen.queryByRole('button', { name: /Run the fit/ })).toBeNull()
})

it('leaves the direction empty where no source gives one', async () => {
  await open('rate-only')
  type(/Fault segment/, 'guinayangan')
  expect((screen.getByLabelText(/Direction, degrees/) as HTMLInputElement).value).toBe('')
  expect(screen.getByText(/No profile direction is in the table/)).toBeTruthy()
  expect(button(/Check the stations/).disabled).toBe(true)
})

it('says why a campaign offers no reference station', async () => {
  serve({ '/api/models': list(), '/api/campaigns/PHSUP/time-series': { configured: true, available: false, campaign: 'PHSUP', reference: null, stations: [], message: 'No daily final CRDs for PHSUP.' } })
  render(<Model />)
  await settle()
  type(/Velocities from/, 'PHSUP')
  await settle()
  expect(screen.getByText('No daily final CRDs for PHSUP.')).toBeTruthy()
})

it('names what is missing or out of order', () => {
  const f: Form = { segment: 'x', campaign: 'P', reference: 'PIMO', lon: '1', lat: '2', azimuth: '3', depth: '15', low: '10', high: '25', halfwidth: '30', reach: '150', x0: '5', reason: '' }
  expect(problem(f)).toBeNull()
  expect(problem({ ...f, lon: ' ' })).toMatch(/longitude/)
  expect(problem({ ...f, depth: '5' })).toMatch(/inside its range/)
})

const fit = (over: Partial<ModelFit> = {}): ModelFit => ({
  trend_fitted: true, trend_at_limit: false, offset: 0, trend_per_100km: 1.6, rate: 41.1, x0: 3, depth: 28, chi2: 49, reduced_chi2: 4.9, dof: 10, at_edge: [], ...over,
})
const iv = { rate: { low: 35.1, median: 43, high: 51 }, x0: { low: -5, median: 3, high: 5 }, depth: { low: 4, median: 28, high: 33 } }
const result = (over: object = {}): ModelResult => ({
  ...preview('rate-only'), labels: [], state: 'fitted', depth_held: true, trend_limit_per_100km: 2, warnings: ['The model fits poorly.'],
  fits: { locked: fit(), creep: fit({ rate: 22.6, depth: null, trend_at_limit: true }), none: fit({ rate: null, x0: null, depth: null }) },
  without_trend: fit({ trend_fitted: false, rate: 44 }), depth_ends: [fit({ depth: 20, rate: 36 }), fit({ depth: 56, rate: 60 })],
  intervals: { locked: iv, creep: iv },
  misfit: { depth: [1, 2, 3], chi2: [9, 5, 7], chi2_no_trend: [10, null, 8], rate: [1, 2, 3], rate_no_trend: [1, null, 3] },
  curve: { x_km: [-60, 0, 70], none: [0, 0, 0], creep: [-10, 10, 10], locked: [-15, 0, 15] }, ...over,
} as ModelResult)
const detail = (over: Partial<ModelRunDetail> = {}): ModelRunDetail => ({
  id: 'J1', state: 'done', segment: 'masbate', name: 'Masbate', campaign: 'PHSUP', reference: 'PIMO', by: 'abc', submitted: 1798000000,
  finished: 1798000005, outcome: 'fitted', detail: 'fitted 4 stations', reason: '', label: 'interim, pending team review',
  settings: { azimuth_deg: 50, origin_lonlat: [123.75, 12.25], halfwidth_km: 30, reach_km: 150, x0_km: 5, literature_depth_km: [15, 10, 25] },
  defaults: masbate, default_label: 'literature, not fitted', read: { F: 'full text read' }, result: result(), files: ['result.json'], log: [], ...over,
})
const show = async (d: ModelRunDetail) => { serve({ '/api/models/J1': d }); render(<ModelRun job="J1" />); await settle() }
const row = (name: RegExp) => screen.getByRole('rowheader', { name }).closest('tr')!.textContent

it('shows a held depth as held, with the rate at both ends of its range', async () => {
  await show(detail())
  expect(screen.getByRole('note').textContent).toMatch(/Interim/)
  expect(row(/^Locked fault$/)).toMatch(/41\.1 \(35\.1 to 51\.0\)28 held/)
  expect(row(/held at 20 km/)).toMatch(/36\.0/)
  expect(row(/held at 56 km/)).toMatch(/60\.0/)
  expect(row(/without the trend/)).toMatch(/44\.0.*none/)
  expect(row(/Creeping/)).toMatch(/22\.6.*at its limit/)
  expect(screen.getByText(/The depth was not fitted\. literature, not fitted: Some et al\. 2020/)).toBeTruthy()
  expect(screen.getByText('The model fits poorly.')).toBeTruthy()
  expect(screen.getByText(/more than one geodetic datum/)).toBeTruthy()
})

it('does not call a depth someone typed literature', async () => {
  const d = detail()
  await show({ ...d, settings: { ...d.settings, literature_depth_km: [12, 10, 25] } })
  expect(screen.getByText(/It was typed in by whoever ran this/)).toBeTruthy()
})

it('gives a fitted depth its range', async () => {
  await show(detail({ result: result({ depth_held: false, depth_ends: [] }) }))
  expect(row(/^Locked fault$/)).toMatch(/28 \(4\.0 to 33\.0\)/)
  expect(screen.queryByText(/depth was not fitted/)).toBeNull()
})

it('lists every station used, with how far each is off the models', async () => {
  await show(detail())
  expect(row(/S002/)).toMatch(/8\.0.*1\.6 ± 1\.0.*0\.4.*2\.0/)
})

it('shows why nothing was fitted, and no model', async () => {
  await show(detail({ outcome: 'not-resolvable', result: { ...preview('neither'), labels: [], state: 'not-resolvable', why: 'x' } }))
  expect(screen.getByRole('heading', { level: 1 }).textContent).toMatch(/can’t resolve it/)
  expect(screen.getByText(/Nothing is fitted/)).toBeTruthy()
  expect(screen.queryByText('Fitted models')).toBeNull()
})

it('shows what a failed fit printed', async () => {
  await show(detail({ outcome: 'failed', detail: 'no column lat', result: null, log: ['Error: no column lat'], files: [] }))
  expect(screen.getByText('no column lat')).toBeTruthy()
})

it('draws round ticks inside the range, and breaks a line where a value is missing', () => {
  expect(ticks(-52, 104, 8)).toEqual([-40, -20, 0, 20, 40, 60, 80, 100])
  const id = (v: number) => v
  expect(path([1, 2, 3], [4, null, 5], id, id)).toBe('M1.0 4.0M3.0 5.0')
})
