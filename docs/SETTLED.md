# Settled — do not re-derive

**Read this before investigating anything in this repository.**

Every entry below was established once, with evidence, and cost real time to
establish. Re-deriving them is the single most repeated waste in this project's
history: `CLAUDE.md` carries a *"Corrections to earlier versions of this
section"* block, the gps3 session log carries three separate *"the mistake,
this session's instances"* catalogues (§22.12, §23.8, §24.7), and both exist
because the same facts kept getting re-established from scratch.

## How to use this

- **If a question is answered here, it is answered.** Do not re-measure, do not
  re-argue, do not open with "we should check whether…".
- **Every entry carries how and when it was established.** That is deliberate —
  it lets you judge staleness instead of trusting the list blindly.
- **If you find evidence that contradicts an entry, that is a finding, not a
  violation.** Say so explicitly, show the evidence, and update the entry in the
  same change. What is forbidden is *silently* re-opening a settled question, or
  quietly working around an entry you believe is wrong.
- **"Settled" is not "good".** Several entries record decisions that are
  deliberate and imperfect. They are closed because they were *chosen*, not
  because they are ideal.

---

## 1. Ghosts — these do not exist; do not go looking

Verified absent 2026-08-25 by direct check, not by memory; re-verified 2026-10-14 (`git grep -w` over `*.py`: 0 hits for each symbol; none of the three directories exists).

| thing | status |
|---|---|
| `src/ingestion/` | **gone.** Repo-root `src/` is now `src/db/` alone — two files |
| `services/vadase-rt-monitor/src/stream/` | **gone.** Consolidation complete |
| `services/vadase-rt-monitor/src/sources/` | **gone.** `src/ports/` + `src/adapters/inputs/` is the one input path |
| `IngestionProcessor` | **0 occurrences.** `IngestionCore` is *the* processor |
| `DataSource` protocol | **0 occurrences** |
| `manual_integration_active` | **0 occurrences.** The one-way latch bug was fixed in `934f8b3`, then removed wholesale by `a74c109`. **Do not re-report it** |
| `vadase-ingestor` console script | **never existed, deliberately.** The hatch wheel maps only `src/` dirs, so the target could not import. Run it from the service dir |
| `tools/velocity-reviewer` | **exists** — despite periodic doubt. Web replacement for the Windows-only outlier GUI |

There is no "dual-processor architecture" in vadase. That section was deleted
from `CLAUDE.md` because both duplicates were removed.

---

## 2. Settled facts — do not re-measure

| fact | established |
|---|---|
| Bernese 5.4 installed and verified on the **T420** (≤0.09 mm vs reference) and the **R740** (0.0000 mm, no `objcopy` patch needed) | 2026-02 / 2026-07-29. **BRN-001 is DONE** |
| `services/bernese-workflow` **invokes BSW for real** — `backends.py` → `startBPE.pm` over Perl | verified in code |
| **The service path gives the same solutions as `scripts/` on the same inputs** (shown on 3 days). `bernese-run-year` ran PHREF 2025 DOY 091–120 (30/30 days, MAXSESS 6, 1h15m, ledger and campaign cleanup as designed); a control run of DOY 094/096/098 through `phref_year.pl` from a PCF differing only in `V_RESULT` is identical to it, coordinates included (`compare_solutions.sh` after #306, and the STAX/STAY/STAZ lines byte-compared). The control ran each day alone (NUM_SESS 1, MAXSESS 1), so the identity also shows **parallel sessions (6 at a time, each in its own REPR campaign) give the same solutions as one session at a time**, for those days: the claim the §21 LZP test could not support (§5). Both differ from **production** PHREF 2025 (run 29 Aug) by up to 16 mm for single stations; not the service, since the two paths agree with each other. This row first put the difference down to the 29–30 Sep input fixes, but those concern four stations PHREF never estimates (the BLQ row below), and the cause is the 2 September binaries (the row below on them) | gps3, 2026-10-27; results in `SAVEDISK/PHRPAR` and `SAVEDISK/PHRCTL` |
| `timeseries/analysis.py` reproduces `vel_line_v8_newvelduetooffset_v4.m` — 161/165 components to <5e-6 mm/yr | verified against PHIVOLCS' own published MATLAB output |
| The 2025 LUZON year is **358/365**, over three runs plus a DOY 036 recovery; the final run was **249 days in 476 min = 1.91 min/day** | session log §24.1, corrected in PR #138 after review |
| **DOY 036** failed on wrongly-fixed integer ambiguities. Float RMS 1.68 mm vs fixed 37.98 mm; recovered as a float solution at 1.79 mm | §24.3, closed by controlled experiment |
| `\\192.168.48.99` (Windows file server) is the **system of record** — not this repo, not gps3 | — |
| PAGENET is **NAMRIA's** national network. Bernese `PAGENET` campaign data is NAMRIA's | — |
| **PLWN (Brooke's Point, Palawan)** is the slowest site because it sits on the Eurasian Plate, not the Philippine Mobile Belt | 2024 report |
| Palawan has **PKLY/PNDO/PPPC only, all continuous CORS** — not a seeding gap | — |
| The repository is **PUBLIC**. `LICENSE` is MIT, holder **PHIVOLCS/DOST** | verified 2026-08-25 |
| `offsets`: **within-station chronological order is clean** (70 stations, 89 events). The BR14/LUZD corruption is fixed | verified 2026-08-25 |
| `offsets_continuous` (beside it): the continuous stations' list, 55 stations, 79 records, byte-identical to the team's file of 2026-11-04 (sha256 `63e63edd…`). In order; one exact duplicate, SPAB 2020.0356, kept as received. **The console doesn't read it yet.** `MASM` is in both lists with different dates, so combine them, never pick one | 2026-12-27 |
| **GEONET partitions by station AGE first, not geography** — ~950 pre-2001 stations (基本網) and everything later (追加網), *each* then split into 5 regional clusters; the backbone is drawn **from** the basic network's clusters | [NAK09], `geo006_network_architecture.md` §1 |
| **GEONET V4 combines clusters top-down, each layer fixed before the next** — backbone → basic regional → additional regional. V3's pairwise merging gave **non-unique troposphere** at backbone stations | [NAK09] §2 |
| **GEONET constrains the whole national network through ONE station (Tsukuba-1).** Under V3 its piecewise-linear coordinate model missed the vertical annual variation, producing an apparent annual signal at **every** GEONET station | [KOT09], §4b |
| **~107 stations** have 2025 RINEX 2 in our local datapool. Not 76 (one day's count), not 439 (file-server catalogue) | measured 2026-08-25 |
| **Production runs through `services/bernese-workflow` since 2026-11-04.** The BPE step is `bernese-run-year`; staging, product fetch, BLQ merge and the QC and comparison scripts are still `scripts/`. Underneath, the service still runs a Perl driver (`sessions_pcs.pl`) through `startBPE.pm` | 2026-11-04: first production run, LUZON January 2026, run `7ca9ccb9`, 31/31 days ok in 53 min, 23–25 stations a day. 2026-11-04 to 05: PHREF 2025 reprocessed, runs `3341af5c` and `0def7ca1`, all 360 planned days solved. Preceded by the parity run (row above, #307). **Until 2026-11-04 this row read "No production month has run through `services/bernese-workflow`"** (confirmed 2026-08-25 from run history, still true 2026-10-14), which is why older documents say production runs through `scripts/` |

| **`MAXPAR` in `$U/OPT/R2S_FIN/ADDNEQ2.INP` was 1000, then 3000, and is 6000 since 2026-09-29** — raised to match the team's BSW 5.2 `R2S_FIN` panel on gps2 (read 2026-09-29) ahead of the ~91-station densification trial; backup `ADDNEQ2.INP.pre-maxpar6000-20260929`. The preliminary step's `$U/OPT/R2S_GEN/ADDNEQ2.INP` went 1000 → 4000 the same day, also matching gps2 (backup `.pre-maxpar4000-20260929`). For a 33–38 station day the requirement is bounded to `(1000, 3000)` and **is not known more precisely** — the "~30 parameters per station" in the first version of `bernese_maxpar_limit.md` was an inference from the overflow report and is **withdrawn** | 24/24 days failed at 1000; 309+ days clean at 3000. Measurement method in `bernese_maxpar_limit.md` |
| **`neqckdim` reports the first request that OVERFLOWS, not the requirement.** Its number is the ceiling plus one and says nothing about how much headroom is needed | the figure was exactly 1001 on all 24 failed days while station counts varied 35–38 |
| **Cass runs ONE network of ~52–65 stations, not six subnetworks.** Her hierarchy is temporal — daily `F1_` → weekly `WK_` → monthly `MO_` — not GEONET's spatial one | established from her `FN*.CRD` output on the file server, 2026-08-28 |
| **BLQ is column-sensitive.** A block indented one column left reports as NOT FOUND, not as malformed. `PHIVOLCS.BLQ` has three such: CALU, PTTN, URDT | `*** SR GTOCNL`, PHNAT attempt 4 |
| **A Bernese campaign needs seven reference file types in `$D/REF54`** — `.CRD .VEL .ABB .STA .BLQ .ATL .CLU` — and `.ATL` needs a trailing blank line as block terminator | PHNAT attempts 1 and 3 |
| **An ATL block must be headed with the station name exactly as the `.CRD` writes it.** A `.ATL` block headed `PTAG` is NOT FOUND for `PTAG 22006M005`, and the error prints the key it searched for. Where the `.CRD` name is itself bare (the `PGN.*` set: `PBOG`, `PTAG` ...) bare ATL headers are correct. For **BLQ** two things are observed: bare-code blocks are accepted, and a block headed `LORE_LORE` is accepted for the `.CRD` name `LORE LORE` (underscore where the name has a blank; `MONT_MONT` likewise). Which key BLQ matches on is now read from `GTOCNL.f` (2026-12-09): the header's 4-character code, then the name line three lines below it, whose columns 4-7 must be the code or whose columns 3-12 must complete the 14-character name (the name-line row below). Whether a full-name block written with the blank is rejected, and whether those two stations' coefficients were actually applied, are untested. So a code-only presence check (`grep "\bPTAG\b"`) passes an ATL file Bernese will reject; check ATL headers against the `.CRD` names | 2026-09-30, PHDEN DOY 200 run 1: `*** SR GTATML ... STATION NAME : PTAG 22006M005` at job 322 `GPSEDT_P`; the block came from the 2026-08-28 merge. Renaming the line fixed it (run 2 OK). Fixed in `PHDEN.ATL` and `PHNAT.ATL`. Every `$D/REF54/*.ATL` and `$P/*/STA/*.ATL` then checked: the only other bare headers are `PGN.ATL`'s 14, which match `PGN.CRD`. `LORE_LORE` / `MONT_MONT` (2026-11-04): `PHNAT.BLQ` lines 917 and 1115, above `$$ END TABLE`; both stations are in the SITE/ID of PHREF 2025 `FIN_20251520.SNX` and `FIN_20251700.SNX` (run 3341af5c, `V_BLQINF = PHNAT`), days that finished, where a missing BLQ entry stops the run with `*** SR GTOCNL` (the column-sensitivity row); DOY 266 of run 0def7ca1 has no GTOCNL or NOT FOUND in `OUT/` or `BPE/` after the float solution |
| **ATL coverage is now checked before the BPE.** A station with RINEX on a day to run and no ATL block under its full STA name (absent, or headed `PTAG` for `PTAG 22006M005`) is a plan problem, so `bernese-run-year --run` refuses; stations without data in the run only warn. `bernese_workflow.station_files.check_atl_presence` | 2026-11-04, `test_atl_coverage_on_a_shared_national_reference_set` (`services/bernese-workflow/tests/test_run_year.py`) |
| **ABB and the BLQ name line are now checked before the BPE.** A station with RINEX on a day to run and no line under its full STA name in `${V_CRDINF}.ABB` is a plan problem: RXOBV3 stops with `RXOBABBR: Station not found in abbreviation table` (R2S_GEN sets `ABBUPD` to `ERROR`). The name checked is the one RXOBV3 gives each day's RINEX file, by `RXOSTA.f90`'s rule (R2S_GEN's `RXOBV3.INP` has `STANAM FILE_NAME` and `TSTANAM ERROR`): the station is the file name's first four characters, and the first TYPE 001 row in file order whose pattern matches it and whose window overlaps the day's data span (00:00 to 23:59:30) gives the name. So a station renamed before or during a run needs a line for its new name. A day no row covers (or every day, in a TYPE 001 section with no rows) is its own problem (`sta_no_rename`), reported with or without an ABB: RXOSTA stops with `RINEX station name not listed in station info file (type 001)`. The plan reads each RXOBV3 step's panel on its own (`run_plan.rxobv3_naming`): `sta_no_rename` blocks only with `TSTANAM ERROR`; under `SKIP` the file is dropped; under `WARNING` or `NO_CHECK` it keeps its 4-character code, which then needs an ABB line, as it does for a step with no `STAINFO`. TYPE 001 is read as D_STACRX reads it: to the first blank line, the old-name pattern in columns 70-85. Where no step's name can be told (another STANAM or STA, a TYPE 001 flag filter, a panel line that cannot be read, no TYPE 001 section, an unreadable date RXOSTA could reach), one listed STA name of the code passes (2026-12-13, #409). A STA with no TYPE 001 section is a plan problem where a modelled step reads it: D_STACRX ends the program with `missed TYPE 001`. A step that is not modelled, or whose panel cannot be read, still makes a gap block unless its TSTANAM says otherwise. Known limits, accepted as no gps3 PCF has them: each day is taken as a whole file (00:00 to 23:59:30), while RXOSTA compares the file's own first and last epochs, so on a rename day a file that starts late or ends early may take another row; with several RXOBV3 steps, whether a missing name line blocks is decided for the PCF as a whole (any step with `ABBUPD ERROR`), not for the step that needs the name; and a RINEX code that TYPE 001 renames to another station's code is refused as not in the STA, which Bernese would accept. So is a station whose only BLQ block has a name line (third line under the header, `$$ DAEJ,`) naming another station: GTOCNL skips that block and stops with NOT FOUND. `station_files.check_abb_presence`, `blq_name_line` | 2026-12-09, PHSUP 2026 DOY 230 (DAE2 added as DAEJ's successor: no ABB line, then a BLQ block copied from DAEJ); `services/bernese-workflow/tests/test_station_files.py` |
| **BLQ blocks after `$$ END TABLE` ARE read: GTOCNL reads the BLQ to its end and takes the first block that matches.** Earlier versions of this row said such blocks were invisible. That was inferred from the file's layout, never tested, and it is wrong: `GTOCNL.f` has no END TABLE test (its read loop runs to the end of the file), and PHSUP 2026 DOY 230 rerun with AGUS's block moved below the marker gave coordinates identical to production, 0.000 mm on every component. So where a block sits relative to the marker does not matter; which block comes first does. A second block for the same code is never read, so an updated block added below an old one has no effect: `bernese-check-stations` and `--plan` warn when a later block's coefficients differ from the one read (`blq_shadowed`), and URDT's two identical blocks in the PHxxx BLQs are not reported. The CUSV, GUUG, NTUS and PTAG blocks the 2026-08-28 merge appended after the marker in `PHNAT.BLQ` were therefore read, and moving them above it on 2026-09-30 changed nothing Bernese read. **PHREF and PHNAT share these reference files** (`PHREF_DLY` sets `V_BLQINF`/`V_ATLINF` to `PHNAT`), so an edit made for PHNAT or the densification trial changes PHREF's inputs too: a coefficient fix for a station PHREF processes would make a PHREF re-run differ from the 360 days on record with nothing in PHREF's own files showing why | corrected 2026-12-13: `$C/SOURCE/LIB/FOR/GTOCNL.f` (the loop from label 20 reads to `END=40`); the DOY 230 test of 2026-12-10 on gps3, a diagnostic PCF reading a copy of `PHSUP.BLQ` with AGUS's block below the marker. The earlier row: found 2026-09-30 while staging PHDEN; moved above the marker in `PHNAT.BLQ` (backup `.pre-endtable-fix-20260930`) and `PHDEN.BLQ`. PHREF **does** read `PHNAT.BLQ` (`PHREF_DLY.PCF`: `V_BLQINF = PHNAT`); none of its 360 `FIN_*.SNX` contains any of the four. **Confirmed 2026-11-05 on gps3**: the four are in 0 of 360 days, in both the 29 Aug and the 2026-11-04 reprocessed PHREF solutions (`SOLUTION/ESTIMATE` and `SITE/ID` of `FIN_*.SNX.gz`). Every `$D/REF54/*.BLQ` and `$P/*/STA/*.BLQ` checked again 2026-12-13: none has a block after the marker, and URDT is the only code with two blocks |
| **"NOT FOUND" does not mean the station is absent from the file.** Three ways a reference entry goes missing are now known — BLQ block indented one column left, BLQ name line naming another station (2026-12-09, the ABB and BLQ name-line row), ATL header not matching the `.CRD` name — and all three report NOT FOUND, never "malformed". Read the file the way Bernese does before concluding the entry is missing. A BLQ block after `$$ END TABLE` was listed here as a fourth until 2026-12-13; it is read (the END TABLE row) | the column-sensitivity row (PHNAT attempt 4) and the ATL row (2026-09-30); the name line: PHSUP 2026 DOY 230 (2026-12-09) |
| **A `***` error line does not mean the step failed.** CCRNXO prints `*** FN O_RNXBASE:rdHdrLine` for each empty RINEX file it skips and then ends normally. Whether a step failed comes from its failure marker: the `.PRT`'s `ERR <program>` line, or the `.LOG`'s `Call to <program> failed:`. The cause is the last `***` before that `ERR` line. Counting `***` lines would stop healthy runs | 2026-10-15, all 13,411 `.PRT` files under `$P` scanned: 100 `rdHdrLine` errors, 0 of them in a failed step. `LUZON/BPE/RP251230_022_004.PRT` has five and no ERR line. `bernese_workflow.bpe_scanner` |
| **Nothing daily catches a bad a priori coordinate for a non-fiducial station.** The daily datum check verifies only fiducials, and weekly stacking does not reject a bad day. Observed once: MILA's a priori in `PHNAT.CRD` (from production's `WK_2405.CRD`) was 97 m off; it recovered on 6 of 7 days and failed on the one day its link was weak (DOY 199: AROY lost 332 observations, MILA joined via a 58 km baseline, 11 % of ambiguities resolved, MILA and MSBT floated ~10 m). That it fails *only* on weak days is one station and one week, not a rule. Check a priori offsets against a recent solution when a station set is new: every other station was within 0.44 m (median 0.036 m) | PHDEN week 2375, 2026-09-30/10-01. Fixed in `PHDEN.CRD` only (backup `.pre-mila-20261001`); DOY 199 rerun resolved 94 %. `PHNAT.CRD` unchanged, since PHREF shares it, and that is safe: MILA is in none of PHREF's 360 `FIN_*.SNX` and `$D/PHREF` has no MILA observations (checked 2026-10-04). `docs/phden_wk2375_densification_results.md` |
| **Launch a long BPE run with `setsid nohup`, never as a Claude Code background Bash job.** Claude Code's background Bash has a time limit and kills the whole process tree at it, BPE server included; the workers keep computing but can no longer report, so no session can finish and it looks exactly like the hang in §4. A plain `cmd &` from a human shell has no such limit; the rule is about the tool | 2026-09-30: PHDEN DOY 194–199 killed at ~30 min; relaunched with `setsid nohup` it finished in 42.5 min. The six orphaned campaigns are kept as `PHD2519x0.orphaned1-bgkill` |

| **A copy of production's PCFs, four drivers and the two changed `ADDNEQ2.INP` panels is in `config/bernese/gpsuser/` since 2026-11-06**, byte-identical to `$U` that day. Runs read `$U`. Restoring is a documented copy, because `provision_gpsuser.py --apply` refuses the tree | `config/bernese/gpsuser/README.md`, tested into an empty directory; `PROVENANCE.md` lists the files |
| **The 2025 PHREF year is 360/360**, 47-station campaign, 846 min at MAXSESS=6, every block first-pass, zero errors after the MAXPAR fix. **This is the 29 Aug run, superseded 2026-11-04** by the reprocess in the next row | verified by full-population check 2026-08-30, `verify_phref_year.sh` |
| **PHREF 2025 was reprocessed, and is 360/360 again.** The reason for the run, not a measured cause of what changed: the 29 Aug run read a `PHNAT.BLQ` with the blocks for CUSV, GUUG, NTUS and PTAG after `$$ END TABLE`, where Bernese was then thought not to see them (it does: the END TABLE row), and a `PHNAT.ATL` whose PTAG block was headed `PTAG` where the `.CRD` writes `PTAG 22006M005`, so PTAG had no S1/S2 loading either; both were fixed 29–30 Sep (rows above; backups `PHNAT.BLQ.pre-endtable-fix-20260930`, `PHNAT.ATL.pre-ptag-20260930`). Those four stations are in none of PHREF's solutions, before or after (the BLQ row above), so the fix cannot explain the differences; the README in `SUPERSEDED/` gives the BLQ/ATL fix as the reason, and it is the reason for reprocessing only. The run used the corrected files. Run `3341af5c` (started 2026-11-04 09:56, gps3 checkout at `e291737`) solved 214 days, then halted at DOY 218 on a LORE RINEX header mismatch against the station information; the header was corrected and run `0def7ca1` (started 17:49 the same day) solved 146 of 146 days, 0 failed, no halt. The other 5 days of 2025 were never in the plan: their data is missing. Before the run the 29 Aug results were **moved, not deleted**, to `$S/PHREF/2025/SUPERSEDED/20261104-0953-blq-atl-fix`. **The coordinates changed on every day, because of the binaries replaced on 2 September** (the row below on them) | gps3's run ledger, `SAVEDISK/PHREF/2025/ledger.jsonl`, runs `3341af5c` and `0def7ca1`; the old-vs-new comparison and the station check measured 2026-11-05 on gps3 from `FIN_*.SNX.gz` |
| **No 2025 daily solutions exist on the file server.** `F1_` dailies are retained for 2012, 2015–17, 2019, 2026 only. 2025 has 53/53 weeklies and 12/12 monthlies | surveyed 2026-08-29; comparison must run at weekly cadence |
| **BSWMAIL is an announcement list, not a support forum** — 429 messages over 31 years (~5–11/yr), and it contains **zero** hits for `neqckdim`, `MAXPAR` or `DIMENSION TOO SMALL`. The AIUB **FAQ** is the real precedent: 11 error entries with causes and remedies | measured against a local mirror 2026-08-29 |

| **PHREF 2025 agrees with PHIVOLCS production at 1.26 mm N / 2.28 mm E / 6.99 mm U (median, 53 of 53 weeks)** after 7-parameter Helmert alignment, outliers rejected on local N/E. An agreement test, not reproduction — different BSW version, network and constraints, and a different frame and antenna model (IGS20/I20 against IGS14/I14). The antenna offsets correlate with the median Up residuals (§6, the join), and their share of these figures isn't otherwise measured | `phref_vs_production_comparison_results.md`, 2026-09-01, unpatched build; revised 2026-10-11 (was 1.29 / 2.37 / 7.09 with the ECEF X/Y outlier test). Measured on the 29 Aug solutions, superseded 2026-11-04; not re-measured on the reprocess |
| **A single day's ADDNEQ2 NEQ needs ~1000–1040 EXPLICIT parameters** (coords + site troposphere) for 33–35 stations, i.e. **~30 per station**; adjusted total incl. pre-eliminated ambiguities is 2153–2448. `neqckdim` checks the *explicit* count | measured from a successful stack, `WKG_2375.OUT`, 2026-09-01 |
| **Outliers in the comparison are East-dominated: 17 of 18 station-weeks over 15 mm.** Overall RMS N 1.86 vs E 7.47 mm. The asymmetry points at ambiguity resolution, not metadata or site motion | 1,979 station-weeks |

| **`CBERN COMPLINK` deletes every executable before rebuilding.** Running it without a toolchain leaves the install with zero working programs | 2026-09-02: 88 → 0, recovered from snapshot. `bsw54_patch_plan.md` |
| **The 2024-11-11 patches are APPLIED, and the binaries replaced that day change solutions.** Solutions from before and after 2026-09-02 are not bit-comparable. PHREF 2025 differs on all 360 days: median largest difference 0.02 mm, 25 station-days over 5 mm, maximum 40.5 mm. DOY 200 is also a change of network: its August SNX is the 33-station pre-flight solution, against November's 34 (§3, the row on verifying a rebuild). The earlier binaries reproduce the August solutions at 0.0000 mm on the three days tested (DOY 329, 089, 194), and the August MAXPAR values change nothing. That replacement was both the patches and a move from AIUB prebuilt to a local gfortran build, and the test doesn't separate them. **This supersedes "verified inert"**, which rested on DOY 201, a quiet day (0.01 mm here), and on EXAMPLE | tested 2026-11-06, `docs/phref_2025_reprocess_attribution_results.md`; patching 2026-09-02, `bsw54_patch_plan.md`. Three days, not the year |
| **The 2 September binaries moved one-year PHREF rates very little:** median 0.01 mm/yr East and North, 0.04 mm/yr Up; largest 0.61 mm/yr Up, at LGYE. Published velocities come from the 5.2 team's solutions through the MATLAB, not from these binaries, so they aren't affected. LUZON 2025 used the earlier binaries and LUZON January 2026 today's, so that series crosses the change | 29 stations, `analysis.estimate_velocity`, 2026-11-06, same document |
| **BSW on gps3 is now LOCALLY COMPILED** (gfortran 13.3.0), not AIUB prebuilt. All 88 executables rebuilt 2026-09-02 | checked against the prebuilt binaries on one of our days (DOY 201) and EXAMPLE, which matched; across PHREF 2025 the two don't match (the row above) |
| **gps3 had no compiler until 2026-09-02** — BSW was installed from prebuilt AIUB binaries. `gfortran`/`gcc`/`make` now present (gfortran 13.3.0) | the absence surfaced as `pytest` failing to collect `test_dc3d.py` with `No such file or directory: 'cc'` |

| **HD-LBU2 is on gps3** at `/srv/gnss-archive/legacy/RECOVERED_HD-LBU2_WD20EARS_WCAZA4430660` — 122 GB including 6,145 `.crd` back to 1996 | synced 2026-09-02 15:46, eight minutes after CR-20260902 was written saying the drive was unmounted |
| **The CRD catalog's output is byte-reproducible.** `KIND_RANK` values are unique and the tie-break sorts on `(rank, name)` — a tie previously resolved by set-iteration order, which varies between Python processes and churned the committed CSV | verified 2026-09-03: repeated full 8,784-file runs byte-identical, and identical to the committed CSV |
| **The rejected rows are genuine bad data, not a parsing fault** — 2,703 of 519,328 (0.5%): 1,824 above / 656 below the Earth's surface (diverged solutions) and 223 all-zero placeholders, spread over 849 files of which only **12** fail entirely | a parser fault would reject files uniformly. `FN142881.CRD` is one of the twelve: a `GPSEST FINALL` that did not converge, all 52 stations ~600 km off |
| **The CRD catalog covers 2,189 site codes** from 8,784 files, 519,328 rows (2026-09-03; the corpus is still growing, so treat counts as as-of). Accuracy against the IGS20 reference: max 0.36 m over seven known stations | `docs/bern52/crd_catalog.csv` |

| **Stage 3 attributes 89.3% of 471,878 archive RINEX files to a monument from the header position alone.** 735 filename conflicts, 1,017 directory-path conflicts | `docs/bern52/rinex_attribution.md`, 2026-09-05 |
| **~18,200 unattributable files are PAGENET (NAMRIA) stations, not a matcher failure.** 40 codes the catalog has never held, 28 of them `P`-prefixed, in `RAW/2018/Pagenet_*`. Median 8 km from the nearest catalog site | the catalog is built from PHIVOLCS `.crd`; NAMRIA coordinates would be needed to attribute them |
| **A glob list is the wrong tool for file selection over this archive.** Three attempts read 84,198 then 443,195 then 471,878 files; each omission was silent, because a glob matching nothing looks like a corpus containing nothing | use one case-insensitive pattern stating the rule |
| **The archive holds ~444,000 RINEX observation files against 75,381 raw ones** — six times more — and they carry `APPROX POSITION XYZ`. Stage 3 needs no decoding | `CR-20260903-stage3-rinex-first.md`. A Hatanaka header is plaintext, so CRX2RNX is not needed to read a position |
| **A negative is evidence only from an instrument you have confirmed was armed.** Check the instrument BEFORE reading its silence | the two poles, both 2026-09: **sysrq** was NOT armed — `kernel.sysrq = 438` masked off `S` and `B`, so REISUB doing nothing on a hung finch meant nothing, and a healthy kernel would have been equally silent. **pstore** WAS armed — `efi_pstore` registered on all three crash boots, verified against the committed journals, and `/sys/fs/pstore` empty. Same silence, opposite worth: the second eliminated kernel panic outright and took the live hypotheses from four to two. The check costs one command |
| **Detect compression by MAGIC BYTES, never by extension.** 165 of 200 sampled plain `.YYd` are `.Z` data with the suffix stripped (`\x1f\x9d`) | trusting the suffix reads them as text and finds no header |
| **`teqc`, `gfzrnx` AND `runpkr00` are all on gps3 at `~/bin`** (runpkr00 arrived 2026-09-03), not on `PATH` | supersedes the earlier note that runpkr00 was absent |
| **A `PATH` check is not an existence check** — `command -v` reported teqc and gfzrnx missing while both were installed, and nearly had stage 3 declared blocked | 2026-09-03 |
| **`CRX2RNX` is at `~/BERN54/SCRIPT/EXE/CRX2RNX` on gps3, and is on `PATH` only in INTERACTIVE shells.** `~/.bashrc:124` sources `~/BERN54/LOADGPS.setvar`, below the interactive guard at lines 6–8 (`case $- in *i*) ;; *) return;;`), so a non-interactive shell returns before reaching it — login or not. An interactive terminal finds it; `cron`, systemd units, scripts and **`ssh host 'cmd'`** do not. Source the setvar explicitly, or call the absolute path | verified 2026-09-17 by `test -x` and by all four interactive × login combinations under `env -i HOME=/home/gps3`: interactive non-login ON path, interactive `--norc` off, non-interactive off, non-interactive LOGIN off. `bash -c` and `bash -lc` run from a configured session both inherit its `PATH` and reported the tool present — the first nearly "disproved" a true claim, and the second produced a false one ("login shells have it") that reached this row and survived its first review. Same lesson as the row above, applied twice |

| **9.5% of archive RINEX files share a filename with another** (44,957 of 471,874), and **26% of those same-name groups are NOT byte-identical**. File count is not observation count | measured 2026-09-05 over 300 sampled groups. No two duplicates share a directory, so this is cross-drive repetition |
| **Byte comparison is too strict an identity for this archive.** 222/300 sampled duplicate groups are byte-identical but 258/300 share a decompressed header — ~12% are the same observations in a different container (gz / .Z / plain) | content identity is station + epoch span after decompression, not the bytes |

### Do not quote the "implementation maturity" table as current

The table in `docs/project_documentation/implementation_maturity.md` (moved there
from `CLAUDE.md`) has been re-measured three times (2026-08-18, 2026-09-22,
2026-10-14), and **every time some rows had drifted** since the last: in the
first gap `bernese-workflow` went 198 → 229 and `pogf-geodetic-suite` 124 → 144,
measured independently on the T420 and the R740 and agreeing exactly; in the
last, `bernese-workflow` 229 → 250 and field-ops 102 + 253 → 131 + 273. The
table states its own measurement date and commit, and the commands that
reproduce it.

**Quote a count only with that date, or re-measure first.** The counts are
correct for the commit named and wrong soon after. What is settled is the
*shape*: `bernese-workflow` is **~60% complete, not ~10%**, and that misreport
stood for months.

---

### Codes ending in a digit are often AUXILIARY BENCHMARKS, not aliases

**From the domain owner, 2026-09-09.** An older PHIVOLCS convention named an
auxiliary benchmark by putting a digit in the 4th character and retaining as
much of the main benchmark's code as possible — `BUGS` → `BUG2`, `CACA` →
`CAC2`.

**An auxiliary benchmark is a physically separate mark, not another name for
the same one.** Treating such a pair as aliases would merge two distinct
monuments.

Measured across the 545 catalog sites inside the Philippines box, for the 48
digit-4 codes having a letter-sibling that shares the first three characters:

```
MAC2 <-> MACZ      0.1 m        BUG2 <-> BUGS     14.7 m
TAW2 <-> TAWI      0.6 m        CAC2 <-> CACA     16.9 m
TUA2 <-> TUAO      1.4 m        CDO2 <-> CDOC     18.0 m
BTU2 <-> BTUN      1.7 m        AUR1 <-> AURO     21.1 m
BRG1 <-> BRGC      1.8 m        NAV1 <-> NAVA     45.0 m
BLN2 <-> BLNA      5.2 m
                                MAR2 <-> MARL   1394.3 m
                                CEB2 <-> CEBB   2456.2 m
```

**The distribution is bimodal with an empty middle:** 11 pairs under 50 m, 37
pairs over 1 km, **nothing between 50 m and 1 km.**

That gap is the useful part. Under ~50 m, a shared three-character prefix means
the convention; over 1 km it is coincidence — `CEB2` and `CEBB` are simply two
different Cebu sites. **The separation classifies the pair; the name alone does
not.**

**There is a third cause, and it produces the same signature.** PHIVOLCS field
staff also, rarely, ran **multiple receivers at one site** — a field decision
made on experience. That is the same practice IGS uses for `WTZ2`/`WTZS` and
`UNB3`/`UNBN`, which sit at 0.0 m in this catalog.

So a digit-4 pair under 50 m has at least three possible causes:

| cause | marks | merging is |
|---|---|---|
| co-located receivers, one mark | one | correct |
| auxiliary benchmark | two | **wrong** |
| coincidental prefix (>1 km) | two | **wrong** |

Separation narrows this and does not settle it. The sub-2 m pairs — `MAC2`/`MACZ`
0.1 m, `TAW2`/`TAWI` 0.6 m — are within antenna-setup precision and look like
co-location; `BLN2`/`BLNA` at 5.2 m and `CAC2`/`CACA` at 16.9 m are deliberate
offsets. But eleven pairs is not enough to fit a threshold to, and the two
causes are not separable by distance at the low end.

**A test that looked decisive and is not.** Comparing the pairs' catalog epoch
ranges for overlap — on the reasoning that co-located receivers run
simultaneously — returns overlap for 8 of 11, including pairs at 14–45 m that
are plainly separate marks. **The test is invalid**: `epoch_min`/`epoch_max` are
*solution reference epochs, not operating periods*, which this file records
elsewhere and which was documented four hours before the test was run. Overlap
there means overlapping solution windows, not simultaneous occupation.

Observation years read from RINEX headers would answer it. The catalog columns
cannot, whatever their names suggest.

**A fourth cause, and it separates two questions that had been treated as
one.** From the domain owner, from experience: an **instrument change on the
same antenna mount** produced a time series that did not join smoothly to the
previous configuration, so the site was **renamed and processed as a new
monument.**

The mark is physically identical. The rename was deliberate and correct — the
coordinate series genuinely has an offset at that epoch, and merging the two
codes would reintroduce a discontinuity that somebody removed on purpose.

> **"Are these the same monument?" and "should these be merged?" are different
> questions, and this cause makes them come apart.** Three of the four causes
> answer both together. This one answers *yes* to the first and *no* to the
> second.

That is the case a distance test cannot see at all, because the separation is
zero by construction. It is an **offset event encoded in a site code** — the
same class of fact as `docs/bern52/phivolcs-scripts/event-catalog/offsets`,
recorded in the naming instead of in the catalog.

The suggestive signature is **same position, disjoint occupation** — and three
pairs show it:

```
MAC2/MACZ    0.1 m    2009-09-15..2010-09-25  |  2014-02-12..2014-02-14
BRG1/BRGC    1.8 m    1996-03-13..2010-04-16  |  2012-02-17..2026-02-12
NAV1/NAVA   45.0 m    1997-06-09..1999-11-17  |  2001-11-20..2014-06-23
```

**Do not read those dates as occupation.** They are solution epochs, for the
reason given above, and the disjointness is a hint rather than a finding. The
real test is observation years from RINEX headers, which stage 3 reads and the
catalog does not carry.

**So this class needs institutional memory per case, not more measurement.** Do
not merge a digit-4 code into its letter-sibling on the strength of the name or
of the distance. The alias radius must stay below 50 m regardless, or the
convention's pairs get collapsed into single monuments.

### `LHO2` / `LHOV` — OPEN, and previously recorded here as settled in error

Lignon Hill, Mayon Volcano GPS observation network. **Both accounts came from
the domain owner and they are in tension:**

1. `LHO2` was a personal disambiguation made around 2009, before the practice of
   not treating RINEX headers as authoritative for provenance — **same mark,
   two names.**
2. The older auxiliary-benchmark convention above — **two marks, ~22 m apart.**

**The position evidence cannot separate them, and an earlier version of this
entry wrongly said it could.** Stage 3 puts 510 `LHO2`-named files on `LHOV` at
a median 22 m. That was recorded as independent confirmation of reading 1. It is
not: **22 m sits squarely inside the auxiliary-benchmark band (0.1–45 m)**, and
a header position good to ~100 m cannot distinguish a mark from another mark
22 m away.

`LHO2` has no catalog entry, so it has no published coordinate to compare.

**This needs the domain owner, not more measurement.** Until then, do not merge
`LHO2` into `LHOV`.

## 3. Settled decisions — do not re-propose the alternatives

| decision | why it is closed |
|---|---|
| **Production on gps3 uses the IGS20 frame and the I20 antenna model.** The maintainer's decision, 2026-11-06. All of `LUZON_DLY`, `LZFLT_DLY`, `PHREF_DLY`, `PHDEN_DLY` and `PHNAT_DLY` already did; `derive_luzon_pcf.py` now defaults to it | I14 can't run on 5.4 at this epoch (runbook §4b.6), and the IGS moved its operational products to IGS20 in November 2022. I20 began as a pipeline test on 2026-08-05 and reached production without a recorded decision; this row is that record. No separate approval by PHIVOLCS management or NAMRIA is on record. The 5.2 team's series stays IGS14/I14, so the two aren't directly comparable (§6) |
| **Raw files from receivers are never deleted, even after conversion to RINEX.** No retention rule, clean-up or move may remove one, and that includes the copies uploaded to the console. The maintainer's rule, 2026-12-22 | RINEX can be made again from raw, never the reverse. The analysis worker's first version deleted uploads after 90 days; that was taken out before it ran |
| **Raw files sent to the console are kept on the archive disk**, in `/srv/gnss-archive/raw-uploads`; the analysis worker's `uploads` folder is a link to it. The maintainer's decision, 2026-12-22 | they are kept for good, so they'd fill gps3's system disk. While the archive disk isn't mounted an upload is refused, never put on the system disk instead |
| **Time series keeps PHIVOLCS' reference method and warns when the reference is far: over 5 degrees, a banner above the plot, and the distance is always shown** (`gmt.REFERENCE_WARN_DEG`); `make_velocity_field.py` says the same in both output headers and its log, and still maps the station. Don't restrict the reference list or switch to each station's own axes without the team | East, North and Up are the reference's axes in `RUNX_v2.py` too, so a far-away reference rotates a station's motion between them. ALAB, one year of LUZON, against the same differences in its own axes (straight-line fits): at most 0.4 mm/yr with PIMO, 1.1 degrees away; 7.7 mm/yr in North and 6.5 mm/yr in Up with AIRA, 19.4 degrees away. Own axes would remove this but stop matching production. **5 degrees is a judgement**, not a limit: about 9% of the relative motion is rotated there. It fires often: against PIMO, 8 of LUZON's 31 stations and 21 of PHREF's 42 are over it, and **S01R, the 5.2 procedure's reference, is itself 9.1 degrees from PIMO**, so production's own reference is not small-angle for every site. Against S01R, by `station_status` over each campaign's daily CRDs on 2026-11-05, the banner shows for all 42 of PHREF's other stations, 89 of PHDEN's other 92 and 25 of LUZON's other 31. Only BASC (3.9 degrees) and TNML (1.7) are inside 5 degrees, in PHDEN. By distance alone, which is what the map shows, the counts are 42, 90 and 30: PHDEN's LABO has too few epochs to fit, and LUZON's BALA, BASC, CLAV, INFA, PTBN and TANY give no series, because LUZON estimates S01R on only 31 of its 388 days (all January 2026; in 2025's 357 files it is listed unflagged, not estimated) and those six share no day with it. Whether 5 degrees is the right distance is question 1 for the team in the work instruction. S01R's position in the CRD files (23.6553 N, 119.5924 E, Penghu) was checked against a map by the project lead, 2026-11-05. Decided by the project lead, 2026-11-05 |
| **Any campaign can start from any estimated station; S01R isn't required.** The operator chooses on the Time series page | S01R is a traditional reference from the collaboration with Taiwan (IES-AS and NCKU), project lead, 2026-11-05. The 5.2 work instruction agrees that it is not fixed: 6.2.4.2 says other stations may be used, and gives its reason for S01R as velocities relative to the Eurasian Plate (quoted in `bernese54_luzon_reprocessing_runbook.md` §4b.9). So another reference is allowed, and it changes what the velocities are relative to. gps3 sets no default: `BSW_CONSOLE_TS_REFERENCE` is absent from its unit, read 2026-11-05. The setting still exists and is only the first choice shown |
| **No LLM in the processing path.** One slot only: drafting a candidate knowledge-base entry at an unrecognised-signature halt, for human approval. Never chooses a resource bound, skips a session, classifies an error benign, or writes a campaign file | a small model asked about `*** SR GTOCNL` produces fluent wrong prose rather than "I don't know", and an articulate wrong diagnosis is worse than silence in a pipeline whose failure mode is silent wrong numbers. `bpe_orchestration_design.md` §4b |
| **Use `grep`/BM25 for the mail and manual corpora, not RAG** | searching BSWMAIL for the MAXPAR failure returned a correct *negative* in milliseconds; a model would have produced something |
| **VNNI is a reason to implement on the R740, never a reason to choose a problem** | it is idle even under BPE (Bernese is float64, VNNI is int8) but sits inside a core, so it costs cores to use. Only waveform-shaped problems benefit; tabular ones gain nothing. §4c |
| **Per-component architecture** (VADASE hexagonal, ingestion Celery, bernese BPEBackend+Command/Builder, others flat) | decided 2026-04-15 |
| **teqc first, gfzrnx as fallback** on exactly two triggers: teqc refusing a RINEX 3 file, and teqc not installed. Any *other* teqc failure raises | teqc is more exercised and its output is what downstream parses. gfzrnx needs a commercial licence for operational use (for `rinex-convert --rinex3` the maintainer set the licence question aside, 2026-12-01: `rinex_conversion_design.md`) |
| **All substantive work reaches `main` through a PR**; branches live ≤1 week | a branch that outlived its purpose became a second trunk and cost a full session to reconcile (PR #57) |
| **Comms between the T420 and R740 sessions go as PR comments** when PR-scoped; rsync'd markdown otherwise. Never paste, never hand-relay through the user | SOP 2026-08-25 |
| **Human-in-the-loop at outlier review.** The target is decision support, not autonomy | `automation_stages.md` |
| **No cron for the scientific pipeline.** Run *status* has cron, and so does fetching input products (`bernese-update-products`, approved 2026-11-06: it only adds missing files and replaces no reference file); the pipeline does not | its failure mode is silent wrong numbers; scheduling removes the person who would notice |
| **Non-commercial free tiers are a legitimate fit** (Vercel Hobby et al.) | PHIVOLCS work generates no profit by design |
| **`analysis/` `01 RINEX conversion` is not ported yet for campaign data** | downstream of the digital logsheet; porting now automates the wrong half. **Narrowed 2026-11-30 to campaign data:** a continuous station needs no logsheet value (height 0, equipment in the STA), and the Linux `runpkr00` and `teqc` converted real archive files on gps3. Design: `project_documentation/rinex_conversion_design.md` |
| **Decimal year is `year + DOY/365.25`** — DOY 1 is `year + 0.0027`, not `year.0000`. Do not "correct" it to `(DOY-1)/365.25` | the `offsets` catalog, every published PLOT file and every published velocity are written in it, and staff compute catalog entries by hand this way. The absolute epoch has no scientific meaning; agreement with the catalog does. Settled 2026-08-25, pinned by tests in `test_crd_pipeline.py` |
| **Do not partition the PH network into clusters yet** | GSI partitioned at ~1,240 stations; we have ~107. Partitioning is a scaling remedy whose cost is paid at the combination step — V3's non-unique troposphere is what that cost looks like |
| **Keep the multi-station minimum-constraint datum**; do not adopt GEONET's single fixed station | its failure mode is *global* — one station's unmodelled motion reached all ~1,240 GEONET stations — and it needs a daily wide-area solution to be safe |
| **Never `--delete-branch` a PR that another open PR is stacked on** | GitHub **auto-closes** the dependent PR when its base branch disappears, and a closed PR can be neither reopened nor retargeted until the branch exists again. Retarget the child to `main` first (`scripts/gh_retarget.sh <child> main`), or merge the base without `--delete-branch`. Learned 2026-08-26: `merge_pr.sh 144 --merge --delete-branch` closed #146. **Repeated 2026-10-14**: merging #266 closed #273. Recovery: push the base's tip back to its branch, `gh pr reopen`, retarget, verify `baseRefName`, delete the branch again |
| **Station proposals are reconciled by group-chat consensus on the code, promoted by whoever is at a laptop** | Answered by Alfie 2026-08-26, closing open question 2 of `field_ops_station_creation_design.md`. The hard half — agreeing the canonical code — happens socially and same-day, so collisions surface in hours rather than in a backlog. Promotion is the bookkeeping that follows, not the decision |
| **`src` is a namespace package spanning `src/db/` and `services/vadase-rt-monitor/src/`; never add an `__init__.py` to either** | a regular package wins the path scan outright and hides the other portion, so the marker file made `src.db` unimportable whenever vadase was also on the path. It was also mapped to a top-level `__init__.py` at the wheel root. Removing it, plus `--import-mode=importlib` and explicit `testpaths`, is what makes a repo-root `uv run pytest` collect all six suites: **785 passed, 3 skipped**, where it previously aborted with 23 collection errors. Fixed 2026-09-03 |

| **Do not quote BRN-001's "0.0000 mm vs reference" as an acceptance bar** | the distribution ships EMPTY `EXAMPLE/SOL` and `EXAMPLE/STA`, so what it compared against is not recoverable. Use the reproducible test instead: re-run EXAMPLE and diff against the previous build's result |
| **Verify a rebuild against a day from the MAIN run, never the pre-flight test day** | DOY 200's stored solution predates PIMO's addition, so re-running it compares 34 stations to 33 and yields 1.88 mm of pure network change. DOY 201 gives 0.00 mm |
| **The CRD catalog does NOT harmonise reference frames or epochs, deliberately** | its inputs span WGS-84, ITRF2005/2008/2014 and IGS20 from the 1990s to 2025. Frame differences are decimetre-level and 30 years of Philippine Mobile Belt motion at ~8 cm/yr is ~2.5 m; the matching problem needs ~100 m, set by the accuracy of a RINEX header position. A transformation chain would be real work for zero gain. `docs/bern52/crd_catalog.md` |
| **A site code that names more than one monument is clustered, never averaged** | CATA is three monuments — two Philippine sites ~220 km apart plus an Argentine station in a global ITRF file. Averaging places it in empty ocean. The catalog publishes the largest cluster and flags `ambiguous` |
| **In a position-vs-name conflict, report both and neither wins** | the position decides which monument; a filename only picks among codes the position has already confirmed. A name the catalog does not know (`TEMP`, receiver numbers) is not contradicting evidence at all |
| **Do not deduplicate the recovery archive** | which drive held which copy is itself the evidence `drive-archaeologist` exists to recover. Group duplicates and report them; never prune. Disk is not scarce (3.7 TB free) and 26% of same-name pairs differ in bytes |
| **Do not inherit one campaign's excluded-days list into another** | LUZON's `058 059 060 061 079 139 345` was derived from LUZON's fiducial coverage. Under PHREF, 079 (3 fiducials) and 139 (8) are fine. Anything computed from a station set must be recomputed when the set changes |
| **Snapshot built executables, not just source, before any rebuild** | a failed compile leaves a half-built `EXE_GNU`; restoring source alone leaves nothing runnable. This is what made the 2026-09-02 recovery possible |
| **A pre-flight test day must be the worst case for the resource under test** | DOY 200 (33 stations) passed and authorised a year that failed on all 359 days; the busiest days carry 41. A guard that picks its own easy sample is not a guard |
| **Post-processing analyses run on gps3, started from the BSW console; nothing is installed on staff PCs, and MATLAB is not a dependency.** Velocities, the export of model inputs, the 2-D dislocation bootstrap and inversion, and later the MCMC inversion run as jobs on gps3, submitted from pages of the one BSW console and queued through the run worker (`run_worker.py`, `run_queue.py`) like a Bernese run. Compiled C or Fortran kernels are fine. The maintainer's decision, 2026-11-13. **Supersedes the 2026-11-11 position** that modelling stays a command-line or notebook step outside the console (session log §43) | Two of 11-11's three reasons no longer hold. The bootstrap that takes about 1.5 hours an iteration in MATLAB takes 0.04 s on gps3 (session log §42), so it does not compete with the BPE; and running on gps3 removes installing anything on staff PCs. The third, that fault geometry and parameter ranges need scientific judgement, is answered by documented defaults with their sources (§6), not by keeping analyses out of the console. VADASE stays separate (Grafana over TimescaleDB), for failure domains, not screens |
| **INTERIM, until the team reviews it in January 2027: how the console models a fault.** (1) Literature fault values are editable defaults, each with its source, shown as "literature, not fitted" (`modeling/fault_defaults.py`, from `fault_model_priors.md`). (2) The method is a grid search with a bootstrap for the uncertainty; MCMC comes later, after its acceptance test is fixed. (3) The fit has a regional trend term, held within ±2 mm/yr per 100 km, and every run shows the result without it too; a fit without it is labelled "single-segment, exploratory". (4) The station layout decides what is fitted (`interseismic.coverage`): rate and depth, or the rate alone with the depth held at a literature value and labelled so, or nothing. A fitted depth is searched over at least 10 to 35 km. (5) No station can be left out to improve a fit, and a poor fit is shown as poor. (6) The Model page and every result say "interim, pending team review". The maintainer's decisions, 2026-12-23: the interim method, then the trend limit, the layout test and the no-dropping rule | Modelling can start before the review without passing for a settled method. The trend is there because a single-fault fit puts regional strain into the rate: with a second fault 90 to 100 km away the fitted rate is 14 to 36% too fast. **Left free, the trend overcorrects:** 3 to 34% too slow. Limited, it is 3% too slow to 14% too fast, though the depth can still be up to 40% too deep. **It is not a cure:** with the second fault 60 km away the limited fit is still 11 to 60% too fast. (Made-up profiles: 30 mm/yr, second fault 8 to 10 mm/yr, both locked to 15 or 20 km.) So each run fits both ways and warns when the rates differ by more than a fifth |

---

## 4. Known and accepted — these are not defects

Do not open these as findings.

- **`decay_factor` defaults to 1.0** in the VADASE leaky integrator — no leak at
  all. The decay is opt-in per station, by design.
- **Integration is skipped when the epoch gap is outside `0 < dt < 5s`** — so an
  outage cannot inject a step. Intended.
- **`offsets` is not globally alphabetical** (first break: `SOMH` → `SOLH`).
  Irrelevant — `parse_offsets_file` groups by station, and within-station order
  is what matters and is clean.
- **`--cov=src` measures almost nothing.** Known; name `packages/ services/
  tools/` instead.
- **A `.trees/` worktree cannot test a change to an installed Python package.**
  The venv's editable install resolves `field_ops` (and every other `services/`
  or `packages/` module) to the **main checkout**, so `uv run pytest` inside a
  worktree reads the branch's *tests* while importing `main`'s *source*. The
  failure is convincing and points the wrong way: on 2026-09-21 a new column
  produced `TypeError: 'collides_with' is an invalid keyword argument for
  StationProposal`, which reads exactly like the column being missing from
  `models.py`, where it was in fact present. Confirm with
  `python -c "import field_ops.models as m; print(m.__file__)"` — if it names
  the main tree, that is what ran. Worktrees remain fine for scripts invoked by
  path, such as `scripts/match_rinex_to_site.py`. To test a package change,
  check the branch out in the main checkout, or `uv sync` inside the worktree.
  Found by gps3 reviewing #234, at the cost of one run.
- **`alembic upgrade head` reports success relative to what it can see.**
  **Verify the DATABASE, never the command.** On 2026-09-23 the field PWA
  returned 500 on every screen touching `station_proposals` while an observer
  was testing it, because fo008 had been merged two days earlier and never
  applied. Three mechanisms can produce that, none of which surfaces as an
  error:

  1. **Stale checkout — the one that looks most like success.** `head` means
     *the newest file in this tree*, not the newest on `main`. finch's main
     checkout was 29 commits behind and had no `008` file, so `upgrade head`
     was a no-op printing nothing, and `current --verbose` answered
     `Rev: fo007 (head)` — a correct answer about the wrong tree. Check
     `git rev-list --count HEAD..origin/main` before migrating, and read the
     `(head)` in that output as a claim about the checkout.
  2. **Wrong `DATABASE_URL`** — migrates a local container while the hosted
     database stays untouched. `migrations/env.py:get_url` falls back to
     `localhost:5433` when the variable is unset, and its docstring records the
     earlier incident. DEPLOY.md documents it too.
  3. **The automation that should have applied it never ran.** That one is a
     live defect, not settled behaviour — see §6. **Do not check this with
     `actions/permissions --jq .enabled` alone.** Since 2026-09-24 that
     returns `true` while the account is billing-locked and nothing executes,
     so the obvious detector passes on a broken guard. Ask whether a run
     actually did anything:

     ```bash
     id=$(gh api "repos/alfieprojectsdev/movefaults/actions/runs?per_page=1" \
            --jq '.workflow_runs[0].id')
     gh api "repos/alfieprojectsdev/movefaults/actions/runs/$id/jobs" \
            --jq '[.jobs[].steps|length]|add'   # 0 = locked or never started
     ```

  None of the three is detectable from the command's exit status, which is the
  point of the entry. **Since #249 the service checks the effect instead of the
  command:** `/health` compares the database's stamped revision with the head
  of the migration files the image ships, and answers 503 when the database is
  behind. Render then refuses the deploy and the previous version keeps
  serving. That catches all three mechanisms at the point where they would
  hurt, but only for the `field_ops` tree, and it refuses the deploy rather
  than migrating: the migration is still run by hand.

  **A dirty working tree on a machine that deploys is a staleness risk, not
  untidiness.** The checkout above was stuck because one uncommitted
  `CLAUDE.md` edit had blocked `git pull --rebase` for days. Nothing connects
  those two facts until the moment you need them connected.

  **Running it from the wrong directory fails loudly, and the error recommends
  the worst available fix.** `alembic.ini` sets a `script_location` relative to
  the **repository root**, so the command works from the root and dies from
  inside `services/field-ops/`:

  ```
  Path doesn't exist: services/field-ops/migrations.
  Please use the 'init' command to create a new scripts folder.
  ```

  That reads as a broken or missing install rather than a wrong `cd`, and
  following the suggestion would create a second, empty migration tree beside
  the real one. Run alembic from the repository root. Asked during the
  2026-09-23 incident and recorded here so it is not re-derived under pressure.
- **A check that could not run reports the same thing as a check that ran and
  found nothing.** The three mechanisms above are instances of this, not
  separate curiosities, and six have now been found in this repository inside
  three days. It is written down as a *family* because each was found alone and
  looked novel, and the next one will look novel too.

  | reported fine | what had actually happened | when | status |
  |---|---|---|---|
  | `alembic upgrade head`, then `Rev: fo007 (head)` | a checkout 29 commits behind shipped no `008` file, so `head` meant fo007 | 2026-09-23 | settled above; `/health` now checks the effect |
  | `actions/permissions --jq .enabled` → `true` | the account was billing-locked and every job ran **zero steps** | 2026-09-24 | §6, open |
  | `ruff ok (no Python changes)` | the commit changed **only** ruff's config; ruff never ran, and a malformed table would have read the same | 2026-09-25 (#253) | fixed in #254 |
  | `845 passed, 1 skipped` | cron's `PATH` lacked `~/bin`, so teqc was absent and the RINEX validator skipped on **every** unattended run | 2026-09-25 | crontab fixed 09:09; #254's preflight now fails a run that lacks it |
  | `changed_files` → nothing changed | a short SHA compared against `merge-base`'s full one made the diff a commit against itself | 2026-09-25 | fixed in #254 |
  | `/health` → 200, deploy proceeds | a cold database is unreachable, which reads `unknown`, so the schema was never checked | 2026-09-25 09:34:56, in production | fixed in #256: a process that has never completed a check answers 503 `unverified` until one succeeds (`schema_check.current_status`) |

  **The rule: never let an absence be the pass condition.** "No error", "no
  findings", "no changed files" and "nothing skipped" are all satisfied by a
  check that never executed. State what must be *present* and assert that.

  **What finds them is reading what an output claims ran**, against what it
  could actually have done. Five of the six came out that way, from a line
  somebody had already seen and skimmed: `(head)`, a step count, "no Python
  changes", "1 skipped", an empty diff. The sixth came from reading the code
  path instead — `TimeoutError` is not in `PERMANENT_ERRORS`, so an unreachable
  database reads `unknown` and returns 200.

  Two further techniques **confirm** a check is real. Neither found any of the
  six; both are cheap enough to be routine once you suspect one:

  1. **Ask whether the green could have been red.** Break the thing on purpose
     and confirm the check fails. `select = ["E", "NOTARULE"]` is what proved
     the config lint actually loads the config; a mock that cancels instantly
     is what *failed* to prove a timeout was a real bound.
  2. **Observe both directions.** An exemption that is working and a rule set
     that is dead both produce silence. `__init__.py` clean **and** a sibling
     module still reporting `F401` is a result; either alone is not.

  Also: **a verification path that differs from the production path only tests
  itself.** The short-SHA bug never fired in cron, because production passes
  full SHAs — it existed solely on the path used to check the other path.

  **A seventh, from watching the #256 deploy: evidence gathered from outside
  can be real and still not answer the question.** 24 consecutive probes of
  production returned 200 `current` at `fo008` across the deploy. That is true,
  and it proves the service is healthy. It does **not** prove the new
  startup rule ran, because a healthy old instance and a healthy new one answer
  identically, and Render probes a new instance privately before switching
  traffic — so the `schema_unverified` window, if there was one, was visible
  only to Render. "No failure visible" and "the new behaviour executed" are
  different claims, and only the first was measured. The rule is proven on
  gps3's real PostgreSQL; production proof would need Render's deploy log or a
  version field in `/health`.
- **`Path.read_text()` then `write_text()` converts a CRLF file to LF**, as
  does any tool that reads the file in text mode. Text mode translates on read
  and writes `\n` back, so the conversion never appears in an editor and
  never appears in a diff as itself — it appears as *the whole file changed*.

  This is not a style question. `.gitattributes` deliberately does **not**
  cover `*.py`, and says why: converting them "belongs in its own change,
  verified against the test suite, not smuggled in beside a UI screen." That
  file puts the count at 82; measured 2026-09-25 it is **80 of 303**, so assume
  any `.py` you touch may be one of them. A flip buries the real
  change — 19 lines inside a 237-line rewrite, in the case that prompted this —
  and repoints `git blame` for the whole file at the commit that did it.

  **Four instances from this one mechanism, across both machines:**

  | file | when | outcome |
  |---|---|---|
  | `models.py` | 2026-09-21 | caught; undone with a byte-level patch |
  | `crd_catalog.csv` | #242 | merged as-is, by decision |
  | `main.py` | #249 | **merged unnoticed**; restored in #256 |
  | `config.py` | #256 | caught in review |

  Two different sessions produced these, so it is not one machine's habit.
  **One of the four reached `main`** — `main.py`, unnoticed by anyone until the
  audit that #256 prompted. Two were caught by whoever made them, one in
  review. That is why the check below matters more than the care above it.

  **Before editing, know what the file is**; if CRLF, patch bytes
  (`read_bytes`/`write_bytes`, or `newline=""`). Then, whatever it was, before
  committing:

  ```bash
  git diff --stat                      # vs
  git diff --ignore-cr-at-eol --stat   # a large gap means endings changed
  ```

  The second command is the durable half: it catches the mistake whatever
  caused it, including whichever tool does this next. Restore a converted file
  **whole** rather than partially: a file left with mixed endings is the state
  in which the next tool converts it silently, and `models.py` was exactly that
  — 309 CRLF lines out of 437.
- **"Is this commit in `main`?" is the wrong question when content was
  cherry-picked.** `git merge-base --is-ancestor <sha> origin/main` (or
  `branch --contains`) answers whether that exact *commit* is in `main`. A
  cherry-pick copies the content under a new SHA, so the original fails the
  test while everything it said is sitting in `main`. On 2026-09-22 this nearly
  caused the restore of `feat/bernese-capture-pagenet-pcf`: its two commits
  failed the ancestry test, but gps3 had cherry-picked `6399c9a` on 2026-08-05,
  and a content diff showed the findings already in `main` — while the
  branch's copy of `config/bernese/gpsuser52-luzon/PROVENANCE.md` §3 was
  *older* than `main`'s, so restoring it would have regressed a correction. To
  ask whether content survived, diff the content — lines, or distinctive
  phrases, across the whole tree, since it may have landed in a different file.
  Same family as the worktree/editable-install entry and the `alembic upgrade
  head` entry: in each, the obvious mechanical check answers a different
  question from the one being asked.
- **`vadase-rt-monitor` and `field-ops` fail collection** without `structlog`
  and `uvicorn`. Environmental, pre-existing, fixed by `uv sync --all-extras`.
- **`RESUME_NEXT.md` discloses the R740 sudo password in prose** and the repo is
  public. The user accepted this 2026-07-31. Do not re-raise it; **do** keep new
  documents free of host and credential detail.
- **The 99 GB `ps4e` directory on DOSTB** is a valuable InSAR pipeline, not
  clutter. Never suggest deleting it to free space.
- **The Backup Plus drive is retired read-only** after corrupting fresh writes.
  DOSTB holds the complete verified GNSS copy. That migration is done.
- **`MERGEABLE/UNSTABLE` shortly after a push usually means a check is still
  running, not that one failed.** Vercel redeploys on every push and the status
  is not final for a minute or so. **Re-query rather than merging over it** —
  poll until the state settles, and read
  `gh api repos/<owner>/<repo>/commits/<sha>/status` if you need to know which
  context is outstanding.

  Recorded with its correction, because the first version of this entry said
  *"`UNSTABLE` is just the non-blocking Vercel context, ignore it"* — asserted
  from `gh pr checks` showing three passes, without checking what was actually
  outstanding. Every context was `success` at that commit; the state had simply
  not settled when it was queried. **"Ignore it" would have taught the next
  session to merge over a genuinely failing check**, which is the opposite of
  what happened. Caught before this entry was written, 2026-08-26.
- **A slow BPE job and a hung one look identical from outside, and the two
  obvious tests for it are both wrong.** Measured on the T420, 2026-07-02,
  across two sessions that behaved differently.

  **Not a stall signal: `.RUN` mtime.** The BPE menu server rewrites
  `<PCF>.RUN` on every poll cycle whether or not a worker is alive, so its
  mtime stays under a few seconds during a *real* hang exactly as it does
  during normal slow work.

  **Not a stall signal: zero child processes under the server PID.** Every
  cluster-parallel stage — `GPSCLU_P`, `GNSL53_P`, `GNSAMB_P`, `MAUPRP_P`,
  anything suffixed `_P` — spawns one worker per cluster *sequentially*, so
  between clusters there is a genuine gap with no workers at all, and a single
  cluster can run tens of minutes.

  **What actually discriminates** is that in a hang the job's *program* has
  finished while its *status* never moved:

  | | session 0870 (hung) | session 0900 (merely slow) |
  |---|---|---|
  | job | 201 `RNXGRA` | 502 `GPSCLU_P` |
  | worker `RS<yyyddd>_<job>_*.PRT` | `MSG RNXGRA PROGRAM ENDED`, output written | no `PROGRAM ENDED` — still computing |
  | `<PCF>.RUN` | stuck at `201 … running <` | advancing |
  | `<PCF>.OUT` | never got `Script finished OK` | — |
  | outcome | dead ~44 min; RUNBPE→server handshake lost | finished on its own, wrote `FIN_20260900.NQ0` |

  So the test is **both** conditions: the program has ended *and* the `.RUN`
  job-state string has not changed — sustained long enough that no legitimate
  stage could still be working. For PAGENET that is **40–45 minutes**, because
  `GPSCLU_P` alone can take ~40. **Size the window from the session, not from
  that number:** a LUZON day is ~5m33s end to end (30/30 days, 2026-08-06), so
  a LUZON session still running at 45 minutes is not a judgement call. For a
  network whose session length is not yet known — the ~91-station densification
  trial, say — measure the first successful session and scale from it.

  **Bias toward waiting — where waiting is cheaper than being wrong.** Session
  0900 was called hung at minute 21 and came within moments of being killed; it
  completed 502→511→512→513→514 twenty-one minutes later. **No driver sets
  `$$bpe{RERUN}=1`** — not `pagenet_pcs.pl`, `luzon_pcs.pl`, `LZFLT_DLY_pcs.pl`
  or `rnx2snx_pcs.pl`, and not `backends.py` — so a kill restarts that session
  from job 001. The wrappers (`run_luzon_month.sh`, `run_luzon_year.sh`,
  `run_phref_year.sh`, `run_pagenet_week.sh`) all resume across *days*, skipping
  any day whose `FIN_*.NQ0` exists, so the cost is **one session**: about two
  hours for PAGENET, minutes for LUZON.

  **Resume is a property of the driver, not of the system.** Until #268
  (merged 2026-10-14) `services/bernese-workflow` exposed only per-session
  `run()` / `run_continuous()`, so under the service the cost of a kill was
  whatever you re-invoked by hand. It now has `month_driver.run_days`, which
  skips a day only when its `FIN_*.NQ0` is intact **and** carries a `.done`
  marker the driver itself wrote. It stops on an unknown or configuration
  error at once, after 3 consecutive days with the same session error, and after
  5 consecutive failed days of any kind (the circuit breaker; until 2026-10-19 it stopped after any two failed days).
  **Days banked by `scripts/` carry no marker and are re-run** under it, and it
  runs one session at a time (no `REPR_MODE`/`MAXSESS`); `run_year.run_year`
  (step F) runs parallel blocks of private-campaign sessions on the same
  banking and breaker rules, but its CLI by default (`--done fin`, #303) treats
  any `FIN_*` as solved, so `scripts/`' days are left alone. So check which path
  you are on — and which driver — before pricing a restart. Since #271 a
  service-side timeout kills the BPE's whole process group, so a timed-out
  session no longer leaves the server and its jobs running unsupervised.

  **The driver's output pipe does not tell you the jobs are done.** Measured on
  gps3 during the PHREF parity run, 2026-10-27: every process of a session (the
  Perl driver, `menu.sh`, `menu`, each job's `sh`, `RUNBPE.sh`, `RUNBPE.pm`, the
  program) is in the driver's process group, but only the server, `menu.sh`,
  holds the pipe to the driver. Job shells write fd 1 to their own
  `$P/<campaign>/BPE/<task>_<pid>_<sub>.LOG`. So `communicate()` returns when the
  server exits, and jobs can still be running at that moment. #288's drain of
  the group after the driver exits is therefore required, not a safety net. An
  earlier reading of the source had guessed the jobs inherit the pipe; they do
  not.

  **Which means the advice inverts for short sessions, and that is not a
  quibble.** Waiting 45 minutes to be sure is obviously right when the session
  costs two hours. It is obviously wrong when the session costs five and a half
  minutes — there, re-running *is* the cheap diagnostic, and a session past a
  few multiples of its normal length should simply be restarted. Compare the two
  costs before waiting; do not carry PAGENET's answer to a network it wasn't
  measured on.

  **The cause, measured 2026-10-27 on finch (the T420): name resolution, not
  I/O.** Each RUNBPE worker connects back to the BPE server by the machine's
  hostname (`RUNBPE.pm t420 <port> <pid> <sub>`). finch's `/etc/hosts` named only
  its old hostname, so `t420` went to DNS, where the office network's search
  domain turned it into `t420.phivolcs.dost.gov.ph`, a wildcard that resolves to
  public CloudFront addresses (18.172.21.2, 2600:9000:…). Workers sat in
  `SYN-SENT` to `18.172.21.2:<port>` (`ss -tnp`) and got through, if at all, on
  a retry: a job LOG read `Reconnect successful at attempt 7/30`. Two step-F runs
  of EXAMPLE stalled this way (at 412 `GNSAMB_P`, then at 001 `R2S_COP` with a
  0-byte LOG and an idle worker); after `t420` was added to the `127.0.1.1` line
  in `/etc/hosts` the second recovered on its next reconnect, finished, and
  matched the reference solution to 0.0000 mm. Because the search domain comes
  from DHCP, the stall depended on which network finch was on, which is why it
  looked intermittent and why the concurrent `uv sync`/pytest of 0870 looked like
  a cause. gps3 is not affected: its hostname is in its `/etc/hosts`, its search
  domain is Tailscale's, and none of its BPE LOGs contains a reconnect (checked
  2026-10-27).

  **Check before any BPE on a machine:** `getent ahostsv4 $(hostname)` must give a
  local address. Use `ahostsv4`: plain `getent hosts` asks for IPv6 first and
  still shows the DNS answer after the fix.

---

## 5. Superseded claims still in circulation

Old documents and older memory still assert these. They are wrong.

| still says | actually |
|---|---|
| headless BPE on the T420 hangs under concurrent `uv sync`/pytest I/O; keep the machine quiet | the hang was the hostname `t420` resolving through the office DNS wildcard to CloudFront; fixed in `/etc/hosts` 2026-10-27 (§4, "The cause, measured") |
| `scripts/compare_solutions.sh` said "identical" (any verdict before 2026-10-27): the parallel-session test, LZP251210–LZP251250 "byte-identical to the sequential baseline" (session log §21), and the LUZON baseline restore "30 identical" | **those verdicts compared covariances and statistics, not coordinates.** The strip pattern for run timestamps (`YY:DDD:SSSSS`) also matched every SOLUTION/ESTIMATE line's reference epoch, deleting the estimates (10,983 of 11,331 lines of a real SINEX); and plain files (`.CRD`) went through `zcat 2>/dev/null` and compared empty. Binary files (`*.NQ0`) were stripped to grep's "binary file matches" line on both sides, so any NQ0 "identical" meant nothing. Fixed 2026-10-27, with tests; NQ0 is now reported `BINARY`, not compared. **Re-checked with the fixed script (gps3, 2026-10-27):** the LUZON baseline restore holds with coordinates (`LUZON_BASELINE_20260806` vs `LUZON`, identical 30). The parallel-session test **cannot be re-checked**: the LZP campaigns are gone and their outputs were overwritten by that restore, so it stays unverified for estimates. The PHREF parity run and its sequential control (2026-10-27, §2) are now the evidence that parallel REPR sessions give the same solutions as sequential ones. GEO-002 is unaffected: it rests on a full unstripped diff of four timestamp lines |
| `bernese-workflow` is "~10% complete" | **~60%**, 229 tests, invokes BSW. The real gap was that production still ran through `scripts/`; closed 2026-11-04, when production's BPE step moved to the service (§2) |
| `scripts/run_luzon_month.sh`, `run_luzon_year.sh` or `run_phref_year.sh` is how production runs the BPE (the LUZON runbook's August run, `workflow_automation_inventory.md`'s stage 2 table, and memory of both) | **`bernese-run-year`, or `bernese-worker` for queued requests, since 2026-11-04** (§2). The three scripts are kept for comparison runs only. True of the August LUZON reprocessing, which did run through `run_luzon_month.sh`. The runbook (a dated status block with today's command) and the inventory were corrected 2026-11-06 |
| `vel_line_v8.m` "remains to port" (`roadmap.md` Deliverable 2.4) | **done and verified** |
| gfzrnx is "not wired into any module" | **wired**, on two triggers |
| VADASE has a one-way integration latch bug | **fixed, then removed.** The `ReceiverMode` state machine moves both ways |
| `automation_stages.md` Stage 3 | **merged into one section 2026-10-14.** It had two `## Stage 3` sections, overlapping and non-identical; the newer one's "Should we go further?" was a paste of Stage 2's. Its next-steps list now carries per-item status checked against the code |
| `SETTLED.md` §6 until 2026-10-14: "`disloc3d` has no source in-tree" (open) | **no longer blocking.** `disloc3d.mexw64` still has no source, but `modeling/disloc3d.py` reimplements its calling convention on the Okada DC3D kernel (#153, 2026-08-26), checked against the independent `disloc` port to 1.5e-16 at the surface |
| `SETTLED.md` §4 until 2026-10-14: the service has "no month driver and no skip-if-`FIN`-exists anywhere in the package" | **true until #268** (merged 2026-10-14), which added `month_driver.run_days`. See the slow-vs-hung entry in §4 |
| `CLAUDE.md` maturity table at 229 (`bernese-workflow`) and 102 + 253 (field-ops) | **250 and 131 + 273** on `6f4ae62`, 2026-10-14 |
| research brief: Nakagawa et al. (2009) is "in Japanese and **not reachable**" | **reachable** — it needed `pdftotext`, not a fetch. "Not reachable" meant "not tried hard enough" |
| `CLAUDE.md`: repo-root `src/` is "`src/db/` alone, **four files**" (twice) | **two** tracked source files — `__init__.py` and `models.py`. The four counts `__pycache__/*.pyc`, which is not in the repository. Verified 2026-08-25 |
| `crd_pipeline.py` is a port of `RUNX_v2.py`'s ENU step, so `crd-to-plots` and the console's Time series give PHIVOLCS' numbers (until 2026-11-05) | **They did not.** `RUNX_v2.py` reads the reference's position from each day's own file, which subtracts its motion. The port read it once, from the first file, and used it for every day, so plate motion stayed in every series: ALAB against PIMO, one year of LUZON, was -24.63, 20.97, -8.16 mm/yr (E, N, U) instead of 2.82, 13.23, -0.52. Fixed 2026-11-05; on all of LUZON 2025 against PIMO and AIRA the port now equals the script's logic exactly (9327 and 8872 epochs), and a day with no reference gives no epoch, as in the script. **`analysis.py`'s 161/165 agreement with the MATLAB is unaffected**: that check starts from PHIVOLCS' PLOT files, after this step, which is why it never caught this. PLOT files made by `crd-to-plots` before the fix are wrong, and the figures in `docs/figures/phref-vs-production/` were made from such files (see its README). Production runs `RUNX_v2.py` and was not affected |
| this file's own §6, until 2026-11-04: production PHREF 2025 was solved without ocean loading for four IGS fiducials (CUSV, GUUG, NTUS, PTAG), "datum stations" of it, with effects "up to 16 mm"; and "whether to reprocess the 360 days" was the project lead's decision, open | **The premise was wrong for PHREF.** The four are in 0 of 360 days of PHREF's `FIN_*.SNX`, in the 29 Aug solutions and the reprocessed ones alike (gps3, 2026-11-05), so they were never its datum stations and their missing loading did not affect it; the 16 mm was not their effect. §2's BLQ row was right. **The decision was made and done**: reprocessed 2026-11-04 (runs `3341af5c` and `0def7ca1`), 360/360, the 29 Aug results kept under `SUPERSEDED/` (§2, the PHREF reprocess row). Why the coordinates changed was then open: it is the binaries replaced on 2026-09-02, on the days tested (§2), and what's left of the question is in §6 |
| this file's own §6, until 2026-09-21: our BSW install has "none of its 7 published patches applied" | **applied on 2026-09-02** — see §2, which no longer calls that build inert. The §6 bullet was written 2026-08-29, three days before the patching, and outlived it. Re-verified on disk 2026-09-21: `IONOSP2.f90` carries IGRF14, `IGRF14SYN.f` is present, 12 `.pre-patch` copies remain in `SOURCE`, and all 88 executables in `SOURCE/PGM/EXE_GNU` are dated 2026-09-02 |

---

## 6. Still open — this list is not a gag

A settled-list that suppresses live questions is worse than none. These are
genuinely unresolved as of 2026-09-24, re-checked 2026-10-14, and *should* be
worked on:

- **How many file-server RINEX days lost a segment in conversion.** The 5.2 scripts call
  teqc once per raw file with `-tbin 1d`, so a day held in two raw files keeps only the
  file converted last. In one Leica folder of APAR raw files (2019 to 2021), all 89 days
  held in two raw files are short in the datapool, by 124,751 epochs in all; 2021 DOY
  055 has 98 of 2,788. Days in one raw file match exactly. Other stations, folders and
  Trimble data haven't been surveyed, and whether to replace the short days is the
  team's call. `rinex-convert` joins the pieces (`rinex_conversion_design.md`).

- **Whether the patches or the local build changed PHREF's solutions, and how a tiny
  change becomes up to 40.5 mm.** The binaries replaced on 2026-09-02 are the cause (§2),
  tested on three days. Building the unpatched source with the same gfortran would
  separate the two, and hasn't been done. The mechanism, a change tipping ambiguity fixing, screening or the fiducial check, is
  inferred. DOY 172 shifts as a block with an unchanged fiducial list, which isn't
  explained. LGYE has the largest differences and is also the subject of the
  East-excursion item below; no link between the two has been looked for. Whether a
  multi-year velocity moved hasn't been measured.

- **Default fault geometry and parameter ranges for the 2-D dislocation models.** Running
  analyses from the console (§3, 2026-11-13) needs defaults a processing staff member can
  use without a geologist on hand: fault trace, dip, locking depth, width and block rate per
  segment, with the published source for each. Widening the grid alone is not the answer:
  87–97% of Southern Leyte's picks already sit on the grid's edge, and depth, width and
  slip trade off against each other with about a dozen stations. **Interim answer since
  2026-12-23 (§3):** the literature values in
  `project_documentation/fault_model_priors.md`, as editable defaults shown as "literature,
  not fitted". Open until the team reviews them in January 2027.

- **GitHub Actions is ENABLED and still runs nothing: the account is
  billing-locked.** Enabled 2026-09-24 (it had been disabled repo-wide since
  before `field_ops_migrate.yml` existed). The switch moved; the behaviour did
  not. Every job of every run since carries **zero steps** and the annotation:

  > The job was not started because your account is locked due to a billing
  > issue.

  Verified 2026-09-24: `enabled=true`, latest run `35837495421`, total steps
  across its jobs **0**. No workflow has executed since **2026-04-23**.
  - `field_ops_migrate.yml` — on `main` since 2026-09-14, triggering on
    `services/field-ops/migrations/**` — **has still never executed.** It was
    added after an earlier migration incident and did not prevent the
    2026-09-23 outage, because it cannot start. **Registration is not
    execution, and neither is being enabled.** Since #249 a merge touching that
    path no longer reproduces the outage: `/health` refuses the deploy and the
    previous version keeps serving. It is still a failed deploy until someone
    runs the migration by hand (DEPLOY.md, "Run the migrations").
  - `tests.yml` has likewise never run, so every "tests pass" on a PR since
    April is a local claim by whichever machine opened it. **While the lock
    holds, every PR shows a red Tests check for reasons unrelated to its code.**
    Say so in the PR body; a reviewer cannot tell the difference from the badge.
  - `deploy_docs.yml` was disabled manually on 2026-09-24. It had failed on all
    twelve of its runs to April, so leaving it active would have added noise
    with no signal.
  **Clearing the lock is an account-billing action, not a repository one** — it
  is Alfie's, and nothing in the repo can do it. Decide alongside
  `render.yaml`'s `autoDeployTrigger: commit`, which deploys `main` regardless.

  **Re-checked 2026-10-14: still locked** (run `38556330712`, created that
  day, executed 0 steps). **Mitigated, not fixed, since #251:**
  `scripts/local_ci.py` runs the whole suite and the field-ops frontend on gps3
  from cron and posts `local-ci/gps3` as a commit status, and
  `scripts/merge_pr.sh` refuses a merge without that status at `success`. So a
  PR's tests are no longer only the opening machine's claim. Two limits: it
  covers what gps3 can run, and it reports nothing if its cron stops — check
  `scripts/local_ci.py status`, which exits 1 when the heartbeat is stale.

- **How the IGS14/I14 series and new IGS20/I20 solutions join.** The antenna offsets
  differ by -7.5 to +4.8 mm in Up for PHREF's antennas, and a straight-line fit to them removes about 60%
  of the between-station differences in the median Up residual against production
  (correlation 0.79, 2026-11-06, `docs/phref_2025_reprocess_attribution_results.md`).
  That is a correlation, with a slope of 2.1 that isn't explained, and no controlled
  test exists, because I14 can't run on 5.4 at these dates. Nothing yet says how a
  velocity spanning both series should treat it.
- **Whether Bernese 5.4 can process the 1990s data we hold.** Its tables and
  fiducials reach back that far, and about 11,600 1990s RINEX files are on gps3,
  but nothing has been run. `docs/project_documentation/legacy_1996_pilot_plan.md`
  is the proposed test.

- **Whether to update the CONFIG and REF files that differ from AIUB's.** On 2026-11-06 five
  of the eleven compared differ: `SAT_2026.CRX`, `SATELLIT_I20.SAT`, `SAT_GNSS.CRX`, `DATUM.BSW`
  and `ANTENNA_I20.PCV`, some unchanged here since 2024. Updating them changes results for days
  already solved, so it should happen at a boundary and be recorded, like the 2026-09-02 binaries
  (§2). Nothing has been measured about what they'd change. `bernese-update-products` reports them.

- **Whether flagged outliers are excluded from the published velocity fit.**
  Two documents record this as decided on 2026-08-13 in favour of excluding:
  `velocity_outlier_policy_delta.md` ("publish the `exclude_outliers=True`
  column") and `automation_stages.md` stage 3 item 1, and
  `analysis.estimate_velocity` defaults to `exclude_outliers=True` on that
  basis. **Evidence that it is open:** the project lead's written brief for
  the console's status API (2026-11-04, the request behind the PR that added
  `timeseries/status.py`) states that "whether a confirmed outlier is excluded
  from the velocity fit is an open team decision" and asks for record-only as
  the default. That is a statement from the decision owner, not a measurement;
  nothing new was measured. Supporting it, the same `automation_stages.md`
  lists "silently removing, correcting, or excluding data" as out of scope,
  which an automatic exclusion arguably is, so the two 2026-08-13 records are
  not consistent with each other either.
  Until it is settled, `timeseries/status.py` (the console's read-only status
  API) defaults to **record only**, which is `exclude_outliers=False`, the
  setting that reproduces PHIVOLCS' published velocities. It supports both
  modes and echoes which one produced its numbers. `analysis.py`'s default is
  unchanged, so the two currently disagree **on purpose**. When this closes,
  align them and move this entry to §3.

- **No solution reaches TimescaleDB.** Steps 2–3 of the designed flow are
  aspirational.
- **Which ambiguities were wrongly fixed on DOY 036, and why that day.**
- **The field-ops server holds zero logsheets** while a handset holds three
  marked `synced`. Cheapest check: is the deployment still pointed at the same
  Neon DB as 2026-08-20, when the password was rotated?
- **The stage-1 `.exe`s are unverified** as builds of the Python we hold.
- **Which of three inversion methods** — grid search, bootstrap, MCMC — PHIVOLCS
  adopts for good. (PR #139, finding 5.) **Interim answer since 2026-12-23 (§3):**
  grid search with a bootstrap, MCMC later. `inversion_method_decision.md` holds the
  evidence. Open until the team meets in January 2027.
- **The network size at which cluster partitioning becomes necessary.** GSI
  partitioned at ~1,240 and never states a threshold. Until it is known, "~107
  is well below 1,240" is an argument from distance, not from a limit. Lead:
  時報 **103** (2004) §1.3.1「GEONETの定常解析戦略の変遷」(畑中雄樹) — retrieval
  method in `docs/external-sources/README.md`.
- **PHNAT (102 stations) is still not diagnosed, but is now sizeable.** The
  parameter count was measured 2026-09-01: ~30 explicit parameters per station.
  102 stations therefore needs **~3060**, which exceeded the then `MAXPAR`
  3000. **MAXPAR is now 6000 (2026-09-29)**, so that blocker is gone; the
  metadata fixes and a re-attempt remain. (The withdrawn estimate turned out to be
  right; the *method* that produced it was not, and the withdrawal stands as a
  correction of method, not of number.)
- **LGYE shows intermittent East excursions up to 76 mm in 11 of 53 weeks of
  2025**, alternating in sign, ceasing after mid-July. Not deformation (sign
  alternates) and not metadata (records are complete). Cause unestablished.
- **Seed the diagnostic knowledge base from the AIUB FAQ's 11 error entries** —
  re-derived and re-worded, not copied: AIUB state no licence, so default
  all-rights-reserved applies. See `external-sources/README.md`.
- **Can PHIVOLCS' seismic catalogue be joined to the VADASE `.rtl` archive by
  time and station?** This is the blocker for any learned artefact/seismic
  discriminator, and it is a *data* question, not a modelling one. 46 MB of
  real 1 Hz `.rtl` exists but is unlabelled; the event catalogue's 88 offsets
  are daily coordinate offsets, not waveform events. Settle this before writing
  model code — if the join is impossible the idea should be dropped, not
  approximated. See `bpe_orchestration_design.md` §4c.
- **Stations per GEONET cluster** (~190 implied across 5 clusters, no stated
  rule) and **how many form the backbone** ("数点ずつ" — a few from each).

---

**Source tags** used above — `[NAK09]`, `[KOT09]` — resolve in
[`docs/external-sources/README.md`](external-sources/README.md), which records
what was taken from each paper, the licence it is redistributed under, and the
extracted text with its sha256.

---

## 7. Maintenance

- **Add an entry the moment a question is closed**, in the same change that
  closes it. Entries added later are guesses about what was decided.
- **Every entry needs the evidence and the date.** An entry that says only
  "settled" is unusable in six months.
- **Move entries out of §6 when they close**, and into §5 when a document goes
  stale rather than deleting the claim — knowing what the old docs *say* is what
  stops the next person believing them.
- **Name the symbol, not the line number.** Line numbers are the first thing to
  rot in this repository; `CLAUDE.md` says so explicitly and it is right.
