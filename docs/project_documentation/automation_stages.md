# The three stages: what is automated, what is not, and what is worth automating

**Created 2026-08-13.** This is the tracking document for the workflow as the
analyst actually experiences it. Update it when a stage moves.

Every other status document in this repo is organised by *component* —
`roadmap.md` by dependency tier, `deliverables_tracker.md` by deliverable ID.
Those answer "what have we built?". This one answers a different question:
**how much of a human's working day have we actually removed?** The two do not
correlate as well as you would hope, and this document exists because we
repeatedly lost track of the second one while making progress on the first.

The stage boundaries come from PHIVOLCS' own `Work_Instruction_ao20251030.docx`
— they are the document's section structure, not a scheme invented here.

---

## The target is decision support, not autonomy

**Decided 2026-08-13, by the project lead with Cass.** This is the framing every
"should we automate this?" question in this document is answered against, so it
comes before the status table.

This system will never be fully autonomous, and that is a design choice rather
than a limitation to be engineered away. The goal is to **squeeze every
available bit of automation out of the orchestration** — the staging, the
fetching, the running, the bookkeeping, the parts where a human adds nothing but
latency and typos — while ending up as a **highly specialised decision support
system** for the parts where judgement is the actual work.

The worked example, in the project lead's own framing: the system should present
candidate outliers *already identified and highlighted* on the time series, so
the analyst confirms or rejects them — instead of hunting for them with a cursor.
The analyst still decides. What disappears is the manual labour of finding the
thing to decide about.

### What this rules in and out

| | |
|---|---|
| **In** | Detect, rank, highlight, pre-fill, explain, and record the decision |
| **In** | Refuse to publish something the data cannot support, *visibly* |
| **Out** | Silently removing, correcting, or excluding data |
| **Out** | Writing to the `offsets` catalog without a human |

### Why this is not just caution

Three concrete reasons, each already demonstrated in this project:

1. **The judgement is the scientific content.** The `offsets` catalog does not
   record *that* a jump happened, it records *what it was* — earthquake,
   eruption, equipment change, unknown. That attribution is years of
   accumulated institutional knowledge and cannot be recovered from the
   coordinates.
2. **Statistics cannot separate a real offset from an artefact.** A station-set
   change produces a step with no physical cause (see
   `provenance_record_design.md`). A detector run over a partially reprocessed
   series will find it, and it will look exactly like an earthquake.
3. **Silent automation is how the current defects survived.** The MATLAB
   computes an outlier mask and quietly discards it; six sites publish rates
   fitted to days of data with nothing objecting. Both failures are silent, and
   both would have been caught in a minute by anything that *showed its work*.

### The design test

For any proposed automation: **if it is wrong, does a human find out?**

If the answer is "only if they go looking", it belongs behind a recommendation
rather than in the pipeline. `make_velocity_field.py` is the reference
implementation of this posture — stations it cannot vouch for become commented
rows carrying their reason, so reinstating one is uncommenting a line and the
omission is visible in the artefact itself, not only in a log nobody opens.

## What to work on next

**Recommended 2026-11-06, against this document, `docs/bern52/workflow_automation_inventory.md`
and `docs/SETTLED.md` §6.** The remaining gap is less about more pipeline than about
this document's own test, "does production use it?": 5.4 has one operator, and
published velocities still come from the MATLAB. So: get stage 2 trusted and used
by someone else, then build what the domain owner asked for in stage 3, and do only
the cheap checks on stage 1 for now.

| # | Task | Why now | Who | Status, 2026-11-06 |
|---|---|---|---|---|
| 1 | **Put a second person through a real run on the console**, and have the team review the console's work instruction (`docs/bsw_console_work_instruction.md`, not the 5.2 one this document's stages come from) and answer its section 9 questions | Stage 2 has one operator, and that instruction is unreviewed | Maintainer and the team | Not started |
| 2 | **Explain the PHREF 2025 differences and measure whether any velocity moved** | Was stage 2's named next step | Maintainer | Done on three days: the binaries replaced on 2026-09-02, and one-year rates barely moved. Patches versus compiler isn't separated (`docs/phref_2025_reprocess_attribution_results.md`) |
| 3 | **Measure the I14/I20 join on our stations** | gps3 and 5.2 results can't be compared directly until this exists, and it decides what the agreement figures in `docs/SETTLED.md` §2 mean | Maintainer | Partly: the antenna offsets are known and correlate with the Up residuals, with no controlled test. How to handle the join is the team's decision (same document) |
| 4 | **Check why field-ops holds zero logsheets** while a handset shows three as `synced` (`docs/SETTLED.md` §6) | The digital logsheet is what unlocks stage 1, and this may mean it's silently losing data | Maintainer | In progress: the count needs a login |
| 5 | **Snapshot the continuous `offsets` catalog** | Only the campaign catalog is captured, and ALBU, a continuous site, had a live defect | Maintainer | **Done 2026-12-27**: `event-catalog/offsets_continuous`. The console doesn't read it yet |
| 6 | **Detect outliers on residuals from the fit** | The trend can hide real outliers today | Maintainer | Not started |
| 7 | **Build offset detection, and show its candidates in the console** for an analyst to confirm or reject | The domain owner's top unbuilt request, and it fits decision support. No detector exists yet, so most of this task is that new machinery (stage 3 below) | Maintainer | Not started |
| 8 | **Run the cheap stage 1 checks**: are the `.exe`s builds of the Python we hold, what are `splname.exe` and `compress.exe` (identified 2026-12-01), and does `runpkr00` work on a real Trimble `.T0x` | They close a succession risk and may change the stage 1 plan | Maintainer, with files from the team | `runpkr00` done 2026-11-30: a real NetR9 `.T02` converted on gps3 (`rinex_conversion_design.md`). `splname.exe`/`compress.exe` identified 2026-12-01. The `campv*.exe` check not started |
| 9 | **Fetch new products nightly, and report CONFIG and REF files that differ from AIUB's** (`bernese-update-products`) | Products were fetched only by hand, and gps3's tables had fallen up to two years behind without anyone being told | Maintainer | Built; on gps3's crontab at 02:20 (checked 2026-11-07) |

**Order:** 2 and 3 come before 7, because a detector run over reprocessed series
can't tell an artefact from an earthquake. 1 can run alongside them, and 4 to 6 fit
in anywhere.

**Decisions only the maintainer or the team can make:**

- **Outliers in the published fit:** still open (`docs/SETTLED.md` §6), and it decides
  how much task 6 would change published numbers once they come from `analysis.py`.
  Until then published velocities come from the MATLAB, which task 6 doesn't touch.
- **Post-seismic velocities:** decide whether to publish them before the next velocities
  are published, because a straight-line fit depends on the window chosen (stage 3 below).
- **`RUNX_v2.py` to `crd-to-plots`:** compare them in parallel for one cycle, and don't
  switch until the join in task 3 is understood.
- **The MATLAB to `analysis.py`:** no task above makes this switch, and the succession
  risk stays until someone does. It waits on the outlier decision: `analysis.py` reproduces
  the published velocities with `exclude_outliers=False`, and its default is `True`.

**Left for later:**

- **Generalising staging and PCF derivation:** this becomes urgent at the next new
  campaign, because `derive_luzon_pcf.py` still hardcodes LUZON.
- **The 1996 pilot** (`legacy_1996_pilot_plan.md`): not run. Its products aren't on gps3
  yet, and the IGSR3 reference files, station information and loading are still to do
  (the plan's table). No production work depends on it.
- **FODITS:** evaluate it alongside task 7, not before.
- **TimescaleDB and the public portal:** the domain owner asked for data and plots in
  one place, and the console already covers part of that. Rescope against that request
  first, rather than building the full schema.
- **The old roadmap's menu** (`docs/gnss_automation_roadmap.md`): OCR, ML outliers, QR
  inventory, USB hot-drop. Nothing there removes more work than the tasks above.

This is a recommendation, not a schedule. Update the status column when a task moves,
in the same PR that moves it.

## Status at a glance

| Stage | Work instruction | What it does | Status |
|---|---|---|---|
| **1** | §4 | RAW → RINEX | ⏳ **Untouched** — Windows `.exe` + interactive Python in production. `rinex-convert` (continuous stations, CLI only) built 2026-11-30: `rinex_conversion_design.md` |
| **2** | §5 | RINEX → coordinates | ✅ **Largely automated** (2026-08) |
| **3** | §6 | coordinates → velocities | 🔄 **Inverted** — the hard part and the plumbing are ported, and production uses neither |

**Live defect, found 2026-08-13.** ALBU's continuous plot, generated
2025-11-11, reports `V=-539 mm/yr` East and `V=-1846 mm/yr` Up against a true
rate near -35 mm/yr. The 2025.7474 Bogo earthquake sits 7 days before the end
of the record, so the published velocity is the slope of one week of scatter.
This is the same defect as the six Luzon campaign sites in
[`velocity_outlier_policy_delta.md`](velocity_outlier_policy_delta.md) — **but
ALBU is a continuous site, so the defect is not confined to the campaign
dataset and is reaching current plots.** Fixed by PR #86.

**Stage 2 being the finished one is not a coincidence and not a plan.** It is
where the LUZON reprocessing forced us: a 31-day run had to work, so it was
made to work. The other two thirds were never chosen against — they were never
reached. Recognising that is the point of this document, because "we automated
the pipeline" is a claim that stage 2 alone does not support.

---

## Stage 1 — RAW → RINEX (§4)

**Status: untouched in production.** Production RINEX still comes from the Windows
scripts. Since 2026-11-30 the monorepo has a command-line converter for continuous
stations, `rinex-convert`, not yet run against the team's RINEX or wired into the
console; its design is in `rinex_conversion_design.md`. Campaign data still waits on
the digital logsheet.

### What it is today

Receiver-native binary (Trimble `.dat`/`.T0x`, Leica) → RINEX observation
files, with field metadata attached. Runs on Windows, driven by a mix of
`.bat` wrappers and interactive Python.

Snapshotted at `docs/bern52/phivolcs-scripts/rinex-conversion/`, plus
`rinex-checker/`, `s01r-hatanaka/`, `modify-igs-rinex3/` — **142 text
artifacts** in total, rescued off `\\192.168.48.99` on 2026-08-12. They were in
no version control before that.

### External dependencies, by frequency of reference

| Tool | References | Linux status |
|---|---|---|
| `teqc` | 2684 | Installed on gps3. **RINEX 2 only** — refuses RINEX 3 on line 1 |
| `runpkr00` | 777 | Trimble raw unpacker. **Linux binaries exist** — [UNAVCO KB 744](https://kb.unavco.org/article/trimble-runpkr00-latest-versions-744.html). On gps3 in `~/bin` since 2026-09-03; **converted a real NetR9 `.T02` on 2026-11-30**. Earlier: not yet shown to work on a real Trimble `.T0x` |
| `gfzrnx` | 11 | Installed. Reads RINEX 3. Writes `rinex-convert --rinex3` output (2026-12-01), used only where a run needs RINEX 3; the licence question was set aside for that use by the maintainer |
| `crx2rnx` / `rnx2crx` | 6 | Hatanaka compression. Trivially available on Linux |
| `campv5.exe`, `campv6.exe`, `campv5_mounted.exe`, `campv5_combine.exe` | — | Almost certainly PyInstaller builds of `campaign_v5.py`, `campaign_v6.py`, `campaign_v5_mounted.py`, `campaign_v5_combine.py` — the naming matches 4-for-4 and we hold the Python. **Verify before relying on it.** |
| `splname.exe`, `compress.exe` | — | Identified 2026-12-01. Both are Windows programs from Hatanaka's RINEX compression package for Windows (`RNXCMP_4.0.7_Windows_bcc\bin`, named in the team's `hatanaka2obs.bat`). `splname.exe` is a Win32 console program (Borland C++, 2010; archived copy in `luzon-bern52`) that prints `set base=`/`set last=` lines so `RNX2CRZ1.BAT`/`CRZ2RNX1.BAT` can split a file name. `compress.exe` is the Windows build of Unix `compress` (`.Z` files); no copy is archived. **Linux counterparts:** `splname` has none and needs none: the Unix RNXCMP front ends are shell scripts. Writing `.Z` needs `compress` from the `ncompress` package, not installed on gps3; reading `.Z` works with gzip (`/usr/bin/uncompress`, `gzip -d`). `rinex-convert` uses neither: it runs RNX2CRX and gzips |

### The real blocker is not the scripts

There are **52 files containing interactive `input()` prompts**. But porting
prompts to CLI flags is a weekend, and it would not buy much, because of what
the prompts are asking for:

```
    Site name:
    Antenna Type:  1 = TRM41249.00, 2 = TRM57971.00, 3 = TRM115000.00
    Average height:
```

**That is a human reading a paper field logsheet.** The bottleneck in stage 1
is not script execution, it is *getting field metadata into a machine-readable
form at all*. Automating the scripts around a human who is still typing antenna
heights off paper removes almost none of the working day, and adds a
transcription step that can now fail silently.

This is why `tech_spec_digital_logsheet.md` and the `field-ops` PWA matter more
to stage 1 than any script port. **The digital logsheet is the stage 1 unlock;
the script port is downstream of it.**

### Should we automate it?

**Not yet, and not as script porting.** In priority order:

1. **Verify the frozen `.exe`s are builds of the Python we hold.** This is a
   half-day and it either closes a succession risk or reveals one. Do it soon —
   it is cheap and the answer changes the plan.
2. **Identify `splname.exe` and `compress.exe`.** **Done 2026-12-01:** Hatanaka's
   Windows batch helpers, not PHIVOLCS code (table above).
3. **Test the `runpkr00` Linux build on gps3,** where it has been since 2026-09-03.
   **Done 2026-11-30:** a NetR9 `.T02` from the archive converted, then teqc wrote
   its RINEX (`rinex_conversion_design.md`).
   Located 2026-08-13 at
   [UNAVCO KB 744](https://kb.unavco.org/article/trimble-runpkr00-latest-versions-744.html).
   This was the dependency most likely to pin stage 1 to Windows, and it
   apparently does not. Expect the same trial-and-error across builds that
   teqc needed — verify against a real Trimble `.T0x`, not by `--version`.
4. **Then** the digital logsheet, **then** the script port.

---

## Stage 2 — RINEX → coordinates (§5)

**Status: largely automated.** This is the stage the LUZON reprocessing forced.

### What works, with evidence

| Capability | Evidence |
|---|---|
| Campaign staging (RINEX 2 + 3) | `scripts/stage_luzon_campaign.sh` |
| IGS/CODE product fetch | `scripts/fetch_igs_products.sh` (AIUB FTP firewalled; SWITCH S3 mirror) |
| Ocean loading | `scripts/merge_blq.py` |
| PCF derivation from 5.4 stock | `scripts/derive_luzon_pcf.py` — refuses dangling WAITs |
| Month-long unattended run, before the service | `scripts/run_luzon_month.sh` — **30/30 days, 2h47m** (no longer the production path) |
| Service vs `scripts/` on the same inputs | 2026-10-27 (#307): `bernese-run-year`, PHREF 2025 DOY 091–120, **30/30 days, 1h15m**; a `scripts/` control run of DOY 094, 096 and 098 on the same configuration gave **identical SNX and CRD, 3 of 3** |
| Production BPE run through the service | 2026-11-04: `bernese-run-year`, LUZON January 2026, run `7ca9ccb9`, **31/31 days, 53 min**, 23–25 stations a day |
| A year reprocessed through the service | 2026-11-04 to 05: PHREF 2025, runs `3341af5c` and `0def7ca1`, **all 360 planned days solved** |
| Parallel multi-session | `REPR_MODE`, one campaign per session: **5/5 sessions, 16m51s**. Same solutions as one session at a time on **3 PHREF days**, coordinates included (the 2026-10-27 control above). The 5-session comparison itself is invalid and can't be re-checked (`docs/SETTLED.md` §5) |
| Precision QC | `scripts/coord_repeatability.py` — median N 2.8 / E 3.0 / U 10.9 mm |
| Multi-station coherence | `scripts/network_coherence_scan.py` — found DOY 126 (14 stations) that single-station thresholds missed |
| Run comparison | `scripts/compare_solutions.sh` |
| Real BPE invocation from the service | `services/bernese-workflow/src/bernese_workflow/backends.py` → `perl $U/SCRIPT/sessions_pcs.pl` → `startBPE.pm` |

### What is not done

- **The reprocessed PHREF 2025 coordinates differ from the ones they superseded**
  (median 0.02 mm, maximum 40.5 mm a day) **because of the Bernese binaries replaced on
  2026-09-02**, shown on three days on 2026-11-06, and one-year velocities barely moved
  (`docs/phref_2025_reprocess_attribution_results.md`). Production's BPE step moved to
  `services/bernese-workflow` on 2026-11-04 (table above). Until then the first item here was "Production
  still runs through `scripts/`": the service sat listed at "~10% complete"
  for months while carrying its tests, which made it the most misreported
  fact in the project's history. Around the BPE, staging, product fetch, BLQ
  merge and the QC and comparison scripts are still `scripts/`.
- **No solution reaches TimescaleDB.** Steps 2–3 of the designed flow are
  aspirational; the ingestion pipeline is not in the loop.
- **RINEX QC is teqc-based and therefore RINEX 2 only**, with a gfzrnx fallback
  added 2026-08-13 (PR #80). Every IGS fiducial is RINEX 3.

### Should we go further?

**The step this section used to name is done.** It was: run one production
month through `services/bernese-workflow` instead of `scripts/`, compared
against the `scripts/` output. The parity run and its `scripts/` control
(table above) were that comparison, and LUZON January 2026 then ran in
production through the service. The differences between the reprocessed PHREF 2025
year and the solutions it superseded have since been attributed, on the three days tested, to the binaries replaced on 2026-09-02,
and one-year velocities measured (`docs/phref_2025_reprocess_attribution_results.md`).

---

## Stage 3 — coordinates → velocities (§6)

**Status: inverted, and this is the interesting one.** The part everyone
assumed was hardest is ported and verified; the trivial plumbing around it is
ported too, and production still runs the originals of both.

### The workflow as it stands

```
FNyyddd0.CRD  (filtered final coordinates)
   -> 00_CRD_PIVS.bat        network filter
   -> 01_GETXYZ.py           extract XYZ
   -> 02_TRANSFORM.py        frame transform
   -> 03_GETENU.py           XYZ -> ENU, relative to a reference station
   -> 04_PLOTFILES.py        per-site series files
                             (driven by RUN.py / RUNX_v*.py)
   -> PLOTS/  +  the hand-maintained `offsets` catalog
   -> vel_line_v8_newvelduetooffset_v4.m       MATLAB
   -> per-site JPGs, an `outliers` file, and Velocity_rover(regress)_10
```

### Done

**The MATLAB can now be replaced, but it hasn't been: published velocities still
come from it.** `pogf_geodetic_suite.timeseries.analysis` reproduces
`vel_line_v8_newvelduetooffset_v4.m` — 161 of 165 velocity components agree to
better than 5e-6 mm/yr with `exclude_outliers=False`, verified against
PHIVOLCS' own published output. `crd_pipeline.py` covers CRD → ENU (matching
`RUNX_v2.py` only since 2026-11-05; see `docs/SETTLED.md` section 5).

That gives a way out of a licensed proprietary dependency sitting in the **final
step of the scientific output**, which was a genuine succession risk. The risk
stays until production switches.

It also surfaced things nobody was looking for — see
[`velocity_outlier_policy_delta.md`](velocity_outlier_policy_delta.md):
six sites publishing velocities fitted to *days* of data, and a catalog edit
that silently corrupted two more. **Porting a calculation is how you find out
what it was actually doing.**

### Not done

- **The 01–04 plumbing is ported but not in production.** `crd-to-plots`
  (#146) reads CRDs, filters the network and writes per-site PLOT files;
  production still runs `RUNX_v2.py`. Until it switches, this is the reason a
  human is still in the loop.
- **The reference-station choice is an interactive prompt**, downstream of BSW
  entirely — not a BSW panel setting. This is what makes S01R→PIMO a
  one-parameter change to a script rather than a reprocessing decision.
- **Outlier flagging is still browser-based point selection** by an analyst.
  The automatic IQR detection exists but the MATLAB never fed it to the fit,
  which is *why* the manual step exists. Since 2026-11-05 the BSW console
  records these decisions from its Time series plot, with the person's name
  (`outlier_review_design.md`); they change only a fit marked as not published,
  because whether confirmed outliers leave the published fit is still open
  (`docs/SETTLED.md` §6).
- **`offsets` is hand-maintained**, unsorted, and has already caused real
  damage. See the delta document.
- **20 versions of `vel_line*.m` are snapshotted.** Only `v8_..._v4` is in
  production. That sprawl is the argument for version control, made by the
  filesystem.

### What PHIVOLCS asked for (2026-08-13)

Cass — who runs the manual processing side and set the de-facto standards this
pipeline is encoding — was asked what she wanted automated. **This list is the
requirements document for stage 3.** It is not what the roadmap assumed, and
in particular it does not include the 01–04 file plumbing.

| # | Request | Status | Where |
|---|---|---|---|
| 1 | Outlier detection and removal | 🔄 **Half done** | `_detect_outliers_iqr` + `exclude_outliers=True` |
| 2 | **Offset detection** | ⏳ **Not started** — and harder than it looks | — |
| 3 | Unified storage/platform for processed data and plots | ⏳ Not started | designed as TimescaleDB; nothing writes to it |
| 4 | Velocity vector mapping / GMT-format input files | ✅ **Done** (PR #87) | `timeseries/gmt.py`, `scripts/make_velocity_field.py` |

She separately described the concrete task behind items 1–2: delegating the
**eyeballing of the gap/step amount** used to reconnect a series across an
earthquake — algorithmically *and* in the plots, with automatic highlighting of
the event and a before/after view per site.

#### 1. Outliers — half done, and the remaining half is the harder half

Detection exists; **removal** is what changed on 2026-08-13, when
`exclude_outliers=True` became the default. Until then the mask was computed,
written to the `outliers` file, and never applied — which is why the work
instruction has an analyst delete points by hand. Item 1 being on this list
independently confirms that decision.

**Reopened 2026-11-04.** The decision owner now calls this an open team
decision; `docs/SETTLED.md` section 6 has the evidence and what each module
defaults to meanwhile. The text above is kept as the record of 2026-08-13.

What remains: detection currently runs IQR on raw ENU values per segment. On a
site with a strong trend the trend itself inflates the spread, so a genuine
outlier can hide inside it. **Detecting on residuals from the fit, iteratively,
is strictly better** and is a small change.

#### 2. Offset detection — the one item that needs new machinery

Note the word: *detection*, not estimation. Estimating a **known** offset is
solved — `estimate_velocity_joint` (PR #86) fits the amplitude with a formal
uncertainty. Finding an **unknown** one is a different problem, and it is where
the honest answer diverges from the obvious approach.

**IQR cannot do this, and it is worth being precise about why.** Cass adopted
IQR over the years as a partial attempt at exactly this, and it earns its place
— it is a sound outlier detector and it is why the flagged-epoch list exists at
all. But **a step is not an outlier.** An outlier sits far from its neighbours;
a step relocates every subsequent point, so the post-event population is
perfectly self-consistent and IQR has no reason to flag any of it. IQR bounds
the scatter; it cannot see a shift in the mean. The partial success it does
have comes from flagging the one or two transitional epochs, not the step.

Detection needs a statistic that compares *populations*: a moving-window mean
test, CUSUM, or model selection over candidate offset dates (which is what
FODITS does inside BSW). This is the strongest argument yet for the FODITS
evaluation — it is not a nice-to-have alternative to our port, it does a thing
we have no implementation of.

Two constraints on whatever gets built:

- **The catalog is judgement, not just a list of dates.** `offsets` records
  whether a jump was an earthquake, an eruption, an equipment change or
  unknown. A detector proposes candidates; it must not write the catalog.
- **Detected offsets and reprocessing artefacts are indistinguishable by
  statistics alone.** A station-set change produces a step with no physical
  cause (see `provenance_record_design.md`). A detector run over a partially
  reprocessed series will find it and it will look real.

#### 3. Unified storage/platform — the largest item, already designed

This is steps 2–3 of the designed flow in `CLAUDE.md` — TimescaleDB + PostGIS —
which have been aspirational since the beginning. Nothing currently writes a
solution into the database. **Worth noting that the domain owner asked for it
unprompted**; it had been carried as architecture rather than as a user need.
Scope it against what she actually wants — processed data *and plots* in one
place, retrievable — rather than against the full designed schema.

#### 4. Velocity vectors / GMT — done (PR #87)

`timeseries/gmt.py` writes `psvelo -Se` for the horizontal field and a separate
file for vertical rates; `scripts/make_velocity_field.py` drives it end to end.
Verified against the real Luzon set using positions from a rescued legacy CRD.

Three decisions worth knowing, each about making a *map* wrong rather than a
number wrong:

- **The reference station is a required argument.** These velocities are
  relative to one site, not ITRF, and nothing in the GMT format records that.
  Once a field is a PNG in a presentation the frame is unrecoverable, so a map
  captioned "PH GNSS velocities" without it is misleading rather than merely
  incomplete.
- **Vertical is a separate file**, because it is noisier by roughly three times
  and sharing a map invites reading both at the same confidence.
- **The correlation column is an honest 0.0.** East and North are solved as
  separate least-squares problems, so their formal errors are uncorrelated
  under this model. A real value needs the daily covariance propagated from
  SINEX, which this pipeline does not yet read.

Running it immediately found something the analysis had missed: **LUZD's
-115 mm/yr passes a 200 mm/yr plausibility filter but comes from 36 days of
data.** Two guards that did not talk to each other, and a station already
flagged "not a velocity" was still being drawn.

#### The question this list answers implicitly

The original framing was *"after a major earthquake, do we continue the
pre-event slope, establish a new epoch 0 at the event, or both explicitly?"*
Estimating the step properly turns that from a policy choice into a
measurement, and **ALBU shows the answer is not one-size-fits-all**: across the
2017 Ormoc M6.5 its East rate goes from about -39 to -30 mm/yr and Up from
about +9 to +2 mm/yr. The site did not step and resume — the rate changed.

So the model needs both a step and a rate change, fitted and *tested*, not
assumed in either direction: one rate across the whole record with a step per
event, `d(t) = a + b·(t−t₀) + Σ cᵢ·H(t−tᵢ)`, plus a slope-change term where the
data support one. "Epoch 0" never has to be declared. That is
`estimate_velocity_joint` with `rate_changes=True`, PR #86.

**But a changed slope after a large earthquake is usually post-seismic
deformation** — afterslip and viscoelastic relaxation — which decays over
months to years and is not a new secular rate. A straight line through
post-event data is the linear approximation to a decaying transient, so its
value depends on where the fitting window starts. Two analysts using different
windows will disagree and both will be right about their window. The rate-change
term is therefore the right tool for *detecting* that the rate changed and the
wrong one for *publishing* a post-seismic velocity. If those velocities are
going to be published, the transient needs modelling properly — a decision
worth making before the 2025 run, not after.

### Should we go further?

**Yes — this was the best remaining value per unit of effort in the project, and
most of the list below has since been done.** Status re-checked against the
code on 2026-10-14:

| item | status |
|---|---|
| Port the 01–04 plumbing | ✅ **Done** — `crd-to-plots` (#146, `timeseries/cli.py` + `plots.py`). Production still runs `RUNX_v2.py`; the port has not replaced it |
| Suppress velocities whose final segment is under ~1 year | ✅ **Done** — `MIN_SPAN_YEARS = 1.0` in `timeseries/gmt.py`; `make_velocity_field.py` withholds such sites as commented rows with the reason |
| Sort and validate the `offsets` catalog on read | ✅ **Done** — `timeseries/offsets_catalog.py` (#111) |
| Snapshot the *continuous* offsets catalog | ✅ **Done 2026-12-27** — `event-catalog/offsets_continuous`, 55 stations, ALBU included. Copied by hand: `scripts/snapshot_phivolcs_scripts.py` still reads only the campaign folder. The console doesn't read the new list yet |
| Visualisation half of Cass's request | 🔄 **Partial** — `velocity-reviewer` draws catalogued offsets as event lines, and `analysis.py` returns the rate in force over each interval (the numbers a before/after view needs). Annotated step amplitudes and a before/after plot per site are not built |
| Outlier detection on residuals from the fit | ⏳ **Open** — `_detect_outliers_iqr` still runs on raw ENU per segment |
| Offset *detection* (unknown steps) | ⏳ **Open** — needs a population statistic (CUSUM, moving-window mean, or FODITS), not IQR |

Cass's own list is worked in the order 4 → 1 → 2 → 3: item 4 is done, item 1
is half done (the residual-based detection above), items 2 and 3 are open.

**Whether to evaluate FODITS is a genuine open question, not a foregone one.**
It would handle seasonal terms, discontinuity detection and outliers natively,
inside BSW, removing a hand-maintained catalog. Against that: our port is
verified against production output and FODITS' results would not be, so
adopting it means re-establishing trust from zero on numbers that feed public
hazard products. Recommendation: evaluate it *alongside* the ported pipeline on
the same data, and treat disagreement as information about both.

> **This section was duplicated until 2026-10-14.** The file carried two
> `## Stage 3` sections: a newer one (Cass's four-item list, the GMT output)
> whose "Should we go further?" had been pasted from Stage 2 by mistake, and an
> older one with the real next steps. They are merged here; nothing that was
> only in the older copy was dropped except text the newer copy already said.

---

## How to keep this honest

Three rules, each earned by getting it wrong:

1. **Status is "does production use it?", not module count or test count.**
   `bernese-workflow` had 198 passing tests while listed at ~10%.
2. **A stage is not done until an unattended run of it has happened.** Stage 2
   earned its status with 30/30 days, not with a passing suite.
3. **Update this document when a stage moves, in the same PR that moves it.**
   The failure mode here is not disagreement, it is silence — the docs that
   went stale did so because nobody was wrong, just busy.
