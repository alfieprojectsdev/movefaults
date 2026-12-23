// Shapes of the console API (services/bsw-console/src/bsw_console). Kept by hand:
// a field renamed there must be renamed here.

export type DayInfo = { year: number; doy: number; date: string; gps_week: number; gps_day: number; session: string }
export type DayState = 'fixed' | 'float' | 'failed' | 'running' | 'queued' | 'excluded' | 'none'

export type Session = { user: string | null; version: string; actions_enabled: boolean; can_act: boolean; campaigns: string[] }
export type Lock = {
  held: boolean
  holder: string
  last_holder: string
  run: { campaign: string; year: number; run: string; doys: number[]; done: number; total: number; started: number } | null
}

// /api/board: the run board (bsw_console/board.py). Times are epoch seconds.
export type BoardItem = {
  id: string | null
  kind: string | null
  campaign: string | null
  year: number | null
  days: number[]
  owner: string | null
  reason: string
}
export type Board = {
  signed_in: boolean
  running: (BoardItem & {
    state: string
    console: boolean
    run?: string
    started: number | null
    done: number
    total: number | null
    estimated_finish: number | null
  }) | null
  lock_holder: string
  waiting: (BoardItem & { queued: number | null; expires: number | null; expiry_paused: boolean; free_hours_left: number | null; past_expiry: boolean })[]
  expired: (BoardItem & { queued: number | null; expired: number })[]
  max_age_hours: number
  worker_alive: boolean
  worker_state: string | null
  reservations: Reservation[]
  can_reserve: boolean
  reservation_today: string
  reservation_max_days: number
  now: number
}

// A reservation (bsw_console/reservations.py): a notice that someone will need
// gps3 from one date to another, Philippine time, both included. Never a run.
export type Reservation = {
  id: string
  owner: string
  from: string
  until: string
  what: string
  note: string
  begins: number
  ends: number
  in_force: boolean
  over: boolean
  mine: boolean
  can_change: boolean
}

export type RunSummary = {
  run: string
  started: number
  ended: number | null
  host?: string
  doys: number[]
  banked?: number[]
  config?: string | null
  state: string
  halt: string | null
  status_lines?: string[]
}
export type CampaignCard = {
  name: string
  pcf: string
  float_pcf: string
  allow_header_mismatches: boolean
  prefix: string
  years: { year: number; fixed: number; float: number; failed: number; not_run: number }[]
  last_run: (RunSummary & { year: number }) | null
}
export type Activity = { ts: number; who: string; campaign: string; year: number; doy: number | null; event: string; text: string }

export type Calendar = {
  campaign: string
  year: number
  counts: Record<DayState, number>
  days: (DayInfo & { state: DayState; note: string })[]
}

export type RunRow = DayInfo & { outcome: string; error: string; note: string; pid: number | null; cells: string[]; seconds: number | null }
export type RunDetail = {
  campaign: string
  year: number
  run: RunSummary | null
  runs: RunSummary[]
  groups?: { key: string; name: string }[]
  rows?: RunRow[]
  breaker?: { identical: number; identical_limit: number; any: number; any_limit: number; last_error: string }
  median_seconds?: number | null
}

export type Attempt = {
  run: string
  doy: number
  session: string
  started: number
  ended: number | null
  outcome: string
  seconds: number | null
  error: string
  note: string
  stations: number | null
  config?: string | null
  host?: string
  provenance?: RunProvenance
}
/** What an attempt's run_start recorded (#318). recorded is false for a run
 *  written before then: its fields are null and the page says so. */
export type RunProvenance = {
  recorded: boolean; started_by: string | null; command: string | null; code_version: string | null
  pcf: string | null; products: string | null; product_tier: string | null; config_hash: string | null
}
export type ResultFile = { name: string; v52: string; folder: string; what: string; size: number | null; written: number | null; path: string | null }
export type DayDetail = DayInfo & {
  campaign: string
  state: DayState
  attempts: Attempt[]
  results: ResultFile[]
  present: number
  quality: { stations: number | null; dropped: string[]; helmert_rms_mm: number | null; ambiguities: AmbiguityTotal[] | null; sources: Record<string, string> }
  provenance: {
    pcf: string; ambiguities: string; campaign_dir: string
    /** The latest attempt's run; its run_start is what the fields below come from. */
    run: string | null; recorded: boolean
    started_by: string | null; command: string | null; code_version: string | null
    products: string | null; product_tier: string | null; config_hash: string | null
  }
}
export type FileText = { name: string; lines: string[]; truncated: boolean; total: number }

export type KBEntry = {
  emitter: string
  message: string
  scope: string
  status: string
  diagnosis: string
  remedy: string
  source: string
  confirm: string | null
  number: number
}
export type Failure = DayInfo & {
  campaign: string
  attempt: Attempt
  attempt_number: number
  label: string
  file: string | null
  pid: number | null
  script: string | null
  program: string | null
  cause: { emitter: string; emitter_type: string; program: string | null; headline: string; kind: string; detail: string[]; params: Record<string, string>; line: number } | null
  lines: string[]
  first_current_line: number
  entry: KBEntry | null
  verdict: { kind: string; text: string; detail: string }
}
export type KnownErrors = {
  path: string
  days: number
  entries: (KBEntry & { fired: number; last: { campaign: string; year: number; doy: number; ts: number } | null })[]
  unknown: { campaign: string; year: number; doy: number; ts: number; label: string }[]
}

export type Check = { level: 'ok' | 'bad' | 'info'; title: string; detail: string }
export type Plan = {
  campaign: string
  year: number
  pcf: string
  from: DayInfo
  to: DayInfo
  todo: number[]
  busiest: number | null
  excluded: { doy: number; reason: string; detail: string }[]
  maxpar: Record<string, number | null>
  label: string
  sources: string[]
  groups: { index: number; key: string; name: string; pids: string[] }[]
  skipped: number[]
  rnxgra: string
  rnxgra_presets: Record<string, string>
  checks: Check[]
  can_start: boolean
  start_blocked_because: string[]
  email_alerts?: { state: 'ok' | 'off' | 'stale' | 'failing' | 'no-address'; text: string }
  pcfs: string[]
}
export type SavedPlan = { id: string; saved: string; by: string; name?: string; campaign: string; year: number; from: number; to: number; pcf: string; skipped: number[] }

export type Redo = DayInfo & { campaign: string; from: string; to: string; files: ResultFile[]; lock: Lock; allow_header_mismatches: boolean }

export type StationFiles = {
  campaign: string
  refdir: string
  files: Record<string, { name: string; present: boolean }>
  columns: string[]
  rows: { station: string; cells: Record<string, number>; notes: string[] }[]
}

/** pogf_geodetic_suite.timeseries.status, as the console serves it (bsw_console/timeseries.py). */
export type Enu = { e: number; n: number; u: number }
export type TsNotConfigured = { configured: false; missing: string[]; message: string }
export type TsUnavailable = {
  configured: true; available: false; message: string; crd_dirs: string[]; reference: string | null; default_reference: string | null
  offsets_path: string; station?: string; all_stations?: string[]; campaign?: string
  positions?: Record<string, { lat: number; lon: number }>; distances?: Record<string, number>; reference_warn_deg?: number
}
export type TsSummary =
  | TsNotConfigured
  | TsUnavailable
  | {
      configured: true; available: true; crd_dirs: string[]; reference: string | null; default_reference: string | null
      positions?: Record<string, { lat: number; lon: number }>; distances?: Record<string, number>; reference_warn_deg?: number
      offsets_path: string; all_stations: string[]; stations: string[]; outlier_mode: string; message?: string
      campaign: string
    }
export type TsSegment = {
  index: number; t_start: number; t_end: number; span_yr: number; n_epochs: number; n_fit: number; n_outliers: number
  velocity_mm_yr: Enu; sigma_mm_yr: Enu; r2: Enu; short_span: boolean
  /** The fitted line at the segment's two ends, in the same millimetre frame as `series`. */
  line?: { t: [number, number]; e_mm: [number, number]; n_mm: [number, number]; u_mm: [number, number] }
}
/** Columnar, index-aligned per epoch: what a chart takes as it is. */
export type TsSeries = {
  t: number[]; e_mm: number[]; n_mm: number[]; u_mm: number[]
  outlier: boolean[]; in_fit: boolean[]; segment: (number | null)[]; excluded?: boolean[]
}
export type TsStation =
  | TsNotConfigured
  | TsUnavailable
  | {
      configured: true; available: true; schema: string; station: string; reference: string | null
      offsets_catalog: { path: string; sha256: string } | null
      outlier_rule: { method: string; factor: number; scope: string; on: string; mode: string }
      series: TsSeries
      offsets: { t: number; type: string; label: string; within_span: boolean }[]
      segments: TsSegment[]
      velocity: { segment: number; velocity_mm_yr: Enu; sigma_mm_yr: Enu; span_yr: number; short_span: boolean; covers_latest_epoch: boolean }
      min_span_years: number; warnings: string[]
      reference_distance_deg: number; reference_warning: string | null
      decisions?: TsDecision[]
      decided_fit?: TsDecidedFit | null
    }
/** One station of the velocity field (pogf_geodetic_suite.timeseries.status.field_status). */
export type TsFieldStation = {
  station: string; lat: number; lon: number; reference_distance_deg: number; far_from_reference: boolean
  velocity: { segment: number; velocity_mm_yr: Enu; sigma_mm_yr: Enu; span_yr: number; short_span: boolean; covers_latest_epoch: boolean }
  /** Why this rate is not a velocity (field_withheld), or null. Decided once, by the package. */
  withheld: string | null
  t_first: number; t_last: number; n_epochs: number; n_segments: number; n_offsets: number; warnings: string[]
}
/** Every station's final-segment velocity relative to one reference (bsw_console/timeseries.py, field). */
export type TsField =
  | TsNotConfigured
  | TsUnavailable
  | {
      configured: true; available: true; schema: string; campaign: string; reference: string
      reference_position: { lat: number; lon: number } | null
      offsets_catalog: { path: string; sha256: string } | null
      outlier_rule: { mode: string; factor: number }
      min_span_years: number; sigma: string; t_first: number; t_last: number
      stations: TsFieldStation[]; left_out: { station: string; reason: string }[]; warnings: string[]
    }
/** One epoch's current outlier decision (bsw_console/outliers.py). */
export type TsDecision = {
  epoch: string; decision: 'outlier' | 'not_outlier'; by: string; ts: string; reason: string
  reference: string; auto_flag: boolean; history: number; superseded: boolean; other_reference: boolean
}
/** The fit with confirmed outliers left out: shown beside the published one, never instead. */
export type TsDecidedFit =
  | { available: false; message: string; excluded: string[] }
  | {
      available: true; excluded: string[]
      velocity: { segment: number; velocity_mm_yr: Enu; sigma_mm_yr: Enu; span_yr: number; short_span: boolean; covers_latest_epoch: boolean }
      segments: Pick<TsSegment, 'index' | 'n_fit' | 'velocity_mm_yr' | 'sigma_mm_yr' | 'line'>[]
    }
/** bernese-check-equipment's report, as the console serves it (bsw_console/equipment.py). */
export type EquipmentField = { sta: string; source: string; status: string; source_igs: string | null; note: string }
export type EquipmentCurrent = {
  station: string; category: string; sta_name: string; sta_line: number | null; sta_from: string; sta_to: string
  fields: Partial<Record<'receiver' | 'antenna' | 'radome', EquipmentField>>; note: string
}
export type EquipmentVisit = {
  station: string; visit_date: string; visit_time: string; visit_time_source: string; equipment_changed: boolean
  before_status: string; before_fields: Partial<Record<'receiver' | 'antenna', EquipmentField>>; before_row_line: number | null
  after_status: string | null; after_fields: Record<string, string>; after_row_line: number | null; after_row_from: string; note: string
}
export type EquipmentAbout =
  | { configured: false; message: string }
  | { configured: true; available: false; message: string }
  | {
      configured: true; available: true; written: number; sta: { path: string; rows: number; codes: number }
      exported_at: string | null; export_counts: Record<string, number> | null; equipment_csv: string | null
      current_equipment_from: string | null
    }
export type EquipmentReport = EquipmentAbout & { summary?: Record<string, number> }
export type StationEquipment = EquipmentAbout & {
  station: string; current?: EquipmentCurrent[]; visits?: EquipmentVisit[]; names?: { station: string; problem: string; sta_names: string[] }[]
}

/** One method's totals from PART 6 of the day's RNX2SNX summary. */
export type AmbiguityTotal = {
  method: string; max_length: string; tag: string | null; system: string
  baselines: number; mean_length_km: number; before: number; after: number; percent: number; line: number
}
/** Station files, the read-only helpers (bsw_console/station_tools.py). */
export type OnsalaRequest = {
  campaign: string; sta: string; crd: string; crd_datum: string | null; crd_epoch: string | null; blq: string
  lines: string[]; no_coordinates: string[]; two_names: string[]; not_read: string[]
  settings: Record<string, string | null>; form: string
}
export type BlqCheck = {
  campaign: string; blq: string; problems: string[]; settings_differ: string[]; new: string[]; ready: boolean; command: string
  stations: { station: string; status: string; key_line: 'ok' | 'early' | 'missing' | 'late'; problems: string[] }[]
}
export type AprioriPreview = {
  campaign: string
  apriori: { file: string; datum: string | null; epoch: string | null }
  final: { file: string | null; datum: string | null; epoch: string | null }
  finals: string[]
  rows: { station: string; change: 'moved' | 'added'; neu_mm: [number, number, number] | null; horizontal_mm: number | null }[]
  not_estimated: string[]
  warnings: string[]
}
/** The inventory (bsw_console/inventory.py): per station, how far a year's data has got. */
export type InventoryRow = {
  station: string; in_sta: boolean | null; rinex_days: number; processed_days: number
  waiting_days: number; waiting_first: number[]; span_years: number | null; velocity: boolean | null
}
export type Inventory = {
  campaign: string; year: number; rinex_dir: string; sta: string | null; min_span_years: number
  not_connected: Record<'field_visits' | 'raw_data' | 'rinex_qc', string>
  totals: {
    rinex_station_days: number; rinex_stations: number; processed_station_days: number; processed_stations: number
    waiting_in_sta: number; waiting_not_in_sta: number; in_time_series: number; short_for_velocity: number
  }
  rows: InventoryRow[]
}

// The Convert page (bsw_console/conversions.py)
export type ConversionSummary = {
  id: string
  state: 'queued' | 'running' | 'done'
  station: string
  by: string
  submitted: number | null
  finished: number | null
  outcome: string | null
  detail: string
  days: number
  held: number
  accepted: number
  rejected: number
  waiting: number
}
export type ConversionList = {
  jobs: ConversionSummary[]
  user: string
  blocked_because: string[]
  sta_files: string[]
  max_bytes: number
  max_files: number
}
export type TeamCopy = { path: string; same: boolean; epochs: number | null; ours: number | null; note: string }
export type ConversionDay = {
  date: string
  doy: number
  status: 'ok' | 'corrected' | 'held' | 'skipped'
  epochs: number
  raw_files: string[]
  reasons: string[]
  file: string | null
  team: { state: 'none' | 'same' | 'differs' | 'unknown'; note: string; copies: TeamCopy[] } | null
  decision: { decision: 'accepted' | 'rejected'; by: string; at: string; reason: string } | null
  waiting: boolean
}
export type Conversion = ConversionSummary & {
  user: string
  settings: { operator: string | null; year: number | null; sta: string | null; antenna_from_sta: boolean | null }
  reason: string
  raw_files: string[]
  day_list: ConversionDay[]
  unread: { raw_files: string[]; reasons: string[] }[]
  log: string[]
  pending: { kind: string; by: string; dates: string[] }[]
  answered: { kind: string; by: string; at: number | null; outcome: string; detail: string }[]
  blocked_because: string[]
  sta_files: string[]
}
export type ServerDay = {
  station: string
  date: string
  doy: number
  file: string
  epochs: number
  state: 'missing' | 'differs' | 'unreadable'
  note: string
  team: TeamCopy[]
  accepted_by: string
  accepted_at: number | null
}

// The Model page (bsw_console/modelling.py): interim profile fits. Every number is
// pogf_geodetic_suite.modeling.interseismic's; the page computes none.
export type LitValue = { default: number; low: number; high: number; source: string; read: string; confidence: string }
export type FaultSegment = {
  key: string; name: string; azimuth: LitValue | null; depth: LitValue; rate: LitValue
  x0_search: string; expect: string; avoid: string
}
export type FaultDefaults = { label: string; read: Record<string, string>; depth_search: string; segments: FaultSegment[] }
export type ModelSettings = {
  azimuth_deg: number; origin_lonlat: [number, number]; halfwidth_km: number; reach_km: number
  x0_km: number; literature_depth_km: [number, number, number]; n_samples?: number; seed?: number
}
export type ModelSummary = {
  id: string; state: string; segment: string; name: string; campaign: string; reference: string
  by: string; submitted: number | null; finished: number | null; outcome: string | null; detail: string; reason: string
}
export type ModelList = {
  label: string; jobs: ModelSummary[]; user: string; blocked_because: string[]; defaults: FaultDefaults; campaigns: string[]
}
export type ModelTier = 'rate-and-depth' | 'rate-only' | 'neither'
export type ModelCoverage = {
  depth: number; tier: ModelTier; sigma_rate: number | null; sigma_depth: number | null; n_left: number; n_right: number
}
export type ModelName = 'none' | 'creep' | 'locked'
export type ModelStation = { station: string; x_km: number; v: number; sigma: number; residual?: Record<ModelName, number> }
export type ModelPreview = { stations: ModelStation[]; withheld: { station: string; reason: string }[]; coverage: ModelCoverage[]; field_notes: string[] }
export type ModelFit = {
  trend_fitted: boolean; trend_at_limit: boolean; offset: number; trend_per_100km: number
  rate: number | null; x0: number | null; depth: number | null; chi2: number; reduced_chi2: number; dof: number; at_edge: string[]
}
export type ModelInterval = { low: number; median: number; high: number }
export type ModelMisfit = { depth: number[]; chi2: (number | null)[]; chi2_no_trend: (number | null)[]; rate: (number | null)[]; rate_no_trend: (number | null)[] }
export type ModelResult = ModelPreview & { labels: string[] } & (
  | { state: 'not-resolvable'; why: string }
  | {
      state: 'fitted'; depth_held: boolean; trend_limit_per_100km: number; warnings: string[]
      fits: Record<ModelName, ModelFit>; without_trend: ModelFit | null; depth_ends: ModelFit[]
      intervals: Record<'locked' | 'creep', Record<string, ModelInterval>>
      misfit: ModelMisfit; curve: { x_km: number[] } & Record<ModelName, number[]>
    }
)
export type ModelRunDetail = ModelSummary & {
  label: string; settings: ModelSettings; defaults: FaultSegment | null; default_label: string; read: Record<string, string>
  result: ModelResult | null; files: string[]; log: string[]
}

/** /api/station-places: where each station is, in words. */
export type StationPlaces = { places: Record<string, { place: string; site: string }>; problem: string | null }
