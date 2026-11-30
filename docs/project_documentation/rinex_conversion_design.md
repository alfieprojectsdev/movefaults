# Raw to RINEX conversion on gps3: design

**Status, 2026-11-30:**
- **Step 1 is built:** the command-line tool, `rinex-convert`
  (`pogf_geodetic_suite.conversion.raw_to_rinex`).
- **Not built:** the console page and the holding and acceptance step.
**Scope:**
- **Continuous stations first.** These are section 4.4 of the BSW 5.2 work
  instruction.
- **Campaign data later.** Sections 4.2 and 4.3 wait on the digital logsheet,
  as before (`docs/SETTLED.md` section 3).

## Why now

`docs/SETTLED.md` kept raw-to-RINEX conversion unported. The scripts' prompts
ask for things a person reads off a paper field logsheet: site, antenna type and
height. Porting the scripts would therefore automate the wrong half.

That reason holds for campaign data. It does not hold for continuous stations:
- **No logsheet values are needed.** The work instruction sets a continuous
  station's antenna height to 0 (section 4.2.1). The interactive script,
  `continuous_v6.py`, asks only for the operator's initials, the site name and
  the file extension. It always passes `-O.pe 0 0 0`.
- **The receiver and antenna are already recorded.** They are in the STA, which
  the 5.4 run checks every RINEX header against.

The Linux tools were the other unknown, and they work. Tested on 2026-11-30 on
gps3, on copies of two raw files from the archive:

| Raw file | Command (the work instruction's) | Result |
|---|---|---|
| Trimble NetR9 `.T02`, PIVS | `runpkr00 -g -d`, then `teqc -tr d ... -tbin 1d PIVS` | `.tgd` written, then `PIVS1990.11o`: 2011 DOY 199, 15 s, the receiver read from the file. teqc also warned: *"translation ... may have started with GPS week 2447 rather than 1645 (try using '-week 1645' option)"* |
| Leica GRX1200PRO `.m00`, APAR | `teqc -lei mdb ... -tbin 1d APAR` | **Two** RINEX files from one raw file: `APAR0550.20o` (2,880 epochs) and `APAR0550.21o` (2,690 epochs), a year apart, with teqc reporting a 31,536,030 s gap. Traced below |

Both were traced on 2026-11-30. Neither turned out to be a fault in the
file, and neither needs a person once the tool handles it.

**The Trimble warning is teqc's guess, not the data.**
- **Where the warning comes from.** Without a hint, teqc starts from the
  current GPS week, 2447 in November 2026. It warns on every old Trimble file,
  and an NetRS file of ISAB from 2016 gets the same warning. Its dates were
  right in both cases.
- **Why a hint isn't the answer.** teqc obeys `-week N` without a warning even
  when N is wrong. ISAB given week 1876 comes out dated 22 December 2015, ten
  weeks early.
- **What can be checked instead.** The broadcast ephemerides in the same raw
  file stay dated 1 March 2016 whatever week is given. They are an independent
  date reference inside every raw file.

**The Leica file holds two real days, and the 5.2 scripts lose data on files
like it.**
- **Two real days.** The receiver reused the name `APAR055a.m00` a year later
  and appended to it. The file's ephemerides are dated 2020-02-24 and
  2021-02-24, and its 2020 day is identical, observation for observation, to
  the team's `APAR0550.20d` in the datapool.
- **The data loss.** The team's `APAR0550.21d` holds 98 epochs. Those are only
  the second raw file of that day, `APAR055x.m10`. The two raw files together
  hold 2,788.
- **Why it happens.** `continuous_v6.py` calls teqc once per raw file with
  `-tbin 1d`, so the second call overwrites the first one's daily file.
- **How far it goes.** Across that folder (450 raw files, 2019 to 2021), all
  89 days held in two raw files are short in the datapool, by 124,751 epochs
  in all. All 672 days held in one file match. Other folders haven't been
  surveyed (`docs/SETTLED.md` section 6).

## What section 4 makes a person do today

1. Copy raw files into `Documents\<SITE>` on a Windows PC.
2. Run `runpkr00` (Trimble), via a `.bat` built from `dir /b` and trimmed by
   hand, or the script's menu.
3. Run `teqc` with a hand-typed site name.
4. "Review the headers of these files and edit any receiver or antenna
   information that is incomplete or incorrect."
5. When a file comes out with the wrong year, delete the RINEX and run
   `fixdatweek.exe` on the `.dat`/`.tgd` through another hand-built `.bat`
   (section 4.5). Then run step 3 again.
6. Upload the RINEX to the file server, where the 5.4 runs later fetch it.

Steps 4 and 5 depend on someone noticing. Nothing records which raw file, tool
version or person produced a RINEX file.

## The design

### 1. A command-line tool: convert, check, hold

`rinex-convert` (name provisional), in `pogf-geodetic-suite` next to
`qc/rinex_qc.py`. Converting isn't specific to Bernese.

**Input:** a station code and one or more raw files for it: Trimble
`.T00`/`.T01`/`.T02`/`.dat`/`.tgd`, or Leica `.mNN`.

**Steps:**
1. **Convert.** `runpkr00 -g -d` for Trimble raw, then `teqc` with the work
   instruction's options:
   - `-O.dec 30 -O.o MOVEFaultsProject -O.ag PHIVOLCS +C2 +obs + -tbin 1d`
   - `-O.mo`/`-O.mn` set to the station code
   - `-O.pe 0 0 0`
   - `-O.r` set to the logged-in person's initials

   Each raw file is first translated on its own, only to learn which days it
   holds. Each day is then written by **one** teqc call over every raw file
   that holds it, sorted by time, inside that day's window (`-st`/`-e`).
   Written this way, APAR 2021 DOY 055 has all 2,788 epochs. The joined day's
   epochs must equal the union of its pieces', or the day is held.
2. **Check each day's date** against two independent sources. This is built.

   | Check | What happens | Catches |
   |---|---|---|
   | Ephemerides in the raw file dated within a day of the observations | If none are, and at least 90% of the ephemerides fall in one GPS week, the file is translated again with that week and checked again: `corrected`. Otherwise `held` | wrong weeks of any size: the `fixdatweek` case, ISAB-style weeks-early files, a wrong `--week` |
   | The date in the raw file's name (a full date, or the day of year) within a day of the observations | `held` when it disagrees after any correction | a 1024-week error, which moves the day of year by about 228 days |
   | A raw file with no ephemerides | written, with a note that only teqc and the file name dated it | nothing; the CODSPP check after a run is the backstop |

   **Not built yet:**

   | Check | Blocking? | Catches |
   |---|---|---|
   | Receiver and antenna type in the header disagree with the station's STA row for that day | yes, unless the campaign allows header mismatches (as PHSUP does) | the "edit the header by hand" step, made a check |
   | No STA row covers the day | yes | the same rule the plan applies (#393) |
   | The day already exists in the datapool with different data | report both epoch counts | short days like APAR 2021 DOY 055 |
   | Fewer epochs than a threshold, or `teqc +qc` reports no usable observations | warning | empty and truncated files |
3. **Hold.** Write the passed days to a holding folder on gps3. Never write them
   straight to where a run reads. Each file is Hatanaka-compressed with
   `RNX2CRX`, which is in `~/BERN54/SCRIPT/EXE`, and gzipped. A file already
   in the folder is never replaced; the day is held instead. A rerun over only
   some of a day's raw files would otherwise put a short day over a whole one,
   the fault this tool removes. To convert a day again, remove its file first.
4. **Record.** `conversions.jsonl`, beside the output, gets one line for each
   day, written or held, as soon as the day is decided. It holds:
   - each raw file's sha256;
   - the output's sha256;
   - the runpkr00 and teqc versions and the exact teqc command;
   - who ran it, and when;
   - the status, with the reasons for a hold or a correction.

**A wrong GPS week is repaired from the satellites, not by judgement.** The
corrected week is the one the file's own broadcast ephemerides carry.
- **When the tool corrects:** only when the ephemerides agree on one week and
  the re-dated day then passes the file-name check.
- **When it holds instead:** when the evidence conflicts, for example a file
  whose ephemerides are split between two years.
- **What is recorded:** the log's `week` is the week used; the week first
  used is in the day's reason ("re-dated from GPS week ... to ...").

`rinex-convert --week N` sets the starting week. It is checked like any
other.

### 2. The console: a Convert page

**What the page does:**
- The operator picks a station and uploads its raw files, or picks them on
  gps3 (decision 2 below).
- The job runs on gps3, and the page shows each output day with its checks.
- Nothing becomes run input until a person presses **Accept** on the day. That
  moves the day from the holding folder to the RINEX folder the staging reads
  (decision 4 below). The acceptance is recorded with their name.

**Jobs:**
- **A new job kind is needed.** The run worker's queue knows `start`,
  `preflight`, `redo` and `stop` (`run_queue.KINDS`). Analysis jobs were decided
  on 2026-11-13 but aren't built. Conversion would be the first non-BPE kind.
- **It takes no BPE lock,** and it must not wait behind a year-long run. So it
  needs its own worker loop, or the worker has to run non-BPE jobs alongside
  the one BPE run.

**Rules it keeps:**
- **Who may convert:** only named operators can start a conversion, the same
  rule as Start.
- **Scheduling:** no cron (`docs/SETTLED.md` section 3). A person starts each
  conversion.

### 3. Campaign data, later

The campaign path adds the logsheet values:
- antenna type and serial;
- slant height, converted to vertical by the formula in `compute_ant-h.xlsx`,
  ported and tested;
- the session's start and end.

That waits on field-ops holding real logsheets. On 2026-11-06 it held none,
and `arp_height_m` is empty for every seeded row
(`field_ops_sta_reconciliation_design.md`). Until then campaign conversion stays
with the Windows scripts.

## Decisions before building

1. **Narrow the settled "not ported" entry to campaign data.** Done in this
   change, on the evidence above.
2. **Where raw files come from.**
   - **Uploaded through the console (recommended).** It matches today's
     workflow, where staff hold the raw files on their PCs. The NetR9 file
     tested, 15 s data starting at 08:44, is 1.5 MB.
   - **A folder on gps3 that a copy from the file server fills.** That is
     possible only if raw files reach the file server, which hasn't been
     checked.
3. **Output format.**
   - **RINEX 2 (recommended).** teqc writes only RINEX 2. It is what the 5.2
     runs and the archive use, and what `stage_year_obs.py --rinex2` already
     stages.
   - **RINEX 3.** gfzrnx needs a commercial licence for operational use.
     RTKLIB's `convbin` is BSD-licensed but untested here.
4. **Where accepted files go, and the system of record.**
   - The file server is the system of record. gps3 must not write to it, and
     `/srv/gnss-archive` is never edited.
   - So accepted files would go to a new folder under the DATAPOOL, for
     example `$D/RINEX2/<year>/`. That folder is passed to
     `stage_year_obs.py --rinex2`.
   - That makes gps3 hold RINEX the file server doesn't have. Should a day
     converted on gps3 also go back to the team for upload, and who does it?

## Before building

- **The cheap stage 1 checks** (`automation_stages.md` task 8): are
  `campv5.exe`/`campv6.exe` builds of the Python we hold, and what are
  `splname.exe` and `compress.exe`?
- **Test against a sample.** Run the CLI on a sample of continuous stations'
  raw files in the archive, against the RINEX the team made from the same days.
  The checks should hold the faulty days and pass the rest.

## Tests

The raw files are real station data and stay out of this public repository:
- **Checks and file naming** are tested on synthetic RINEX text, as the header
  validator's tests are.
- **Conversion itself** is tested end to end, in
  `tests/test_raw_to_rinex.py`, on the four raw files named there. Those tests
  run when `POGF_RAW_SAMPLES` names a folder holding the files (copies, on
  gps3) and are skipped elsewhere.

The tool writes run input, so its pull requests get the high-tier review.
