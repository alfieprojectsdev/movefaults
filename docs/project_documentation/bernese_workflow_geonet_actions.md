# What the GEONET research changes in `services/bernese-workflow`

**Date:** 2026-08-20
**Source:** `geonet_bernese_strategy_research.md` (verified brief) and the
co-authored SATREPS papers surfaced with it.
**Companion:** `bernese_orchestrator_r740_readiness.md` (tasks A–L),
`bernese_orchestrator_r740_gaps` [MEM].

**Updated 2026-12-23** after five more papers were read in full (brief §11): new
§2.4, two real-time items in §3, and a correction to §1.1.

This is the engineering half of the research. Every item below is tied to a
specific file or panel, and marked with whether it needs the R740.

---

## 0. The one conceptual correction

**`v_clu` / `v_clufin` are *compute* clustering. GEONET's clusters are *network
architecture*. These are different axes and the codebase currently only has the
first.**

`pcf_context.py` carries:

```python
v_clu: str = "10"      # files per parallel processing cluster
v_clufin: str = "A"    # final-solution clustering mode in GPSCLU
```

with a comment noting `"A"` produced "ONE giant single-core solve on the full
network", and readiness task K is to tune it against `USER.CPU` maxjobs. That is
correct and remains the biggest R740 performance lever
(`bernese_orchestrator_r740_readiness.md` §2.4: *"Without it, 270 stations/day
is infeasible"*).

What GEONET adds is a **second, independent** question that no amount of
`V_CLU` tuning answers: *which stations anchor which sub-network, and how do
sub-network solutions recombine into one national set?* GSI's answer at ~1,300
stations was a **backbone cluster + regional clusters** with basic/additional
station roles, and F5 later added **global network processing** alongside the
domestic solution.

**Action:** treat these as two tracked concerns, not one. Tuning `V_CLUFIN` is
a performance task. Designing a backbone/regional station hierarchy is a
*datum and network-design* task that changes what the solution means, and it is
not yet on any list. Neither blocks the other.

**Precedent already exists in Philippine work.** [Ohkura et al. 2015] processed
PHIVOLCS campaign data hierarchically: PIMO tightly constrained → **NMMB**
chosen as the Mindanao reference *because it had the longest observation period*
→ further site pairs chained by observation overlap. That is a backbone/regional
architecture in miniature, on our own data, with a stated selection rule.

---

## 1. Do now — no R740 required

### 1.1 Make the fiducial set part of the provenance record
**Files:** `campaign_builder.py`, `orchestrator.py`; see
`provenance_record_design.md`.

`ADDNEQ2.INP` resolves its datum from `FREESTA_F = ${P}/PHIVOLCS\STA\REF190110.FIX`
[REPO]. That file is **not in this repository**, and the project's own records
disagree about its contents — a 12-station list in `docs/session-logs/session_log_20260226.md`, a
nine-station set in `T420_REPLY_20260805b.md`, and one run logging "6 fiducials
accepted" in `docs/session-logs/session_log_20260626.md`.

A solution's datum is the least reproducible thing about it, and right now the
run does not record which fiducials defined it.

**Change:** at campaign build, read the resolved `.FIX` file, and record into
the provenance record: the filename, its content hash, and the station list it
contained. Fail loudly if it cannot be resolved rather than letting BPE fall
back silently.

> **Correction, 2026-12-23: written, but not in use.** `fiducial_set.py` (GEO-001,
> PR #112) resolves the file and records its hash and stations, and is tested. No
> run calls it: nothing in `services/` or `scripts/` outside its own tests imports
> it. Runs still don't record their datum. **Calling it when a run starts won't
> work:** the live `R2S_FIN/ADDNEQ2.INP` names the placeholder
> `./DUMMY/STA/REF_19800060.FIX`, which BSW replaces with each session's own
> `STA/REF_<yyyyddd>0.FIX`, and the function raises on a file that isn't there.
> HELMCHK (PID 513) can also send the solve back to 511 with fewer stations. So
> read each session's `REF_*.FIX` after its solve, before the campaign is cleaned
> up, and write one ledger entry per day.

> Bonus, already known: that path contains a Windows separator
> (`PHIVOLCS\STA\`), the same class `panel_sanitizer.py` exists to fix. Worth
> confirming the sanitizer covers `FREESTA_F`, not only the paths in gap #8.

### 1.2 Resolve the mapping-function inconsistency

> **SETTLED 2026-08-24 — measured, not argued. It does not matter.**
>
> Reprocessing 2025 DOY 121 with the three ambiguity panels set to `WET_GMF3`
> gives a **bit-identical** solution: the whole SINEX diff is four run-timestamp
> lines. The intermediate QIF output is identical too.
>
> The reason is that those panels do not estimate a troposphere — they
> *introduce* one from the float solution's `.TRP` and estimate only clock
> parameters. With no zenith delay estimated, `MAPPNG` has nothing to act on.
> It is a dead field there. The final panel, by contrast, estimates 870
> site-specific troposphere parameters, so `MAPPNG` is live there.
>
> **Close this as cosmetic** — and record it as *"the field is inert"*, not as
> *"GMF3 was chosen"*, or a later reader will infer an evaluation that never
> happened. Full evidence: `geo002_mapping_function_result.md`.



> **Correction, 2026-08-24 — the table below is measured from the wrong tree.**
>
> The panels quoted here come from `config/bernese/gpsuser52-luzon/OPT`, which
> is PHIVOLCS' **5.2** set. The live 5.4 tree the R740 actually runs
> (`/home/gps3/GPSUSER/OPT`) differs on the two panels that matter:
>
> | panel | doc / declared | **live 5.4** |
> |---|---|---|
> | R2S_EDT (float) | `WET_GMF` | **`WET_GMF3`** |
> | R2S_FIN (final) | `WET_GMF` | **`WET_GMF3`** |
>
> `WET_GMF` and `WET_GMF3` are both valid 5.4 cards and are different
> functions — GMF is the 2006 Global Mapping Function, GMF3 its GPT3/VMF3-era
> gridded successor. **Every LUZON solution produced on the R740 used GMF3**,
> the 30-day 2026-08-06 run included.
>
> GEO-003's drift test (`test_pcf_context.py`) compares the declared table
> against the same 5.2 files the table was read from, so it could not have
> caught this and never fired. A guard pointed at the wrong tree reads exactly
> like a guard.
>
> This does not change §1.2's conclusion — the ambiguity panels still disagree
> with the float/final panels, which is the point. It changes what "make them
> agree" means: the target is **`WET_GMF3`**, not `WET_GMF`. Being measured by
> `scripts/run_gmf_comparison.sh`.


**Files:** `config/bernese/gpsuser52-luzon/OPT/*/GPSEST.INP`

Measured across the panels [REPO]:

| Panel | `MAPPNG` | `NUMPAR` | `NUMGRD` |
|---|---|---|---|
| R2S_EDT (float) | `WET_GMF` | 02:00:00 | 24:00:00 |
| **R2S_FIN (final)** | `WET_GMF` | **01:00:00** | 24:00:00 |
| R2S_QIF / L53 / L12 | `WET_NIELL` | 02:00:00 | 24:00:00 |
| R2S_AMB (MW) | `COSZ` | 02:00:00 | — |

`COSZ` for Melbourne-Wübbena is unremarkable. The **`WET_GMF` vs `WET_NIELL`
split** between the final/float steps and the three ambiguity-resolution steps
looks unintentional — project memory records GMF as the PHIVOLCS standard, which
the ambiguity panels do not follow.

**Change:** decide deliberately, then make the panels agree — and once decided,
template it (§1.3) so it cannot drift again.

**Do NOT shorten the troposphere interval** (*the zenith delay; F5 turned out to be
hourly too. Gradients are a separate question, §2.4*). F5 reports that shortening drove
its accuracy gain, but POGF's final solve is **already hourly**, shorter than
the 3-hourly interval GSI used on PHIVOLCS' own Mindanao data [TOB15]. The
research says POGF is already on the right side of that finding. An earlier
draft of the brief recommended shortening; it was wrong.

### 1.3 Template the troposphere block in `PCFContext`
**File:** `pcf_context.py`

`PCFContext` templates the reference frame, sampling, HOI file, constellation
and clustering — but **not** the mapping function or parameter spacing, so those
live only as literals in six panel files and drift independently (§1.2 is the
evidence that they already have).

**Change:** add `v_mappng`, `v_numpar`, `v_numgrd` (or the panel-templating
equivalent), defaulting to the current values so the change is inert until
someone chooses otherwise. This is what makes an F5-style comparison a config
change instead of a hand-edit across six files. `WET_VMF` / `DRY_VMF` are
already available as `MAPPNG` cards, so no software change is needed to try VMF.

### 1.4 HELMCHK residual → provisional-solution gate
**New file:** `helmchk_qc.py`, mirroring the existing `codspp_qc.py`

`bernese_bpe_phases` [MEM] already identifies PID 513 HELMCHK as "a secondary
seismic sensor — if a reference station fails Helmert, it may indicate it moved"
and says the orchestrator "should flag this for human review". Nothing
implements that.

GSI's practice gives the missing half: a **stated threshold** triggering a
deliberate freeze, not an automatic recompute. Their criterion was 2 ppm
estimated strain, suspending survey data for 438 control stations until a
revised datum was published.

**Change:** parse HELMCHK residuals; above a configured threshold, mark the
session's solution **provisional** in the provenance record and refuse to feed
it to velocity estimation until a human clears it. `codspp_qc.py` is the pattern
to follow — same shape, different extractor.

This is the code half of the governance procedure the brief recommends
adopting; the threshold value itself is a PHIVOLCS decision, not an engineering
one.

### 1.5 Record coseismic offsets as first-class run inputs
**Files:** `campaign_models.py`, `campaign_builder.py`

[TOB15] removed the 2013 Bohol (Mw 7.1, 15 Oct 2013) coseismic offsets before
fitting velocities — manually, as a processing step outside the daily chain.
POGF has an event catalog at `docs/bern52/phivolcs-scripts/event-catalog/offsets`
and `velocity_pipeline` [MEM] notes the offsets file must be applied before
`vel_line_v8.m`.

**Change:** make the offset catalog an explicit, versioned input to a campaign —
recorded in provenance with its hash — rather than a file someone remembers to
apply downstream. Same argument as §1.1: the correction applied is part of what
the numbers mean.

---

## 2. Needs the R740 — which is available now

> **BRN-001 is DONE** (2026-07-29): Bernese 5.4 verified on the R740, and LUZON
> reprocessed 30/30 days unattended on 2026-08-06 at 5m33s/day. Nothing below is
> gated on hardware; it is gated on someone doing it. An earlier draft of this
> document and of the research brief both repeated a stale memory that BRN-001
> was still open.

### 2.1 Finish readiness task K with the right mental model — **actionable now**
Tune `V_CLUFIN` / `V_CLU` against `USER.CPU` maxjobs (`cpu_config.py`). Unchanged
by this research except for §0's warning: this is a **performance** fix. If
270 stations/day still does not fit after tuning, the next lever is
architectural (§2.2), not another knob.

**There is now a baseline to measure against:** the 2026-08-06 LUZON run,
30/30 days in 2h47m, 5m33s/day. Any clustering change can be scored against that
number rather than against an impression. `bernese_orchestrator_r740_readiness.md`
§2.4 measured ~40 min of a ~2 h daily run inside PID 502 alone on the T420 — the
equivalent measurement on the R740 is the first thing to take.

### 2.2 Evaluate a backbone/regional network architecture
Only worth designing once there is a machine to measure it on. Inputs: GEONET's
backbone/regional model, Ohkura's PIMO→NMMB→overlap-chained precedent, and
whatever GSI answers about cluster sizing and recombination (enquiry Q1).

### 2.3 A rapid tier — **corrected 2026-08-24: the consumer exists**

This section said *"POGF has no consumer for that yet. Revisit only if one
appears."* **That was wrong.** PHIVOLCS already runs a rapid tier — by hand,
staging ultra-rapid and rapid ephemerides manually after major earthquakes, a
practice going back to at least 2013.

The error is worth naming because it is a repeat: the conclusion was drawn from
surveying the codebase and finding no consumer, when the consumer was a manual
workflow that no document records. An absence of evidence read as evidence of
absence — the same shape as the troposphere drift test that guarded the 5.2
tree and therefore never fired.

So the question is not *"should we build a rapid tier?"* but *"should the rapid
tier already being run by hand be automated?"*

**Why it fits the mission.** The tiers differ in orbit quality, and that maps
onto which question each can answer:

| tier | orbit error | latency | answers |
|---|---|---|---|
| Final (today) | ~2.5 cm | ~2–3 weeks | interseismic velocity, mm/yr |
| Rapid | ~2.5 cm | ~1 day | the same, sooner |
| Ultra-rapid | ~5 cm (predicted half) | hours | **coseismic offset, cm to m** |

A coseismic offset from an M6.5+ is tens of centimetres against a ~5 cm orbit
error. The rapid tier is *scientifically adequate for the question asked at that
moment*, even though it is not adequate for velocity work, where a 2 cm
systematic competes with a ~40 mm/yr signal. Matching tier to question is the
design, not a compromise.

**The strongest argument is when the manual step runs.** It runs after a major
earthquake — under time pressure, out of hours, feeding hazard assessment.
Every manual step this project has examined has carried a defect (the discarded
outlier mask, the out-of-order catalog records, the empty `2024/` directories),
and all of those were found in calm conditions. Automating the routine path
saves time; automating the emergency path removes a failure mode from the moment
it is least affordable.

**Cost is lower than it looks.** `V_ORBDIR` and `V_ORB` are already PCF
variables, so the BPE chain does not change — `COD0OPSFIN` → `COD0OPSRAP` /
`COD0OPSULT` is a substitution. The work is: parameterise
`fetch_igs_products.sh` (it hardcodes `AC="IGS0OPSFIN"` and `COD0OPSFIN` in six
places), add a PCF variant per tier, and add a driver.
`scripts/run_gmf_comparison.sh` is the working pattern for a variant tier
— variant PCF, variant driver, variant `V_RESULT`.

**Capture the manual procedure before automating it.** It encodes decisions —
which stations, how long to wait for coverage, what to do when the ultra-rapid
window only partly covers the session. Automating before writing it down bakes
in choices nobody can later explain. Same argument as the `offsets` catalog.

**The design hazard that matters most: tiers must be distinguishable in the
output.** GEONET names them Q3/R3/F3 for a reason. A rapid solution landing in
`SOL/` under the same `FIN_` prefix as a final one gives a coordinate series
that silently mixes accuracy tiers, and a 2 cm orbit-quality difference then
appears in the time series as a step with no physical cause — the reprocessing
artefact of `provenance_record_design.md` arriving by another route, and equally
indistinguishable from a real offset by statistics alone. So: separate
`V_RESULT` per tier, tier recorded in provenance, and **velocity estimation
consuming Final only** unless someone deliberately decides otherwise. The rapid
tier answers "what just happened"; it must never quietly become an input to
"how fast is this moving".

**Against VADASE, which it does not duplicate.** `vadase-rt-monitor` gives
real-time displacement at a single station, seconds after the event. A
Q3-equivalent gives a network-adjusted coordinate solution across all stations,
hours later — the consistent offset *field* one would publish or invert for a
fault model. The gap between "seconds, one station" and "three weeks, whole
network" is exactly what Q3/R3 fills.

**Sequencing:** a real ticket, not "on demand". Best placed directly after §1.4
(the HELMCHK gate) — both are earthquake-response capabilities and they share
the "flag it for a human" plumbing.

### 2.4 Compare 3-hour gradients with 24-hour ones (GEO-007)

F5's GEONET step estimates troposphere gradients every 3 hours. gps3's final step
does so every 24 (`NUMGRD` in the live `R2S_FIN/GPSEST.INP`, and `GRD_RDT` in
`R2S_FIN/ADDNEQ2.INP`). It is the one troposphere setting where the two differ
(brief §11.1).

**Do:** run the same days both ways and compare day-to-day scatter with
`scripts/coord_repeatability.py`. `scripts/run_gmf_comparison.sh` is the pattern:
a variant panel set and process file, and a separate result folder.

- **Change both files.** ADDNEQ2 has its own gradient spacing, and at 24 hours it
  could combine the 3-hour values away. Then the test would show no difference for
  the wrong reason. Check the number of gradient parameters in the output.
- **Watch the parameter limit** (`docs/bernese_maxpar_limit.md`): 4.5 times as
  many gradient parameters per station (18 a day instead of 4: north and east at 9
  epochs instead of 2).
- **Use at least a month, and a wet season one.** That is when gradients should
  matter most here.
- Keep 24 hours unless the scatter clearly improves. A change of setting part way
  through a series needs the whole series reprocessed.

---

## 3. Not `bernese-workflow` — but downstream of it

**Semi-dynamic datum correction model.** The highest-value idea in the research
(brief §4.3). It is a *product* built on the velocity output, not a change to
the processing chain — closer to `pogf-geodetic-suite/timeseries` than to this
service. Scope separately once the routine pipeline is stable.

**VADASE: require several stations to agree (GEO-008).** `vadase-rt-monitor` alarms
when one station's horizontal velocity passes 15 mm/s, the same limit everywhere.
RAPiD, the method behind GSI's REGARD, needs several stations at once and sets each
limit from that station's own quiet-time noise. The evidence from our own captures
is in the brief, §11.2.

- **Test it on files first.** No live change is needed for that. The ten-station
  Sarangani capture tests the rule both ways: it must detect the earthquake, and stay
  silent in the 37 minutes before it. **TUA2 can't test the multi-station part:** it is
  one station, so any rule that needs two rejects it, however bad its limits are. Use
  it only to check the per-station limit. 37 minutes is too short to give a false-alarm
  rate; that needs longer captures from several stations over the same hours.
- **Allow for travel time.** The four Sarangani detections spread over 71 seconds
  across 196 km, so "at once" has to mean a window that fits the distance.
- **Don't replace the single-station alarm yet.** Only four stations are configured
  (PBIS, BOST, BTU2, PAPI), and PAPI is at the other end of the country. With so few,
  a real event near one station could be held back. Mark an alarm as "one station" or
  "confirmed by others" until more are connected.
- **Quiet-time limits need verified quiet time per station**, which
  `vadase_threshold_evidence.md` says is still missing.

**Real-time positioning: never depend on one correction stream (GEO-009).** REGARD's
PPP failed in a 2025 M7.5 because its single orbit and clock stream had stopped. The
in-house streaming software is not in this repository, so this is a requirement to
pass on to it, not a code change here:

- take orbits and clocks from at least two independent providers, and switch when
  one stops;
- raise an alarm when a stream goes stale, long before an earthquake needs it;
- record which stream each solution used.

---

## 4. Summary

| # | Change | File(s) | R740? |
|---|---|---|---|
| 1.1 | Fiducial `.FIX` set into provenance (hash + station list) — **module written, no run calls it** | `campaign_builder.py`, `orchestrator.py` | No |
| 1.2 | Resolve `WET_GMF` / `WET_NIELL` panel inconsistency | `OPT/*/GPSEST.INP` | No |
| 1.3 | Template troposphere block (`MAPPNG`, `NUMPAR`, `NUMGRD`) | `pcf_context.py` | No |
| 1.4 | HELMCHK residual → provisional-solution gate | new `helmchk_qc.py` | No |
| 1.5 | Offset catalog as versioned campaign input | `campaign_models.py`, `campaign_builder.py` | No |
| 2.1 | `V_CLUFIN`/`V_CLU` tuning (readiness task K) | `pcf_context.py`, `cpu_config.py` | R740 **available** |
| 2.2 | Backbone/regional network architecture | design task | R740 available |
| 2.3 | Rapid tier — **consumer exists, run manually today** | `fetch_igs_products.sh`, PCF variants | R740 available |
| 2.4 | Compare 3 h with 24 h gradients (GEO-007) | variant `R2S_FIN` panels, PCF variant | R740 available |
| 3 | VADASE: several stations must agree (GEO-008) | `vadase-rt-monitor`, replay first | No |
| 3 | No single correction stream (GEO-009) | in-house streaming software, outside this repo | No |

**Explicitly not doing:** shortening the zenith delay interval (already hourly,
the same as F5), and adopting GEONET's single-fixed-station datum
(POGF's multi-station minimum constraint is the stronger design).
