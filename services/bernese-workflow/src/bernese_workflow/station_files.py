"""Check a campaign's station files the way Bernese reads them, before a run.

WHY THIS EXISTS
Bernese drops a station for the whole day, without failing the run, when its
STA TYPE 002 rows overlap in time. On gps3 that happened to one station every
day: one row was left open to 2099, a second duplicated another, and a third
started a new receiver while the first was still open. A scan of that file
found overlaps for three more stations. Ocean loading has traps of the
same kind (docs/SETTLED.md §2): a BLQ block whose name line names another
station is skipped, and an ATL block is matched on the full station name, so
`PTAG` and `PTAG 22006M005` are different stations. Every one of these reads
as correct on inspection and surfaces, if at all, as NOT FOUND or a missing
station. A BLQ block after `$$ END TABLE` is NOT one of them: GTOCNL reads the
file to its end (PHSUP 2026 DOY 230, 2026-12-10: AGUS's block moved below the
marker gave coordinates identical to production).

WHAT IT REPORTS
  STA  per full station name: TYPE 002 windows that overlap; exact duplicate
       rows; a row open to 2099 (or with TO blank) that a later row follows;
       a row whose FROM is after its TO; a date column that does not parse.
       An end equal to the next start is the IGS convention, not an overlap.
  BLQ  every block whose name line (the third line under its header,
       `$$ DAEJ,   RADI TANG ...`) does not name the header's station, since
       Bernese skips that block; every second readable block for a code whose
       coefficients differ from the first, since Bernese reads only the
       first. `$$ END TABLE` changes nothing: GTOCNL reads past it.
  ATL  every STA station with no block under its full STA name (atl_status:
       absent, or only a header such as `PTAG` for `PTAG 22006M005`); and
       every header whose code is in the STA under a different full name,
       unless the header is another station's name in the CRD.
  ABB  every station with RINEX in the run whose name has no abbreviation
       line in ${V_CRDINF}.ABB (see run_plan.check_station_files_for_pcf):
       the name TYPE 001 renames its marker to on each day, as RXOBV3 does
       (check_abb_presence), else any of its STA names.
  RINEX  stations with RINEX on a day to be run but absent from the STA, the
       CRD or the BLQ (the BLQ check also says why: indented one column,
       a name line naming another station, or absent); and stations in
       the STA with RINEX on
       a day no TYPE 002 row covers (blocking), or covers only in part
       (warning).

WHICH FINDINGS BLOCK
run_plan puts a blocking finding in RunPlan.problems, where each entry refuses
the run, and the rest in RunPlan.warnings. Blocking: an overlap form
(duplicate and open-ended rows are overlaps with a known cause) for a station
with RINEX on a day to run, when the overlap covers that day (S01R, LUZON
2026: Bernese dropped it every day). An overlap for a station with no data in
the run, or one that ended before the run's first day (BTUN, SNFO and SPAB in
LUZON.STA; BTUN, SPAB and URDT in PHNAT.STA), is a warning: it cannot affect
these days, and blocking on it refused runs that solve. Without a datapool
scan (the CLI with no --rinex-dir) every overlap blocks. Also blocking: a
station with RINEX to run that the STA, CRD or BLQ does not have (the header validator already treats a station missing from the STA
as an error, and a missing BLQ entry stops GPSEDT). A station with no ATL
block under its full name blocks when it has RINEX in the days to run, since
GTATML stops the run with NOT FOUND (PHDEN DOY 200, docs/SETTLED.md section
2); stations without data are one warning, and without a datapool scan every
one blocks. A station with RINEX in the days to run and no ABB line blocks
too, as does every STA station without a datapool scan (see below). A BLQ
block whose name line names another station is a warning on its own, and
blocks through the RINEX check when the station has data and no other block;
without a datapool scan it blocks for every STA station with no other
readable block, as ATL and ABB gaps do. Misnamed blocks for codes outside the
STA are one warning, since a shared national BLQ can hold many. A later block
that Bernese never reads because an earlier one for the code is read first is
a warning when their coefficients differ (an update appended below an old
block does not take effect); identical copies, such as URDT's two in the
PHxxx BLQs, are not reported.
A stray ATL header beside a correct block is a warning. A reversed
window and an unreadable date are warnings: what Bernese does with them has
not been observed, so they are reported rather than allowed to refuse a run.
A day with RINEX that no TYPE 002 row covers blocks, because ADDNEQ2 stops on
it (D_STACRX:getLongStaId_timint, PHSUP 2023: BLNA and MILA); a day covered
only in part is a warning, for the same reason as a reversed window.

ABB BLOCKS SINCE A FAILURE WAS RECORDED
A missing ABB line was a warning until a run failed on one: PHSUP 2026 DOY 230
(2026-12-09) stopped in RXOBV3 with `*** SR RXOBABBR: Station not found in
abbreviation table` for DAE2 23902M003, which this check had reported as a
warning. The row is in config/bernese/bpe_errors.yaml. RXOBV3 stops only
when its RXOBV3.INP sets ABBUPD to ERROR, as R2S_GEN's does; with UPDATE it
adds the line itself. This module blocks, as R2S_GEN would; run_plan
(scope_missing_abb) reads the setting from the PCF's RXOBV3 steps and turns
the finding into a warning unless one of them is ERROR. The standalone CLI has
no PCF, so it blocks. An ABB that cannot be read stays a warning in run_plan:
the path is inferred from V_CRDINF, not named by the PCF.

SHARED READERS
The STA rows come from rinex_header_validator.sta_type002_rows, the RINEX
station-days from the datapool scan run_plan already makes. The CRD, BLQ and
ATL readers below were scripts/check_ref_coverage.py's and moved here so that
script and this module read the files one way; it imports them from here, and
only public names.

Nothing here writes a file. Files are read in text mode, which accepts CRLF
and LF alike; since nothing is written back, the line endings on disk are
never touched.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .rinex_header_validator import (
    StaRow,
    sta_type002_rows,
    windows_overlap,
)

if TYPE_CHECKING:
    from pogf_geodetic_suite.qc.completeness import Coverage

# pogf_geodetic_suite is imported where it is used, not here: it pulls in
# click, and scripts/check_ref_coverage.py imports this module under a plain
# system python3 that has neither.

# A TO date in or after this year is how Bernese files write "still valid".
OPEN_YEAR = 2099

_CRD_LINE = re.compile(r"^\s*\d+\s{2}(\S{4}.{12})\s*-?\d+\.\d+\s+-?\d+\.\d+\s+-?\d+\.\d+")
_END_TABLE = "$$ END TABLE"
# What may follow a BLQ header's 4-char code: end of line, a blank, or `_`
_BLQ_NAME_END = ("", " ", "_")


# ---------------------------------------------------------------------------
# Readers (moved from scripts/check_ref_coverage.py, which imports them;
# all public, so the script depends on no private name)
# ---------------------------------------------------------------------------


def split_lines(text: str) -> list[str]:
    """Lines split on ``\\n`` alone, a trailing ``\\r`` dropped: CRLF and LF both
    work, and a stray U+0085 in a description column does not split a line."""
    return [line.rstrip("\r") for line in text.split("\n")]


def crd_names(text: str) -> dict[str, list[str]]:
    """Code -> every full station name with that code (columns 6-21, blanks dropped).

    A code is not unique: LUZON.CRD carries both `BILI 12363M001` (the IGS
    fiducial) and `BILI BILI` (the PHIVOLCS site). Keeping only one would make
    CRD line order decide which station gets checked.
    """
    names: dict[str, list[str]] = {}
    for line in split_lines(text):
        m = _CRD_LINE.match(line)
        if m:
            full = m[1].rstrip()
            names.setdefault(full[:4], []).append(full)
    return names


def name_listed(text: str, full_name: str) -> bool:
    """True if some line starts with the full name and its name field ends there.

    The name field is 16 wide and followed by at least two blanks in both STA
    and ABB, while a name holds at most single blanks. So `PTAG 22006M005`
    does not list the bare name `PTAG`, which is a different key to Bernese.
    """
    for line in split_lines(text):
        rest = line[len(full_name) :]
        if line.startswith(full_name) and (not rest.strip() or rest.startswith("  ")):
            return True
    return False


def _blq_header_code(line: str) -> str | None:
    """The code of a BLQ block header in the column Bernese reads (3), else None.

    Two blanks, four characters, then a blank, an underscore or the end of the
    line. Data rows also start with two blanks but carry numbers (`  .01857`),
    so the four characters are not alphanumeric. The underscore is the OLMPP
    form `  LORE_LORE`: PHNAT.BLQ carries LORE and MONT that way, and PHREF's
    GPSEST read PHNAT.BLQ for both without a NOT FOUND (PHR251700, DOY 170).
    """
    code = line[2:6]
    if line[:2] == "  " and line[6:7] in _BLQ_NAME_END and len(code) == 4 and code.isalnum():
        return code
    return None


_CUT_SHORT = "is missing: the block ends before its third line"


def _name_line_problem(header_line: int, wrong: str) -> str:
    """blq_name_line's phrase as a sentence, citing the line it is about (1-based)."""
    if wrong == _CUT_SHORT:
        return f"the block headed on line {header_line} has no name line: it ends too soon"
    return f"the name line under its header (line {header_line + 3}) {wrong}"


def blq_name_line(lines: list[str], header: int, full_names: Iterable[str] = ()) -> str | None:
    """What is wrong with the name line of the block at ``lines[header]``, as a
    phrase ("names 'DAEJ'"), or None when the name line is what GTOCNL wants.

    GTOCNL reads the header's code, then the third line below it (format
    `(//,2X,A10)`), and takes the block only when that line's columns 4-7 are
    the code (`$$ DAEJ,` for `  DAEJ`) or the code and its columns 3-12 make the
    station's 14-character name. Otherwise it reads on, and with no other block
    the station is NOT FOUND (PHSUP 2026 DOY 230: a block copied from DAEJ and
    headed DAE2, its name line still `$$ DAEJ,`). The 14-character form needs
    ``full_names``, the station's STA names; no BLQ in gps3's REF54 uses that
    form (1,112 headers, 2026-12-09).
    """
    code = lines[header][2:6]
    full_names = tuple(full_names)
    below = lines[header + 1 : header + 4]
    # split_lines keeps the "" after a final newline: that is the file's end.
    at_end = header + 4 == len(lines) and below[-1:] == [""]
    # `$$ END TABLE` is a comment line to GTOCNL like any other (blq_status),
    # so one among the two lines above the name line is read past. Only where
    # the name line should be does it say the block ends too soon.
    if len(below) < 3 or at_end or below[2].startswith(_END_TABLE):
        return _CUT_SHORT
    # Fortran's A10 reads a short line as if padded with blanks.
    line = below[2].ljust(12)
    if line[3:7] == code or any(code + line[2:12] == n[:14].ljust(14) for n in full_names):
        return None
    if line.startswith("$$ ") and line[3:7].strip():
        return f"names '{line[3:7].strip()}'"
    return "is not a `$$ <name>,` line (OLMPP writes two comment lines, then the name line)"


def blq_status(text: str, code: str, full_names: Iterable[str] = ()) -> str:
    """'ok', 'indented 1 column', a name line naming another station (see
    blq_name_line), or 'absent'. ``full_names``: the station's STA names, for
    GTOCNL's 14-character match.

    GTOCNL reads the whole file and takes the first block that matches:
    `$$ END TABLE` is a comment line to it like any other `$$` line, so a
    block after the marker is read (PHSUP 2026 DOY 230, 2026-12-10). After a
    header whose name line fails, it reads on from the line after the name
    line, so a header among the three lines below it is never seen (a header
    line duplicated by a copy-paste)."""
    full_names = tuple(full_names)
    misindented = False
    misnamed: str | None = None
    skip_to = 0  # GTOCNL resumes here after a failed name line
    lines = split_lines(text)
    for index, line in enumerate(lines):
        if line.startswith("$$") or index < skip_to:
            continue
        if _blq_header_code(line) == code:
            other = blq_name_line(lines, index, full_names)
            if other is None:
                return "ok"
            misnamed = misnamed or _name_line_problem(index + 1, other)
            skip_to = index + 4
        elif (
            line[1:5] == code
            and line[:1] == " "
            and line[1:2] != " "
            and line[5:6] in _BLQ_NAME_END
        ):
            misindented = True
    if misnamed:
        return f"{misnamed}; another block is indented 1 column" if misindented else misnamed
    if misindented:
        return "indented 1 column"
    return "absent"


def blq_read_line(text: str, code: str, full_names: Iterable[str] = ()) -> int | None:
    """The header line (1-based) of the block GTOCNL reads for ``code``: the
    first whose name line passes, as blq_status finds it. None when no block
    is read. With two blocks for a code, the first one in the file is not
    necessarily the one read: a misnamed block above is skipped."""
    full_names = tuple(full_names)
    lines = split_lines(text)
    skip_to = 0  # GTOCNL resumes here after a failed name line
    for index, line in enumerate(lines):
        if line.startswith("$$") or index < skip_to:
            continue
        if _blq_header_code(line) == code:
            if blq_name_line(lines, index, full_names) is None:
                return index + 1
            skip_to = index + 4
    return None


def _blq_headers(text: str) -> list[tuple[str, int]]:
    """(code, line number) for every block header, `$$ END TABLE` or not."""
    return [
        (code, number)
        for number, line in enumerate(split_lines(text), start=1)
        if (code := _blq_header_code(line))
    ]


def atl_headers(text: str) -> list[tuple[str, int]]:
    """(header, line number) of every ATL block header: unindented, not `$$`."""
    return [
        (line.rstrip(), number)
        for number, line in enumerate(split_lines(text), start=1)
        if line and not line.startswith(("$$", " "))
    ]


def atl_status(text: str, full_name: str) -> str:
    """'ok', "header 'X' != 'NAME'", or 'absent'. Headers are unindented."""
    return _atl_status_in([h for h, _ in atl_headers(text)], full_name)


def _atl_status_in(headers: list[str], full_name: str) -> str:
    """atl_status over headers already read, so many names cost one pass."""
    code = full_name[:4]
    near = None
    for header in headers:
        if header == full_name:
            return "ok"
        if header[:4] == code and near is None:
            near = header
    if near is not None:
        return f"header '{near}' != '{full_name}'"
    return "absent"


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    """One defect in one file. ``str()`` is the line a plan prints."""

    file: str  # file name as reported, e.g. PHNAT.STA
    kind: str  # see KINDS
    station: str  # full name for STA/ATL findings, the 4-char code otherwise
    detail: str
    blocking: bool
    # For STA overlap forms: the moment range both rows cover (None = open).
    window: tuple[dt.datetime | None, dt.datetime | None] | None = None

    def __str__(self) -> str:
        return f"{self.file}: {self.station}: {self.detail}"


KINDS = (
    "sta_overlap",
    "sta_duplicate",
    "sta_open_then_later",
    "sta_reversed",
    "sta_bad_date",
    "sta_empty",
    "blq_name_line",
    "blq_shadowed",
    "atl_name",
    "missing_sta",
    "missing_crd",
    "missing_blq",
    "missing_atl",
    "missing_abb",
    "sta_no_rename",
    "sta_no_window",
    "sta_part_window",
)


def _fmt(row: StaRow, which: str) -> str:
    return (row.from_field if which == "from" else row.to_field).strip() or "blank"


def _is_open(row: StaRow) -> bool:
    return row.end is None or row.end.year >= OPEN_YEAR


def _overlap(a: StaRow, b: StaRow) -> bool:
    """Both windows cover a common moment (``windows_overlap``, the rule the
    header check uses too). A shared boundary between two ranges does not
    count; a single-instant row (FROM == TO) at either end of another does."""
    return windows_overlap(a.start, a.end, b.start, b.end)


def _common(a: StaRow, b: StaRow) -> tuple[dt.datetime | None, dt.datetime | None]:
    """The window both rows cover; None at either end means open."""
    starts = [x for x in (a.start, b.start) if x is not None]
    ends = [x for x in (a.end, b.end) if x is not None]
    return (max(starts) if starts else None, min(ends) if ends else None)


_OVERLAP_KINDS = frozenset({"sta_overlap", "sta_duplicate", "sta_open_then_later"})


def _touches(
    window: tuple[dt.datetime | None, dt.datetime | None], lo: dt.datetime, hi: dt.datetime
) -> bool:
    w_lo, w_hi = window
    if w_lo is not None and w_lo == w_hi:
        # A single-instant overlap (windows_overlap): the instant is inside
        # the run when it falls in [lo, hi), including lo itself, the first
        # day's midnight. The strict test below would read that as ending
        # exactly where the run begins.
        return lo <= w_lo < hi
    return (w_lo is None or w_lo < hi) and (w_hi is None or w_hi > lo)


def _start_key(row: StaRow) -> tuple[int, object, int]:
    # None (open start) sorts first; the line number keeps ties in file order.
    return (0, 0, row.line) if row.start is None else (1, row.start, row.line)


def check_sta(text: str, label: str, rows: list[StaRow] | None = None) -> list[Finding]:
    """TYPE 002 defects, per full station name (the key Bernese uses).

    Each offending pair is reported once, under the most specific cause:
    an exact duplicate, then an open-ended row that a later row follows, then a
    plain overlap. All three are overlaps to Bernese, and all three block.
    ``rows``: ``sta_type002_rows(text)`` when the caller already has it.
    """
    if rows is None:
        rows = sta_type002_rows(text)
    if not rows:
        return [Finding(label, "sta_empty", "-", "no TYPE 002 rows were read", True)]
    out: list[Finding] = []
    by_name: dict[str, list[StaRow]] = {}
    for r in rows:
        by_name.setdefault(r.name, []).append(r)

    for name, group in by_name.items():
        usable: list[StaRow] = []
        for r in group:
            bad = [
                f"{which} '{raw.strip()}'"
                for which, raw, parsed in (
                    ("FROM", r.from_field, r.start),
                    ("TO", r.to_field, r.end),
                )
                if raw.strip() and parsed is None
            ]
            if bad:
                out.append(
                    Finding(label, "sta_bad_date", name,
                            f"line {r.line}: {' and '.join(bad)} does not parse; "
                            "the row was left out of the overlap check", False)
                )  # fmt: skip
                continue
            if r.start is not None and r.end is not None and r.start > r.end:
                out.append(
                    Finding(label, "sta_reversed", name,
                            f"line {r.line}: FROM {_fmt(r, 'from')} is after "
                            f"its own TO {_fmt(r, 'to')}", False)
                )  # fmt: skip
                continue
            usable.append(r)

        first_seen: dict[str, StaRow] = {}
        for r in usable:
            if r.text in first_seen:
                out.append(
                    Finding(label, "sta_duplicate", name,
                            f"line {r.line} repeats line {first_seen[r.text].line} exactly", True,
                            (r.start, r.end))
                )  # fmt: skip
            else:
                first_seen[r.text] = r

        ordered = sorted(usable, key=_start_key)
        for i, a in enumerate(ordered):
            closed_at_first_later = False
            for b in ordered[i + 1 :]:
                if a.text == b.text or not _overlap(a, b):
                    continue
                later = b.start is not None and (a.start is None or b.start > a.start)
                # Not for a later single-instant row: closing ``a`` at its FROM
                # would still leave ``a`` ending at that instant, which
                # ``windows_overlap`` counts as an overlap.
                if _is_open(a) and later and b.start != b.end:
                    # Closing ``a`` at the first later start also ends its
                    # overlap with every row that starts after that one; a
                    # finding per later row would advise closing it at each.
                    if closed_at_first_later:
                        continue
                    closed_at_first_later = True
                    out.append(
                        Finding(label, "sta_open_then_later", name,
                                f"line {a.line} is open (TO {_fmt(a, 'to')}) but line {b.line} "
                                f"starts {_fmt(b, 'from')}; close line {a.line} there", True,
                                _common(a, b))
                    )  # fmt: skip
                else:
                    out.append(
                        Finding(label, "sta_overlap", name,
                                f"line {a.line} ({_fmt(a, 'from')} to {_fmt(a, 'to')}) overlaps "
                                f"line {b.line} ({_fmt(b, 'from')} to {_fmt(b, 'to')})", True,
                                _common(a, b))
                    )  # fmt: skip
    return out


def check_blq(text: str, label: str, names: Mapping[str, set[str]] | None = None) -> list[Finding]:
    """Blocks Bernese skips or never reaches, each a warning.

    A block whose name line names another station (blq_name_line): Bernese
    skips it, and whether that stops a run depends on the station having
    data, which check_rinex_stations decides. A block for a code whose
    earlier block Bernese has already read, when the coefficients differ:
    GTOCNL stops at the first match, so this one is never used. ``names``:
    code -> STA names, for the 14-character form.

    `$$ END TABLE` plays no part: GTOCNL reads past it (blq_status).
    """
    lines = split_lines(text)
    out = []
    read: dict[str, int] = {}  # code -> header line of the block Bernese reads
    skip_to: dict[str, int] = {}  # per code: GTOCNL resumes here after a failed name line
    for code, number in _blq_headers(text):
        if number < skip_to.get(code, 0):
            continue  # GTOCNL never sees this header
        wrong = blq_name_line(lines, number - 1, (names or {}).get(code, ()))
        if code in read:
            if wrong is None and _blq_values(lines, number) != _blq_values(lines, read[code]):
                out.append(
                    Finding(label, "blq_shadowed", code,
                            f"line {number}: Bernese reads the block on line {read[code]} "
                            "first and never this one, whose coefficients differ "
                            "(warning only)", False)
                )  # fmt: skip
            continue
        if wrong is None:
            read[code] = number
            continue
        skip_to[code] = number + 4
        out.append(
            Finding(label, "blq_name_line", code,
                    f"{_name_line_problem(number, wrong)}, so Bernese skips this block "
                    "(warning only)", False)
        )  # fmt: skip
    return out


def _blq_values(lines: list[str], header_line: int) -> list[list[str]]:
    """The six coefficient rows GTOCNL reads below a block's name line, as
    fields, so spacing alone does not make two blocks differ."""
    return [row.split() for row in lines[header_line + 3 : header_line + 9]]


def sta_names(rows: Iterable[StaRow]) -> dict[str, set[str]]:
    """Code -> the full names the STA gives it (usually one; BILI has two)."""
    out: dict[str, set[str]] = {}
    for r in rows:
        out.setdefault(r.code, set()).add(r.name)
    return out


def check_atl(
    text: str,
    label: str,
    names: Mapping[str, set[str]],
    other_stations: Iterable[str] = (),
) -> list[Finding]:
    """ATL headers whose code is a STA station but whose name is not its STA name.

    ATL is matched on the full name, so a header `PTAG` is NOT FOUND for
    `PTAG 22006M005`. Headers for codes the STA does not have are not this
    campaign's stations (LUZON.ATL carries hundreds of global sites) and are
    left alone. ``other_stations``: full names known to be real stations (the
    CRD's), so a header naming one is another station that shares the code,
    not a misnamed one; LUZON.ATL's `BILI 12363M001` is the IGS fiducial beside
    the STA's `BILI BILI`.

    Always a warning. Whether the run can read the station is check_atl_presence's
    question, and it blocks: a station whose only block is misnamed is reported
    there with this same reason, and check_station_files drops the duplicate
    here. What is left is a stray header beside a correct block, which Bernese
    never reads.
    """
    other = set(other_stations)
    out = []
    for header, number in atl_headers(text):
        code = header[:4]
        expected = names.get(code)
        if not expected or header in expected or header in other:
            continue
        want = " or ".join(f"'{n}'" for n in sorted(expected))
        out.append(
            Finding(label, "atl_name", code,
                    f"line {number}: header '{header}' is not the STA name {want}", False)
        )  # fmt: skip
    return out


def atl_missing(text: str, names: Mapping[str, set[str]]) -> dict[str, str]:
    """Code -> atl_status's reason, for STA codes with no block under any STA name."""
    headers = [h for h, _ in atl_headers(text)]
    out = {}
    for code in sorted(names):
        statuses = [_atl_status_in(headers, n) for n in sorted(names[code])]
        if "ok" not in statuses:
            out[code] = statuses[0]
    return out


def check_atl_presence(
    text: str,
    label: str,
    names: Mapping[str, set[str]],
    active_days: Mapping[str, list[int]] | None,
    missing: Mapping[str, str] | None = None,
) -> list[Finding]:
    """STA stations with no ATL block under their full STA name.

    Bernese looks the station up by its full name and stops the run when it is
    not there: `*** SR GTATML ... STATION NAME : PTAG 22006M005`, NOT FOUND,
    with a block headed `PTAG` in the file (docs/SETTLED.md section 2). A code
    the STA gives two names (BILI) passes when either has a block.

    ``active_days``: code -> the days to run that have its RINEX. A station
    with data blocks. Stations without data in the run cannot stop it and are
    gathered into one warning, since a national STA can hold hundreds. None
    means no datapool scan: every station blocks, as overlaps do. ``missing``:
    atl_missing's result, when the caller already has it.
    """
    from pogf_geodetic_suite.qc.completeness import compress_ranges

    if missing is None:
        missing = atl_missing(text, names)
    out: list[Finding] = []
    quiet: list[str] = []
    for code, why in missing.items():
        if active_days is None:
            out.append(
                Finding(label, "missing_atl", code, f"no block under the STA name: {why}", True)
            )
        elif code in active_days:
            days = compress_ranges(active_days[code])
            out.append(Finding(label, "missing_atl", code, f"RINEX on DOY {days} but {why}", True))
        else:
            quiet.append(code if why == "absent" else f"{code} ({why})")
    if quiet:
        out.append(
            Finding(label, "missing_atl", "-",
                    f"{len(quiet)} STA station(s) with no RINEX in this run have no block "
                    f"under their STA name (warning only): {', '.join(quiet)}", False)
        )  # fmt: skip
    return out


@dataclass(frozen=True)
class Renaming:
    """One TYPE 001 row: RINEX markers matching ``pattern`` (``ABUY*``) are
    renamed to ``name`` from ``start`` to ``end``. ``usable`` False: a date
    column that does not parse, or FROM after TO."""

    line: int
    name: str
    pattern: str
    start: dt.datetime | None
    end: dt.datetime | None
    usable: bool


def has_type001(content: str) -> bool:
    """Whether a .STA text has a TYPE 001 section (rows or none), found as
    D_STACRX's findPatternLoc finds it."""
    return "TYPE 001" in content


def sta_type001_rows(content: str) -> list[Renaming]:
    """Every TYPE 001 (renaming) data row of a .STA text, in file order, as
    D_STACRX reads them: from the fifth line below `TYPE 001` (after the
    dashes, a blank, the column titles and the `****` template) to the first
    blank line, the old-name pattern as A16 (columns 70-85)."""
    from .rinex_header_validator import _sta_time

    rows: list[Renaming] = []
    lines = [raw.rstrip("\r") for raw in content.split("\n")]
    head = next((i for i, line in enumerate(lines) if "TYPE 001" in line), None)
    if head is None:
        return rows
    for index in range(head + 5, len(lines)):
        line = lines[index]
        if not line.strip():
            break
        f_raw, t_raw = line[27:46], line[48:67]  # a blank TO is open
        start, end = _sta_time(f_raw), _sta_time(t_raw)
        usable = (
            (start is not None or not f_raw.strip())
            and (end is not None or not t_raw.strip())
            and not (start and end and start > end)
        )
        rows.append(
            Renaming(index + 1, line[:16].rstrip(), line[69:85].strip(), start, end, usable)
        )
    return rows


def wildcard_match(pattern: str, name: str) -> bool:
    """Bernese's WILDCD: ``*`` any run, ``?`` and ``%`` one character, the rest literal."""
    rx = "".join(
        ".*" if ch == "*" else "." if ch in "?%" else re.escape(ch) for ch in pattern.rstrip()
    )
    return re.fullmatch(rx, name.rstrip()) is not None


# RXOSTA compares a row's window with the RINEX file's data span: a daily file
# runs from 00:00 to its last epoch, 23:59:30 at the 30 s sampling used here.
_LAST_EPOCH = dt.timedelta(hours=23, minutes=59, seconds=30)
_TOL = dt.timedelta(microseconds=100)  # m_time's defaultTimeTol


def _rxosta_overlap(a0, a1, b0, b1) -> bool:
    """m_time's overlapInt for [a0, a1] and [b0, b1]; None ends are open."""
    lo, hi = dt.datetime(1900, 1, 1), dt.datetime(2200, 1, 1)  # open ends, room for _TOL
    a0, a1, b0, b1 = a0 or lo, a1 or hi, b0 or lo, b1 or hi
    return (a1 - _TOL >= b0 and a0 - _TOL <= b0) or (b1 - _TOL >= a0 and b0 - _TOL <= a0)


def _renamed_to(code: str, day_start: dt.datetime, renamings: list[Renaming]) -> str | None:
    """The name RXOBV3 gives the RINEX file of ``code`` for the day starting
    ``day_start``: "" when no TYPE 001 row renames it, None when that cannot
    be told (a matching row, before any that covers the day, with a date
    that does not parse and might cover it).

    As RXOSTA.f90 does it with STANAM FILE_NAME (R2S_GEN's RXOBV3.INP): the
    station is the first 4 characters of the file name, the code; the first
    TYPE 001 row in file order whose window overlaps the file's data span and
    whose old-name pattern matches (WILDCD) gives the name.
    """
    day_end = day_start + _LAST_EPOCH
    matching = [r for r in renamings if r.pattern and wildcard_match(r.pattern, code)]
    # RXOSTA compares the file's own first and last epochs; a whole day is
    # assumed here (a file starting late or ending early on a rename day may
    # take another row: a known limit, docs/SETTLED.md).
    for r in matching:
        if r.usable or (r.start is not None and r.end is not None):
            # Both dates known (FROM after TO included): RXOSTA's comparison.
            if _rxosta_overlap(day_start, day_end, r.start, r.end):
                return r.name
            continue
        # A date that does not parse: the date that does may still rule the
        # row out; otherwise RXOSTA could stop here, and the name is unknown.
        if r.start is not None and r.start - _TOL > day_end:
            continue
        if r.end is not None and r.end + _TOL < day_start:
            continue
        return None
    return ""


def check_abb_presence(
    text: str | None,
    label: str,
    names: Mapping[str, set[str]],
    active_days: Mapping[str, list[int]] | None,
    renamings: Iterable[Renaming] | None = None,
    year: int | None = None,
    *,
    sta_label: str = "STA",
    keep_code: bool = False,
    bare_code: bool = False,
) -> list[Finding]:
    """STA stations with no abbreviation line under their full STA name. Blocking.

    RXOBV3 stops the run: `*** SR RXOBABBR: Station not found in abbreviation
    table` (PHSUP 2026 DOY 230, DAE2 23902M003; see the module docstring). The
    test is check_ref_coverage's: a line that starts with the full name, whose
    16-column name field ends there (name_listed). Reported for stations with
    RINEX in the run, or for every station without a datapool scan.

    Which name, day by day: with ``renamings`` (the TYPE 001 rows of a STA that
    has the section, possibly none) and ``year``, the name RXOSTA renames each
    day's RINEX file to (_renamed_to). That name needs a line, so a station
    renamed before or during the run needs one for its new name, and a listed
    old name does not pass it. A day no TYPE 001 row renames is its own
    finding (sta_no_rename, against ``sta_label``): RXOSTA reports "RINEX
    station name not listed in station info file (type 001)"; TSTANAM ERROR
    (R2S_GEN) stops the run there and SKIP drops the file, while with
    ``keep_code`` (a step with WARNING or NO_CHECK) the file keeps its
    4-character code, so that code needs a line. ``bare_code``: a step with
    no station information renames nothing, so the code needs a line on
    every day.
    Where the name cannot be told (``renamings`` None, a date that does not
    parse), or without a scan, one listed STA name of the code passes.

    ``text`` None: no ABB was read. Only sta_no_rename is reported, since
    RXOSTA's stop does not depend on the ABB.
    """
    from pogf_geodetic_suite.qc.completeness import compress_ranges

    listed_cache: dict[str, bool] = {}

    def listed(n: str) -> bool:
        if text is None:
            return True  # no ABB to check
        if n not in listed_cache:
            listed_cache[n] = name_listed(text, n)
        return listed_cache[n]

    out: list[Finding] = []
    for code in sorted(names):
        if active_days is not None and code not in active_days:
            continue
        any_listed = any(listed(n) for n in names[code])
        fallback = " or ".join(f"'{n}'" for n in sorted(names[code]))
        if active_days is None or year is None or renamings is None:
            if not any_listed:
                where = (
                    "no line for the STA name"
                    if active_days is None
                    else f"RINEX on DOY {compress_ranges(active_days[code])} but no line for"
                )
                out.append(Finding(label, "missing_abb", code, f"{where} {fallback}", True))
            continue
        rows = [r for r in renamings if r.pattern and wildcard_match(r.pattern, code)]
        missing: dict[str, list[int]] = {}  # what has no line -> its days
        unrenamed: list[int] = []
        for d in active_days[code]:
            name = _renamed_to(code, _day_bounds(year, d)[0], rows)
            if name is None:
                if not any_listed:
                    missing.setdefault(fallback, []).append(d)
            elif name == "":
                unrenamed.append(d)
                if keep_code and not listed(code):
                    missing.setdefault(f"'{code}'", []).append(d)
            elif not listed(name):
                missing.setdefault(f"'{name}'", []).append(d)
        if missing:
            parts = [f"DOY {compress_ranges(ds)} but no line for {w}" for w, ds in missing.items()]
            out.append(Finding(label, "missing_abb", code, "RINEX on " + "; ".join(parts), True))
        if unrenamed:
            out.append(
                Finding(sta_label, "sta_no_rename", code,
                        f"RINEX on DOY {compress_ranges(unrenamed)} but no TYPE 001 row renames "
                        f"{code} then: RXOBV3 reports the station not listed (type 001) and, "
                        "with TSTANAM ERROR, stops", True)
            )  # fmt: skip
    if bare_code and text is not None and active_days is not None:
        for code in sorted(names):
            if code in active_days and not listed(code):
                out.append(
                    Finding(label, "missing_abb", code,
                            f"RINEX on DOY {compress_ranges(active_days[code])} but no line "
                            f"for '{code}', the name an RXOBV3 step with no station "
                            "information keeps", True)
                )  # fmt: skip
    return out


def check_rinex_stations(
    coverage: Coverage,
    days: Iterable[int],
    *,
    names: Mapping[str, set[str]],
    sta_label: str,
    crd_text: str | None = None,
    crd_label: str = "CRD",
    blq_text: str | None = None,
    blq_label: str = "BLQ",
    sta_read: bool = True,
    rows: Iterable[StaRow] = (),
    year: int | None = None,
) -> list[Finding]:
    """Stations with RINEX on one of ``days`` but absent from the STA, CRD or BLQ.

    One finding per station and file, with the days compressed into ranges.
    The CRD must carry one of the station's STA names, since that is the name
    Bernese looks up; a code the STA lacks is checked by code alone.
    ``sta_read`` False: the STA yielded no rows, which check_sta already
    reports once as sta_empty; a missing_sta line for every station would
    bury that one finding, so STA presence is not checked.

    With ``rows`` and ``year``, also the days a station that IS in the STA has
    RINEX but no TYPE 002 row in force (see sta_window_findings).
    """
    from pogf_geodetic_suite.qc.completeness import compress_ranges

    crd = crd_names(crd_text) if crd_text is not None else None

    def why_missing(code: str) -> list[tuple[str, str, str]]:
        """(kind, file label, reason) for each file that lacks ``code``."""
        out = []
        if sta_read and code not in names:
            out.append(("missing_sta", sta_label, "no TYPE 002 row"))
        if crd is not None:
            in_crd, wanted = crd.get(code, []), names.get(code, set())
            if not in_crd:
                out.append(("missing_crd", crd_label, "absent"))
            elif wanted and not wanted & set(in_crd):
                out.append(
                    ("missing_crd", crd_label,
                     f"CRD names {', '.join(map(repr, in_crd))}, "
                     f"STA names {', '.join(map(repr, sorted(wanted)))}")
                )  # fmt: skip
        if (
            blq_text is not None
            and (status := blq_status(blq_text, code, names.get(code, ()))) != "ok"
        ):
            out.append(("missing_blq", blq_label, status))
        return out

    # A station's files do not change from day to day, so ask once per station.
    days_by_code: dict[str, list[int]] = {}
    for doy in sorted(set(days)):
        for code in coverage.by_day.get(doy, set()):
            days_by_code.setdefault(code, []).append(doy)
    out = [
        Finding(label, kind, code, f"RINEX on DOY {compress_ranges(doys)} but {why}", True)
        for code, doys in sorted(days_by_code.items())
        for kind, label, why in why_missing(code)
    ]
    if year is not None and sta_read:
        out += sta_window_findings(rows, days_by_code, year, sta_label)
    return out


def _day_bounds(year: int, doy: int) -> tuple[dt.datetime, dt.datetime]:
    lo = dt.datetime(year, 1, 1) + dt.timedelta(days=doy - 1)
    return lo, lo + dt.timedelta(days=1)


# A gap this short between rows, or before the day's end, is not a gap: STA
# files close a row at 23:59:59 (or 23:59:00) and open the next at 00:00:00.
# LUZON.STA does so on 138 rows; read strictly, every one of those days would
# be reported as covered only in part.
_EDGE = dt.timedelta(minutes=1)


def _covered(
    windows: list[tuple[dt.datetime | None, dt.datetime | None]],
    lo: dt.datetime,
    hi: dt.datetime,
) -> str:
    """'all', 'part' or 'none': how much of [lo, hi) the windows cover together.

    A window touches the day by the rule overlaps are scoped with (``_touches``,
    so a single-instant row inside the day counts). Two rows that meet
    mid-day, the IGS convention for an equipment change, cover the whole day,
    and so do rows that leave at most ``_EDGE`` between them.
    """
    touching = [w for w in windows if _touches(w, lo, hi)]
    if not touching:
        return "none"
    spans = sorted((max(a or lo, lo), min(b or hi, hi)) for a, b in touching)
    reach = lo
    for a, b in spans:
        if a > reach + _EDGE:
            return "part"
        reach = max(reach, b)
    return "all" if reach + _EDGE >= hi else "part"


def sta_window_findings(
    rows: Iterable[StaRow],
    days_by_code: Mapping[str, list[int]],
    year: int,
    label: str,
) -> list[Finding]:
    """Days a station has RINEX and is in the STA, but no TYPE 002 row is in force.

    Blocking when no row touches the day at all: Bernese reads the station's
    information at the day's epochs and stops with getLongStaId_timint
    "not found in station information file" (BLNA, PHSUP 2023 DOY 016: its
    last row ended 2020-11-25; MILA 2023 DOY 068-075: its row started on 17
    March, the data on 9 March). A day covered only in part is a warning: what
    Bernese does with the uncovered hours has not been observed here.

    A code with two STA names (BILI) is covered by the rows of either.
    Unreadable dates read as open (None), as everywhere in this module;
    check_sta reports those rows separately.
    """
    from pogf_geodetic_suite.qc.completeness import compress_ranges

    windows: dict[str, list[tuple[dt.datetime | None, dt.datetime | None]]] = {}
    for r in rows:
        windows.setdefault(r.code, []).append((r.start, r.end))
    out: list[Finding] = []
    for code, doys in sorted(days_by_code.items()):
        if code not in windows:
            continue  # missing_sta, reported by the caller
        by_state: dict[str, list[int]] = {"none": [], "part": []}
        for doy in doys:
            state = _covered(windows[code], *_day_bounds(year, doy))
            if state != "all":
                by_state[state].append(doy)
        if by_state["none"]:
            out.append(
                Finding(label, "sta_no_window", code,
                        f"RINEX on DOY {compress_ranges(by_state['none'])} but no "
                        "TYPE 002 row covers those days", True)
            )  # fmt: skip
        if by_state["part"]:
            out.append(
                Finding(label, "sta_part_window", code,
                        f"RINEX on DOY {compress_ranges(by_state['part'])} but TYPE 002 "
                        "rows cover only part of each day (warning only)", False)
            )  # fmt: skip
    return out


def check_station_files(
    *,
    sta: tuple[str, str],
    crd: tuple[str, str] | None = None,
    blq: tuple[str, str] | None = None,
    atl: tuple[str, str] | None = None,
    abb: tuple[str, str] | None = None,
    coverage: Coverage | None = None,
    days: Iterable[int] = (),
    year: int | None = None,
    rxosta_names: bool = True,
    keep_code: bool = False,
    bare_code: bool = False,
) -> list[Finding]:
    """Every finding for one campaign's files. Each file is ``(label, text)``.

    ``keep_code``, ``bare_code``: see check_abb_presence; run_plan.rxobv3_naming
    reads them from the PCF's RXOBV3 panels.

    ``rxosta_names`` False: the ABB check does not take each day's name from
    TYPE 001 (the PCF's RXOBV3 names stations otherwise; run_plan.rxobv3_naming)
    and passes any listed STA name of a code.

    ``crd``/``blq``/``atl``/``abb`` None: that file is not checked (a PCF with
    V_BLQINF or V_ATLINF blank does not use it). ``coverage`` None: the RINEX
    checks are skipped; the caller is expected to say so, as run_plan does.
    """
    sta_label, sta_text = sta
    days = list(days)
    rows = sta_type002_rows(sta_text)
    names = sta_names(rows)
    active = {c for d in days for c in (coverage.by_day.get(d, set()) if coverage else set())}

    out = check_sta(sta_text, sta_label, rows)
    if coverage is not None and year is not None:
        # No days to run: nothing an overlap could affect, so active is empty
        # and every overlap scopes down to a warning.
        first, last = (min(days), max(days)) if days else (1, 1)
        lo, _ = _day_bounds(year, first)
        _, hi = _day_bounds(year, last)
        out = [_scope_overlap(f, active, lo, hi) for f in out]
    if blq is not None:
        out += check_blq(blq[1], blq[0], names)
    # code -> the days to run with its RINEX, for STA stations; None: no scan
    active_days: dict[str, list[int]] | None = None
    if coverage is not None:
        active_days = {}
        for d in sorted(set(days)):
            for c in coverage.by_day.get(d, set()):
                if c in names:
                    active_days.setdefault(c, []).append(d)
    if atl is not None:
        missing = atl_missing(atl[1], names)
        crd_full = [n for ns in crd_names(crd[1]).values() for n in ns] if crd else []
        out += [
            f
            for f in check_atl(atl[1], atl[0], names, other_stations=crd_full)
            if f.station not in missing  # reported below, with the same reason
        ]
        out += check_atl_presence(atl[1], atl[0], names, active_days, missing)
    # TYPE 001 as RXOSTA reads it: None where the name cannot be modelled (the
    # PCF names stations otherwise, or the STA has no TYPE 001 section, which
    # D_STACRX refuses with 'missed TYPE 001'; run_plan warns of that).
    renamings = (
        sta_type001_rows(sta_text) if rxosta_names and has_type001(sta_text) else None
    )
    if abb is not None or renamings is not None:
        out += check_abb_presence(
            abb[1] if abb else None,
            abb[0] if abb else "ABB",
            names,
            active_days,
            renamings,
            year,
            sta_label=sta_label,
            keep_code=keep_code,
            bare_code=bare_code,
        )
    if coverage is not None:
        rinex = check_rinex_stations(
            coverage,
            days,
            names=names,
            sta_label=sta_label,
            crd_text=crd[1] if crd else None,
            crd_label=crd[0] if crd else "CRD",
            blq_text=blq[1] if blq else None,
            blq_label=blq[0] if blq else "BLQ",
            sta_read=bool(rows),
            rows=rows,
            year=year,
        )
        # A misnamed BLQ block for a station with data is reported there, with
        # the same reason, as missing_blq; drop the warning saying it again.
        unread = {f.station for f in rinex if f.kind == "missing_blq"}
        out = [f for f in out if not (f.kind == "blq_name_line" and f.station in unread)]
        out += rinex
    elif blq is not None:
        # No datapool scan: as for ATL and ABB, a misnamed block blocks for an
        # STA station with no other readable block, once per station. A
        # station absent from the BLQ is not reported here: that check needs
        # the RINEX (check_rinex_stations), as it did before.
        out = [_block_unread(f, blq[1], names) if f.kind == "blq_name_line" else f for f in out]
        blocked: set[str] = set()
        kept = []
        for f in out:
            if f.kind == "blq_name_line" and f.blocking:
                if f.station in blocked:
                    continue
                blocked.add(f.station)
            kept.append(f)
        out = kept
    # Misnamed blocks for codes outside the STA cannot affect this campaign:
    # one warning for all of them, as check_atl_presence gathers its stations.
    other = sorted({f.station for f in out if f.kind == "blq_name_line" and f.station not in names})
    if other and names:  # no STA rows read: sta_empty says so, and nothing is "outside" it
        label = blq[0] if blq else "BLQ"
        out = [f for f in out if not (f.kind == "blq_name_line" and f.station not in names)]
        out.append(
            Finding(label, "blq_name_line", "-",
                    f"{len(other)} block(s) for codes not in the STA have a name line naming "
                    f"another station (warning only): {', '.join(other)}", False)
        )  # fmt: skip
    return out


def _block_unread(f: Finding, blq_text: str, names: Mapping[str, set[str]]) -> Finding:
    """``f`` made blocking when its station is in the STA and has no readable block."""
    if f.station not in names or blq_status(blq_text, f.station, names[f.station]) == "ok":
        return f
    detail = f.detail.removesuffix(" (warning only)") + "; no other block for this STA station"
    return Finding(f.file, f.kind, f.station, detail, True)


def _scope_overlap(f: Finding, active: set[str], lo: dt.datetime, hi: dt.datetime) -> Finding:
    """An STA overlap blocks only for a station with RINEX to run, over the run's days."""
    if f.kind not in _OVERLAP_KINDS or f.window is None:
        return f
    if f.station[:4] in active and _touches(f.window, lo, hi):
        return f
    why = (
        "no RINEX for it on the days to run"
        if f.station[:4] not in active
        else "it does not cover the days to run"
    )
    return Finding(f.file, f.kind, f.station, f"{f.detail} (warning only: {why})", False, f.window)


def read_text(path: Path) -> str:
    """A reference file's text. latin-1 accepts any byte, so a stray accented
    character in a description column cannot stop the check; text mode accepts
    CRLF and LF. Read only: nothing in this module writes."""
    return path.read_text(encoding="latin-1")


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    from pogf_geodetic_suite.qc.completeness import scan

    ap = argparse.ArgumentParser(
        description="Check a campaign's STA, CRD, BLQ, ATL and ABB the way Bernese reads them. "
        "Reads only; writes nothing. Inside a planned run the same findings appear "
        "in `bernese-run-year --plan` as PROBLEM and WARNING lines."
    )
    ap.add_argument("--sta", type=Path, required=True, help="station information file (.STA)")
    ap.add_argument("--crd", type=Path, help="coordinate file (.CRD)")
    ap.add_argument("--blq", type=Path, help="ocean loading file (.BLQ)")
    ap.add_argument("--atl", type=Path, help="atmospheric loading file (.ATL)")
    ap.add_argument("--abb", type=Path, help="abbreviation file (.ABB)")
    ap.add_argument("--rinex-dir", type=Path, help="datapool directory (V_RNXDIR) to scan")
    ap.add_argument("--year", type=int, help="with --rinex-dir: the year to scan")
    ap.add_argument("--from", dest="doy_from", type=int, default=1)
    ap.add_argument("--to", dest="doy_to", type=int, default=366)
    args = ap.parse_args(argv)
    if args.rinex_dir and args.year is None:
        ap.error("--rinex-dir needs --year")
    if args.rinex_dir and not args.rinex_dir.is_dir():
        # scan() of a missing directory finds nothing, and nothing reads as clean
        ap.error(f"--rinex-dir {args.rinex_dir} is not a directory")

    def load(p: Path | None) -> tuple[str, str] | None:
        return None if p is None else (p.name, read_text(p))

    try:
        sta = (args.sta.name, read_text(args.sta))
        files = {k: load(getattr(args, k)) for k in ("crd", "blq", "atl", "abb")}
    except OSError as e:
        print(f"cannot read: {e}", file=sys.stderr)
        return 2
    coverage = scan(args.rinex_dir, args.year) if args.rinex_dir else None
    findings = check_station_files(
        sta=sta,
        **files,
        coverage=coverage,
        days=range(args.doy_from, args.doy_to + 1),
        year=args.year,
    )
    files_given = (args.crd, args.blq, args.atl, args.abb)
    checked = [args.sta.name] + [p.name for p in files_given if p]
    if coverage is not None:
        checked.append(f"RINEX in {args.rinex_dir} ({len(coverage.stations)} stations)")
    print(f"checked: {', '.join(checked)}")
    if args.abb:
        print("ABB: a missing line is a problem, as RXOBV3 with ABBUPD ERROR (R2S_GEN) stops on "
              "it; `bernese-run-year --plan` reads ABBUPD from the PCF")  # fmt: skip
    if any(f.kind == "sta_no_rename" for f in findings):
        print("TYPE 001: a day no row renames is a problem, as RXOBV3 with TSTANAM ERROR (R2S_GEN) "
              "stops on it; `bernese-run-year --plan` reads TSTANAM from the PCF")  # fmt: skip
    blocking = [f for f in findings if f.blocking]
    for f in findings:
        print(f"  {'PROBLEM' if f.blocking else 'WARNING'}: {f}")
    print(f"{len(blocking)} problem(s), {len(findings) - len(blocking)} warning(s)")
    return 1 if blocking else 0


if __name__ == "__main__":
    sys.exit(main())
