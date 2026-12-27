# Work instruction (draft): processing GPS data with the BSW 5.4 console

**Draft, 27 December 2026. Not yet reviewed by the processing team.** The main
path was tried on 27 December 2026 in a separate test copy of the console: raw files to
accepted days, a plan to solved days, one station's velocity, and a fault fit. **Stop**,
**Redo**, reservations, outlier decisions and the zips for the file server were not
part of that test.

This is a companion to the October 2025 work instruction for BSW 5.2
(`docs/bern52/Work_Instruction_ao20251030.docx`, called "the 5.2 work
instruction" below). It keeps that document's section numbers, so a step can be
looked up in both. For each step it says what you do instead when the
processing runs on gps3 with Bernese 5.4 and you follow it in the Bernese
processing console (`services/bsw-console`).

It describes the console as it is today, including what is not built yet. Where
a step still has to be done on gps3 from the command line, it says so and names
who does it.

**The screenshots use made-up data**: synthetic stations (`SYN1`, `REF0`), days and
run records, signed in as `demo`. They show what each page looks like, not any real
result. There are two exceptions: the protocol file on the Failure page is a real
captured failure kept as a test fixture, and the entries on the Known errors page
are the project's real list, with made-up counts. The fault on the Model page is made up
too, and lies in the open sea. `scripts/console_screenshots.py` retakes them when a
page changes. Each one shows what one page looks like, so they don't add up to one consistent run: a day can read differently from one image to the next.

## 1. Objective and scope

The objective is unchanged: one standard way to process GPS data, so results
are consistent and reproducible.

The 5.2 work instruction covers three tasks: data conversion (§4), Bernese
processing (§5) and time series (§6). The console covers §4 for continuous stations,
§5, and part of §6, including a first, interim fault model (6.4). **For campaign
stations, §4 is unchanged:** keep following the 5.2 work instruction for them.

Two roles appear below.

- **Processing staff** follow processing, check plans and results, read
  failures and record outlier decisions. They use the console in a browser and
  need no Linux. Those the maintainer names as **operators** can also start,
  stop and redo runs, reserve gps3, convert raw files and run fault models.
- **The 5.4 maintainer** looks after gps3: the campaign files, the products, the
  run worker and anything that needs the command line.

## 2. What is different on gps3

| | 5.2 work instruction | 5.4 on gps3 |
|---|---|---|
| Where Bernese runs | Each person's Windows PC | One Linux server, gps3. Nobody opens the Bernese menu program on it |
| How you see it | The Bernese menu, File Explorer, Notepad++ | The console, in a browser on any office PC |
| Campaign | One campaign, e.g. `PHIVOLCS`, selected in the menu | Configured campaigns (today LUZON, PHREF, PHDEN, PHPAR and PHSUP), picked in the console's header. Each day runs in its own working campaign (e.g. `LZY250360`), so several days run at once |
| Final coordinates | `F1_$YSS+0.CRD`, two-digit year (`F1_251520.CRD`) | `FIN_` with a four-digit year (`FIN_20251520.CRD`). The Day page shows the 5.2 name beside each 5.4 name |
| Frame and antenna model | IGS14, I14 | IGS20, I20, because I14 can't run on 5.4 at these dates. Coordinates and velocities from gps3 are not directly comparable with 5.2 results: the frame and antenna model both differ, and the size of that difference hasn't been measured for our stations |
| Orbits, clocks, ERP | IGS finals from CDDIS, or `FTP_DWLD` | CODE finals (`COD0OPSFIN`), fetched by the maintainer with `scripts/fetch_igs_products.sh` from a mirror, because the AIUB FTP server is blocked from gps3 |
| Starting a run | RUNBPE 1 and 2 panels | **Queue preflight**, then **Start**, on the console's Plan page, for operators (section 5). A run that skips steps, changes RNXGRA or uses another PCF is a maintainer task on the command line (see 5.6.1, step 5) |
| When a run fails | Open `$YSS+0_$PID_$SUBID.LOG` in the BPE folder | The console's Failure page names the step, script and program, and shows the known-errors entry |

## 3. Opening the console

Open `https://<gps3-address>:8443` in a browser on an office PC and sign in with
your personal login. Ask the maintainer for the address and your login.

The browser warns about the certificate the first time, because gps3 signs its
own; accept it for this address. If the page times out, your network may not be
allowed through gps3's firewall: tell the maintainer.

The header shows your name, and whether the BPE lock is held and by which run.
Anyone signed in can read every page and record outlier decisions. Only operators
can use **Start**, **Queue preflight**, **Stop** and **Redo**, reserve gps3, send and
decide on raw files on the **Convert** page, or run a fit on the **Model** page; for
anyone else the console refuses them. **The maintainer sets the operator list.**

The pages are **Campaigns**, **Convert**, **Inventory**, **Calendar**, **Runs**, **Plan**, **Known errors**,
**Station files**, **Time series** and **Model**. Pick a day on the Calendar and **Open this
day** for its **Day** page; **Failure** and **Redo** open from there.

**Station codes come with their place**, such as "ABUY Abuyog, Leyte", in lists, tables and
headings. Rest the mouse on a place to see the site's full name, or on a station on the map to
see its place. "Place not recorded" means nobody has given one yet: if you know the site, tell
the maintainer its town and province.

**Inventory** shows, per station and year, how many days have RINEX, how many were
processed, and which are waiting between the two.

**Campaigns** is the first page: where each campaign stands, year by year, and what
happened most recently.

![Campaigns page: LUZON with a halted run, its days by year as fixed, float, failed and not run, and a list of recent activity.](images/bsw_console/campaigns.png)

## 4. Data conversion (5.2 §4)

**For continuous stations, use the Convert page.** It replaces converting by hand on
your PC. It was tested on 27 December 2026 with real Trimble files from 19
stations (2014 to 2017, and 2021): every converted day has the same observations as the team's own RINEX. Leica
files were tested earlier, on fewer days. The page compares each day with the team's file, if
there is one, so look at that column before accepting.

1. Open **Convert** and choose the station's raw files, as they came from the receiver.
   One station at a time, at most 200 MB, which is about four months of 15-second data.
   Hourly files are joined into one day: choose all of a day's files together.
2. Give the station code and your initials, and choose the station file (`.STA`) to
   check the receiver and antenna against. Check the code against the place that appears
   beside it: every day is written under that code. If a file's name starts with another
   station's code, the day is marked. A name that starts with the receiver's serial number
   can't be checked, so make sure of those yourself.
3. Press **Send and convert**, and keep the page open until it says the files are stored
   on gps3: closing it before then stops the sending, and nothing is kept. After that you
   can close it. A few days convert in seconds; a few months take minutes.

   ![Convert page: the form for one station's raw files, a list with one conversion waiting for a decision and one decided, and two accepted days to upload to the file server.](images/bsw_console/convert.png)

4. Open the conversion from the list. Each day shows its number of epochs, what was
   checked, and how it compares with the team's file for that day. Read the notes under
   **Checks**. "Part of a day" means epochs are missing: a file may be missing or cut
   short in the copy, or the receiver was off. "Is named for" another station means the
   code may be wrong. Click the file name
   to download the RINEX and look at it.
5. Tick the days you want and press **Accept**. To turn days down, give a reason and
   press **Reject**. A decision can't be changed.

   ![One conversion: two days ticked to decide on, one held because its date is not confirmed, and the Accept and Reject buttons.](images/bsw_console/convert_days.png)

An accepted day is ready for the maintainer to stage into a campaign on gps3. A day
nobody has accepted is never used in a run.

**The raw files are never deleted.** gps3 keeps every raw file you send, unchanged,
also after it has been converted. Keep your own copy as you do today.

**A held day** was not written, and the page says why:

| Reason given | What to do |
|---|---|
| The date can't be confirmed, or is 1024 weeks early | Open **Convert the same raw files again**, and give the year the data is from |
| The receiver or antenna differs from the station file | Find out which is right. If the station file is, convert again with **Write the station file's antenna** ticked. If not, tell the maintainer |
| Anything else | Tell the maintainer, with the station and the day |

**Putting accepted days on the file server.** gps3 can't write there, so whoever sent
the raw files does this:

1. On the Convert page, go to **To upload to the file server**.
2. Under **New days**, download the station's zip, unpack it, and upload the files to
   the file server, in the folder where that year's files are. gps3's copy of the file
   server can be some days behind, so if the server already has a file for a day, don't
   replace it: ask whoever keeps the file server.
3. **Would replace a file already there** lists days the file server has with other
   observations. Ask whoever keeps the file server before replacing any of them.

A day leaves the list once it shows in gps3's own copy of the file server, which can be
some days behind.

**For campaign stations, nothing changes yet.** Their antenna heights come from paper
log sheets, which the field-ops logsheet app (`services/field-ops`) replaces. Convert
as the 5.2 work instruction says, then give the daily RINEX files to the maintainer to
put in gps3's DATAPOOL.

## 5. Bernese processing (5.2 §5), step by step

### 5.1 Installation

| 5.2 step | With the console |
|---|---|
| 5.1 Install BERN52, GPSUSER52, CAMPAIGN52, Perl, gzip, Hatanaka, FTPSSL | Nothing to install on your PC. BSW 5.4 is installed on gps3, and the maintainer looks after it |

### 5.2 Campaign setup

| 5.2 step | With the console |
|---|---|
| 5.2.1 Launch Bernese | Open the console (section 3) |
| 5.2.2 Edit list of campaigns | Not done by staff. Campaigns are set in the console's configuration (`BSW_CONSOLE_CAMPAIGNS`) by the maintainer. A new campaign is a maintainer task |
| 5.2.3 Select active campaign | Pick the campaign in the header. It is part of the page address, so two tabs can show two campaigns |
| 5.2.4 Create new campaign (NEWCAMP subfolders) | Not needed. The processing service builds each day's working campaign itself |
| 5.2.5 Session table | Not needed. Sessions are daily, and the service sets them |
| 5.2.6 Menu variables | Not needed. The Day page shows each day's date as YYYY MM DD, DOY and GPS week together |

### 5.3 Preparation of campaign files

The eight station files (STA, CRD, ABB, ATL, PLD, VEL, CLU, BLQ) still exist,
in gps3's DATAPOOL, and are still maintained by the maintainer. The console
shows them but does not edit them yet.

| 5.2 step | With the console |
|---|---|
| 5.3.1 Copy RINEX into `DATAPOOL\<campaign>` | The maintainer puts the files in gps3's DATAPOOL. **Plan** checks only the reference stations: a day with too few of them is left out, but it does not tell you whether a given station's RINEX is there. Ask the maintainer, and after the run check the stations in the solution on **Day** |
| 5.3.2 Set session | On **Plan**, choose the first and last day |
| 5.3.3 Copy RINEX from DATAPOOL to RAW | Don't. The service stages each day's files itself. On gps3, RAW is working space and may hold leftovers from earlier runs |
| 5.3.4–5.3.9 Create STA (RNX2STA), CRD and ABB (RXOBV3), ATL (GRDS1S2), PLD (EDITPLD), VEL (NUVELO), CLU (EDITCLU) | Maintainer task on gps3. Open **Station files** to see, for each station, which of the eight files list it and which don't, and codes that appear under two names |
| 5.3.10 BLQ from the Chalmers ocean-loading service | Still by email, because the service is external. **Station files** gives the lines to paste into the service's form for each station without a block, and **Check the reply** checks what comes back. The maintainer then merges it with `scripts/merge_blq.py`. The page also lists stations missing from the BLQ, and counts a block Bernese skips (its name line naming another station) as missing |
| 5.3.11 Copy the eight files into `DATAPOOL\REF52` | Maintainer task. On gps3 the reference folder is `REF54` |

![Station files page: one row per station, a tick for each of the eight files that lists it. NEW1 has a dash under BLQ and a note that ocean loading would fail.](images/bsw_console/station_files.png)

### 5.4 BPE setup

| 5.2 step | With the console |
|---|---|
| 5.4.1–5.4.2 Edit `PHIVOL_REL.PCF` variables (V_ATLINF, V_BLQINF, V_CRDINF, V_RNXDIR) | Not edited by staff. Each campaign has its own daily PCF (e.g. `LUZON_DLY`), derived and checked by the maintainer. **Plan** shows the PCF's steps |
| 5.4.3 RNXGRA thresholds: campaign 100/70/3, continuous 200/10/3 | **Plan** has an RNXGRA choice with the same two presets, for the record only: the preset in use is set in the RNXGRA panel, and the console doesn't change panels. **Start** refuses a plan that changes it. A run with the other preset is a maintainer task on the command line |

### 5.5 First BPE processing

Section 5.5 sets up a new campaign: first downloads, adding the IGS stations,
replacing the a priori coordinates. On gps3 all of it is a maintainer task.

| 5.2 step | With the console |
|---|---|
| 5.5.1 Run `FTP_DWLD` with every other script skipped | Not used. **Plan** checks the orbits, clocks, ERP, biases and ionosphere for the days that will run, and names the days missing each (the first ten). The maintainer fetches missing ones |
| 5.5.2 Run 001 R2S_COP to 099 DUMMY | Not done as a separate step. The service runs the whole daily PCF |
| 5.5.3 Update STA, CRD, ABB and CLU with the IGS stations | Maintainer task. Check the result on **Station files** |
| 5.5.4 Run the BPE to the last script | See 5.6.1 below |
| 5.5.4 note: Kill, then Reset CPU file | The console has no Kill button. **Stop after the current block** (operators) ends a run the console started, after the block of days in progress, and kills nothing. A run started from the command line is stopped there. A BPE that has to be killed is a maintainer task |
| 5.5.5 Check SAVEDISK outputs | Open the day on **Calendar**. The **Day** page lists the seven archived results with their 5.2 names, opens each in a viewer with search, and shows the stations in the solution, the stations dropped since the day before, and the HELMCHK RMS |
| 5.5.5 On error, open `$YSS+0_$PID_$SUBID.LOG` | **Why it failed**, on a failed day, opens the **Failure** page: the failed step (PID), script and program, the matching known-errors entry if there is one, and the log lines, with earlier attempts greyed out |
| 5.5.6 Replace the a priori CRD with the final one | Maintainer task. **Station files** shows what would change, station by station. Replacing the file from the console is not built |

### 5.6 Routine processing

#### 5.6.1 Daily BPE processing

This replaces 5.6.1.1 to 5.6.1.7.

1. Ask the maintainer to put new RINEX files in gps3's DATAPOOL (5.6.1.1).
2. Open **Campaigns**. Each campaign shows, per year, how many days are fixed,
   float, failed and not run, and its last run and that run's state.
3. Open **Calendar** for the campaign and year. Each day is coloured fixed,
   float, failed, running, queued, excluded or not run. An excluded day has no
   solution, and the latest run to mention it left it out: too little data, or listed
   by hand.

   ![Calendar page for LUZON 2025: one square per day, coloured by state, with a failed day selected and links to open the day or see why it failed.](images/bsw_console/calendar.png)

4. Open **Plan**. Choose the first and last day. The page checks the plan
   before anything runs:
   - which days will run, and which won't: too few reference stations, or
     already solved;
   - the products (orbits, clocks, ERP, biases, ionosphere), naming days that
     miss any;
   - the PCF steps, and whether the steps chosen leave any step waiting on one
     that won't run;
   - MAXPAR in each ADDNEQ2 option directory, beside the busiest day's station
     count. This is reported, not compared: a tick means the value was found,
     not that it is large enough.

   Fix or report anything it marks. "No results folder" means the campaign has never been
   run for that year: ask the maintainer to make the folder.

   ![Plan page: days and PCF on the left. On the right, the checks: 5 of 6 days will run with one short of reference stations, MAXPAR, WAITs and products, and Start off until a preflight finishes.](images/bsw_console/plan.png)

5. To run it, if you are an operator, first look at the board at the top of **Runs**
   (5.6.1a) to see who is using gps3. Then:
   - **Queue preflight** for the days. Start opens only after a preflight for
     exactly those days has finished OK in the last 7 days;
   - **Start**. The run worker on gps3 starts the run when the BPE lock is free.

   The preflight solves the busiest day for real, in about five minutes, and keeps the
   result. So for a single day the preflight is the whole run, and there is nothing left
   to start.

   The console only runs the campaign's daily PCF whole. It refuses a plan that
   skips steps, changes RNXGRA or names another PCF. For those, or if you are not
   an operator, use **Save plan**, which writes the plan to a file the maintainer
   can read, and ask the maintainer to run it. `bernese-run-year` takes another
   PCF with `--pcf`, but has no option to skip steps or change RNXGRA, and it does
   not read a saved plan: the maintainer works out how to run those.
6. Follow the run on **Runs**: days down the side, PCF step groups across, each
   cell not started, running, done or failed. The running or failed step's PID
   is named. Stopping the whole run after repeated failures (the circuit
   breaker) is shown with its counters.

   ![Runs page: a halted run with one day done, one failed at PID 513 and one not started, and the circuit-breaker counters.](images/bsw_console/runs.png)

7. When it finishes, check a few days on **Day** (5.6.1.7): the stations in the
   solution, any drops, the HELMCHK RMS, and the share of ambiguities resolved by
   each method.

   ![Day page: how the result was produced, its quality, its attempts, and the seven results with their 5.4 and 5.2 names.](images/bsw_console/day.png)

8. For each failed day, open **Failure**. If the error has a known-errors entry,
   follow its remedy. If not, report it to the maintainer with the day and the
   PID. **Known errors** lists every entry and how often it fired in the last 30
   days.

   ![Failure page: the failed PID, script and message, the known-errors entry with its remedy, and the protocol file with the error line marked.](images/bsw_console/failure.png)

   ![Known errors page: each entry's program, message, scope, whether it is established or proposed, how often it fired in the last 30 days and when it was last seen.](images/bsw_console/known_errors.png)

9. To run a day again, an operator uses **Redo this day** on its **Day** page,
   not deletion.
   In 5.2, a day is redone by deleting its F1 files. On 5.4 that replaces only 2
   of the day's 7 results, and later steps pick up the old ones by name. Redo
   lists every file that will move aside, needs a reason and the DOY typed in,
   and moves the files only when the job starts. If the redo fails, they come
   back.

   ![Redo page for a synthetic day: the seven files that will move aside, what happens if the redo succeeds or fails, and the form with a reason and the DOY typed in.](images/bsw_console/redo.png)

#### 5.6.1a Sharing gps3

gps3 processes one run at a time. The board at the top of **Runs** shows everyone who is
signed in the same picture:

- **Running now:** whose run it is, how many of its days are done, and an estimated
  finish once its first block of days is done. Early on, the estimate runs late.
- **Reserved:** who has said they will need gps3, for which dates and for what.
- **Waiting:** the queued requests. One that has waited 24 hours while gps3 was free is
  dropped without being run; time while a run holds gps3 doesn't count. Dropped
  requests stay listed for 7 days, so you can queue them again.

![The run board: nothing running, one reservation in force by another user, and one preflight waiting with its expiry time.](images/bsw_console/run_board.png)

To reserve gps3 for a long run, an operator presses **Reserve gps3**, gives the first and
last day (at most 14 days after the first) and says what it is for. Every operator with an
address on file is emailed. The one who made it, or the maintainer, can **Change** or
**Withdraw** it.

**A reservation is a notice; it doesn't block anyone.** While someone else's is in force,
**Start**, **Queue preflight** and **Redo** show it and queue nothing until you press
**Queue it anyway**. Talk to them first.

#### 5.6.2 Updating station information

Equipment changes are still entered in the STA file by the maintainer, with the
same rule as 5.2: a new line after the old one, with start and end dates,
spaces not tabs. On **Station files**, the equipment panel shows one station's
entries from the latest equipment report (`bernese-check-equipment`), which
compares the STA file with the field logsheets. The disagreement below is made up
for the test data, including the station it is shown on.

![Equipment panel for one station: receiver, antenna and radome in the STA file against field-ops, with the antenna marked different, and one visit with no STA row for its change.](images/bsw_console/equipment.png)

#### 5.6.3 Adding a new site, 5.6.4 Adding an IGS reference site

Maintainer task, following the 5.2 steps on gps3. Afterwards, **Station files**
shows whether the new station is in all eight files. A guided "add a site" in
the console is planned but not built.

#### 5.6.5 Updating the GEN folder

Maintainer task. It can't follow 5.2 as written, because the AIUB FTP server is
blocked from gps3. Not in the console. A nightly job compares these files with AIUB's
and tells the maintainer what differs. It doesn't replace them, because updating one
changes results for days already solved.

### 5.7 Manual download of external inputs

Maintainer task. gps3 uses CODE products (orbits, clocks, ERP and biases, all
from the one analysis centre) from a mirror of the AIUB data, through
`scripts/fetch_igs_products.sh` and a nightly job, instead of the CDDIS and AIUB FTP
downloads in 5.7.1. **Plan** shows which days are missing products.

The IGS reference stations are set per campaign. The 5.2 work instruction lists
twelve (5.7.2.3). The LUZON campaign uses nine, and only seven of them are on
both lists (`docs/bern52/workflow_automation_inventory.md`, Inventory E). Check
which list a campaign uses with the maintainer.

## 6. Time series (5.2 §6)

The console's **Time series** page runs the project's Python port of the
velocity computation, `pogf_geodetic_suite.timeseries`. It reproduces the
MATLAB results of `vel_line_v8_newvelduetooffset_v4.m`, the variant of
`vel_line_v8.m` held in this repository, to better than 5e-6 mm/yr on 161 of 165
velocity components (`docs/SETTLED.md` §2).

**It reads every year of the campaign as one series**, so a velocity comes from
the station's whole history in that campaign, as in 5.2. The buttons above the plot
jump to one calendar year; the velocities stay those of the whole series. A final
segment under the one-year minimum shows crossed out.

| 5.2 step | With the console |
|---|---|
| 6.1 Install Python and MATLAB; download the scripts and `offsets` from Google Drive | Nothing to install. The `offsets` catalogue is in this repository (`docs/bern52/phivolcs-scripts/event-catalog/offsets`). The page shows the catalogue's path and its sha256, so you can tell which version a result used |
| 6.2.1–6.2.3 Copy `F1_*.CRD` files, run `filter-fncrd.bat` | Not needed. The page reads the daily final CRDs from the `STA` folder of the campaign's result folder for each year, and uses only the stations each solution estimated |
| 6.2.4 `plot_v2.py`; enter the reference station (S01R) | Choose the **Reference station** on the map of the stations or in the list. Both hold every estimated station in the CRD files. On the map, press **Reference**, then click a station; a dashed ring shows the 5 degrees past which the page warns, and hovering over a station gives its distance. **Any campaign can start from any estimated station.** gps3 sets no default, so you choose one; where a default is configured, as in the demo screenshot below, the list marks it "(default)". S01R isn't required: 5.2 uses it by tradition, from the collaboration with Taiwan (IES-AS and NCKU), and 6.2.4.2 itself says the choice is not fixed. Changing it refits every station. As in 5.2, the reference's position is read from each day's own file, so its motion is subtracted, and a day without it gives no epoch for any station. **So the reference decides what a velocity is relative to.** 6.2.4.2 uses S01R for velocities relative to the Eurasian Plate; with a station in the Philippines they are relative to that station's own motion, so say which reference you used, and don't compare them directly with velocities against S01R. **For the axes, pick a nearby station.** East, North and Up are the reference's axes, so a far-away one, such as an IGS station, rotates a station's motion between them: for ALAB, about 0.4 mm/yr with PIMO, 1.1 degrees away, and up to 7.7 mm/yr with AIRA, 19.4 degrees away. The page always shows the distance, and warns above the plot when it is over 5 degrees. The numbers are not changed. **With S01R, expect this warning on nearly every station** (section 9, question 1, has the counts). It comes from the distance: East, North and Up are tilted the same way as in 5.2's own plots. It does not mean the run has a problem, and the velocities are computed from those axes as in 5.2. Check the campaign estimates S01R too: LUZON does only from January 2026, so with S01R its series starts there, and the page says how many days the reference is missing from |
| 6.2.5–6.2.6 Check the `123` file and the `offsets` file | Click a **Station** on the map, or choose it from the list. The page shows the offsets that apply to it, and whether each falls inside the series. **The page reads only the campaign catalogue. The continuous stations' list is now beside it in this repository (`offsets_continuous`), but the page doesn't read it yet (section 8).** A continuous station can show no offsets because they are missing, and its velocity is then fitted straight across any real step. Check those against `offsets_continuous` |
| 6.2.7 Run `vel_line_v8.m` | Shown for the station chosen. A plot of East, North and Up on one time axis replaces the JPG: epochs in the fit as dots, epochs the outlier rule flagged in orange, epochs left out of the fit for any other reason hollow, the fitted line for each segment, and the catalogue's offsets as dashed lines. Ctrl with the mouse wheel zooms, Shift with the wheel pans, dragging selects a span, and a double-click shows everything. Below it: the velocity of the final segment with its 1-sigma, East, North and Up, and the span it covers, with a note when the newest epochs are too few to fit, so the rate is the one before the latest event; then, for each segment between offsets, its start and end as decimal years, epochs, epochs in the fit, outliers and velocities. A final segment shorter than the minimum span (one year) is crossed out, because a rate from too little data means nothing |
| 6.2 note: horizontal only, usually | Unchanged. The page shows Up as well; read it with the same care |
| 6.3 Outlier removal: `outlier_input-site.py`, right-click, hand-edit PLOT files, re-run MATLAB | Click an epoch on the plot; a drag doesn't pick one. A small popup opens beside the point, with the rule's flag and any decision so far. A flagged epoch offers **Confirm outlier**, or **Keep it: not an outlier** with a reason. An unflagged one offers **Mark as outlier** with a reason. **Undo decision** takes a decision back. Recording closes the popup, so you can go straight to the next epoch; Escape, the close button or a click elsewhere closes it too. Each decision is kept with your name, the reference station and a hash of the day's CRD files, and no file is edited. Rings mark decided epochs. A dashed line and a row marked "not published" show the fit without the confirmed outliers. A decision made against another reference station, or on a day since reprocessed, is shown as such and not applied. The page's outlier mode stays `record`: flagged epochs are reported and kept in the fit. Decisions don't reach PLOT files or production plots; for those, keep using `tools/velocity-reviewer` |

The map opens on the stations near the middle of the network. The dashed ring is 5 degrees around
the reference, and stations outside it are orange. **All stations** also brings in
the far ones.

![Map of synthetic stations: the reference in black inside a dashed ring, blue stations inside the ring, and an orange selected station outside it, labelled with its distance from the reference.](images/bsw_console/station_map.png)

With a far reference, nearly every station is orange and the warning appears above
the plot:

![The map with a far-away reference to the north-east, its ring far from the other stations, which are all orange, and the warning above the plot giving the distance.](images/bsw_console/reference_warning.png)

**Velocity field.** Above the map, **Velocity field** draws every station's
velocity at once, for the reference you chose: 5.2's GMT velocity map, without GMT.

- **Horizontal** draws an arrow from each station. Its length is the rate: the
  scale arrow in the corner says how long 20 or 50 mm/yr is, and **−** and **+**
  change it. Arrows keep their length when you zoom the map. The thin ellipse at
  the tip is the 95% confidence region.
- **Vertical** draws a circle instead: red for up, blue for down, larger for a
  faster rate, and hollow when the rate is under twice its uncertainty, so not
  clearly different from zero.
- **A station with a hollow grey marker has no arrow.** Its final segment is under
  one year, or its newest epochs are too few to fit, so its rate isn't a velocity.
  The table under the map lists it struck through, with the reason.
- **Under the map:** what the arrows are relative to, the epochs covered, a table
  of every station (press a heading to sort, a station to open its series), and
  three files: GMT `psvelo`, GMT vertical rates and a CSV table. Each file names
  the reference station and the offsets catalogue in its header. The two GMT
  files write a station without a velocity as a comment line with the reason;
  the CSV keeps its row and gives the reason in its last column, `withheld`.

**Read it with three cautions.** The velocities are relative to the reference, not
ITRF: with another reference every arrow changes. The uncertainties are formal
(white noise only) and too small, by a factor of 2 to 11 in the literature, so an
ellipse is a lower bound. And orange stations are over 5 degrees from the
reference, where East, North and Up are tilted. A very wide ellipse means a
noisy or disturbed series: open that station and look.

![The map of synthetic stations with the velocity field on: an arrow and a small ellipse at each station, and a scale arrow in the corner.](images/bsw_console/velocity_field.png)

The page after a flagged epoch was confirmed: the ring on the plot, a line saying what was recorded, and a velocity row marked "not published" beside the one that counts.

![Time series page for a synthetic station: East, North and Up over three years with an earthquake step and one ringed outlier, a line saying what was recorded, and the velocity and segment tables.](images/bsw_console/time_series.png)

The popup on a flagged epoch, before anything is recorded:

![The plot with a popup beside one ringed epoch: the rule flagged it and no decision is recorded yet, with Confirm outlier and Keep it: not an outlier buttons.](images/bsw_console/outlier_decision.png)

Whether a confirmed outlier is left out of the published fit is an open team
decision (`docs/SETTLED.md` §6). The page names the mode it used so the numbers
can be read either way.

For a velocity map, the maintainer runs `scripts/make_velocity_field.py`, which
writes GMT `psvelo` input. It is not in the console.

### 6.4 Fault models (interim)

**This is an interim method, waiting for the team's review in January 2027. Don't quote
a result from it as a PHIVOLCS result.** The page says so too, as does the `result.json`
it writes.

The **Model** page estimates how fast a fault slips and how deep it is locked, from the
station velocities along one straight line across it (a profile). In 5.2 this was done in
MATLAB, outside the work instruction.

1. Open **Model** and choose the **Fault segment**. The published direction, locking depth
   and slip rate for it appear with their sources. They are from the literature, not
   fitted. **Another fault** has none: give a depth and a range you can defend.
2. Choose the campaign the velocities come from and the station they are **relative to**.
   Choose a quiet station with a long record. Its noise goes into every other station's
   error, so a different one can change whether anything can be fitted at all.
3. Type the longitude and latitude where the profile **crosses the fault**. The page doesn't
   supply this point: read it from a fault map, and write which map in the **Note**. If the
   direction is empty, use the direction of the fault trace plus 90 degrees.
4. Leave the half-width (30 km), the length (150 km each side) and the distance the fault
   may sit from the mapped trace as they are, unless you have a reason to change them.
   Every station inside is used. None can be left out because it fits badly.
5. Press **Check the stations**. Nothing is run yet. The page says which of these the
   stations could resolve:

   | The page says | What a fit does |
   |---|---|
   | The slip rate and the locking depth | Fits both. Needs at least 7 stations on the profile |
   | The slip rate but not the locking depth | Holds the depth at the value given, and fits the rate. Needs at least 6 |
   | Neither | Nothing: **Run the fit** stays off |

   Expect "neither" often. It means too few stations lie near this part of the fault, or all
   on one side of it. Changing the settings until a fit runs doesn't add information.

   ![Model page: the form for a made-up fault, twelve stations plotted by distance from the fault, and a line saying the slip rate and locking depth could both be resolved.](images/bsw_console/model.png)

6. If you are an operator, press **Run the fit**. The run opens on its own page and stays in
   the list under **Runs** on the Model page. It doesn't use Bernese, so it doesn't wait for gps3
   to be free of a processing run.

**Reading the result.** Read **Before using this** first, if it is there. Then, in
**Fitted models**:

- **Locked fault** is the answer: the slip rate, the depth it is locked to and, in
  brackets, the 95% range. A positive rate is left-lateral. "Held" beside a depth means it
  was given, not fitted.
- The row below it is the same fault with the regional trend left out (or added, if the
  answer has none). If the two rates differ much, the answer depends on that choice.
- **Creeping to the surface** and **No fault** are there to compare with. If their reduced
  χ² is about as low as the locked fault's, the velocities can't tell them apart.
- **Reduced χ²** well above 1 is a poor fit. The velocity uncertainties are too small
  (see the velocity field cautions above), which also raises it.

Under **Misfit at each locking depth**, a flat curve means the velocities can't tell one
depth from another. The velocities and settings used are kept with the run, and its files
can be downloaded at the bottom of the page.

![A finished run on the made-up fault: the table of fitted models, the stations with the locked and creeping curves, the misfit at each locking depth, and the stations used.](images/bsw_console/model_run.png)

## 7. What the console does not do yet

| | Where it stands |
|---|---|
| Cancelling a queued request | Not built. The run board lists them (5.6.1a), but one can be cancelled only on gps3 |
| Start with skipped steps, another RNXGRA or another PCF | Refused on purpose: the console runs the PCF whole. These stay on the command line |
| Editing station files, adding a site, replacing the a priori CRD | Planned (console stage 4). **Station files** is read-only today |
| GEN folder age against AIUB's | Not in the console. A nightly job emails the maintainer what differs (5.6.5) |
| Confirmed outliers leaving the published fit | Waiting on the team's decision (section 9, question 2). Today they change only the side-by-side fit |
| Steps after velocities | One profile with a locked-fault fit and bootstrap is on the **Model** page, as an interim method (6.4). Shallow creep above a locked part, a second fault on the same profile, MCMC and the published figures are still MATLAB. `matlab_to_gps3_guide.md` lists every MATLAB step and where it is done now |

## 8. Automation gaps beyond the console

The console is one part of a longer effort to remove manual steps from the
three tasks in the 5.2 work instruction. That effort is tracked in two
documents, both written by going through the 5.2 work instruction step by
step:

- `docs/project_documentation/automation_stages.md`: the three stages (§4, §5,
  §6), how far each is automated, and what is worth automating. Its working
  rule is decision support, not autonomy: the system finds, ranks and
  highlights, and a person decides.
- `docs/bern52/workflow_automation_inventory.md`: every program, script and
  external source the 5.2 work instruction uses, and its status on gps3.

What they list as still open, in short:

| Task | Open |
|---|---|
| §4 Raw data to RINEX | The Convert page covers continuous stations (section 4), and was tried with real raw files on 27 December 2026. Open: campaign stations, which wait on the field-ops logsheet app for antenna type and height |
| §5 Bernese processing | Largely automated: production runs through the processing service since 4 November 2026. Open: explaining why the reprocessed PHREF 2025 coordinates differ from the ones they replaced (median 0.02 mm, maximum 40.5 mm a day), and whether any velocity moved. No solution is written to the database yet |
| §6 Time series | The velocity computation is ported and checked against the MATLAB output. Open: outlier detection on residuals from the fit instead of raw values; detecting offsets that are not in the catalogue yet, which needs a different statistic from IQR; one place to keep processed data and plots; a before-and-after view at each offset; reading the continuous stations' offsets list (`offsets_continuous`) along with the campaign one. Production plotting still runs `RUNX_v2.py` |

The scripts in Google Drive's `03 Scripts` folder are not all in this
repository yet (`compute_ant-h.xlsx`, `filter-fncrd.bat`, `plot_v2.py`,
`vel_line_v8.m`, `outlier_input-site.py`). The inventory lists that as the first
thing to fix: losing them would lose the procedure.

## 9. Questions for the processing team

1. Is 5 degrees the right distance for the page to warn at? Against PIMO it warns
   for 21 of PHREF's 42 stations, and S01R is itself 9.1 degrees from PIMO.
   Against S01R (2026-11-05) it warns for all 42 other stations in PHREF, for 89
   of the other 92 in PHDEN, and for 25 of the other 31 in LUZON, so an operator
   following 5.2 would see it nearly every time. The stations it does not warn
   for: BASC and TNML in PHDEN are inside 5 degrees, and PHDEN's LABO has too few
   epochs to fit. LUZON's other six (BALA, BASC, CLAV, INFA, PTBN, TANY) show no
   series, because LUZON estimates S01R on only 31 of its 388 days, all in January
   2026, and those six have no day in common with it. So in LUZON, S01R gives one
   month, under the one-year minimum, which is one reason to choose another
   station there. No single reference is required, which is settled: any campaign
   can start from any estimated station.
2. Should a confirmed outlier be left out of the fit, or kept and recorded?
   (`docs/SETTLED.md` §6.)
3. Which IGS reference stations should each campaign use (5.7.2.3 against the
   LUZON list)?
4. Start, Stop and Redo are limited to the maintainer's list of operators. Is the
   list right?
5. Is the interim fault model's method acceptable, and which map should the crossing points
   on the Model page come from? (January 2027 review; `docs/SETTLED.md` §3.)
6. Is anything you do in the 5.2 menu missing from this document?
