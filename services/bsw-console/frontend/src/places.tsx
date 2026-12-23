import { createContext, useCallback, useContext, useMemo, type ReactNode } from 'react'
import { useApi } from './lib'
import type { StationPlaces } from './types'

/** Where each station is. `complete` only when every list was read: until then a code
 *  that isn't found is shown bare, because its place may well be recorded. */
type Known = { places: StationPlaces['places']; complete: boolean }
const PlacesContext = createContext<Known>({ places: {}, complete: false })

/** Bernese names a station by its code and a DOMES number or the code again: "PIMO 22003M001". */
const find = (places: Known['places'], station: string) => places[station.split(' ')[0]]

export const NOT_RECORDED = 'place not recorded'

/** Read once for the whole console: every page shows station codes. */
export function PlacesProvider({ children }: { children: ReactNode }) {
  const { data, error } = useApi<StationPlaces>('/api/station-places')
  const problem = error ?? data?.problem
  const known = useMemo<Known>(() => ({ places: data?.places ?? {}, complete: !!data && !data.problem }), [data])
  return (
    <PlacesContext.Provider value={known}>
      {problem && <div className="banner warn" role="status"><span>Some station place names could not be read: {problem}.</span></div>}
      {children}
    </PlacesContext.Provider>
  )
}

/** For text that can't hold an element (an <option>, a map label):
 *  "ABUY · Abuyog, Leyte", or the code alone when its place is not known. */
export function usePlaceText(): (code: string, sep?: string) => string {
  const { places } = useContext(PlacesContext)
  return useCallback((code, sep = ' · ') => {
    const at = find(places, code)
    return at ? `${code}${sep}${at.place}` : code
  }, [places])
}

/** The place alone, small, to stand beside a station code. The site's full name is on hover. */
export function Place({ code }: { code: string }) {
  const { places, complete } = useContext(PlacesContext)
  const at = find(places, code)
  if (at) return <> <span className="place" title={at.site || undefined}>{at.place}</span></>
  return complete ? <> <span className="place none">{NOT_RECORDED}</span></> : null
}
