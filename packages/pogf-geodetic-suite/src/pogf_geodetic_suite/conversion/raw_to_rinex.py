"""Raw Trimble and Leica files to daily RINEX 2, each day's date confirmed by the
satellites' own ephemerides.

This replaces the conversion in section 4.4 of the BSW 5.2 work instruction
(continuous stations): ``runpkr00 -g -d`` for Trimble raw, then ``teqc`` with the
same options the 5.2 scripts pass. Campaign data (sections 4.2 and 4.3) needs
logsheet values and is not handled here. Design and evidence:
``docs/project_documentation/rinex_conversion_design.md``.

TWO FAULTS OF THE 5.2 SCRIPTS THAT THIS REMOVES

1. Lost segments. ``continuous_v6.py`` calls teqc once per raw file with
   ``-tbin 1d``. When a day is split over two raw files, the second call writes
   the same daily file name and overwrites the first. In one APAR folder
   (2019-2021) every one of the 89 days held in two raw files is short in the
   datapool, by 124,751 epochs in all; 2021 DOY 055 kept 98 of 2,788.

   Here each raw file is first translated on its own, only to learn which days
   it holds. Each day is then written once, by one teqc call over every raw file
   that holds it, restricted to that day's time window. A Leica file the
   receiver appended to a year later (APAR055a.m00 holds 2020 and 2021 DOY 055)
   is two genuine days, and both are written.

2. Wrong dates. teqc dates the observations from the receiver's time tags, and
   where those lack the full GPS week, from a guess. Given ``-week N`` it obeys
   N without a warning, even when N is wrong. The broadcast ephemerides in the
   same raw file are dated independently of that hint. So a day is kept only
   when its raw files carry ephemerides dated within a day of it. When they
   don't, and the ephemerides agree on a date, the raw file is translated again
   with that date's GPS week and checked again. This is what fixdatweek.exe was
   used for by hand. teqc's "may have started with GPS week ..." message is not
   used: run in 2026 on old data it appears on every Trimble file.

   The date in the raw file's name is a second, independent check. A
   1024-week error by teqc moves the day of year by about 228 days, so it
   cannot pass.

3. A receiver past a GPS week rollover. An old receiver whose firmware wraps
   the 10-bit week dates everything 1024 weeks (19.6 years) early: the
   observations, the ephemerides, and the file names and timestamps it writes.
   The checks above all agree with each other and are all wrong. MSBT's
   Trimble 5700 wrote 2017-18 data as 1998 (found 2026-12-08). Nothing in the
   file can tell such a day from a real one, so any day whose date 1024 weeks
   later has also passed is held unless ``--year`` says which year the data is
   from. With ``--year``, a day that is 1024 or 2048 weeks short of that year
   is re-dated by that many weeks and checked again.

TWO MORE CHECKS ON EACH WRITTEN DAY

- A "day" with fewer than ``MIN_DAY_EPOCHS`` epochs is skipped: recorded with
  status "skipped", not written, and not counted as held. teqc puts a file's
  last epoch at 00:00:00 into a day of its own, and that is not a day. Held
  stays for days a person has to look at.
- With ``--sta``, the day's receiver and antenna (with radome) must match the
  STA file's entry for the station and date, the check Bernese's RINEX import
  makes. A mismatch holds the day. ``--antenna-from-sta`` writes the STA's
  antenna instead, for a receiver whose configured antenna is known wrong; the
  raw file's value is kept in the day's record.

TWO NOTES THAT HOLD NOTHING

A written day carries a note, for the person who decides on it, when

- a raw file's name starts with another station's code (``CLYN201503020000A.T02``
  given as CMGN). The observations carry no code, and some files are named for a
  site's old code, so this is a question and not an error. A name that starts
  with a receiver's serial number says nothing about the station.
- the day has less than ``SHORT_DAY`` of the epochs its own sampling interval
  gives a full day. A raw file cut short in a copy unpacks without an error, and
  the epoch count alone doesn't say that the rest of the day is missing.

A day is HELD, not written, when the evidence conflicts or a step fails. Each
day, written or held, gets one line in ``conversions.jsonl`` in the output
folder, with the raw files' sha256, the commands and the reasons.

``--rinex3`` writes RINEX 3 instead, converted by gfzrnx from the checked RINEX
2 day and checked again value by value. See ``rinex3``.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from pathlib import Path

from pogf_geodetic_suite.conversion import rinex3

GPS_EPOCH = dt.date(1980, 1, 6)
ROLLOVER = dt.timedelta(weeks=1024)
# A day with less than this share of a full day's epochs gets a note; see the module doc.
SHORT_DAY = 0.9
# Time tags no further apart than this are one epoch, when a day's epochs are counted for it.
SAME_EPOCH_S = 0.01
# Fewer epochs than this is not a day (5 minutes at 30 s); see the module doc.
MIN_DAY_EPOCHS = 10

# The options the 5.2 scripts pass (continuous_v6.py), less -O.r, which is the
# operator. +C2 keeps C2 for Bernese; -O.pe 0 0 0 is the continuous-station
# antenna height.
TEQC_OPTS = [
    "-O.dec",
    "30",
    "-O.o",
    "MOVEFaultsProject",
    "-O.ag",
    "PHIVOLCS",
    "-O.pe",
    "0",
    "0",
    "0",
    "+C2",
]

TRIMBLE_RAW = re.compile(r"\.t0\d$", re.IGNORECASE)
TRIMBLE_UNPACKED = re.compile(r"\.(dat|tgd)$", re.IGNORECASE)
LEICA = re.compile(r"\.m\d\d$", re.IGNORECASE)

# Raw file names and the date they carry.
#   Leica:         APAR055a.m00            station, DOY, session
#   Trimble 8.3:   22841992.T02            serial (4), DOY, session
#   Trimble long:  ISAB201603010000a.T00   station, YYYYMMDDhhmm, session
#                  MAR2______202406020000A.T02 (the work instruction's form)
_NAME_LEICA = re.compile(r"^[A-Za-z0-9]{4}(\d{3})[A-Za-z0-9]\.m\d\d$", re.IGNORECASE)
_NAME_TRIMBLE_SHORT = re.compile(r"^\d{4}(\d{3})\d\.(t0\d|dat|tgd)$", re.IGNORECASE)
_NAME_TRIMBLE_LONG = re.compile(
    r"^[A-Za-z0-9]{4}_*(\d{4})(\d\d)(\d\d)\d{4}[A-Za-z]?\.(t0\d|dat|tgd)$", re.IGNORECASE
)

# The code a dated raw file's name starts with: four characters, a letter among those
# four (a session letter after a serial number and a date doesn't count).
_NAME_CODE = re.compile(r"^(?=\d{0,3}[A-Za-z])([A-Za-z0-9]{4})_*\d{3}")

# RINEX 2 observation epoch line, event flag 0 (OK) or 1 (power failure).
_OBS_EPOCH = re.compile(r"^ (\d\d) ([ \d]\d) ([ \d]\d) ([ \d]\d) ([ \d]\d) ([ \d]\d\.\d{7})  [01]")
# RINEX 2 GPS navigation record, first line: PRN yy mm dd hh mm ss.s
_NAV_RECORD = re.compile(r"^([ \d]\d) (\d\d) ([ \d]\d) ([ \d]\d) ([ \d]\d) ([ \d]\d) ")
# teqc -tbin 1d output name: SSSSDDD0.YYo
_DAILY_NAME = re.compile(r"^(.{4})(\d{3})0\.(\d\d)o$", re.IGNORECASE)


class ConversionError(Exception):
    """A tool is missing or failed in a way that stops the whole conversion."""


@dataclass(frozen=True)
class NameDate:
    """The date a raw file's name carries: a full date, or only a day of year."""

    doy: int
    date: dt.date | None = None


@dataclass
class Tools:
    teqc: str
    runpkr00: str | None = None
    rnx2crx: str | None = None
    gfzrnx: str | None = None  # only for --rinex3


@dataclass
class RawFile:
    path: Path
    kind: str  # "trimble" | "leica"
    sha256: str
    name_date: NameDate | None
    source: Path | None = None  # what teqc reads (.tgd/.dat for Trimble)
    week: int | None = None  # -week passed to teqc, if any
    corrected_from: int | None = None  # the week first used, when corrected
    corrected_by: str = ""  # "ephemerides" | "rollover", when corrected
    ephemeris_dates: dict[str, int] = field(default_factory=dict)
    days: dict[dt.date, set[str]] = field(default_factory=dict)  # date -> epochs
    equipment: tuple[str, str] = ("", "")  # (receiver, antenna) teqc wrote from the raw file
    # After a rollover re-dating, the receiver named the file with the early date
    # too, so the name is checked that many weeks back.
    name_shift: dt.timedelta = dt.timedelta(0)
    problems: list[str] = field(default_factory=list)


@dataclass
class DayResult:
    station: str
    date: str
    status: str  # "ok" | "corrected" | "held" | "skipped" (too few epochs to be a day)
    epochs: int
    raw_files: list[str]
    output: str | None
    week: int | None
    reasons: list[str]
    raw_sha256: dict[str, str]
    command: list[str] | None
    operator: str
    converted_at: str
    output_sha256: str | None = None
    tool_versions: dict[str, str] = field(default_factory=dict)
    rinex_version: int = 2
    rinex3_command: list[str] | None = None  # gfzrnx, for a RINEX 3 day


# --------------------------------------------------------------------------
# Pure helpers (tested without teqc)
# --------------------------------------------------------------------------


def gps_week(day: dt.date) -> int:
    return (day - GPS_EPOCH).days // 7


def raw_kind(path: Path) -> str | None:
    name = path.name
    if TRIMBLE_RAW.search(name) or TRIMBLE_UNPACKED.search(name):
        return "trimble"
    if LEICA.search(name):
        return "leica"
    return None


def name_date(path: Path) -> NameDate | None:
    """The date in a raw file's name, or None for a name in no known form."""
    name = path.name
    m = _NAME_TRIMBLE_LONG.match(name)
    if m:
        try:
            d = dt.date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
        return NameDate(doy=d.timetuple().tm_yday, date=d)
    for pattern in (_NAME_LEICA, _NAME_TRIMBLE_SHORT):
        m = pattern.match(name)
        if m and 1 <= int(m[1]) <= 366:
            return NameDate(doy=int(m[1]))
    return None


def name_code(path: Path) -> str | None:
    """The station code a dated raw file's name starts with, or None: no date in the
    name, or a receiver's serial number in the code's place."""
    m = _NAME_CODE.match(path.name) if name_date(path) else None
    return m[1].upper() if m else None


def short_day(epochs: set[str]) -> str | None:
    """A note when a day's epochs (``obs_epochs``) are well under a full day's."""
    times = sorted(int(e[10:12]) * 3600 + int(e[13:15]) * 60 + float(e[16:26]) for e in epochs)
    # Two files' tags for one epoch can differ by a few milliseconds. That is one epoch:
    # counted twice, half a day would pass for a whole one.
    times = times[:1] + [b for a, b in pairwise(times) if b - a > SAME_EPOCH_S]
    steps = Counter(round(b - a, 3) for a, b in pairwise(times))
    if not steps:
        return None
    interval = steps.most_common(1)[0][0]
    full = round(86400 / interval)
    if len(times) >= SHORT_DAY * full:
        return None

    def clock(t: float) -> str:
        return f"{int(t) // 3600:02d}:{int(t) % 3600 // 60:02d}"

    return (
        f"part of a day: {len(times):,} of {full:,} epochs at {interval:g} s, "
        f"from {clock(times[0])} to {clock(times[-1])} GPS time"
    )


def _two_digit_year(yy: int) -> int:
    return 1900 + yy if yy >= 80 else 2000 + yy


def obs_epochs(text: str) -> set[str]:
    """The distinct observation epochs (flag 0 or 1) in RINEX 2 observation text."""
    body = text.split("END OF HEADER", 1)[-1]
    return {line[:26] for line in body.splitlines() if _OBS_EPOCH.match(line)}


def ephemeris_dates(nav_text: str) -> Counter[dt.date]:
    """How many broadcast ephemerides are dated on each day, in RINEX 2 nav text."""
    body = nav_text.split("END OF HEADER", 1)[-1]
    counts: Counter[dt.date] = Counter()
    for line in body.splitlines():
        m = _NAV_RECORD.match(line)
        if not m:
            continue
        try:
            counts[dt.date(_two_digit_year(int(m[2])), int(m[3]), int(m[4]))] += 1
        except ValueError:
            continue
    return counts


def daily_file_date(name: str) -> dt.date | None:
    m = _DAILY_NAME.match(name)
    if not m:
        return None
    year = _two_digit_year(int(m[3]))
    try:
        return dt.date(year, 1, 1) + dt.timedelta(days=int(m[2]) - 1)
    except (ValueError, OverflowError):
        return None


def ephemerides_support(day: dt.date, ephem: Counter[dt.date]) -> bool:
    """True when the raw file carries an ephemeris dated within a day of ``day``.

    A real day's file carries dozens dated that day (a NetR9 day: 105). A day
    dated weeks or years wrong carries none near it.
    """
    return any(ephem.get(day + dt.timedelta(days=k), 0) for k in (-1, 0, 1))


def name_supports(day: dt.date, nd: NameDate | None) -> bool | None:
    """Does the raw file's name agree with ``day``? None when the name has no date.

    A file starting late in the day runs into the next one, so a day either side
    passes.
    """
    if nd is None:
        return None
    if nd.date is not None:
        return abs((day - nd.date).days) <= 1
    # The name has no year, so try its DOY in the day's year and either side of
    # it; the length of the year the DOY belongs to decides the wrap at New Year.
    for year in (day.year - 1, day.year, day.year + 1):
        start = dt.date(year, 1, 1)
        if nd.doy > (dt.date(year + 1, 1, 1) - start).days:
            continue
        if abs((day - (start + dt.timedelta(days=nd.doy - 1))).days) <= 1:
            return True
    return False


def rollover_ambiguous(day: dt.date, today: dt.date) -> bool:
    """True when ``day`` could be a later day dated 1024 weeks early: that day has passed too."""
    return day + ROLLOVER <= today


def year_problem(day: dt.date, expect_year: int | None, today: dt.date) -> str | None:
    """Why ``day`` can't be trusted on its year alone; None when it can."""
    if expect_year is None:
        if rollover_ambiguous(day, today):
            return (
                f"observations dated {day}, and {day + ROLLOVER}, 1024 GPS weeks later, "
                "has also passed: a receiver past a week rollover can't be ruled out. "
                "Pass --year with the year the data is from"
            )
        return None
    if abs(day.year - expect_year) > 1:
        return f"observations dated {day}, but --year says {expect_year}"
    return None


def rollover_week(days: list[dt.date], expect_year: int) -> tuple[int, dt.timedelta] | None:
    """(GPS week to re-date to, the shift) when the days are 1024 or 2048 weeks
    short of ``expect_year``; None when they aren't."""
    if not days:
        return None
    first = min(days)
    for k in (1, 2):
        later = first + k * ROLLOVER
        if abs(later.year - expect_year) <= 1:
            return gps_week(later), k * ROLLOVER
    return None


@dataclass(frozen=True)
class StaEntry:
    start: dt.datetime
    end: dt.datetime
    receiver: str  # 20 characters, as RINEX writes it
    antenna: str  # antenna and radome, 20 characters


def _sta_time(text: str, blank: dt.datetime) -> dt.datetime | None:
    """A STA FROM/TO time; ``blank`` for an empty field (Bernese reads a blank
    FROM as since ever and a blank TO as still in place); None when unreadable."""
    text = text.strip()
    if not text:
        return blank
    try:
        return dt.datetime.strptime(text, "%Y %m %d %H %M %S")
    except ValueError:
        return None


def read_sta_equipment(text: str, station: str) -> list[StaEntry]:
    """The station's TYPE 002 rows of a Bernese STA file (fixed columns, as Bernese reads them)."""
    entries = []
    in_002 = False
    for line in text.splitlines():
        if line.startswith("TYPE 002"):
            in_002 = True
            continue
        if line.startswith("TYPE 003"):
            break
        if not in_002 or len(line) < 141 or line[:16].split()[:1] != [station]:
            continue
        # A station's current entry usually has a blank TO (PHSUP.STA: 19 rows).
        start = _sta_time(line[27:46], dt.datetime.min)
        end = _sta_time(line[48:67], dt.datetime.max)
        if start is None or end is None:
            continue
        entries.append(StaEntry(start, end, line[69:89].rstrip(), line[121:141].rstrip()))
    return entries


def sta_entry_for(day: dt.date, entries: list[StaEntry]) -> StaEntry | None:
    """The entry covering all of ``day``, or None (no entry, or a change during the day)."""
    start = dt.datetime.combine(day, dt.time())
    end = start + dt.timedelta(days=1) - dt.timedelta(seconds=1)
    for e in entries:
        if e.start <= start and end <= e.end:
            return e
    return None


def header_equipment(rinex_text: str) -> tuple[str, str]:
    """(receiver type, antenna type with radome) from a RINEX 2 header."""
    rec = ant = ""
    for line in rinex_text.splitlines():
        label = line[60:].strip()
        if label == "REC # / TYPE / VERS":
            rec = line[20:40].rstrip()
        elif label == "ANT # / TYPE":
            ant = line[20:40].rstrip()
        elif label == "END OF HEADER":
            break
    return rec, ant


def _same_antenna(a: str, b: str) -> bool:
    """Equal as antenna type plus radome; a blank radome reads as NONE."""

    def norm(s: str) -> tuple[str, str]:
        return s[:16].strip(), (s[16:20].strip() or "NONE")

    return norm(a) == norm(b)


def correction_week(ephem: Counter[dt.date]) -> int | None:
    """The GPS week the ephemerides point to, when they agree on one.

    Agree means at least 90% of them fall within one GPS week, so a file whose
    ephemerides are themselves spread out is not "corrected" to a guess.
    """
    total = sum(ephem.values())
    if not total:
        return None
    weeks: Counter[int] = Counter()
    for day, n in ephem.items():
        weeks[gps_week(day)] += n
    week, n = weeks.most_common(1)[0]
    return week if n >= 0.9 * total else None


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


def find_tool(name: str, *, required: bool = True) -> str | None:
    """A tool on PATH, else in ~/bin or the Bernese EXE folder (as on gps3)."""
    found = shutil.which(name)
    if found:
        return found
    for folder in (Path.home() / "bin", Path.home() / "BERN54/SCRIPT/EXE"):
        candidate = folder / name
        if candidate.is_file():
            return str(candidate)
    if required:
        raise ConversionError(f"{name} not found on PATH, in ~/bin or ~/BERN54/SCRIPT/EXE")
    return None


def tool_versions(tools: Tools) -> dict[str, str]:
    """teqc's, runpkr00's and gfzrnx's own version lines, for the log."""
    versions = {}
    r = subprocess.run([tools.teqc, "+version"], capture_output=True, text=True, errors="replace")
    m = re.search(r"version:\s*(.+)", r.stdout + r.stderr)
    versions["teqc"] = m[1].strip() if m else "unknown"
    if tools.runpkr00:
        r = subprocess.run([tools.runpkr00], capture_output=True, text=True, errors="replace")
        m = re.search(r"Version\s+([^\n]+)", r.stdout + r.stderr)
        versions["runpkr00"] = m[1].strip() if m else "unknown"
    if tools.gfzrnx:
        versions["gfzrnx"] = rinex3.gfzrnx_version(tools.gfzrnx)
    return versions


# On gps3 teqc read 450 Leica raw files (590 MB, about two years of 30 s data)
# in 75 s. A call still running after this long is hung (a corrupt raw file),
# and is stopped. What it wrote by then may be short, so the raw file is held.
# Well under the analysis worker's limit for a whole job (CONVERT_TIMEOUT_S, 30 min),
# or one hung file would end the job before the other files are converted.
TOOL_TIMEOUT_S = 300
TIMED_OUT = 124  # the return code _run gives a call it stopped


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=TOOL_TIMEOUT_S
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            cmd, TIMED_OUT, "", f"timed out after {TOOL_TIMEOUT_S} s"
        )


def _format_args(kind: str) -> list[str]:
    return ["-tr", "d"] if kind == "trimble" else ["-lei", "mdb"]


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------


def _unpack(raw: RawFile, work: Path, tools: Tools) -> None:
    """Point ``raw.source`` at what teqc reads; runpkr00 for Trimble .T0x."""
    if raw.kind == "leica" or TRIMBLE_UNPACKED.search(raw.path.name):
        raw.source = raw.path
        return
    if tools.runpkr00 is None:
        raw.problems.append("runpkr00 is not installed, so Trimble raw can't be unpacked")
        return
    # runpkr00 writes beside its input, so it works on a copy.
    copy = work / raw.path.name
    shutil.copy2(raw.path, copy)
    r = _run([tools.runpkr00, "-g", "-d", copy.name], cwd=work)
    if r.returncode == TIMED_OUT:  # what it unpacked by then may be cut short
        raw.problems.append(f"runpkr00 {r.stderr}")
        return
    unpacked = [
        p for p in work.iterdir() if p.stem == copy.stem and TRIMBLE_UNPACKED.search(p.name)
    ]
    if len(unpacked) != 1:
        raw.problems.append(f"runpkr00 produced {len(unpacked)} .tgd/.dat files, expected 1")
        return
    raw.source = unpacked[0]


def _survey(raw: RawFile, station: str, work: Path, tools: Tools) -> None:
    """Translate one raw file alone, to learn its days and its ephemerides' dates."""
    assert raw.source is not None
    for p in work.glob("survey_*"):
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    out = work / "survey_obs"
    out.mkdir()
    week = ["-week", str(raw.week)] if raw.week is not None else []
    r = _run(
        [
            tools.teqc,
            *_format_args(raw.kind),
            *week,
            "-O.mo",
            station,
            "-O.mn",
            station,
            *TEQC_OPTS,
            "+obs",
            "+",
            "-tbin",
            "1d",
            station,
            str(raw.source),
        ],
        cwd=out,
    )
    raw.days = {}
    raw.equipment = ("", "")
    for f in sorted(out.iterdir()):
        day = daily_file_date(f.name)
        if day is None:
            continue
        # A header-only file is not a day: it has no epochs to join or count.
        text = f.read_text(errors="replace")
        epochs = obs_epochs(text)
        if epochs:
            raw.days[day] = epochs
            raw.equipment = header_equipment(text)
    raw.ephemeris_dates = {}
    # Days after the point where teqc was stopped are missing here, and would be
    # lost without a word, so a stopped call is a problem that holds the file.
    if r.returncode == TIMED_OUT:
        raw.problems.append(f"teqc {r.stderr} reading the observations")
        return
    nav = work / "survey_nav.n"
    r = _run(
        [tools.teqc, *_format_args(raw.kind), *week, "+nav", str(nav), str(raw.source)], cwd=work
    )
    if r.returncode == TIMED_OUT:
        raw.problems.append(f"teqc {r.stderr} reading the ephemerides")
        return
    ephem = ephemeris_dates(nav.read_text(errors="replace")) if nav.exists() else Counter()
    raw.ephemeris_dates = {d.isoformat(): n for d, n in sorted(ephem.items())}


def _ephem(raw: RawFile) -> Counter[dt.date]:
    return Counter({dt.date.fromisoformat(k): v for k, v in raw.ephemeris_dates.items()})


def _days_confirmed(raw: RawFile, expect_year: int | None, today: dt.date) -> list[str]:
    """Reasons any of the raw file's days is not confirmed; empty when all are."""
    ephem = _ephem(raw)
    reasons = []
    if not raw.days:
        reasons.append("teqc wrote no observations from this file")
    for day in sorted(raw.days):
        why = year_problem(day, expect_year, today)
        if why:
            reasons.append(why)
        if ephem and not ephemerides_support(day, ephem):
            reasons.append(
                f"observations dated {day}, but no ephemeris in the file is within a day of it"
            )
        named = name_supports(day - raw.name_shift, raw.name_date)
        if named is False and raw.name_shift:
            # A file renamed with the real date (not the receiver's early one).
            named = name_supports(day, raw.name_date)
        if named is False:
            reasons.append(
                f"observations dated {day}, but the file name says "
                + (
                    str(raw.name_date.date)
                    if raw.name_date.date
                    else f"DOY {raw.name_date.doy:03d}"
                )
            )
    return reasons


def check_raw(
    raw: RawFile,
    station: str,
    work: Path,
    tools: Tools,
    *,
    expect_year: int | None = None,
    today: dt.date | None = None,
) -> None:
    """Survey a raw file; if its dates disagree with its ephemerides, or are a
    week rollover short of ``expect_year``, re-date it once."""
    today = today or dt.date.today()
    _survey(raw, station, work, tools)
    reasons = _days_confirmed(raw, expect_year, today)
    if raw.problems:  # teqc was stopped: held as it is, not surveyed again
        raw.problems.extend(reasons)
        return
    if not reasons:
        return
    # A rollover moves the ephemerides with the observations, so they can't
    # point to the right week; --year can. When the days are a rollover short of
    # --year that is the one re-dating tried; otherwise the ephemerides are.
    target, by, shift = None, "", dt.timedelta(0)
    rolled = rollover_week(list(raw.days), expect_year) if expect_year is not None else None
    if rolled is not None:
        (target, shift), by = rolled, "rollover"
    else:
        target, by = correction_week(_ephem(raw)), "ephemerides"
    if target is not None and target != raw.week:
        first = raw.week
        first_days, first_ephem = raw.days, raw.ephemeris_dates
        first_equipment = raw.equipment
        raw.week, raw.name_shift = target, shift
        _survey(raw, station, work, tools)
        retry = _days_confirmed(raw, expect_year, today)
        if not retry:
            raw.corrected_from = first if first is not None else -1
            raw.corrected_by = by
            return
        # The correction didn't confirm either: report the first survey's days
        # with its reasons, so the held days and their reasons describe the same
        # translation, and say what the retry found.
        raw.week, raw.days, raw.ephemeris_dates = first, first_days, first_ephem
        raw.equipment = first_equipment
        raw.name_shift = dt.timedelta(0)
        reasons = reasons + [f"re-dated to GPS week {target}, still: {r}" for r in retry]
    raw.problems.extend(reasons)


def write_day(
    day: dt.date,
    raws: list[RawFile],
    station: str,
    operator: str,
    work: Path,
    tools: Tools,
    antenna: str | None = None,
) -> tuple[Path | None, list[str], list[str] | None]:
    """One teqc call over every raw file holding ``day``, inside that day's window.

    ``antenna`` (type and radome, as in the STA file) replaces the raw file's.
    Returns (RINEX file, reasons it was held, command).
    """
    kinds = {r.kind for r in raws}
    # A file teqc dated right on its own (week None) and one re-dated to week W
    # can share a day: both are confirmed, so W is the day's week. Passing it to
    # both is safe because the joined day's epochs are checked against the pieces.
    weeks = {r.week for r in raws if r.week is not None}
    if len(kinds) > 1 or len(weeks) > 1:
        return None, ["the day's raw files differ in receiver type or GPS week"], None
    raws = sorted(raws, key=lambda r: min(r.days[day]))
    out = work / f"day_{day.isoformat()}"
    out.mkdir()
    week = ["-week", str(weeks.pop())] if weeks else []
    start = f"{day:%Y_%m_%d}:00:00:00"
    end = f"{day:%Y_%m_%d}:23:59:59.999"
    cmd = [
        tools.teqc,
        *_format_args(raws[0].kind),
        *week,
        "-O.r",
        operator,
        "-O.mo",
        station,
        "-O.mn",
        station,
        *(["-O.at", antenna] if antenna else []),
        *TEQC_OPTS,
        "+obs",
        "+",
        "-st",
        start,
        "-e",
        end,
        "-tbin",
        "1d",
        station,
        *(str(r.source) for r in raws),
    ]
    r = _run(cmd, cwd=out)
    # The epoch check below can't see a last epoch whose observations were cut off.
    if r.returncode == TIMED_OUT:
        return None, [f"teqc {r.stderr} writing the day"], cmd
    files = [f for f in out.iterdir() if daily_file_date(f.name) == day]
    if len(files) != 1:
        return None, [f"teqc wrote {len(files)} files for the day, expected 1"], cmd
    expected = set().union(*(r.days[day] for r in raws))
    got = obs_epochs(files[0].read_text(errors="replace"))
    if got != expected:
        return None, [f"the joined day has {len(got)} epochs, the pieces {len(expected)}"], cmd
    return files[0], [], cmd


def _store(rinex: Path, out_dir: Path, tools: Tools, compress: bool) -> tuple[Path, str | None]:
    """Move the day to <out>/<year>/, Hatanaka-compressed and gzipped if asked.

    Returns (destination, reason it was not written). An existing file is never
    replaced: a rerun over only some of a day's raw files would otherwise put a
    short day over a whole one, the 5.2 scripts' fault this tool exists to remove.
    """
    rx3 = rinex3.RX3_NAME.match(rinex.name)
    if rx3:
        day = dt.datetime.strptime(rx3[2] + rx3[3], "%Y%j").date()
        name = rinex.name if not compress else rinex.name[:-4] + ".crx.gz"
    else:
        day = daily_file_date(rinex.name)
        assert day is not None
        name = rinex.name if not compress else rinex.name[:-1] + "d.gz"
    dest_dir = out_dir / str(day.year)
    dest = dest_dir / name
    # The day in any of its forms counts: a --plain run beside a compressed one
    # (or the reverse) would otherwise write a second, possibly short, copy.
    # A RINEX 3 day counts whatever its sampling, systems, monument/receiver
    # numbers or country code in the name (SSSS.._R_YYYYDDD0000_01D_ is the day);
    # a RINEX 2 day of the same date is a different product and doesn't.
    if rx3:
        same_day = re.compile(
            re.escape(rinex.name[:4])
            + r"[A-Z0-9]{2}[A-Z]{3}_R_"
            + re.escape(rinex.name[12:28])
            + r".*\.(rnx|crx)(\.gz)?$"
        )
        found = sorted(dest_dir.iterdir()) if dest_dir.is_dir() else []
        taken = [p for p in found if same_day.match(p.name)]
    else:
        n = rinex.name
        taken = [dest_dir / f for f in (n, n + ".gz", n[:-1] + "d", n[:-1] + "d.gz")]
        taken = [p for p in taken if p.exists()]
    if taken:
        return taken[0], (
            f"{taken[0]} already exists and was not replaced; remove it to write the day"
        )
    dest_dir.mkdir(parents=True, exist_ok=True)
    if not compress:
        shutil.copy2(rinex, dest)
        return dest, None
    if tools.rnx2crx is None:
        raise ConversionError("RNX2CRX not found; pass --plain to write uncompressed RINEX")
    r = subprocess.run(
        [tools.rnx2crx, "-f", "-", "-"], input=rinex.read_bytes(), capture_output=True
    )
    # RNX2CRX exits 2 on a warning with its output complete; only 1 is an error.
    # A failure holds this day rather than stopping the run, so the day still
    # gets its line in the log and the later days are still converted.
    if r.returncode not in (0, 2):
        return dest, (f"RNX2CRX failed on {rinex.name}: {r.stderr.decode(errors='replace')[:200]}")
    dest.write_bytes(gzip.compress(r.stdout, mtime=0))
    return dest, None


def convert(
    raw_paths: list[Path],
    station: str,
    out_dir: Path,
    work_dir: Path,
    operator: str,
    tools: Tools,
    *,
    week: int | None = None,
    compress: bool = True,
    rinex3_out: bool = False,
    country: str = "PHL",
    expect_year: int | None = None,
    sta_text: str | None = None,
    antenna_from_sta: bool = False,
    today: dt.date | None = None,
) -> list[DayResult]:
    """Convert one station's raw files to daily RINEX in ``out_dir``. See the module doc.

    With ``rinex3_out``, each checked RINEX 2 day is converted to RINEX 3 by
    gfzrnx and only the RINEX 3 file is written (``rinex3.to_rinex3``).
    ``country`` is the ISO code in the RINEX 3 file name. ``expect_year`` is
    the year the data is from (``--year``); ``sta_text`` is a Bernese STA file
    whose TYPE 002 entries each day's equipment must match.
    """
    today = today or dt.date.today()
    if antenna_from_sta and sta_text is None:
        raise ConversionError("--antenna-from-sta needs --sta")
    station = station.upper()
    if not re.fullmatch(r"[A-Z0-9]{4}", station):
        raise ConversionError(f"station must be 4 letters or digits, got {station!r}")
    # The operator goes to teqc as its own argument; one starting with - or +
    # would be read as an option. RINEX gives the field 20 characters.
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}", operator):
        raise ConversionError(f"operator must be initials (letters or digits), got {operator!r}")
    if compress and tools.rnx2crx is None:
        raise ConversionError("RNX2CRX not found; pass --plain to write uncompressed RINEX")
    if rinex3_out and tools.gfzrnx is None:
        raise ConversionError("gfzrnx not found; set GFZRNX_BIN, or leave out --rinex3")
    if rinex3_out and not re.fullmatch(r"[A-Z]{3}", country):
        raise ConversionError(f"country must be a 3-letter ISO code, got {country!r}")
    # The log and the held-day records name raw files by name, so two with one
    # name (a Leica name reused in another folder, or one file given twice)
    # would be indistinguishable, and one sha256 would be lost.
    dupes = sorted(n for n, k in Counter(p.name for p in raw_paths).items() if k > 1)
    if dupes:
        raise ConversionError(
            f"raw files share a name: {', '.join(dupes)}; convert them in separate runs"
        )
    # teqc runs with its cwd in a scratch folder, so every path it is handed
    # must be absolute; a relative --out, --work or raw path would not be found.
    raw_paths = [p.resolve() for p in raw_paths]
    missing = [str(p) for p in raw_paths if not p.is_file()]
    if missing:
        raise ConversionError(f"raw file not found: {', '.join(missing)}")
    out_dir, work_dir = out_dir.resolve(), work_dir.resolve()
    now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    versions = tool_versions(tools)
    out_dir.mkdir(parents=True, exist_ok=True)
    log_path = out_dir / "conversions.jsonl"
    # Read before the surveys, so a STA file without the station stops the run
    # before teqc has been run over every raw file.
    sta = read_sta_equipment(sta_text, station) if sta_text is not None else None
    if sta is not None and not sta:
        raise ConversionError(f"the STA file has no TYPE 002 entry for {station}")
    raws: list[RawFile] = []
    for i, p in enumerate(sorted(raw_paths)):
        kind = raw_kind(p)
        if kind is None:
            raise ConversionError(f"{p.name}: not a Trimble (.T0x/.dat/.tgd) or Leica (.mNN) file")
        raw = RawFile(path=p, kind=kind, sha256=sha256(p), name_date=name_date(p), week=week)
        work = work_dir / f"raw_{i:04d}"
        work.mkdir(parents=True)
        _unpack(raw, work, tools)
        if raw.source is not None:
            check_raw(raw, station, work, tools, expect_year=expect_year, today=today)
        raws.append(raw)

    results: list[DayResult] = []

    def record(r: DayResult) -> None:
        # Logged as each day is decided, so a failure on a later day can't leave
        # RINEX already written with no record of where it came from.
        results.append(r)
        with log_path.open("a") as log:
            log.write(json.dumps(asdict(r)) + "\n")

    def result(
        day: dt.date,
        held_by: list[RawFile],
        status: str,
        epochs: int,
        output: Path | None,
        reasons: list[str],
        cmd: list[str] | None,
        rx3_cmd: list[str] | None = None,
    ) -> None:
        record(
            DayResult(
                station=station,
                date=day.isoformat(),
                status=status,
                epochs=epochs,
                raw_files=[r.path.name for r in held_by],
                output=str(output) if output else None,
                week=next((r.week for r in held_by if r.week is not None), None),
                reasons=reasons,
                raw_sha256={r.path.name: r.sha256 for r in held_by},
                command=cmd,
                operator=operator,
                converted_at=now,
                output_sha256=sha256(output) if output else None,
                tool_versions=versions,
                rinex_version=3 if rinex3_out else 2,
                rinex3_command=rx3_cmd,
            )
        )

    # A raw file with a problem holds every day it touches: its pieces can't be
    # trusted, and writing the day from the other files alone would lose data.
    by_day: dict[dt.date, list[RawFile]] = {}
    for raw in raws:
        for day in raw.days:
            by_day.setdefault(day, []).append(raw)
    for raw in raws:
        if not raw.days and raw.problems:
            record(
                DayResult(
                    station=station,
                    date="",
                    status="held",
                    epochs=0,
                    raw_files=[raw.path.name],
                    output=None,
                    week=raw.week,
                    reasons=raw.problems,
                    raw_sha256={raw.path.name: raw.sha256},
                    command=None,
                    operator=operator,
                    converted_at=now,
                    tool_versions=versions,
                    rinex_version=3 if rinex3_out else 2,
                )
            )

    day_work = work_dir / "days"
    day_work.mkdir(parents=True, exist_ok=True)

    # A raw file whose survey found no day (runpkr00 failed, teqc wrote nothing)
    # or left its days at a date it couldn't confirm may still hold one of the
    # days above. Writing that day from the other files alone is the lost-segment
    # fault, so it holds every day its name dates, or, with no date in its name,
    # every day of the run.
    # With --year, a file the rollover re-dating failed on is named with the
    # receiver's early date, so its name is also checked 1024 and 2048 weeks back.
    name_shifts = [dt.timedelta(0)] + ([ROLLOVER, 2 * ROLLOVER] if expect_year is not None else [])

    def may_hold(day: dt.date, r: RawFile) -> bool:
        return any(name_supports(day - s, r.name_date) is not False for s in name_shifts)

    def suspects(day: dt.date) -> list[str]:
        return [
            f"{r.path.name} may hold this day and was not converted: {p}"
            for r in raws
            if r.problems and day not in r.days and may_hold(day, r)
            for p in r.problems
        ]

    for day in sorted(by_day):
        holders = by_day[day]
        epochs = len(set().union(*(r.days[day] for r in holders)))
        bad = [f"{r.path.name}: {p}" for r in holders for p in r.problems] + suspects(day)
        if epochs < MIN_DAY_EPOCHS and not bad:
            why = f"only {epochs} epoch(s): the end of a neighbouring day's file, not a day"
            result(day, holders, "skipped", epochs, None, [why], None)
            continue
        if epochs < MIN_DAY_EPOCHS:
            bad.append(f"only {epochs} epoch(s)")
        entry = sta_entry_for(day, sta) if sta is not None else None
        if sta is not None and entry is None:
            bad.append(
                f"no single STA entry for {station} covers {day} "
                "(none, or the equipment changes during the day)"
            )
        if bad:
            result(day, holders, "held", epochs, None, bad, None)
            continue
        antenna = entry.antenna if (entry is not None and antenna_from_sta) else None
        rinex, reasons, cmd = write_day(
            day, holders, station, operator, day_work, tools, antenna=antenna
        )
        if rinex is None:
            result(day, holders, "held", epochs, None, reasons, cmd)
            continue
        equipment_notes: list[str] = []
        if entry is not None:
            rec, ant = header_equipment(rinex.read_text(errors="replace"))
            mismatch = []
            if rec != entry.receiver:
                mismatch.append(f"receiver {rec!r} in the raw file, {entry.receiver!r} in the STA")
            if not _same_antenna(ant, entry.antenna):
                mismatch.append(f"antenna {ant!r} in the raw file, {entry.antenna!r} in the STA")
            if mismatch:
                result(day, holders, "held", epochs, None, mismatch, cmd)
                continue
            if antenna is not None:
                equipment_notes.extend(
                    f"antenna written from the STA file, {antenna!r}; "
                    f"{r.path.name} has {r.equipment[1]!r}"
                    for r in holders
                    if not _same_antenna(r.equipment[1], antenna)
                )
        rx3_cmd, rx3_notes = None, []
        if rinex3_out:
            assert tools.gfzrnx is not None
            rx3 = rinex3.to_rinex3(rinex, day_work, tools.gfzrnx, country=country)
            rx3_cmd, rx3_notes = rx3.command, rx3.notes
            if rx3.path is None:
                result(day, holders, "held", epochs, None, rx3.held + rx3_notes, cmd, rx3_cmd)
                continue
            rinex = rx3.path
        dest, not_stored = _store(rinex, out_dir, tools, compress)
        if not_stored:
            result(day, holders, "held", epochs, None, [not_stored, *rx3_notes], cmd, rx3_cmd)
            continue
        notes = [
            f"{r.path.name}: re-dated from GPS week "
            f"{'teqc default' if r.corrected_from == -1 else r.corrected_from} to {r.week}, "
            + (
                f"a GPS week rollover short of --year {expect_year}"
                if r.corrected_by == "rollover"
                else "as its ephemerides say"
            )
            for r in holders
            if r.corrected_from is not None
        ] + equipment_notes
        if any(not r.ephemeris_dates for r in holders):
            notes.append("no ephemerides in a raw file: dated by teqc and the file name only")
        notes += [
            f"{r.path.name} is named for {code}, not {station}: check which station it is from"
            for r in holders
            if (code := name_code(r.path)) and code != station
        ]
        if short := short_day(set().union(*(r.days[day] for r in holders))):
            notes.append(short)
        status = "corrected" if any(r.corrected_from is not None for r in holders) else "ok"
        result(day, holders, status, epochs, dest, notes + rx3_notes, cmd, rx3_cmd)

    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="rinex-convert",
        description="Convert one continuous station's Trimble or Leica raw files to "
        "daily RINEX 2 (or RINEX 3 with --rinex3), checking every day's date against "
        "the ephemerides.",
    )
    ap.add_argument("station", help="4-character station code, e.g. APAR")
    ap.add_argument("raw", nargs="+", type=Path, help="raw files (.T0x, .dat, .tgd, .mNN)")
    ap.add_argument(
        "--out",
        type=Path,
        required=True,
        help="output folder; days go to <out>/<year>/, with conversions.jsonl",
    )
    ap.add_argument(
        "--operator", required=True, help="your initials, written as the RINEX observer"
    )
    ap.add_argument(
        "--week",
        type=int,
        help="GPS week to start teqc with (checked, and corrected if the ephemerides disagree)",
    )
    ap.add_argument(
        "--plain",
        action="store_true",
        help="write uncompressed (.YYo or .rnx, not .YYd.gz/.crx.gz)",
    )
    ap.add_argument(
        "--rinex3",
        action="store_true",
        help="write RINEX 3 (gfzrnx, from the checked RINEX 2 day) instead of RINEX 2; "
        "not for production yet: its L2 labels are unconfirmed (see rinex3.py)",
    )
    ap.add_argument(
        "--country", default="PHL", help="ISO country code for RINEX 3 file names (default PHL)"
    )
    ap.add_argument(
        "--year",
        type=int,
        help="the year the data is from; needed for days dated more than 1024 GPS weeks "
        "(19.6 years) ago, which a receiver past a week rollover would also produce",
    )
    ap.add_argument(
        "--sta",
        type=Path,
        help="Bernese STA file: hold any day whose receiver or antenna differs from its "
        "TYPE 002 entry",
    )
    ap.add_argument(
        "--antenna-from-sta",
        action="store_true",
        help="write the STA file's antenna instead of the raw file's (needs --sta)",
    )
    ap.add_argument("--work", type=Path, help="scratch folder (default: a new one under --out)")
    args = ap.parse_args(argv)

    work = args.work or args.out / f".work_{dt.datetime.now():%Y%m%dT%H%M%S}"
    if work.exists():
        print(f"work folder {work} already exists", file=sys.stderr)
        return 2
    try:
        # Inside the try: a missing teqc is exit 2 with a message, not a
        # traceback's exit 1, which this command uses for "some days held".
        tools = Tools(
            teqc=find_tool("teqc"),
            runpkr00=find_tool("runpkr00", required=False),
            rnx2crx=find_tool("RNX2CRX", required=False) or find_tool("rnx2crx", required=False),
            gfzrnx=rinex3.find_gfzrnx() if args.rinex3 else None,
        )
        results = convert(
            args.raw,
            args.station,
            args.out,
            work,
            args.operator,
            tools,
            week=args.week,
            compress=not args.plain,
            rinex3_out=args.rinex3,
            country=args.country.upper(),
            expect_year=args.year,
            sta_text=args.sta.read_text(encoding="latin-1") if args.sta else None,
            antenna_from_sta=args.antenna_from_sta,
        )
    except (ConversionError, OSError) as e:
        # OSError too: a traceback exits 1, which this command uses for
        # "some days held".
        print(f"rinex-convert: {e}", file=sys.stderr)
        return 2
    finally:
        if args.work is None:
            shutil.rmtree(work, ignore_errors=True)
    for r in results:
        line = (
            f"{r.date or '(no date)'}  {r.status:<9} {r.epochs:>5} epochs  {','.join(r.raw_files)}"
        )
        print(line)
        for reason in r.reasons:
            print(f"    {reason}")
    held = sum(r.status == "held" for r in results)
    written = sum(r.status in ("ok", "corrected") for r in results)
    skipped = sum(r.status == "skipped" for r in results)
    print(
        f"\n{written} day(s) written, {held} held, {skipped} skipped. "
        f"Log: {args.out / 'conversions.jsonl'}"
    )
    if not written:
        return 2
    return 1 if held else 0


if __name__ == "__main__":
    raise SystemExit(main())
