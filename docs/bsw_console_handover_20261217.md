# BSW 5.4 processing console: handover for an open-source release and a talk

*Written 2026-12-17 against `main` at `f8f742a`. Meant as the source for a
conference abstract (FOSS4G 2027 or IUGG 2027) and as the checklist for
releasing the console as open source. Every number below says where it came
from; anything not measured says so.*

The console is a browser front end, served from gps3 (PHIVOLCS' Bernese 5.4
processing server), for daily GNSS processing with the Bernese GNSS Software
5.4 (BSW). It shows what the processing is doing, checks a plan before it
runs, and, for named operators, queues runs, stops and redos for a worker
that drives the Bernese Processing Engine (BPE). It makes no scientific
decisions: every number on a page comes from the same Python code the
command-line tools use.

---

## 1. Stack and structure

Two components, both in this repository and both under the repository's MIT
licence (`LICENSE`, scope in `NOTICE`):

| Component | Path | What it is | Size on `f8f742a` |
|---|---|---|---|
| Processing service | `services/bernese-workflow/` | Python package: planning, the BPE lock, the run ledger, the circuit breaker, banking of results, the run queue and worker, the station-file checks, email notices | 31 source files, 12,477 lines; 30 test files, 11,943 lines |
| Console backend | `services/bsw-console/src/bsw_console/` | FastAPI app (`bsw-console`), served by uvicorn | 14 files, 4,206 lines; 9 test files, 2,957 lines |
| Console frontend | `services/bsw-console/frontend/` | React 18 + TypeScript, built with Vite; uPlot for time series, Leaflet with a bundled Natural Earth coastline (no tile server) for maps; vitest + Testing Library | 41 files including 12 test files, 5,644 lines |

Line counts are `git show | wc -l` over `.py`, `.ts` and `.tsx` files, test
fixtures excluded.

**Tests, latest:** local CI on gps3 passed `main` at `f8f742a` with 2,110
pytest tests passed and 6 skipped (whole repository, not just the console;
`scripts/local_ci.py status`, 2026-12-17 17:02). Frontend: 148 vitest tests
passed and `tsc` clean on the run-board PR (#415), the same day. GitHub
Actions has run nothing since 2026-04-23 (billing lock); local CI on gps3 is
the merge gate.

**Runtime on gps3:**

- `bsw-console-alpha.service` (systemd) runs the console on 127.0.0.1:8002.
- Caddy in front of it gives HTTPS and one login per person, and passes the
  signed-in user to the console in `X-Remote-User`. The console trusts that
  header only from the configured proxy address.
- `bernese-worker.service` runs the queued requests.
- Cron: `bernese-notify` every 5 minutes (email when a run starts, stalls,
  ends or fails; new reservations), `bernese-update-products` nightly (fetches
  CODE products, reports changed CONFIG and REF files).
- All of these run from one checkout, `~/repos/mf_run`, moved to `main` by
  `scripts/sudo/deploy_bsw_console_gps3.sh`.
- Hardware: Dell R740, one Intel Xeon Silver 4214R (12 cores, 24 threads).

**Pages** (detail per page in `services/bsw-console/README.md`, *What is
wired*): Campaigns, Inventory, Calendar, Runs (with the run board), Day,
Failure, Plan, Redo, Known errors, Station files, Time series, Velocity
field. Stubs answer HTTP 501 with a reason, and the page shows it.

Design documents: `docs/web_console_design_brief.md`,
`docs/project_documentation/run_worker_design.md`, `run_board_design.md`,
`outlier_review_design.md`, `velocity_map_design.md`. Operator guide:
`docs/bsw_console_work_instruction.md`.

## 2. How it runs BPE jobs

The console never runs a BPE itself. It writes a request; a separate worker
carries it out.

1. **Button press.** Start, Queue preflight, Stop or Redo posts to the
   console. `bsw_console/actions.py` checks, in order: actions are switched on
   (`BSW_CONSOLE_ACTIONS=on`, off by default); someone is signed in through
   the trusted proxy; they are in `BSW_CONSOLE_OPERATORS`; a worker is alive
   (it holds `worker.lock`). Start also needs a preflight of the same days in
   the last 7 days, the plan's checks are re-run on the server, and someone
   else's reservation of gps3 (run board) has to be confirmed past.
2. **Queue.** The console writes one JSON request into the worker's queue
   directory (`bernese_workflow/run_queue.py`) and returns its id.
3. **Worker.** `bernese-worker run` (`run_worker.py`) takes one request at a
   time and calls `run_year.run_year`, the same function the command-line
   tool `bernese-run-year` uses.
4. **Plan and checks.** `run_plan.py` decides which days to run (skipping
   days already solved, with an intact `FIN_*.NQ0` and a `.done` marker), and
   a header check compares each day's RINEX receiver and antenna with the
   station information file before any BPE starts.
5. **Lock.** A machine-wide BPE lock (`bpe_lock.py`, `flock`) is held for the
   whole request, so two runs never share the BPE.
6. **BPE.** Days are cut into blocks of at most 2 × MAXSESS (MAXSESS 6 by
   default). Each block is one call to
   `LinuxBPEBackend.run_sessions` (`backends.py`), which runs
   `perl $U/SCRIPT/sessions_pcs.pl`. That script calls BSW's own `startBPE.pm`,
   which runs up to MAXSESS sessions in parallel, each in its own campaign
   directory (BSW's reprocessing mode).
7. **Banking and ledger.** Each solved day's SINEX and normal-equation files
   are moved into `$S/<campaign>/<year>/SOL/`, and every run, attempt and
   outcome is appended to `ledger.jsonl` beside it, with who started the run,
   the command, the code commit, the PCF and the IGS products.
8. **Failures.** `bpe_scanner.py` reads the failed step's protocol and
   matches it against a known-errors list (`config/bernese/bpe_errors.yaml`,
   built from the processing team's troubleshooting notebook). The circuit
   breaker (`circuit_breaker.py`) stops the run when failures repeat, and a
   configuration error that would fail every day stops it at once.
9. **Display.** The console reads the ledger, the live BPE status files and
   the protocol files, and shows them on Runs, Day, Failure and Calendar.

The Perl layer is still BSW's: the service does not drive the BPE server
itself. What the service took over is everything around it.

The command line does the same thing without the console:
`bernese-run-year --plan | --run`, and `bernese-worker submit` to queue.

## 3. What works now

**Live on gps3**, from the production checkout at `759e1e5` (older than
`main`):

- All read-only pages: Campaigns, Inventory (in part, see below), Calendar,
  Runs, Day (attempts, results, protocol viewer, station drops, ambiguity
  resolution totals, run provenance), Failure, Plan (with Save plan), Redo
  preview, Known errors, Station files (coverage, ocean-loading request and
  reply check, a priori preview, equipment panel), Time series (pick any
  reference station, plot E/N/U, per-station velocity, outlier decisions
  recorded), Velocity field relative to a station.
- Login through Caddy, one account per person.
- The worker service and email notices.
- **The run buttons are deployed but switched off** on gps3. That is the
  maintainer's decision, not a missing feature. Production runs so far have
  been started from the command line or with `bernese-worker submit`.

**Merged to `main`, not yet deployed** (deploy pending, 2026-12-17):

- Run board (#412): who holds gps3, until when, and who is waiting, at the
  top of the Runs page.
- Expiry pause (#414): a queued request does not age out while gps3 is busy
  or halted.
- Reservations (#415): an operator can reserve gps3 for up to 14 days; Start,
  Redo and preflight warn and ask for confirmation while someone else's
  reservation is in force; each new reservation is emailed.

**Production use:** since 2026-11-04 every BSW 5.4 production run on gps3 goes
through this service (`CLAUDE.md`, *What actually runs today*). The first was
LUZON January 2026 (run `7ca9ccb9`). Section 6 lists the runs.

**Not connected yet**, and the pages say so: Inventory's field visits, raw
data received and RINEX QC columns; queued requests are not listed (cancel on
gps3 with `bernese-worker submit stop --target <id>`); Station files writes
nothing (merging a BLQ or replacing a priori coordinates waits on how a change
to a campaign file is reviewed).

## 4. What is planned for about February 2027

**No document in the repository commits to a February 2027 date.** The list
below is what is designed and next in line, in the order recorded so far. Treat
any date in an abstract as a target, not a plan of record.

1. **Deploy the run board** and decide who may reserve while the buttons stay
   off. A change to the deploy script that lets operators reserve with the
   buttons off is ready on branch `fix/deploy-console-reservers`, not yet
   merged.
2. **Switch the run buttons on** for the operators. This is the maintainer's
   decision and is deferred.
3. **RINEX conversion from the console** (`docs/project_documentation/rinex_conversion_design.md`):
   step 1, the `rinex-convert` command-line tool, is built and was checked
   against the team's own RINEX on 2026-12-08. Still to build: a second,
   non-BPE worker with its own queue (`analysis_jobs_design.md`, proposed
   2026-12-08), an accept step into the datapool, and a Convert page. Open
   decision: who returns accepted days to the file server.
4. **Routine processing** (`routine_processing_design.md`, proposal
   2026-11-07, nothing built): Phase A, a nightly job that brings in new data
   and *proposes* a run that a person still starts; Phase B, an acceptance
   step after each run, so time series and velocities use accepted days only.
   Unattended starts (Phase C) come last and need a recorded decision
   reopened (`docs/SETTLED.md` section 3).
5. **Velocity maps beyond stage 1** (`velocity_map_design.md`): displacement
   maps and stacked time series; stage 1 (velocity field) is built.

## 5. Original code versus Bernese-derived material

BSW 5.4 is licensed software from the Astronomical Institute of the University
of Bern (AIUB). The console needs a licensed BSW installation to run anything,
and none of BSW's programs, Perl modules or reference files are in the
repository.

**Original work of this project:**

- All of `services/bsw-console/` (backend, frontend, tests).
- All of `services/bernese-workflow/src/` and its tests' Python code. It
  reads and writes Bernese file formats (STA, CRD, BLQ, ABB, PCF, panels,
  protocols) with its own parsers; no BSW source was copied into it.
- The deploy and service scripts in `scripts/sudo/`.
- `config/bernese/bpe_errors.yaml` (from the processing team's own notes) and
  `config/bernese/equipment_names.yaml`.

**Derived from AIUB material, needing a licence check before release:**

| Path | What it is | Why it counts as derived |
|---|---|---|
| `config/bernese/gpsuser/SCRIPT/*.pl` (10 files) and `scripts/pagenet_pcs.pl` | Perl drivers that start the BPE | Ten of the eleven carry AIUB's `rnx2snx_pcs.pl` header ("Author: R. Dach … Created for version 5.4"). The eleventh, `sessions_pcs.pl`, the one the service runs, is derived from two of them (its own header says so). |
| `config/bernese/gpsuser/PCF/*.PCF` (10 files) | Process control files | Nine are headed `RNX2SNX.PCF`, BSW's example processing chain, adapted per campaign; `PAGENET_DLY.PCF` has no header but the same structure and BSW's `R2S_*` scripts |
| `config/bernese/gpsuser/OPT/**` (8 files) | Program input panels | BSW panel files, edited |
| `config/bernese/gpsuser52-luzon/OPT/**` (210 files) and `PCF/` (3 files) | The PHIVOLCS BSW 5.2 production panels and PCFs | BSW panels and PCFs edited by the processing team; see that directory's `PROVENANCE.md` |
| `docs/bern52/AIUB_AFTP.TXT` | AIUB's FTP server readme | A verbatim copy of an AIUB text |
| `services/bernese-workflow/tests/fixtures/bpe_errors/*` and `bpe_status/*` | 29 BPE log, protocol and status files from real runs | Output of BSW programs, kept as test inputs for the error scanner |

Two `PROVENANCE.md` files (`config/bernese/gpsuser/` and
`config/bernese/gpsuser52-luzon/`) record where the panels came from and what
was changed on capture.

**What the release would need:** a decision, ideally checked with AIUB's licence
terms, on whether edited panels, PCFs and the driver scripts may be
redistributed. The release does not depend on that answer. The console and
service can ship without them, with the drivers and PCFs supplied by the user's
own BSW installation (`sessions_pcs.pl` is the one script the service needs,
and it is 90 lines). Test fixtures made from BSW output can be replaced
by synthetic files; the console's own tests already use a synthetic BSW tree
(`services/bsw-console/tests/conftest.py`).

## 6. Measured processing times

**Source:** the run ledgers on gps3,
`~/GPSDATA/SAVEDISK/<campaign>/<year>/ledger.jsonl`, read on 2026-12-17. Wall
time is `run_end` minus `run_start`. All runs used MAXSESS 6 (recorded in the
command line for `bernese-run-year` runs; the worker's default,
`run_queue.MAXSESS_DEFAULT`, for worker runs). "Stations" is the per-day count
the ledger records for solved days. Note that a ledger attempt's `seconds`
field is the time of the whole block the day ran in, not of the day alone, so
per-day cost below is wall time divided by days.

**Whole runs that finished with every planned day solved:**

| Campaign / year | Run | Started (PHT) | Days solved / planned | Stations a day | Wall time | Per day |
|---|---|---|---|---|---|---|
| PHRPAR 2025 (parity run) | `4375dcb1` | 2026-10-27 15:31 | 30 / 30 | 33–38 | 75 min | 2.5 min |
| LUZON 2026 (January) | `7ca9ccb9` | 2026-11-04 08:33 | 31 / 31 | 23–26 | 53 min | 1.7 min |
| PHREF 2025 (second part) | `0def7ca1` | 2026-11-04 17:49 | 146 / 146 | 33–41 | 343 min | 2.3 min |
| PHPAR 2025 | `19b7edbb` | 2026-11-07 13:34 | 358 / 358 | 80–96 | 36.7 h | 6.2 min |
| PHSUP 2025 | `b2c7a582` | 2026-11-09 15:20 | 294 / 294 | 85–98 | 31.6 h | 6.4 min |
| PHSUP 2023 | `c7164a19` | 2026-11-17 16:02 | 346 / 346 | 74–91 | 32.0 h | 5.5 min |
| PHSUP 2024 | `1c07dd84` | 2026-11-19 00:11 | 273 / 273 | 78–92 | 26.1 h | 5.7 min |
| PHSUP 2026 | `a10f15e5` | 2026-12-05 03:57 | 92 / 92 | 9–12 | 89 min | 1.0 min |

The first PHREF 2025 run (`3341af5c`, 2026-11-04 09:56) solved 214 days in
470 minutes (2.2 min a day) before stopping on an antenna mismatch in a
RINEX header. `0def7ca1` resumed it.

**One day at a time** (single-day runs, so no parallel sessions):

| Campaign / year | Runs | Stations | Wall time per run (min / median / max) |
|---|---|---|---|
| PHSUP 2023 (2026-11-20) | 62 | 74–85 | 10.2 / 11.8 / 13.8 min |
| PHSUP 2024 (2026-11-24) | 21 | 77–92 | 11.8 / 13.0 / 14.2 min |

For a network of 75–90 stations, one day alone takes about 12 minutes and a
year run with six parallel sessions averages about 6 minutes a day. That is
roughly a 2× gain from parallel sessions on this machine, not 6×, which is
consistent with the sessions competing for 12 physical cores. This is an
inference from the two tables, not a controlled benchmark.

**Not measured here:** the console's own response times; the BSW 5.2 runs by
the processing team on the older servers (not recorded on the same basis, so
not compared); any run on hardware other than gps3.

**Also in `CLAUDE.md`, consistent with the ledgers:** the parity run (1 h 15 min
for 30 days) and LUZON January 2026 (53 min for 31 days). The PHREF 2025
reprocessing differs from the August 2026 solutions by a median of 0.02 mm
and at most 40.5 mm per day's largest station difference. The cause is the
replaced BSW binaries (`docs/phref_2025_reprocess_attribution_results.md`),
not the service: on three control days, the old `scripts/` driver and the
service gave identical SINEX and CRD files.

## 7. What to scrub before a public release

The repository is already public, so nothing below is secret from the world
today. The point is what should **not** be carried into a cleaner,
advertised release. **Recommendation: release the console and the service as a
new repository with fresh history**, copying in only the paths listed in
section 5 as original. That removes most of the items below at once.

**In the console and service paths themselves** (counts from `git grep` on
`f8f742a`):

- **Paths and hostnames.** `/home/gps3/...` appears in
  `scripts/sudo/deploy_bsw_console_gps3.sh` (8 times), the frontend test
  fixture `services/bsw-console/frontend/src/__fixtures__/api.json` (4), and
  every BPE fixture protocol (4–6 each). The hostname `gps3` appears in the
  README, the deploy and install scripts, the run-board page text
  (`RunBoard.tsx`) and its test, and the fixtures. Make the machine name a
  setting, and regenerate the fixture from a synthetic tree
  (`tests/make_frontend_fixture.py`).
- **Default campaigns.** `settings.py` defaults `BSW_CONSOLE_CAMPAIGNS` to
  PHIVOLCS campaign names (LUZON, PHREF, PHDEN). Make the default empty or
  EXAMPLE.
- **Real station codes and site data in test fixtures.** The BPE fixtures
  are real protocol output and name real stations, receivers and antennas.
  Replace them with synthetic files.
- **Email addresses:** none real; the tests use `example.org`.
- **Credentials:** none found in these paths (searched for password, secret,
  token and key assignments; the hits are variable names).

**Elsewhere in the repository, if it is released whole or with history:**

- **Private IP addresses** in 32 files (searched for 192.168.x.x, 10.x.x.x
  and the 100.64–127 range), including `CLAUDE.md` and three scripts in
  `scripts/sudo/`.
- **Station configuration and coordinates:**
  `config/bernese/gpsuser52-luzon/STA/` (the LUZON network's STA, CRD, VEL,
  BLQ and related files, 152 stations), `data/network_inventory/stations.csv`
  (138 sites with coordinates, host municipality and land owner) and
  `equipment.csv`, and the event catalog under
  `docs/bern52/phivolcs-scripts/event-catalog/`. Some of these sites are
  NAMRIA's (PAGENET), shared under an MOU/MOA (`NOTICE`).
- **Staff:** `data/network_inventory/staff.csv` lists 13 staff with full names
  and initials. The console's logins are staff initials, set at deploy time,
  and are not in the code.
- **Session logs and handovers** in `docs/gps3-sessions/` and at the repo
  root (`RESUME_NEXT.md`, `session_handover.md`, `T420_*.md`) describe the
  machines, accounts and network. The project record says `RESUME_NEXT.md`
  carried a gps3 login password, accepted as a risk for this repository in
  July 2026. It must not go into a release.
- **History:** a full-history secret scan has **not** been run for this
  handover. Run one (gitleaks or trufflehog) before publishing any history.

## 8. Facts for the abstract

These can be quoted as they stand, each with its source above:

- A browser console and job worker around BSW 5.4's BPE, in Python (FastAPI)
  and React/TypeScript, MIT-licensed, about 9,800 lines of console code (frontend tests included) over a
  12,500-line processing service (section 1).
- In production for PHIVOLCS' BSW 5.4 processing since 4 November 2026
  (section 3). Its run buttons are not yet switched on for operators.
- Eight full-year or full-span runs finished with every planned day solved,
  1,570 days solved in all, for networks of up to 98 stations a day (section 6
  table: 30 + 31 + 146 + 358 + 294 + 346 + 273 + 92 days).
- About 6 minutes a day for 75–98-station networks, on one 12-core server
  (section 6).
- Decision support, not autonomy: the console proposes and checks, and a
  person starts runs and judges the results (section 4, routine processing).

Check before quoting: that the release has happened, and which items in
section 4 are done by the time of the talk.
