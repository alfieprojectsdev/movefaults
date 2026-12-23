# Project Roadmap: Phased Implementation Based on Dependency Hierarchies

**Last updated:** 2026-10-14 (status of every deliverable re-checked against the code)
**Original date:** 2026-01-26

> For per-deliverable status and projected dates, see [`deliverables_tracker.md`](deliverables_tracker.md).
>
> For detailed *designs* of features not yet scheduled — OCR of legacy log sheets,
> ML outlier detection, QR equipment inventory, the alerting matrix — see the
> [GNSS Automation Design Backlog](../gnss_automation_roadmap.md). It was written
> the same day as this document from the same material; **this file is the version
> that is maintained**, and the backlog is a menu of ideas rather than a schedule.

---

**The current recommended next tasks are in `automation_stages.md`, under "What to work on next" (2026-11-06).**

## 0. Where the human's day actually goes

This roadmap is organised by dependency tier — what must be built before what.
For the complementary view, organised by the analyst's workflow and tracking
how much manual work has actually been removed, see
[`automation_stages.md`](automation_stages.md). The two do not correlate as
well as you would hope, which is why both exist.

## 1. Introduction

This document outlines the roadmap for the Philippine Open Geodesy Framework (POGF) monorepo,
structured around a phased implementation based on technical dependencies. Foundational components
are built before dependent systems to minimise rework.

---

## 2. Domain Terminology: The Nuance of "Campaign"

A key term requiring clarification is "campaign," which has distinct meanings within the project:

- **Campaign GPS (Observation Method):** Periodic, temporary GNSS deployments for measuring
  slow interseismic motion (hours to days in the field).
- **Continuous GPS (cGPS) (Observation Method):** Permanently installed GNSS receivers.
  - *Proprietary raw data:* High-rate observations for Bernese post-processing.
  - *VADASE real-time data:* NMEA streams for rapid displacement detection (`vadase-rt-monitor`).
- **Bernese Processing Campaign (Software Context):** A Bernese GNSS Software execution run
  on a defined set of observation data over a time window. Distinct from field "campaign GPS."

**Goal:** Automate the workflow for *both* observation methods, organising them into efficient
Bernese processing campaigns.

---

## 3. Overall Project Goal

Establish the POGF by consolidating disparate codebases and manual workflows into a single,
unified, maintainable monorepo — a cohesive system for ingesting, processing, analysing, and
distributing geodetic data from PHIVOLCS' GNSS network.

---

## 4. Current Repository Structure

```
movefaults_clean/
├── packages/
│   ├── pogf-geodetic-suite/     # Shared: coordinate transforms, RINEX QC, IGS downloader
│   └── CORS-dashboard/          # Legacy React/GraphQL dashboard (forensic reference only)
├── services/
│   ├── vadase-rt-monitor/       # Real-time NMEA earthquake detection (~80%; ReceiverMode state machine, TimescaleDB wired)
│   ├── ingestion-pipeline/      # Celery-based RINEX ingestion (~30%; not in the production loop)
│   ├── bernese-workflow/        # Bernese BPE orchestrator (~60%; invokes BSW for real; production BPE runs since 2026-11-04)
│   └── field-ops/               # Digital field logsheet PWA (deployed)
├── tools/
│   ├── drive-archaeologist/     # CLI + TUI: excavate legacy GNSS data (~60%; GNSS classification untested on a real GNSS drive)
│   └── velocity-reviewer/       # Web UI: interactive GNSS time series outlier review (complete, bd743bb)
├── scripts/                     # Around the BPE in production: staging, PCF derivation, fetch, BLQ merge, QC
├── src/db/                      # Shared SQLAlchemy models (src/ingestion/ was consolidated away)
├── migrations/                  # Root Alembic tree, 001–013
├── analysis/                    # Numbered research scripts 01–10 (largely ported; see 2.4) + epb_discriminator
└── docs/
    ├── SETTLED.md               # What is established; read first
    ├── project_documentation/   # Roadmap, tracker, tech specs, ADRs
    └── bernese_orchestration_explainer.md
```

---

## 5. Phased Implementation Roadmap

### Legend
- ✅ **COMPLETE** — implemented, tested, committed
- 🔄 **IN PROGRESS** — partially implemented
- ⏳ **PENDING** — not yet started; blocked on earlier deliverable
- 🔬 **RESEARCH** — design/investigation work done; implementation not started

---

### Tier 1: Foundational Infrastructure

> Foundational components all other systems depend on.

**Deliverable 1.1: Centralized Geodetic Database** ✅ **COMPLETE**
- PostgreSQL + TimescaleDB + PostGIS via docker-compose
- Alembic migrations 001–006 at completion; the root tree is now at 013 (offset events, SHA-256 rename, VADASE tables and policies, QC fields); 4 CORS stations seeded
- **Nothing writes Bernese solutions into it yet** (`docs/SETTLED.md` §6)
- Schema: `stations`, `timeseries_data`, `velocity_products`, `ingestion_logs`
- Committed: `bafa06b` (branch `feat/phase0-database-foundation`)
- *Spec: `docs/project_documentation/pogf_infrastructure/tech_spec_database.md`*

**Deliverable 3.1: Centralized Documentation Portal** ⏳ **PENDING**
- MkDocs + GitHub Actions + GitHub Pages
- *Spec: `docs/project_documentation/documentation_portal/tech_spec_docs_portal.md`*

---

### Tier 2: Data Acquisition & Ingestion

> Build on Tier 1. Components can be developed in parallel once 1.1 is complete.

**Deliverable 2.3: Digital Field Operations System** ✅ **COMPLETE — DEPLOYED**
- FastAPI backend + React/Vite PWA; offline-first with IndexedDB queue + Service Worker sync
- Since August: deployed and used on a real handset; Today screen; site proposals from the
  field with office review (#155, #226, #227); check-before-sending (2026-09-29); `/health`
  refuses a deploy whose schema is behind (#249, #256). 131 backend + 273 frontend tests.
- Pending: amendments and review status (`field_ops_amend_review_design.md`, proposed);
  logsheet PDF with paper-layout parity; equipment QR scanner in the PWA
- Own `field_ops` schema namespace; station picker syncs from central `stations` table
- Location: `services/field-ops/`
- *Spec: `docs/project_documentation/gnss_automation_modules/tech_spec_digital_logsheet.md`*

**Deliverable 2.5: RINEX Quality Control Module** ✅ **DONE IN PRACTICE** (2026-10-14)
- **Current state:** teqc first, gfzrnx fallback on exactly two triggers (teqc refuses RINEX 3,
  or teqc is not installed), wired since PR #80; every result records which tool produced it.
  Completeness preflight `rinex-completeness` (#144). Open: the gfzrnx commercial licence for
  operational use. Evidence: `gfzrnx_vs_teqc_rinex3_evidence.md`.
- *The bullets below are the 2026-06 decision record, kept as written.*
- `teqc` as primary QC backend. **gfzrnx migration decision (2026-06):** teqc stays primary for
  GPS-only RINEX-2 work; the migration trigger is the **first RINEX 3/4 file teqc can't process**,
  NOT a multi-GNSS desire. teqc is unmaintained (UNAVCO 2019); the mixed-version PAGENET data
  (IGS=RINEX3) makes the version migration when-not-if. gfzrnx needs a **commercial campus license**
  for the planned automated pipeline (scientific-free covers current manual work). The licence
  inquiry draft is not in the repository.
- Wrapper exists in `packages/pogf-geodetic-suite/`; Trimble conversion step documented
- Trimble NetR9 filename pattern identified; `drive-archaeologist` profiles need updating
- *Spec: `docs/project_documentation/gnss_automation_modules/tech_spec_rinex_qc.md`*

**Deliverable 2.2: Automated IGS Product Downloader** 🔄 **IN PROGRESS**
- Partial implementation in `packages/pogf-geodetic-suite/`
- Needs: correct IGS20 naming, CDDIS/IGN/BKG fallback chain
- *Spec: `docs/project_documentation/gnss_automation_modules/tech_spec_igs_downloader.md`*

**Deliverable 1.2: Unified Data Ingestion Pipeline** 🔄 **IN PROGRESS (~30%)**
- Celery chain `standardize_format → validate_rinex → load_to_postgres`, 36 tests; **not in
  the production loop**
- Phase 1B-i: consolidation of `src/ingestion/` → `services/ingestion-pipeline/` complete (PR #32)
- Done since: RINEX QC through `pogf_geodetic_suite.qc.rinex_qc` (teqc, gfzrnx fallback);
  scanner → pipeline handoff (`drive-arch scan --ingest`)
- Pending: Trimble→RINEX conversion step; running it on real data
- *Spec: `docs/project_documentation/pogf_infrastructure/tech_spec_ingestion_pipeline.md`*

**Deliverable 2.1: drive-archaeologist Integration** 🔄 **IN PROGRESS (~60%)**
- Phase 1 scanner works; archive support partial
- **Testing gap (found 2026-07-01):** scanner *mechanics* (walk/dedup/checkpoint) were run once on a
  REAL mounted drive — but a **DOST media/movies drive** (`/run/media/finch/DOSTB20150918`, per
  `artifacts.db`), NOT a GNSS drive. The **GNSS classification path** (RINEX/Trimble/Hatanaka
  profiles — the tool's actual purpose) has only synthetic/mock coverage (`mock_drive/`, `test_data/`,
  `tmp_path` fixtures). → **DA-001: validate classification against a real legacy GNSS drive** before
  trusting excavation output. Real GNSS drives likely available (DOST/PHIVOLCS archive).
- Since July: `survey` triage, recycle-bin `recover` (DA-006), a Textual TUI with detached
  scans (DA-005), hardened scanning (DA-002); ingestion handoff via `scan --ingest` (ING-001)
- Pending: DA-001 (above); Trimble raw file classification (`.T01`, `.T02`, `.T04`, `.DAT`, `.TGD`)
- Location: `tools/drive-archaeologist/`
- *Ref: `docs/project_documentation/gnss_automation_modules/ref_drive_archaeologist.md`*

---

### Tier 3: Core Data Processing

> Primary scientific processing engine. Depends on robust data ingestion from Tier 2.

**Deliverable 1.3: Automated Bernese Processing Workflow** 🔄 **RUNS PRODUCTION SINCE 2026-11-04**

> **Status (2026-11-05): production runs through the service.** The BPE step of
> production is now `bernese-run-year` (`services/bernese-workflow`); the
> `scripts/` year and month drivers are no longer the production path, and are
> kept for comparison. What is still `scripts/`: the file-server transfer,
> product fetch, BLQ merge, campaign staging, PCF derivation, and the QC and
> comparison scripts after the run. Underneath, the service still runs a Perl
> driver, `sessions_pcs.pl`, through `startBPE.pm`.
>
> | when | what ran through the service |
> |---|---|
> | 2026-10-27 | **Parity** (#307): PHREF 2025 DOY 091–120, 30/30 days ok in 1h15m, into a separate result tree (PHRPAR). Not identical to the August production run, because of the binaries replaced on 2026-09-02 (tested on three days of the year, none in this range). **Control:** the `scripts/` driver on DOY 094, 096 and 098 with the same configuration gave SNX and CRD files identical to the service's, 3 of 3, which is the evidence that the service reproduces `scripts/` |
> | 2026-11-04 | **First production run:** LUZON January 2026, run `7ca9ccb9`, 31/31 days ok in 53 min, 23–25 stations a day |
> | 2026-11-04 to 05 | **PHREF 2025 reprocessed:** runs `3341af5c` and `0def7ca1`, all 360 planned days solved |
>
> **Compared 2026-11-05:** the reprocessed PHREF 2025 coordinates differ from
> the superseded ones on every day (median 0.02 mm, maximum 40.5 mm). The cause, tested on
> three days, is the binaries replaced on 2026-09-02, and one-year velocities barely moved
> (`docs/phref_2025_reprocess_attribution_results.md`). Still true: nothing writes solutions to TimescaleDB,
> and the ingestion pipeline is not in the loop.
>
> The two status blocks below are kept as they were written: they record why
> the move was needed and how far apart the two paths had drifted.


> **Status correction (2026-08-29).** The previous framing — "R740-hardening is
> the frontier" — is retired. It implied the service was one hardening push from
> production. Measured against what has actually run since:
>
> | path | days of 2025 solutions produced |
> |---|---|
> | `scripts/` + Perl drivers | **683** at the time (LUZON 358 complete; PHREF 325/359, run in progress 2026-08-29). Final: **LUZON 358 + PHREF 360 = 718** |
> | `services/bernese-workflow` | **0** (still 0 on 2026-10-14) |
>
> The gap has *widened*, not closed. `scripts/` gained a year driver, block
> resume, staging, data-derived exclusions, and status/email reporting. The
> service gained tests. Neither is wrong; the roadmap simply stopped describing
> which one runs production.
>
> **The worked example, 2026-08-29.** The PHREF year launched and returned zero
> solutions in nine hours. All 24 attempted days died on one panel value:
> `ADDNEQ2 MAXPAR = 1000`. This document has listed "ADDNEQ2 MAXPAR" as one of
> exactly **three** parameters needing an override **since March 2026** (see the
> INP-diff milestone below). The design knew. The production path had nowhere to
> put the knowledge, so it was rediscovered at a cost of nine hours.
>
> That is the case for the migration, and it is not about automation. It is
> about **where knowledge lives**. Design: `bpe_orchestration_design.md`.
>
> **Endgame constraint (stated 2026-08-29):** AI assistance here is bounded to
> BSW configuration experiments on the R740. The target system has **no AI in
> the loop** — mechanical automation, a human-editable knowledge base, and an
> unknown error that halts rather than guesses.

> **Status correction (2026-07-01):** this deliverable is NOT "starting" — the core orchestrator is
> built and the real PHIVOLCS PAGENET pipeline was run headless end-to-end on live data during the
> NAMRIA training week. What remains is hardening it for unattended R740 production.

**BUILT (BRN-002..006, commits `bead683`→`c002a88`, 2026-04/05):**
- `BPEBackend` protocol + `LinuxBPEBackend` (Perl `startBPE.pm` subprocess invocation)
- `campaign_builder` (8-step campaign file generation), `pcf_context`, PHIVOL_REL PCF template
- `rinex_header_validator` (BRN-006: pre-BPE receiver/antenna cross-check)
- Orchestrator velocity-pipeline hook + `plot_v2.py` `--reference-station` (BRN-005)

**PROVEN (NAMRIA training week, 2026-06):**
- Full Modules 1-14 ran headless + unattended on live 71-station PAGENET data via a parameterized
  stock driver (`pagenet_pcs.pl`) + idempotent runner (`scripts/run_pagenet_week.sh`).
- Module 13/14 HELMCHK passed: RMS 8.64 mm, 6 fiducials accepted, 0 rejected (sub-10mm datum gate).
- The orchestrator's **execution contract is validated on real data.**

**Progress since 2026-08-29 (re-checked 2026-10-14).** The service gained the two
mechanical pieces of a multi-day run that only `scripts/` had: `month_driver.run_days`, a
day-level resume driver with `.done` markers and a two-consecutive-failures stop (#268), and
a timeout that kills the BPE's whole process group (#271). PHREF 2025 finished 360/360 and
agrees with PHIVOLCS production at 1.26 / 2.28 / 6.99 mm N/E/U median over 53 weeks
(`phref_vs_production_comparison_results.md`). **None of the five decision-layer items below
is built yet**, and no production day had run through the service (it has
since 2026-11-04: see the status at the top of this deliverable).

**THE FRONTIER — the decision layer (see `bpe_orchestration_design.md`):**
Build order, each independently useful and testable without Bernese:
1. **Error-signature scanner** + golden corpus of captured `.PRT` files.
   Bernese emits `' *** SR '` as one fixed literal from 262 source files —
   this is a *regular* language, so a scanner, not an AST.
2. **Circuit breaker**: K consecutive attempts sharing one signature halts the
   run. A per-session failure is data; N identical failures are configuration.
   Converts today's nine-hour null run into twenty minutes.
3. **Ledger** — append-only run state, replacing disk-scanning (which cannot
   tell "broken" from "slow").
4. **Plan phase** — exclusions derived from data, resource envelope computed,
   **worst-case** preflight session selected.
5. **PCF/panel static analysis** — the PCF *is* a graph (`PHREF_DLY`: 64 steps,
   70 edges). Dangling `WAIT=`/`NEXTJOB=`, unreachable steps, resource
   mis-sizing, all catchable before launch. This is where parsing earns its
   keep; the logs are not.

**Measured 2026-08-29:** at `MAXSESS=6` on 24 cores the R740 is **53% idle**.
RH-006 was "gated on measurement, not hardware" — this is the measurement, and
there is roughly a factor of two in parallelism alone.

**Prior gap list (2026-08-12), still valid where not superseded:**
See `docs/project_documentation/bernese_orchestrator_r740_readiness.md` for the full P0/P1/P2 plan.
Every failure worked around BY HAND in training is a thing the orchestrator must do AUTOMATICALLY:
- P0: per-session station validator (PLG2 hard-abort), parameterize backends, GEN/SESSIONS.SES,
  MAXPAR sizing, panel `\`→`/` sanitizer.
- P1: CODSPP-QC + tropo auto-recovery, final-solution clustering tuning (the 502 GPSCLU_P
  single-core bottleneck — the R740 multi-core payoff is a CONFIG task, not free hardware).
- ~~Only **BRN-001 (R740 install)** remains open on the infrastructure side.~~
  **Superseded 2026-08-20: BRN-001 is DONE (2026-07-29)** — Bernese 5.4 verified on
  the R740 over SSH, 0.0000 mm vs reference; LUZON since reprocessed 30/30 days
  unattended (2026-08-06, 5m33s/day). Nothing on the infrastructure side blocks
  Bernese work. RH-006 clustering tuning is now gated on measurement, not hardware.

---

**Prior research milestones (2026-02-26/27), retained for reference:**
- Bernese 5.4 **installed and verified** on T420 — EXAMPLE campaign BPE ran 47 steps, solutions
  match reference at ≤0.09 mm
- Non-interactive BPE API confirmed: `startBPE.pm` Perl module (`$BPE/startBPE.pm`)
- Full BPE phase map documented (47 steps, quality gates, output files)
- PHIVOLCS-specific INP settings extracted from work instruction via RAG (GPSEST ×3,
  HELMR1, MAUPRP, ADDNEQ2, CODSPP)
- Post-BPE velocity pipeline fully mapped (`filter-fncrd.bat` → `plot_v2.py` →
  `vel_line_v8.m` → outlier review → final velocity)
- Bernese orchestration explainer written for data processing staff
- **velocity-reviewer tool** built and complete: web-based replacement for the Windows-only
  `outlier_input-site.py` GUI; PLOT file stripping on export via `write_cleaned_plots()`
  (location: `tools/velocity-reviewer/`, commit `bd743bb`)

Research milestones completed (2026-03-03):
- **INP file diff complete** (PHIVOLCS 5.2 vs EXAMPLE 5.4): ADDNEQ2, MAUPRP, RNXGRA,
  RXOBV3, CODSPP — only 3 parameters need Jinja2 overrides (RNXGRA MINOBS/MAXBAD,
  ADDNEQ2 MAXPAR); all path variables injected by PCF at runtime
- **Primary source code verification**: PLOT file format confirmed from `RUNX_v2.py:137`;
  offsets format confirmed from production `analysis/offsets` file; `vel_line_v8.m`
  confirmed does NOT read `OUTLIERS.txt` (has internal `rmoutliers(ThresholdFactor=3)`);
  `00_CRD_*.bat` three-variant exclusion logic mapped; teqc commands confirmed from §4.2.3
- **`offset_events` DB table** complete (Migration 007) — materialises to offsets flat file
  before MATLAB run; decimal year computed at materialisation time
- **8 campaign file generation order** confirmed: STA → CRD+ABB → ATL → PLD → VEL → CLU → BLQ;
  BLQ from Chalmers web service (FES2004 model, no tabs, 24-char fixed-column)

Pending (superseded by the R740-hardening frontier above — this list is the OLD 2026-03 view):
- ~~Jinja2 INP templates → `LinuxBPEBackend` skeleton~~ — DONE (BRN-002/003)
- ~~`plot_v2.py` parameterisation~~ — DONE (BRN-005, `--reference-station`)
- ~~R740 Bernese installation (BRN-001)~~ — **DONE 2026-07-29**; as predicted, easier
  than the T420 (AVX-512 present, no ISA `objcopy` patch)

Architecture decisions:
- `BPEBackend` protocol: `LinuxBPEBackend` (R740) + `WindowsBPEBackend` (future)
- Two pipeline variants: Campaign GPS (single-pass BPE) vs. Continuous GPS (two-pass BPE)
- Pre-download IGS products via our downloader (skip/bypass BPE step 000 FTP_DWLD)
- Human-in-the-loop gate at outlier review; all other steps automated

- *Spec: `docs/project_documentation/pogf_infrastructure/tech_spec_bernese_workflow.md`*

---

### Tier 4: Analysis, Presentation & Automation

> Consume, analyse, and present processed data.

**Deliverable 2.4: Geodetic Post-Processing & Modeling Suite** 🔄 **IN PROGRESS**
- Port legacy MATLAB/Python scripts from `analysis/` into `packages/pogf-geodetic-suite/`
- Covers: time series analysis, dislocation modeling, bootstrapping, visualization
- **`velocity-reviewer` tool complete** (`tools/velocity-reviewer/`, commit `bd743bb`):
  browser-based ENU time series review, IQR auto-outlier detection, PLOT file stripping
  on export with backup/restore for idempotency — replaces Windows-only GUI
- **Done since (re-checked 2026-10-14):** `vel_line_v8.m` ported and verified against PHIVOLCS'
  published output (161/165 components to <5e-6 mm/yr; `timeseries/analysis.py`); joint
  step + rate estimation (#86); GMT velocity-field output (#87); `RUNX_v2.py` chain as
  `crd-to-plots` (#146); offsets catalog sorted and validated on read (#111); DC3D, disloc and
  disloc3d without MATLAB, so no MEX code remains (#153); the 2-D grid-search inversion
  (`modeling/inversion.py`)
- Interim since 2026-12-23: grid search with a bootstrap and a limited regional trend
  (`modeling/interseismic.py`), run from the console's Model page, pending the team's review in January 2027
- Remaining: a creep term and a second strand in the interim fit; which inversion method to adopt for good
  (`inversion_method_decision.md`); production still runs
  `RUNX_v2.py` and MATLAB
- *Spec: `docs/project_documentation/gnss_automation_modules/tech_spec_timeseries_suite.md`*

**Deliverable 1.4: Public Data Portal and API** ⏳ **PENDING**
- React/FastAPI web application; open access to processed historical geodetic data
- Cross-links to `vadase-rt-monitor` for real-time views
- *Spec: `docs/project_documentation/pogf_infrastructure/tech_spec_portal_api.md`*

**Deliverable 3.2: Automated Processing Documentation** ⏳ **PENDING**
- Auto-generate CLI help, config references from source; integrate into MkDocs build
- *Spec: `docs/project_documentation/documentation_portal/tech_spec_autodocs.md`*

---

## 6. VADASE Real-Time Monitor

`services/vadase-rt-monitor/` (~80% complete) is developed on a parallel track independent
of the Bernese pipeline. Key remaining work:

- ~~Fix one-way latch bug in `domain/processor.py:130`~~ — resolved in `a74c109` (2026-04-25);
  `ReceiverMode` enum state machine replaces the one-way bool
- ~~Trimble sentence parser dead code~~ — removed (VAD-003); GR50 is Leica, `$PTNL` sentences
  were never called
- ~~`TCPAdapter`: complete NTRIP handshake~~ — done (VAD-002): `ICY 200` / header drain,
  SOURCETABLE refusal, jittered exponential backoff, `FatalConfigError` for bad credentials
- ~~TimescaleDB compression + retention policies~~ — done (VAD-001, migration 012). Neon
  refuses 012's compression, so the hosted database is stamped at 011 (`services/field-ops/DEPLOY.md`)
- Threshold evidence from real captures: `vadase_detection_validation.md`,
  `vadase_threshold_evidence.md` (2026-09/10)
- Open: the service `Dockerfile` cannot build as written (it copies a `pyproject.toml` the
  service does not have and runs a console script that does not exist)
- PR #1 remediation (paused, lower priority than Phase 1B)

---

## 7. Key Principles

- **Iterative development:** Modules within a tier can be developed in parallel once their dependencies are met.
- **Test-driven:** Critical for porting legacy scientific code — correctness must be verified.
- **Open source first:** Avoid vendor lock-in; foster future collaboration.
- **Human-in-the-loop:** Orchestration automates mechanics; scientific judgment stays with staff.
- **Documentation-as-code:** Every architectural decision recorded in ADRs; every session logged.
