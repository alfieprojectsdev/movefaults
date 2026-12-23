import { act, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { Place, PlacesProvider, usePlaceText } from './places'
import { SettingsFields, type Settings } from './pages/Convert'

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)) })
const PLACES = { ABUY: { place: 'Abuyog, Leyte', site: 'Abuyog Municipal Office, Abuyog, Leyte' } }

function serve(body: unknown, status = 200) {
  vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(body), { status })))
}
afterEach(() => vi.unstubAllGlobals())

function Codes() {
  const text = usePlaceText()
  return (
    <>
      <p data-testid="known">ABUY<Place code="ABUY" /></p>
      <p data-testid="unknown">ZZZZ<Place code="ZZZZ" /></p>
      <p data-testid="full">ABUY 22003M001<Place code="ABUY 22003M001" /></p>
      <select>{['ABUY', 'ZZZZ'].map((c) => <option key={c} value={c}>{text(c)}</option>)}</select>
    </>
  )
}
const show = async () => { render(<PlacesProvider><Codes /></PlacesProvider>); await flush() }

it('puts the place beside the code and the site name on hover', async () => {
  serve({ places: PLACES, problem: null })
  await show()
  expect(screen.getByTestId('known').textContent).toBe('ABUY Abuyog, Leyte')
  expect(screen.getByTestId('full').textContent).toBe('ABUY 22003M001 Abuyog, Leyte')
  expect(screen.getAllByTitle('Abuyog Municipal Office, Abuyog, Leyte')).toHaveLength(2)
  expect(screen.getByTestId('unknown').textContent).toBe('ZZZZ place not recorded')
  const options = screen.getAllByRole('option') as HTMLOptionElement[]
  expect(options.map((o) => [o.value, o.textContent])).toEqual([['ABUY', 'ABUY · Abuyog, Leyte'], ['ZZZZ', 'ZZZZ']])
})

it('never says "not recorded" when a list could not be read', async () => {
  serve({ places: PLACES, problem: 'other_sites.csv could not be read (FileNotFoundError)' })
  await show()
  expect(screen.getByTestId('known').textContent).toBe('ABUY Abuyog, Leyte')
  expect(screen.getByTestId('unknown').textContent).toBe('ZZZZ')
  expect(screen.getByRole('status').textContent).toMatch(/other_sites\.csv could not be read/)
})

it('shows bare codes, and says why, when the server does not answer', async () => {
  serve({ detail: 'down' }, 500)
  await show()
  expect(screen.getByTestId('known').textContent).toBe('ABUY')
  expect(screen.getByRole('status').textContent).toMatch(/down/)
})

it('names the place as a station code is typed for a conversion', async () => {
  serve({ places: PLACES, problem: null })
  function Form() {
    const [f, setF] = useState<Settings>({ station: '', operator: '', sta: '', antenna: false, year: '' })
    return <SettingsFields f={f} set={setF} staFiles={[]} />
  }
  render(<PlacesProvider><Form /></PlacesProvider>)
  await flush()
  const type = (value: string) => fireEvent.change(screen.getByPlaceholderText('BATU'), { target: { value } })
  type('abu')
  expect(screen.queryByText(/Abuyog|not recorded/)).toBeNull()
  type('abuy')
  expect(screen.getByText('Abuyog, Leyte')).toBeTruthy()
  type('abux')
  expect(screen.getByText('place not recorded')).toBeTruthy()
})
