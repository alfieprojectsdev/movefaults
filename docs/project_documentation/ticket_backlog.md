# Implementation Ticket Backlog

**Last updated:** 2026-10-14 (ticket headers re-checked against the code and merge history)
**Source:** Codebase survey [`codebase_status_20260425.md`](codebase_status_20260425.md) cross-referenced with [`roadmap.md`](roadmap.md) and [`bernese_orchestrator_r740_readiness.md`](bernese_orchestrator_r740_readiness.md) (14 gaps from NAMRIA training week, 2026-06)

> **Priority:** P0 = critical path blocker · P1 = production deployment · P2 = feature complete · P3 = deferred
> **Size:** S ≤ 1 day · M 2–3 days · L 1 week · XL > 1 week

---

## Dependency Graph (Critical Path)

```
~~IGS-001~~ ──┐
               ├──▶ ~~BRN-002~~ ─▶ ~~BRN-003~~ ─▶ ~~BRN-004~~ ─▶ ~~BRN-005~~ ─▶ ~~BRN-006~~
~~ING-003~~ ──┘                                                          │
                                                                          ▼
   R740 orchestrator hardening:  ~~RH-001~~ ─ ~~RH-002~~ ─ ~~RH-003~~ ─ RH-004* ─ **RH-007** ──▶ ~~BRN-001~~ (R740 install, DONE 2026-07-29)
                                  (P1 side: RH-004* / RH-005* code done, content/action remainder · RH-006 solve tuning)
                                  └── acceptance: MET — LUZON 30/30 days unattended on R740 (2026-08-06, 5m33s/day)
                                  * = code mechanisms shipped, non-code remainder open (see tickets)

~~PR#33~~ ──▶ ~~ING-001~~ ──▶ ~~ING-002~~     (Bernese-parallel track)
                                └──▶ DA-001 (validate GNSS classification on a real legacy drive)

~~ING-003~~ ──▶ ING-005 (gfzrnx RINEX-3/4 QC backend · trigger MET · license-gated for automation)

~~VAD-001~~  ~~VAD-002~~                       (done; were needed before R740 go-live)
```

**Status shift (2026-06/07):** the core Bernese orchestrator is BUILT (BRN-002..006) and the real
PAGENET pipeline ran headless end-to-end on live data (NAMRIA training week). The critical path is no
longer "start Bernese" — it is **R740 orchestrator hardening** (RH-00x below, from the 14-gap readiness
eval) plus the BRN-001 install. **Progress (2026-07-02):** RH-001..003 DONE, RH-004/RH-005 code
mechanisms DONE (PRs #38–#41, stacked on #38). **Next critical-path P0 = RH-007** (retire FTP_DWLD,
wire Option-B IGS pre-download). RH-004/RH-005 non-code remainders + RH-006 (solve tuning) are P1/P2.

---

## VADASE RT Monitor

### ~~VAD-001~~ · P1 · M · **DONE** `08fd153`
**TimescaleDB compression + retention policies**

At 35 stations × 1 Hz, uncompressed rows accumulate ~3 M rows/day. Without policies the R740 drives fill silently. Explicitly deferred as DL-012 in the TimescaleDB adapter.

- Add migration 012 (or standalone ops script) enabling `timescaledb.compress` on `vadase_velocities` and `vadase_displacements`
- `add_compression_policy()` after chunk age ≥ 7 days
- `add_retention_policy()` dropping raw 1 Hz rows after 60 days
- `CREATE MATERIALIZED VIEW` continuous aggregates at 1-min and 1-hour resolution for long-term tectonic drift analysis
- Document first-run instructions in docker-compose README

*Unblocks: R740 go-live with all 35 stations.*

---

### ~~VAD-002~~ · P1 · M · **DONE** `0c9768d`
**TCPAdapter: complete NTRIP client handshake for Leica GR50**

`TCPAdapter` opens a TCP socket but does not implement the NTRIP HTTP/1.0 handshake required by the GR50 NTRIP caster. Without this, live ingestion silently reads nothing.

- Implement NTRIP request: `GET /mountpoint HTTP/1.0\r\nAuthorization: Basic <b64>\r\n\r\n`
- Parse `ICY 200 OK` vs `SOURCETABLE` vs error response
- Implement reconnect-on-drop with exponential backoff
- Test against `scripts/mock_ntrip_caster.py`

*Unblocks: live 35-station ingestion on R740.*

---

### ~~VAD-003~~ · P2 · S · **DONE** `9cd8795`
**Remove Trimble parser dead code; update roadmap stale entries**

- Delete or clearly tombstone Trimble sentence stubs in `nmea_parser.py` (GR50 is Leica, not Trimble)
- Update `roadmap.md` §6: one-way latch bug is resolved (`a74c109`) — remove stale entry
- Update `deliverables_tracker.md` Near-Term Work Items accordingly

---

## Bernese Workflow

### ~~BRN-001~~ · P0 · L · **DONE 2026-07-29**
**R740 Bernese 5.4 installation**

> **Completed 2026-07-29**, entirely over SSH — physical console access was never
> needed. EXAMPLE campaign matched the reference to **0.0000 mm** (max abs diff
> 20 nm) in 11m28s. AVX-512 present, so no `objcopy` ISA patch. The R740 has since
> reprocessed **LUZON 30/30 days unattended** (2026-08-06, 2h47m, 5m33s/day).
> Memory files carried "R740 PENDING" until 2026-08-20; the tracker was right.

T420 install is verified (EXAMPLE BPE ran 47 steps, solutions ≤ 0.09 mm). R740 is the production server. Same Ubuntu 24.04 OS; no ISA mismatch (Haswell = x86-64-v3, unlike Sandy Bridge T420 — no `objcopy` patch needed).

- Follow verified procedure in `memory/bernese_install.md`
- Install gfortran-14, g++-14, Qt 4.8.7 from source with the same three patches (gnu++98, Q_FOREACH rewrite, unsigned cmp fix)
- Run EXAMPLE campaign; verify solutions match reference at ≤ 0.09 mm
- Stage `CRX2RNX` at `$EXE` and `DE421.EPH` at `$MODEL`
- No per-machine license activation required (AIUB institution license)

*Unblocks: BRN-002 through BRN-005.*

---

### ~~BRN-002~~ · P0 · L · **DONE** `bead683`
**`BPEBackend` protocol + `LinuxBPEBackend` implementation**

`run_bpe()` in `orchestrator.py` is a logged placeholder. The Perl `startBPE.pm` API is fully documented in `memory/bernese_install.md` and `memory/bernese_bpe_phases.md`.

- Define `BPEBackend` Protocol: `prepare_campaign()`, `run()`, `collect_outputs()`
- `LinuxBPEBackend.run()`: set `PCF_FILE`, `CPU_FILE`, `BPE_CAMPAIGN`, `YEAR`, `SESSION`; invoke `perl $U/SCRIPT/rnx2snx_pcs.pl` via subprocess; block until complete
- Parse stdout for quality gates: PID 221/222 (station drop), PID 443 (ambiguity fixing rate ≥ ~80%), PID 513 (HELMCHK reference station motion < 1 cm), PID 514 (COMPARF daily repeatability < 3%)
- `WindowsBPEBackend` stub (no implementation, satisfies Protocol)

*Depends on: BRN-001.*

---

### ~~BRN-003~~ · P0 · M · **DONE** `bead683`
**Jinja2 INP templates from completed 5.2 → 5.4 diff**

INP file diff is complete (2026-03-03). Exactly 3 parameters need Jinja2 overrides. Current PCF template is a 16-line placeholder; `PHIVOL_REL.PCF` (127 lines, 7 stages) is the real target.

- Replace `templates/basic_processing.pcf.j2` with full `PHIVOL_REL.PCF`-derived template
- Parameterise server variables: `V_CRDINF`, `V_RNXDIR`, `V_B`, `V_REFINF`, `V_SAMPL`, `V_SATSYS`, `V_HOIFIL`
- Add three GPSEST INP variants (float / QIF / fixed) with Stochastic Ionosphere Parameters (SIPs) enabled — required for Philippine equatorial belt stations
- `prepare_campaign()` must stage the HOI model file in `OPT_DIR` before each BPE run
- The 3 override parameters: `RNXGRA MINOBS`, `RNXGRA MAXBAD`, `ADDNEQ2 MAXPAR`

*Depends on: BRN-001.*

---

### ~~BRN-004~~ · P0 · M · **DONE** `e11a135`
**Campaign file generation pipeline (8-step)**

Before any BPE run the campaign directory must be populated in dependency order. Architecture decisions are finalised (see `memory/bernese_inp_settings.md`).

- Implement `prepare_campaign()` in `LinuxBPEBackend` generating files in order: STA → CRD+ABB → ATL → PLD → VEL → CLU → BLQ
- BLQ from Chalmers web service (FES2004 model, 24-char fixed-column format, no tabs)
- Create required subdirs: `ATM BPE GRD OBS ORB ORX OUT RAW SOL STA`
- Two pipeline variants:
  - **Campaign GPS**: single-pass BPE
  - **Continuous GPS**: two-pass BPE (output CRD replaces input CRD; re-run)
- Pre-download IGS products via `igs_downloader` (bypass BPE step 000 FTP_DWLD)

*Depends on: BRN-002, BRN-003, IGS-001.*

---

### ~~BRN-006~~ · P1 · S · **DONE** `e1f2de2`
**Pre-BPE RINEX header validator — receiver/antenna code cross-check**

Staff-identified bottleneck (2026-05-05): RXOBV3 (PID 221/222) silently drops stations whose RINEX `REC TYPE` / `ANT TYPE` headers don't match the STA file or the staged ATX file. Stations disappear from the solution with no upfront warning.

- Implement `rinex_header_validator.py` in `bernese_workflow/`: reads RINEX OBS headers from the campaign RAW/ directory, extracts `REC # / TYPE / VERS` and `ANT # / TYPE` per station
- Cross-check against the campaign `.STA` TYPE 002 entries (receiver and antenna fields)
- Cross-check antenna type against the staged ATX file (IGS antenna calibration coverage)
- Return a structured `ValidationReport`: list of `Mismatch(station, field, header_value, sta_value)` — never silently pass
- Wire into `LinuxBPEBackend.run()` as a pre-flight check; raise `ValidationError` with the full mismatch list if any station would be silently dropped
- Reference source for expected equipment codes: `gpsdb_rev.receiver_models` + `gpsdb_rev.antenna_models` (legacy CORS dashboard MySQL DB) — import optional, fall back to STA-only check if DB unreachable

*Depends on: BRN-004. The legacy CORS dashboard already catalogued receiver/antenna inventory — this ticket makes that data load-bearing.*

> **Follow-up shipped (RH-001, `1e3c952`):** training exposed that the validator ran on the campaign
> `RAW/`, which is empty until RNX_COP stages data inside the BPE → 0 stations → vacuous pass. Now
> reads the DATAPOOL source per-session with a `no_rinex_found` guard. See RH-001.

---

### ~~BRN-005~~ · P1 · M · **DONE** `c0b23ca`
**`plot_v2.py` parameterization — headless reference station**

`plot_v2.py` blocks headless execution with `input("Input the reference station: ")`. This is the sole automatable human gate in the post-BPE velocity pipeline.

- Add `--reference-station` CLI argument; maintain interactive fallback when omitted (preserves staff UX)
- Wire into orchestrator post-BPE step
- **Do not** automate `outlier_input-site.py` — the `velocity-reviewer` web UI is its intentional replacement; outlier review remains a human gate

*Depends on: BRN-004.*

---

## GEONET-derived (ANA-002 research, 2026-08-20)

> Source: `geonet_bernese_strategy_research.md` (verified against primary sources)
> and `bernese_workflow_geonet_actions.md`. GEO-001 to GEO-005 don't need the R740.

### GEO-001 · P1 · S · **PARTIAL** — module DONE (PR #112, `bernese_workflow/fiducial_set.py`); no run calls it
**Record the fiducial set in the provenance record**

`ADDNEQ2.INP` resolves its datum from `FREESTA_F = ${P}/PHIVOLCS\STA\REF190110.FIX`,
a file not tracked in this repo. Project records disagree on its contents — 12
stations in `docs/session-logs/session_log_20260226.md`, 9 in `T420_REPLY_20260805b.md`, "6 accepted"
in `docs/session-logs/session_log_20260626.md`. A solution's datum is the least reproducible thing
about it and is currently unrecorded.

- Read the resolved `.FIX` at campaign build; record filename, content hash, station list
- Fail loudly if unresolvable rather than letting BPE fall back silently
- Confirm `panel_sanitizer.py` covers the Windows separator in `FREESTA_F`
- **Open (found 2026-12-22):** nothing outside its tests imports `fiducial_set.py`,
  so runs still don't record their datum. The live panel names a placeholder that BSW
  replaces per session, so read each session's `STA/REF_*.FIX` after its solve (not at
  run start) and write the file name, hash and station list to the ledger.

*Files: `campaign_builder.py`, `orchestrator.py`. See `provenance_record_design.md`.*

---

### ~~GEO-002~~ · P2 · S · **SETTLED BY MEASUREMENT** (`geo002_mapping_function_result.md`: the split is inert)
**Resolve the mapping-function inconsistency across GPSEST panels**

Measured: `WET_GMF` in R2S_EDT/R2S_FIN, `WET_NIELL` in R2S_QIF/L53/L12, `COSZ` in
R2S_AMB. `COSZ` for Melbourne-Wübbena is fine; the GMF/Niell split looks
unintentional, and memory records GMF as the PHIVOLCS standard.

Also: R2S_FIN estimates zenith delay at `01 00 00` while every upstream panel is
`02 00 00` — possibly deliberate, currently undocumented.

- Decide deliberately, make panels agree, document the reasoning
- **Do NOT shorten the zenith delay interval** (gradients: GEO-007). POGF's final solve is already
  hourly — shorter than the 3-hourly GSI used on PHIVOLCS' own Mindanao data

*Files: `config/bernese/gpsuser52-luzon/OPT/*/GPSEST.INP`*

---

### ~~GEO-003~~ · P2 · S · **DONE** (PR #113; drift guard fixed in #125)
**Template the troposphere block in `PCFContext`**

`MAPPNG`/`NUMPAR`/`NUMGRD` live only as literals across six panel files and have
already drifted (GEO-002 is the evidence). Templating them with current values as
defaults makes the change inert while making an F5-style comparison a config edit.
`WET_VMF`/`DRY_VMF` are already available as `MAPPNG` cards.

*File: `pcf_context.py`*

---

### GEO-004 · P1 · M
**HELMCHK residual → provisional-solution gate**

`bernese_bpe_phases` already calls PID 513 HELMCHK "a secondary seismic sensor"
and says the orchestrator should flag it for human review. Nothing implements it.
GSI's practice supplies the missing half: a stated threshold triggering a
deliberate freeze (theirs was 2 ppm strain, suspending 438 control stations until
a revised datum published).

- Parse HELMCHK residuals; above a configured threshold mark the solution **provisional**
- Refuse to feed a provisional solution to velocity estimation until cleared
- Follow the `codspp_qc.py` pattern — same shape, different extractor
- Threshold value is a PHIVOLCS decision, not an engineering one

*New file: `helmchk_qc.py`*

---

### GEO-005 · P2 · S
**Coseismic offset catalog as a versioned campaign input**

Tobita et al. (2015) removed the 2013 Bohol coseismic offsets manually before
fitting velocities. POGF has `docs/bern52/phivolcs-scripts/event-catalog/offsets`
and `velocity_pipeline` notes it must be applied before `vel_line_v8.m` — but it
is a file someone remembers, not a recorded input.

- Make the offsets catalog an explicit campaign input, hashed into provenance

**Progress (#319):** the time-series status (`pogf_geodetic_suite/timeseries/status.py`)
now records the path and sha256 of the offsets catalog it fitted. The catalog is
still not a campaign input: `campaign_models.py` and `campaign_builder.py` do not
mention it.

*Files: `campaign_models.py`, `campaign_builder.py`*

---

### GEO-006 · P3 · L · **RESEARCH SETTLED** (PR #141, `geo006_network_architecture.md`); partitioning deliberately not adopted at ~107 stations (`SETTLED.md` §3)
**Backbone/regional network architecture evaluation**

Distinct from RH-006. GEONET partitions ~1,300 stations into a backbone cluster
plus regional clusters; F5 adds global network processing. Philippine precedent
exists: Ohkura et al. (2015) chained PIMO (tightly constrained) → NMMB (longest
occupation) → site pairs by observation overlap.

Blocked on: GSI's answer to enquiry Q1 (cluster sizing + recombination), and on
RH-006 measurement showing whether tuning alone suffices.

---

### GEO-007 · P2 · M
**Compare 3-hour troposphere gradients with 24-hour ones**

F5's GEONET step uses 3 hours; gps3's final step uses 24. Measure before changing
anything: same days both ways, separate result folder, scatter compared with
`coord_repeatability.py`. Change the spacing in both `GPSEST.INP` and `ADDNEQ2.INP`,
or the combination may undo it.

*See `bernese_workflow_geonet_actions.md` §2.4.*

---

### GEO-008 · P2 · M
**VADASE: require several stations to agree, each against its own noise**

One station above 15 mm/s alarms today. RAPiD needs several stations at once, with a
limit per station from its quiet time. Replay the Sarangani capture against a candidate
rule first: it must detect the earthquake and stay silent in the 37 minutes before it.
TUA2 is one station, so rejecting it proves nothing about a multi-station rule. Keep the
single-station alarm, marked as such, while only four stations are configured.

*See `bernese_workflow_geonet_actions.md` §3 and `vadase_threshold_evidence.md`.*

---

### GEO-009 · P2 · S · outside this repository
**Real-time positioning must not depend on one orbit and clock stream**

REGARD's PPP failed in a 2025 M7.5 when its only stream stopped. Requirement for the
in-house streaming software: a second independent stream, a stale-stream alarm, and a
record of which stream was used.

*See `bernese_workflow_geonet_actions.md` §3.*

---

## R740 Orchestrator Hardening (from readiness eval — the 14 training-week gaps)

> Source: [`bernese_orchestrator_r740_readiness.md`](bernese_orchestrator_r740_readiness.md) +
> `memory/bernese_orchestrator_r740_gaps.md`. The core orchestrator is built; these close the
> un-happy paths so it can run unattended on R740. Acceptance test: re-run the PAGENET week on R740
> and have it clear the PLG2/PTAG/MAXPAR failures AUTOMATICALLY (this week they were fixed by hand).

### ~~RH-001~~ · P0 · S · **DONE** `1e3c952`
**Per-session RINEX validation against the DATAPOOL source (gaps #1, #12)**

- Validator read the empty pre-BPE `RAW/` → 0 stations → vacuous pass. Now reads `$D/$V_RNXDIR`
  per-session with a `no_rinex_found` guard (`require_stations`) so empty/wrong source fails loudly.
- Per-session DOY filter (RINEX2/3/RXO names) so intermittent stations (PLG2) are checked on the day
  they appear. Catches the RXOBV3 hard-abort pre-BPE. Backward compatible; 65 tests, ruff+mypy clean.

### ~~RH-002~~ · P0 · S · **DONE** `e544492` (PR #38)
**Parameterize `backends.run()` — PCF_FILE / campaign / CPU_FILE + MAXPAR sizing (gaps #3, #10)**

- ~~`run()` hardcodes `PCF_FILE="RNX2SNX"`, `CPU_FILE="PCF"` → cannot run PAGENET (the real workflow).~~
  **Shipped:** `LinuxBPEBackend` constructor now takes `pcf_file` (default `RNX2SNX`), `cpu_file`
  (default `USER` — the shipping `USER.CPU`, not the phantom `PCF.CPU`), `driver_script`, and `max_par`.
  `run()` exports the parameterized `PCF_FILE`/`CPU_FILE`/`BPE_CAMPAIGN` and passes the PCF as `argv[2]`
  for `pagenet_pcs.pl`-style drivers (stock `rnx2snx_pcs.pl` ignores it). Defaults preserve the stock
  contract.
- ~~Size `ADDNEQ2 MAXPAR` from station count.~~ **Shipped:** `compute_maxpar(n_sta)` (≈ N_sta×4 + 500,
  floor 1000) + `_count_crd_stations()`; `run()` auto-sizes from the campaign CRD (or `max_par` override)
  and exports `MAXPAR` as a BPE variable. NOTE: the value is *exported*; wiring it into the ADDNEQ2 panel
  templates themselves is **RH-004 / readiness task B** (panel templating). Left unset when uncomputable
  so the panel default stands.
- Tests: `test_backends.py` +10 (compute_maxpar bounds, CRD count, env-var flow, default preservation).
  75 tests pass, ruff + mypy clean.

*Consumer wiring: orchestrator still constructs the backend with defaults; thread `pcf_file`/`max_par`
through `BerneseOrchestrator` when driving PAGENET (small follow-up, out of this ticket's scope).*

### ~~RH-003~~ · P0 · S · **DONE** `b84c4a6` (PR #39)
**`prepare_campaign()` adds GEN/ + SESSIONS.SES (gap #2)**

- ~~`_SUBDIRS` omits `GEN`; no session table → BPE dies.~~ **Shipped:** `GEN` added to `_SUBDIRS`;
  `campaign_builder.generate_sessions_ses()` + `stage_sessions_ses()` write the stock daily `???0` table
  into campaign `GEN/`, unconditionally in `prepare_campaign()` (BPE needs it regardless of config),
  preserving a hand-tuned existing file; `sessions_template=` copies an exact install file. +5 tests.

### RH-004 · P1 · M · **PARTIAL** — all code mechanisms DONE `6c0d8a2`/`425735b`/`11bb672` (PR #40)
**Panel/script sanitizer + gold-standard config provisioning (gaps #8, #14)**

- **Shipped `panel_sanitizer.py`:** `sanitize_panel_text()` converts *mixed* Bernese/Windows separators
  but **flags, never rewrites** foreign drive paths (`C:\Bernese\...`) + hardcoded session/date literals;
  `find_dangling_waits()` (WAIT→undefined PID); `set_addneq2_maxpar()` (readiness task B, from RH-002
  `compute_maxpar`); `provision_opt_dir()` — sanitizes `*.INP` on the way to `$U/OPT`, copies `*.pl`
  verbatim, **two-pass atomic** strict-refusal of dirty panels. INP-only (Perl `\`=escape). +12 tests.
- **STILL OPEN:** author the **gold-standard panel content** — hand-remap real `PGN_WK`/`PGN_MO`
  `C:\Bernese\` paths to `${X}/${U}/${P}`, strip frozen sessions, commit under
  `services/bernese-workflow/script/` for `provision_opt_dir` to sync. Data/ops task (domain remap), not
  code; the strict provisioner enforces it can't be skipped. Also patch BSW_DWLD / ADD_MON (gap #8).

### RH-005 · P1 · M · **PARTIAL** — CODSPP-QC core DONE `26cc914` (PR #41)
**CODSPP-QC + tropo auto-recovery gates (gaps #9, #11)**

- **Shipped `codspp_qc.py`:** `parse_codspp_output()` (RMS OF UNIT WEIGHT, BAD/USED obs, X/Y/Z
  `NEW- A PRIORI` → `coord_shift_m`), `classify_codspp()` → `ok`/`bad_apriori`/`bad_obs`/`unknown`
  (tunable thresholds), `parse_codxtr_summary()`. Verified on the real CUSV 0840 block. +9 tests.
- **STILL OPEN:** the re-seed **action** (on `bad_apriori`, rewrite `.CRD` from CODSPP NEW coords, retry —
  applied/orchestrator layer) + the PID-322 **tropo quarantine** (quarantine the malformed/short-baseline
  NON-IGS partner, retry; never drop an IGS fiducial — needs a failed-322 output sample to parse against).

### RH-006 · P2 · S · **PARTIAL** — plumbing DONE (PR #43); empirical value pending R740
**Final-solution clustering tuning (gap #13)**

- **Shipped (plumbing):** `cpu_config.py` — `compute_maxjobs(physical_cores, ram_gb=…, reserve_cores=…)`
  (task L: physical cores not threads, FPU-bound; RAM-capped) + `set_user_cpu_maxjobs()` rewrites the
  `localhost` maxjobs field in `USER.CPU`. `PCFContext` now exposes `v_clu` (default 10) and **`v_clufin`**
  (default `"A"`), and the template templates both (`V_CLUFIN` was absent before). +13 tests.
- **STILL OPEN — but NO LONGER BLOCKED (updated 2026-08-20).** BRN-001 completed 2026-07-29
  and the R740 has a real 30-day LUZON baseline (2h47m, 5m33s/day) to score changes against.
  This is now gated on someone doing the measurement, not on hardware. See also
  `bernese_workflow_geonet_actions.md` §0: `V_CLU`/`V_CLUFIN` are *compute* clustering;
  GEONET's backbone/regional clusters are a separate *network-architecture* axis, and
  tuning this knob will not answer that question.
- **The value itself:** the actual `V_CLUFIN` value that splits the final GPSCLU_P solve across
  cores. Correction from the real PCF: `V_CLUFIN` is a MODE flag (`A` auto / `N` skip), not a
  cluster-size number — `A` produced ONE giant single-core solve. Finding the split that parallelizes
  it is empirical and needs the R740's core count + real timing (BRN-001). The orchestrator can now
  *inject* both the chosen `V_CLUFIN` and a core-sized `maxjobs`; the value itself is a tuning task.
  **The multi-core R740 payoff is CONFIG, not free hardware** — untuned, R740 runs the same single-core
  solve on a bigger network = worse than T420.

### ~~RH-007~~ · P0 · S · **DONE** (PR #42)
**Wire Option-B IGS pre-download; retire FTP_DWLD from the template**

**Shipped:** (1) stripped `000 FTP_DWLD` + its WAIT ref from `basic_processing.pcf.j2` (001 R2S_COP is
now the head PID). (2) `verify_igs_products()` in `campaign_builder` — reuses `igs_downloader`'s
`_build_long_filename` + on-disk layout (`ORB/YYYY/DDD/<decompressed>`) as the single source of truth;
returns the missing product set (IGS20 long-name era; pre-2022 raises). (3) `prepare_campaign(...,
prefetch_products=True, product_ac=...)` pre-downloads ORB/CLK via `prefetch_igs_products` then verifies,
raising BEFORE any BPE run if incomplete. Opt-in (default off) → existing callers unchanged.
`test_igs_predownload.py` +8, `test_orchestrator` FTP_DWLD assertion inverted. 83 pass, ruff clean.
NOTE: the ORB→CLK loop in `prefetch_igs_products` already fails loudly on download error; `verify` is
the belt-and-suspenders check that also covers pre-staged (`$D`) products.

<details><summary>original ticket</summary>

Reconciliation debt found 2026-07-01: the "pre-download products, skip in-BPE FTP_DWLD" decision
(Option B) is only half-built. Three sources disagree:
- Decision (memory/roadmap): skip FTP_DWLD, pre-download via `igs_downloader`.
- Production PAGENET PCF (`~/GPSUSER/PCF`): no download step at all — matches Option B (relies on
  pre-staged `$D/COD0OPSFIN`). Empirically what PHIVOLCS/NAMRIA run (Eldar PCFs ship without FTP_DWLD).
- Orchestrator template `basic_processing.pcf.j2`: **still ships `000 FTP_DWLD`** (Option-A leftover).
- Orchestrator code `campaign_builder.py:273` `download_igs_products`: **defined but never called**
  (zero call sites) — the Option-B pipe is dead code.

Why Option B wins for orchestration: separation of concerns (retry download independently of the
multi-hour run), pre-flight-validatable products, reproducible product vintage, CDDIS/IGN/BKG mirror
fallback (IGS-001 already built it; FTP_DWLD has none), and resilience to the AIUB endpoint move
(gap #6) that would break in-BPE download silently.

- Strip `000 FTP_DWLD` from `basic_processing.pcf.j2` (folds into gap #4 — retemplate to PAGENET
  `PGN_GEN` flavor, not stock `R2S_GEN`).
- Wire `download_igs_products` into `prepare_campaign()` so Option B actually executes.
- Add a pre-flight product-existence + naming check: `COD0OPSFIN_YYYYDDD0000_..._{ORB.SP3,CLK.CLK,
  ERP.ERP,OSB.BIA}.gz` — verify IGS-001's downloader emits exactly what `V_ORB=COD0OPSFIN` expects
  (gaps #6, #7). Fail the run BEFORE launching BPE if products are missing/incomplete.

*P0-adjacent: no full run works without staged products. Depends on IGS-001 (done). See
`bernese_orchestrator_r740_readiness.md` gaps #4/#6/#7.*
</details>

---

## Ingestion Pipeline

### ~~ING-001~~ · P1 · M · **DONE** `2aeac1b`
**drive-archaeologist → ingestion-pipeline Celery handoff**

The scanner classifies GNSS files; the Celery pipeline validates and loads them. The handoff between the two does not exist.

- Add `dispatch_to_pipeline(artifact)` in drive-archaeologist post-classification
- Wire to `ingest_rinex.delay()` Celery task with file path + station metadata
- Integration test: scan a small fixture directory, verify task fires and `IngestionLog` row is created in DB

*Prerequisite: PR #33 merged `c138806` — scanner hardening + `on_classified` callback seam.*

---

### ~~ING-002~~ · P1 · M · **DONE** `e11a135`
**Trimble raw file classification in drive-archaeologist**

`.T01`, `.T02`, `.T04`, `.DAT`, `.TGD` (Trimble proprietary formats) are absent from `profiles.py`. PHIVOLCS has Trimble NetR9 receivers in the field; these files exist in the archive.

- Add Trimble profile to `profiles.py` with extensions and known filename patterns
- Add `TrimbleStrategy` in `strategies/gnss.py`; tag classified files as `requires_conversion`
- Stage conversion via `runpkr00` or `teqc -tr d` before RINEX ingestion step
- Update `drive-archaeologist` tests for new profile

*Depends on: ING-001.*

---

### ~~ING-003~~ · P2 · S · **DONE** `6a697eb`
**teqc as RINEX QC backend**

`rinex_qc.py` now shells to `teqc +qc` (replacing placeholder `gfzrnx` stub). Structured `RINEXQCResult` dataclass; QC metrics propagated to `IngestionLog` through the Celery chain. Two CodeRabbit review cycles addressed (timeout, QC persistence, error propagation, test coverage). 12 unit tests.

---

### ING-005 · P1 · M · **PARTIAL** — RINEX-3 blindness solved `b07d527`; version routing NOT built
**gfzrnx as RINEX-3/4 QC backend — version-routed dual-tool QC**

> **Status, 2026-08-18.** `RinexQC` now falls back to gfzrnx, so the fiducials
> are no longer invisible to QC — the outcome this ticket existed for. But it
> is **not** the design specified below, and the difference matters if you are
> deciding whether to close this.
>
> Shipped: teqc runs first; gfzrnx is used on exactly two triggers — teqc
> refusing the file (regex on its `must be RINEX Version <= 2.11` message) and
> teqc not being installed. Results normalise into the existing
> `RINEXQCResult`, which carries `tool` and `fallback_reason`. `gfzrnx_path` /
> `GFZRNX_BIN` discovery as specified. Tests cover refusal recognition,
> non-triggering on normal output, and the gfzrnx parser.
>
> Not shipped: **header version detection**. Nothing reads the RINEX version
> field and dispatches on it; routing is reactive, driven by teqc's error
> text. Consequences — a machine without teqc sends *everything* to gfzrnx
> (recorded in `fallback_reason`, but it is not routing); RINEX 4 is untested
> and only works if teqc happens to refuse it with the same wording; and there
> is no RINEX-3.04-fixture test asserting a file *routes* to gfzrnx.
>
> Remaining scope is therefore the version-detection seam and its tests, not
> the backend. Licence position unchanged: gfzrnx's free licence covers
> research use; operational pipeline use needs a commercial licence.

teqc is unmaintained (last build `2019Feb25`) and a RINEX-2-era tool: it **hard-refuses RINEX 3** (`must be RINEX Version <= 2.11 ... exiting`, zero obs read) and cannot do RINEX 4 at all. The live PAGENET campaign is already mixed-version — every IGS fiducial is RINEX 3.04 (`CUSV00THA_R_2026...`, GPS+GLO+GAL+QZS+BDS), only the PAGENET CORS subset still emits RINEX 2 short-name. So the current teqc-only `RinexQC` silently cannot QC any fiducial. Trigger to migrate is **met now, empirically** — evidence: `docs/project_documentation/gfzrnx_vs_teqc_rinex3_evidence.md` (gfzrnx 2.2.0 QC'd all constellations in 14s on the same file teqc rejected on line 1).

Migration is **de-risked, not greenfield**: PHIVOLCS (Cass, COS staff under MOVE Faults) has run gfzrnx as a teqc substitute with manual BPE GPS processing for years; gfzrnx 2.2.0 lx64 binary verified on-disk (`~/Downloads/gfzrnx/`).

- Add a `GfzrnxQC` backend in `qc/` that shells to `gfzrnx -finp <file> -check` (or the QC stat mode from Cass's manual), parsing into the **existing `RINEXQCResult`** dataclass — keep the return type stable so the Celery chain and `IngestionLog` propagation are untouched.
- Version-route in the QC entry point: detect RINEX version from the file header (major version field, line 1), dispatch RINEX-2 → teqc (unchanged, keeps GPS-only CORS subset working), RINEX-3/4 → gfzrnx. Do NOT rip out teqc — it stays the RINEX-2 path.
- Normalise QC metrics across the two tools so downstream consumers see one schema regardless of backend (map gfzrnx's fields to `obs_count` / `cycle_slips` / `mp1_rms` / `mp2_rms`, `None` where a tool doesn't emit an equivalent).
- Binary discovery: `gfzrnx_path` param like `teqc_path`, default `"gfzrnx"`, same `FileNotFoundError → RuntimeError` install-hint pattern. **Do NOT commit the gfzrnx binary** (licensed; each user registers their own free GFZ scientific account and downloads the identical non-node-locked binary).
- Tests: RINEX-3.04 fixture (fiducial) routes to gfzrnx and parses; RINEX-2 fixture still routes to teqc; header version-detection unit tests incl. malformed/short header; missing-binary path.

*Prerequisite met (evidence doc + on-disk RINEX-3 fiducials + gfzrnx 2.2.0). Depends on: ING-003 (teqc seam to route around). Feeds: Deliverable 2.5 (RINEX QC), `bernese-workflow` ingestion QC.*
*LICENSE GATE — automation only: manual desktop use fits the free **Scientific** license (established practice, years). The PLANNED automated server pipeline = "recurring process chain / operational use" → needs the **Commercial campus** license per GFZ terms; PHIVOLCS being public does NOT exempt it. This ticket lands the code; do not flip the ingestion pipeline to automated/orchestrated gfzrnx QC until the GFZ inquiry confirms terms (email drafted `~/Downloads/gfzrnx_license_inquiry_GFZ.md`). See `memory/gfzrnx_teqc_decision.md`.*

---

### ING-004 · P3 · S
**Stable checkpoint key for archive-extracted files**

During archive recursion, `mark_scanned(filepath)` records the ephemeral temp-extraction path. Across interrupted/resumed scans the temp dir changes, so previously processed archive members are rescanned rather than skipped. Correctness impact is low (rescanning is safe; just slow).

- Key should be `str(archive_path) + "::" + member_relative_path` rather than the temp path
- Requires threading `extraction_root` through `_scan_directory` and `_process_file`

*Deferred — Heavy Lift; correctness impact is bounded to extra work on resume, not data loss.*

---

### DA-001 · P1 · S
**Validate drive-archaeologist GNSS classification on a REAL legacy GNSS drive**

Found 2026-07-01: `artifacts.db` shows the scanner ran on a real mounted drive — but a **personal
media/movies drive** (`/run/media/finch/DOSTB20150918` — "DOSTB" = DOS + TB, a 2TB drive, NOT a
DOST asset), NOT GNSS data. So scanner *mechanics*
(walk/dedup/checkpoint) have real-FS exercise, but the **GNSS-classification path** (RINEX / Trimble
`.T0x` / Hatanaka / legacy profiles in `profiles.py` + `classifier.py`) has only synthetic/mock
coverage (`mock_drive/`, `test_data/`, `tmp_path`). A movies drive tests everything EXCEPT the tool's
actual purpose — the classifier could mis-tag or miss real RINEX/Trimble files and no test would catch it.

**UPDATE 2026-07-03 — partially validated, by accident.** The hardened scanner (PR #46) surveyed
DOSTB20150918 itself with `--include-hidden` and found **16,001 GNSS-classified files** the original
media-drive scan never saw: ~15,900 sit in `$RECYCLE.BIN` under THREE different Windows user SIDs —
8,385 Trimble `.t02` raw, 4,616 `.sp3`, 2,369 `.erp`, 353 `.clk`, 124 Hatanaka `.crx`, RINEX obs
spanning `.02o`–`.19o` (the 2002/2003 files matched only via the new regex fallback; the static list
starts at `.15`). Plus 3,665 Leica `.mNN` raw (classified after `cd7316c`). Live (non-deleted) GNSS:
`repos/BERN54`, `repos/GPSDATA`. So the classification path HAS now run against real GNSS data and
caught real gaps (year-extensions, Leica). Remaining for full DA-001 closure: spot-check
classifications against known content + excavate/recover the recycle-bin GNSS before this drive is
ever repurposed.

- Mount a real legacy GNSS drive (PHIVOLCS archive)
- Run the scanner; verify RINEX/Trimble/Hatanaka files classify correctly (spot-check against known content)
- Capture any mis-classifications as profile fixes; add a real-data regression fixture if feasible

*Do before trusting excavation output for the ingestion pipeline (ING-001 handoff). See
`memory/drive_archaeologist_test_gap.md`.*

---

### ~~DA-002~~ · P2 · M · **DONE** `0247e4b` (PR #46)
**Harden scanner against corrupt FAT filesystems — lessons from first real corrupt drive (2026-07-02)**

First scan of a genuinely corrupt drive (hp v210w 7.5G thumbdrive, FAT trashed by a failed USB-auth
experiment) exposed failure modes that WILL recur on decades-old PHIVOLCS legacy drives. The scan
succeeded only because corruption zones were mapped manually (via `find`/`df` forensics) and excluded
by orchestrating 51 separate per-subdir scans externally. An unattended excavation run would have hung
or produced garbage. Catalog + evidence: `~/sdc_catalog_20260702/`.

Observed failure modes → required guards:

1. **Bogus direntry sizes** — 941 entries claiming 100MB–3.4GB each on a 7.5GB stick (`du` said 1.1TB;
   `statvfs`/`df` said 916MB). Any hashing/dedup/copy step would read garbage for hours or EIO-loop.
   → Pre-scan sanity gate: warn when Σ(claimed sizes) ≫ filesystem capacity ("directory metadata
   inconsistent with filesystem usage — probable FAT corruption"); per-file `claimed_size > fs_capacity`
   → classify `corrupt_direntry`, never open/read.
2. **Mojibake / undecodable filenames** (`ç▄#╦ßrl.╦d╓`, trailing-space dirnames, `.@`) — classifier
   regexes assume decodable names; path serialization can choke on surrogates.
   → Detect non-UTF-8-decodable / control-char names → `corrupt_direntry`; surrogateescape-safe JSONL writes.
3. **Cross-linked duplicate direntries** (same path yielded twice in one walk) — path-keyed dedup breaks;
   future checksum dedup would double-read. → De-dupe walk output on (dev, inode/path) per pass.
4. **Silent read errors** — 421 unreadable entries surfaced only in stderr. → Count + report per-scan read
   errors in the summary (visibility gate, same spirit as the RXOBV3 silent-drop fix in BRN-006).
5. **No `--exclude` CLI option** — cannot skip a known-corrupt subtree. → Add repeatable `--exclude GLOB`.
6. **Checksums missing entirely** — scan JSONL has no hash field, so Phase-1 MD5 dedup (design doc) is
   unimplemented; when it lands, guards 1–3 become mandatory prerequisites, not nice-to-haves.

**Addendum (2026-07-03) — full-source safety audit before a 2TB survey; write-safety CONFIRMED
(all writes/deletes verified: output-side only, rmtree targets are mkdtemp dirs exclusively; zero
content reads except read-only archive extraction), plus four survey-correctness gaps:**

7. **Silent skip-list hides real content** (`utils/paths.py::should_skip_path`) — ALL dot-prefixed
   entries + `$RECYCLE.BIN` / `System Volume Information` / `.Trash*` / `__MACOSX` are skipped with only
   an aggregate `skipped_count`. Bit in practice: one rehabbed thumbdrive's ENTIRE contents lived in
   `.Trash-1000` — a survey would have reported it empty. On ext4 drives this hides `.ssh`, `.git`,
   `.config`, shell histories — high-value excavation material. → Make the skip-list configurable
   (`--include-hidden`), and ALWAYS itemize skipped roots in the summary so exclusions are visible.
8. **Symlinks are followed** (`is_dir()`/`is_file()`/`stat()`, never `follow_symlinks=False`) — a
   symlink on the scanned drive pointing at `/` or `/home` makes the scan silently walk the HOST
   filesystem and catalog it as drive contents. Loops self-terminate via ENAMETOOLONG→OSError (no
   hang), but escape-the-drive is real on ext4 sources. → `is_symlink()` gate: record symlinks as
   their own category, never traverse.
9. **Nested-archive recursion is depth-unbounded** — archive-in-archive recurses with no cap; a zip
   quine/bomb fills `$TMPDIR` until ENOSPC (self-limits + cleans up, but can transiently starve /tmp,
   which is RAM-backed on tmpfs systems). Multi-GB media RARs also mean long extractions to /tmp.
   → Depth cap (e.g. 3) + honor a size budget; document `TMPDIR` override for big scans.
10. **Re-run truncates prior results** — without `--resume`, output opens mode `"w"`: re-running the
    same `-o` OVERWRITES the previous survey JSONL. Checkpoint (with `--resume`) holds every path in
    RAM and rewrites the full JSON every 1000 files (O(n²/1000) I/O — acceptable at ~10⁵ files, wrong
    shape for 10⁶+). → Refuse to clobber an existing output without `--force`; append-only checkpoint.

*Do before or alongside DA-001 — a real legacy GNSS drive is MORE likely to be corrupt than this one.*

---

### ~~DA-003~~ · P3 · S · **DONE** `0247e4b` (PR #46)
**`drive-arch survey` — fast triage subcommand (no JSONL, no hashing)**

Triaging the 6 thumbdrives on 2026-07-02/03 for wipe never needed a full scan — the wipe/keep call
came from three cheap signals: total size, top-N extension histogram, and "does anything classify as
GNSS?". The full `scan` (per-file JSONL, metadata, eventual MD5) is overkill for a 116MB photo stick.
Rather than have operators fall back to ad-hoc `du -sh` / `find | sed` one-liners (non-portable GNU-isms,
and — critically — `du` reported a bogus **1.1 TB** on the corrupt hp v210w, exactly the lie a shell
fallback would inherit), fold the summary INTO the existing scanner as a lightweight mode.

- Add `drive-arch survey <path>` (Click subcommand alongside `scan`): walk once via the SAME
  `DeepScanner`/classifier, accumulate counts in memory, emit NO artifact file.
- Output: total size + file count, top-N extension/category histogram, GNSS-classified count, and a
  one-line verdict (`no GNSS payload — safe-to-wipe candidate (human confirms)` vs `N GNSS files — DO
  NOT wipe, run full scan`). Rich table, human-first.
- Reuse the classifier already trusted for `scan` — do NOT introduce a second, dumber heuristic that
  can disagree with `scan` on the same tree. In-process only; NO `subprocess` shell-out to `du`/`find`
  (portability + the corruption-lie reason above).
- Sizes come from the DA-002 sanity-gated walk, so `survey` reports corrupt/oversized direntries
  honestly instead of parroting a fake total. Verdict must surface "⚠ filesystem metadata inconsistent
  — capacity check failed" when the gate trips.
- Verdict must DISCLOSE exclusions: itemize skipped hidden/system roots (DA-002 #7) and symlink count —
  "safe-to-wipe" is meaningless if `.Trash-1000` (or any dot-dir) was silently omitted from the survey.
- Tests: `tmp_path` trees — pure-media (safe verdict), one-RINEX-present (do-not-wipe verdict), empty,
  and a fixture with a claimed-oversize file (corruption verdict).

*Small. Depends on DA-002 (needs the capacity-sanity gate so `survey` can't be fooled the way `du` was).
Quality-of-life for the recurring "is this stick safe to blank?" task; NOT on the GNSS critical path.*

---

### DA-005 · P3 · L · **PARTIAL** — 005a and 005b shipped; 005c (explorer) and 005d not started
**Textual TUI — the drive-rehab funnel as an interface**

Full design: [`tools/drive-archaeologist/docs/TUI_PLAN.md`](../../tools/drive-archaeologist/docs/TUI_PLAN.md).
Five screens mirroring the proven workflow (drive picker -> survey verdict -> resumable scan ->
JSONL explorer -> action scripts), Textual-based, read-only toward scanned drives, identity-gated
targeting (device letters never trusted), command-echo pane for reproducibility. Phased: 005a
picker+survey (M), 005b scan+reattach (M), 005c explorer+SQLite index (M/L), 005d recovery/migration
scripts (L, gated on Phase 2/3). Scanner needs only an `on_progress` callback seam.

*Depends on: DA-002/DA-003 (merged, PR #46).*

**Progress, 2026-08-18:** 005a (picker+survey) and 005b (scan+reattach) are
**shipped** — PRs #50-#52, `b51124a` append-only checkpoint log and `f52684f`
detached scan jobs + scan screen. **005c (explorer + SQLite index) is the next
unblocked piece**; 005d stays gated on Phase 2/3. The ticket header still reads
P3/L for the whole five-screen arc — read the phase list, not the header.

---

## pogf-geodetic-suite

### ~~IGS-001~~ · P0 · M · **DONE** `f742571`
**IGS downloader rewrite — correct IGS20 naming + CDDIS/IGN/BKG fallback**

IGS20 long filenames, `.gz` decompression in-memory, IGN→BKG→CDDIS mirror order (anonymous first), legacy fallback for pre-week-2238 dates. 21 unit tests.

*Unblocks: BRN-004.*

---

## Field Ops

*First entry in this section. field-ops shipped to ~90% without ever appearing
in this backlog, which is why its one structural gap went unrecorded until the
field reported it.*

### ~~FO-001~~ · P1 · L · **DONE** — API + table (fo007, PR #155), review/promote/reject (PR #227), field form (PR #226), collisions (fo008)
**Let an observer create a station from inside the app**

Reported from the field ([#118](https://github.com/alfieprojectsdev/movefaults/issues/118)):
observers arrive at a monument that is not in the Station picker and cannot file
a sheet at all. The framing in the report is that the list is stale; it is worse
than that. `public.stations` is seeded from a 138-row CSV in which **every row is
`monitoring_method = continuous`**, and `seed_network_inventory.py` states that
campaign occupations "must be seeded from another source" — a source that does
not exist. Campaign sites have no ingest path whatsoever, so keeping the export
fresher fixes nothing.

Design decided, nothing built *(as of 2026-08-23; all of it has since shipped, see the header)*:

- App-created stations go to a new `field_ops.station_proposals` table, **not**
  `public.stations` — which serves VADASE and Bernese too, and which field-ops
  deliberately does not own. "Unverified" becomes a different table rather than
  a flag someone must remember to filter on, and the migration lands in the
  field-ops alembic tree instead of the root one (which cannot reach head on
  Neon).
- `GET /stations` UNIONs both, tagging each row `inventory` or `field`.
- No role gate on proposing — the person blocked is the observer at the
  monument. `require_role`, still unused since it was written, gates the
  *reconcile* endpoints instead. That is its first consumer.
- Duplicate guard in three layers (client-side near-miss warning, server 409,
  partial unique index on `reconciled_at IS NULL`). The offline hole is real and
  is what reconcile exists to close.
- Extend the existing `useOfflineQueue` with a `station_queue` store — do not
  build a second queue. New constraint: a proposal must flush before any sheet
  naming it.

**Two prerequisites, both larger than they look.** There is no Postgres test
fixture: `tests/conftest.py` is in-memory SQLite with no PostGIS, which is why
`GET /api/v1/stations` has zero coverage today and why nothing proposed here is
testable as things stand. And the station list is not in IndexedDB (despite the
docstring saying so) — it is a Workbox cache with a 24-hour expiry, so a
week-long campaign loses the list mid-trip.

Full design, including the open questions that must be answered before building:
[`field_ops_station_creation_design.md`](field_ops_station_creation_design.md).

*Blocks nothing. Blocked by nothing — but do not start without answering "who
reconciles, and how often?", which is the question that decides whether the
design works at all.*

---

## Infrastructure & Ops

### ~~OPS-001~~ · P1 · S · **DONE** `c52a138`
**Grafana alerting rule — velocity threshold breach**

The Grafana dashboard is provisioned. An alerting rule turns it from visualisation into an operational tool.

- Add alert rule: `avg(v_horizontal) > 0.015 m/s` (15 mm/s) over 10 s evaluation window
- Contact point: email to `alfieprojects.dev@gmail.com`; optionally Telegram (bot client already in vadase extras)
- Provision via `services/vadase-rt-monitor/grafana/provisioning/alerting/vadase_threshold.yml`

---

## Deferred (P3)

| Ticket | Title | Blocked on |
|---|---|---|
| DOC-001 | MkDocs documentation portal (Deliverable 3.1) | Most P0/P1 tickets |
| ~~ANA-001~~ | Port `RUNX_v2.py` + `vel_line_v8.m` to Python library — **DONE** `7f79174` | BRN-004 stable |
| ANA-002 | Port dislocation models from `analysis/06` to pogf-geodetic-suite | ANA-001 |
| POR-001 | Public data portal + API (Deliverable 1.4) | Bernese pipeline live, NAMRIA partnership |
| DOC-002 | Automated processing documentation (Deliverable 3.2) | DOC-001, ANA-001 |
