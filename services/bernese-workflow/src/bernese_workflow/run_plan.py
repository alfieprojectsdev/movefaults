"""Plan a multi-day run before any of it starts: which days, in which blocks,
and what to check first.

WHY THIS EXISTS
Every exclusion and preflight in scripts/run_phref_year.sh was learned from a
failed BPE run, minutes or hours in:

* Days with fewer than three reference stations cannot be tied to the frame
  (Helmert needs three). LUZON 2025 lost six days that way, each discovered by
  failing. The scripts carry the result as a hand-kept list
  (PHREF_EXCLUDE="058 059 060 061 345"), and SETTLED.md records why a list is
  wrong: LUZON's was copied to PHREF and was wrong for it.
* A dangling WAIT= or NEXTJOB= breaks the BPE when that step is reached.
* MAXPAR too small failed 24 of 24 days on 29 August. The single test day had
  33 stations; the busiest day had 41.

This module derives the list instead of keeping it: the reference set is the
PCF's V_REFINF .FIX file, and which of those stations have data on each day is
read from the campaign's datapool directory. On PHREF 2025 that gives exactly
058-061 and 345.

MAXPAR IS REPORTED, NOT CHECKED
The cutover plan asks for "the parameter count against the panel's MAXPAR".
The parameter count is not known: docs/bernese_maxpar_limit.md withdrew its
per-station estimate, and all that is measured is (1000, 3000) for a 33-41
station day. A pass/fail against a guessed number would certify configurations
nobody has run. So the plan prints every ADDNEQ2 MAXPAR the PCF uses next to
the busiest day's station count, and names the busiest day as the preflight:
run it first, and the real requirement is tested on the worst case rather than
an arbitrary one.

Nothing here runs Bernese or writes anything.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pogf_geodetic_suite.qc.completeness import Coverage, days_in_year, scan

from .month_driver import fin_banked, session_for
from .panel_sanitizer import find_dangling_jumps, find_dangling_waits
from .station_files import Finding, check_station_files, has_type001
from .station_files import read_text as read_station_file

MIN_REFERENCES = 3

# 5.4: `V_REFINF = IGS20;   DESCRIPTION=...`
_VAR54_RE = r"^{name}\s*=\s*([^;]*);"
# A .FIX station line: 4-character code, a blank, then the DOMES number or name.
_FIX_LINE_RE = re.compile(r"^([A-Z0-9]{4}) ")
# PCF process line: PID, script, option directory.
_PCF_PROCESS_RE = re.compile(r"^\d{3}\s+\S+\s+(\S+)")
_PCF_TABLE_END_RE = re.compile(r"^(PID\s+USER\b|VARIABLE\b)")
_MAXPAR_RE = re.compile(r'^MAXPAR\s+\d+\s+"(\d+)"', re.MULTILINE)
_PCF_STEP_RE = re.compile(r"^\d{3}\s+(\S+)\s+(\S+)")
_ABBUPD_RE = re.compile(r'^\s*ABBUPD\s+\d+\s+"([^"]*)"', re.MULTILINE)
# A selwin field with no file is written `ABBREV 0`, with no quotes.
_ABBREV_RE = re.compile(r'^\s*ABBREV\s+(?:\d+\s+"([^"]*)"|0\b)', re.MULTILINE)


def _inp_value(text: str, key: str) -> str | None:
    """A panel keyword's value (`STANAM 1  "FILE_NAME"`); "" for an empty
    selwin field (`STAINFO 0`); None when the keyword is not there."""
    m = re.search(rf'^\s*{key}\s+(?:\d+\s+"([^"]*)"|0\b)', text, re.MULTILINE)
    return None if m is None else (m.group(1) or "").strip()


@dataclass(frozen=True)
class Excluded:
    doy: int
    reason: str  # solved | short | listed
    detail: str = ""


@dataclass
class RunPlan:
    year: int
    todo: list[int]
    excluded: list[Excluded]
    station_counts: dict[int, int] = field(default_factory=dict)
    maxpar: dict[str, int | None] = field(default_factory=dict)  # option dir -> value
    problems: list[str] = field(default_factory=list)  # each one blocks the run
    warnings: list[str] = field(default_factory=list)  # printed, never block

    @property
    def blocks(self) -> list[tuple[int, int]]:
        return contiguous_blocks(self.todo)

    @property
    def busiest(self) -> int | None:
        """The day to run first: most stations with data; the earliest on a tie."""
        counted = [d for d in self.todo if d in self.station_counts]
        if not counted:
            return None
        return max(counted, key=lambda d: (self.station_counts[d], -d))

    @property
    def run_order(self) -> list[int]:
        """The busiest day first as the preflight, then the rest in order."""
        b = self.busiest
        return self.todo if b is None else [b] + [d for d in self.todo if d != b]

    @property
    def ok(self) -> bool:
        return not self.problems


def contiguous_blocks(days: Iterable[int]) -> list[tuple[int, int]]:
    """Runs of consecutive days as (first, last).

    BSW's multi-session mode runs N consecutive sessions from a start and cannot
    skip one, so every excluded day becomes a block boundary.
    """
    out: list[tuple[int, int]] = []
    for d in sorted(set(days)):
        if out and d == out[-1][1] + 1:
            out[-1] = (out[-1][0], d)
        else:
            out.append((d, d))
    return out


def pcf_variable(pcf_text: str, name: str) -> str | None:
    """A PCF variable's default value, in either dialect, or None if absent.

    5.4 writes `V_X = value;`. 5.2 has a fixed-column table whose value column
    starts where the header's DEFAULT does.
    """
    m = re.search(_VAR54_RE.format(name=re.escape(name)), pcf_text, re.MULTILINE)
    if m:
        return m.group(1).strip()
    col = None
    for line in pcf_text.splitlines():
        line = line.rstrip("\r")
        if line.startswith("VARIABLE") and "DEFAULT" in line:
            col = line.index("DEFAULT")
        elif col is not None and line.split(" ", 1)[0] == name:
            return line[col:].strip()
    return None


_BSW_ENV_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


def expand_bsw_path(value: str, env: Mapping[str, str], year: int) -> str | None:
    """Expand a PCF path the way the BPE does for the parts this needs.

    ${X} comes from ``env``; $Y+0 is the four-digit year. Anything else
    left with a $ (another offset, an unset variable) gives None rather than a
    guessed path.
    """
    out = value.replace("$Y+0", f"{year:04d}")
    out = _BSW_ENV_RE.sub(lambda m: env.get(m.group(1), m.group(0)), out)
    return None if "$" in out else out


def _pcf_dir(
    pcf_text: str, name: str, env: Mapping[str, str], year: int, fallback: Path
) -> tuple[Path, str]:
    value = pcf_variable(pcf_text, name)
    if value is None:
        return fallback, f"fallback ({name} not in the PCF)"
    expanded = expand_bsw_path(value, env, year)
    if expanded is None:
        return fallback, f"fallback ({name} = {value} could not be expanded)"
    return Path(expanded), f"from {name} = {value}"


def rinex_dir(pcf_text: str, env: Mapping[str, str], year: int, fallback: Path) -> tuple[Path, str]:
    """The datapool directory the PCF reads RINEX from (V_RNXDIR), and where that came from.

    Not $D/<campaign>: LZFLT reads LUZON's data, and RNX2SNX reads ${D}/RINEX.
    """
    return _pcf_dir(pcf_text, "V_RNXDIR", env, year, fallback)


def result_dir(
    pcf_text: str, env: Mapping[str, str], year: int, fallback: Path
) -> tuple[Path, str]:
    """The SAVEDISK directory the PCF archives to (V_RESULT, year expanded); SOL/ is under it.

    Not $S/<campaign>/<year>: EXAMPLE's RNX2SNX.PCF archives to ${S}/RNX2SNX/$Y+0.
    """
    return _pcf_dir(pcf_text, "V_RESULT", env, year, fallback)


def ref_file(
    pcf_text: str, variable: str, ext: str, env: Mapping[str, str], year: int, fallback_dir: Path
) -> Path | None:
    """A reference file R2S_COP copies into the campaign: ${V_REFDIR}/${variable}.ext.
    None when the PCF leaves ``variable`` blank or does not have it."""
    name = pcf_variable(pcf_text, variable)
    if not name:
        return None
    refdir, _ = _pcf_dir(pcf_text, "V_REFDIR", env, year, fallback_dir)
    return refdir / f"{name}.{ext}"


def sta_file(pcf_text: str, env: Mapping[str, str], year: int, fallback_dir: Path) -> Path | None:
    """The station information file R2S_COP copies into the campaign:
    ${V_REFDIR}/${V_STAINF}.STA. None when the PCF names no V_STAINF."""
    return ref_file(pcf_text, "V_STAINF", "STA", env, year, fallback_dir)


def check_station_files_for_pcf(
    pcf_text: str,
    env: Mapping[str, str],
    year: int,
    fallback_dir: Path,
    sta: Path,
    coverage: Coverage | None,
    days: Iterable[int],
    rxosta_names: bool = True,
    keep_code: bool = False,
    bare_code: bool = False,
) -> tuple[list[Finding], list[str], list[str]]:
    """station_files' checks on the files this PCF's R2S_COP copies.

    ``rxosta_names`` False: the PCF's RXOBV3 does not name stations the way
    station_files models (rxobv3_naming), so the ABB check takes any listed
    STA name of a code rather than the name TYPE 001 gives it on each day.

    Returns (findings, problems the check itself hit, source lines). CRD comes
    from V_CRDINF, which R2S_COP copies unconditionally, so a PCF without it is
    a problem. BLQ and ATL are copied only when V_BLQINF / V_ATLINF are set, so
    a blank one is not checked, as Bernese does not read it, and the source
    lines say so.

    ABB has no PCF variable of its own: R2S_COP copies ${V_CRDINF}.ABB beside
    the CRD (the EXAMPLE tarball ships EXAMPLE.{CRD,VEL,ABB}_REF together, and
    scripts/check_ref_coverage.py resolves it the same way). A station missing
    from it is a blocking finding here (station_files.check_abb_presence), which
    plan_from_env then scopes by the PCF's ABBUPD (scope_missing_abb); an ABB that cannot
    be read is a warning finding, not a problem: its path is inferred here,
    not named by the PCF, and a wrong inference should not refuse a run.
    """
    problems: list[str] = []
    sources: list[str] = []
    files: dict[str, tuple[str, str] | None] = {}
    for kind, var in (("CRD", "V_CRDINF"), ("BLQ", "V_BLQINF"), ("ATL", "V_ATLINF")):
        path = ref_file(pcf_text, var, kind, env, year, fallback_dir)
        files[kind] = None
        if path is None:
            if kind == "CRD":
                problems.append(f"the PCF has no {var}: the CRD cannot be checked")
            else:
                sources.append(f"{kind}:      not used ({var} is blank)")
            continue
        try:
            files[kind] = (path.name, read_station_file(path))
        except OSError as exc:
            problems.append(f"cannot read {path}: {exc}")
            continue
        sources.append(f"{kind}:      {path}")
    abb_findings: list[Finding] = []
    files["ABB"] = None
    abb = ref_file(pcf_text, "V_CRDINF", "ABB", env, year, fallback_dir)
    if abb is not None:
        try:
            files["ABB"] = (abb.name, read_station_file(abb))
            sources.append(f"ABB:      {abb}")
        except OSError as exc:
            abb_findings.append(
                Finding(abb.name, "missing_abb", "-",
                        f"cannot read {abb}: {exc} (warning only)", False)
            )  # fmt: skip
    try:
        sta_text = read_station_file(sta)
    except OSError as exc:
        return abb_findings, [*problems, f"cannot read {sta}: {exc}"], sources
    findings = check_station_files(
        sta=(sta.name, sta_text),
        crd=files["CRD"],
        blq=files["BLQ"],
        atl=files["ATL"],
        abb=files["ABB"],
        coverage=coverage,
        days=days,
        year=year,
        rxosta_names=rxosta_names,
        keep_code=keep_code,
        bare_code=bare_code,
    )
    return abb_findings + findings, problems, sources


# IGS long product name: centre (3), version (1), project (3), type (3), as in
# COD0OPSFIN, IGS0OPSRAP, COD0MGXFIN. The type is the tier.
_LONG_PRODUCT_RE = re.compile(r"^[A-Z0-9]{3}[0-9][A-Z0-9]{3}([A-Z]{3})$")
_TIERS = {"FIN": "final", "RAP": "rapid", "ULT": "ultra"}


def product_tier(pcf_text: str) -> tuple[str | None, str | None]:
    """The products a PCF tells the BPE to read (V_ORB), and their tier.

    V_ORB is where the products are chosen: the BPE opens the orbit, ERP, clock
    and bias files named after it. Its last three letters are the IGS type,
    FIN, RAP or ULT. The tier is None, rather than guessed, when:

    * V_ORB is absent: a 5.2 PCF names only the centre (V_B = COD), so the
      tier is in which files were downloaded, and the PCF does not say;
    * V_ORB is not a long name, or holds a variable the BPE expands later;
    * the type is none of the three (PRD, predicted, say).

    This names what the BPE was told to read, not what was on disk: a product
    missing from V_ORBDIR fails the step that opens it, which the ledger records.
    """
    orb = pcf_variable(pcf_text, "V_ORB")
    if not orb:
        return None, None
    m = _LONG_PRODUCT_RE.match(orb)
    return orb, (_TIERS.get(m.group(1)) if m else None)


def fix_stations(fix_text: str) -> set[str]:
    """Station codes in a Bernese .FIX file (the reference set)."""
    return {m.group(1) for line in fix_text.splitlines() if (m := _FIX_LINE_RE.match(line))}


def pcf_option_dirs(pcf_text: str) -> list[str]:
    """Option directories named in the PCF's process table, in first-use order."""
    seen: list[str] = []
    for line in pcf_text.splitlines():
        s = line.strip()
        if _PCF_TABLE_END_RE.match(s):
            break
        m = _PCF_PROCESS_RE.match(s)
        if m and m.group(1) not in seen:
            seen.append(m.group(1))
    return seen


def addneq2_maxpar(opt_root: Path, option_dirs: Iterable[str]) -> dict[str, int | None]:
    """MAXPAR of every ADDNEQ2.INP among the option directories (None: no MAXPAR line)."""
    out: dict[str, int | None] = {}
    for d in option_dirs:
        p = opt_root / d / "ADDNEQ2.INP"
        if p.is_file():
            m = _MAXPAR_RE.search(p.read_text(errors="replace"))
            out[d] = int(m.group(1)) if m else None
    return out


def _rxobv3_dirs(pcf_text: str) -> list[str]:
    """The option directories of the PCF's RXOBV3 steps, in PCF order."""
    dirs: list[str] = []
    for line in pcf_text.splitlines():
        s = line.strip()
        if _PCF_TABLE_END_RE.match(s):
            break
        m = _PCF_STEP_RE.match(s)
        # The BPE scripts are RXOBV3AP and RXOBV3_P in RNX2SNX; both run the
        # program with the option directory's RXOBV3.INP.
        if m and m.group(1).startswith("RXOBV3") and m.group(2) not in dirs:
            dirs.append(m.group(2))
    return dirs


def _substitute(pcf_text: str, path: str) -> str:
    """A panel path with its $(X) replaced by the PCF's V_X, as the BPE does."""
    return re.sub(
        r"\$\((\w+)\)",
        lambda m: pcf_variable(pcf_text, f"V_{m.group(1)}") or m.group(0),
        path,
    )


@dataclass(frozen=True)
class Rxobv3Naming:
    """How the PCF's RXOBV3 steps name a RINEX file's station, step by step.

    ``by_file_name``: some step names it as station_files checks it, RXOSTA
    with STANAM FILE_NAME through the TYPE 001 of the plan's STA (STAINFO
    `$(STAINF).STA`, no flag filter: R2S_GEN), so each day's name is checked.
    With none, the ABB check falls back to any listed STA name. For a day no
    TYPE 001 row renames, such a step: ``stops`` (TSTANAM ERROR, or unread),
    drops the file (SKIP), or ``keep_code`` (WARNING, NO_CHECK). ``bare_code``:
    a FILE_NAME step with no station information renames nothing, so the
    4-character code needs an ABB line every day. A step none of this models
    (another STANAM or STA, a flag filter) adds nothing. ``why`` says what the
    fallback or the scoping rests on.
    """

    by_file_name: bool
    stops: bool
    why: str
    keep_code: bool = False
    bare_code: bool = False


def rxobv3_naming(opt_root: Path, pcf_text: str, sta: Path | None) -> Rxobv3Naming:
    """Read STANAM, STAINFO, STAFLG/FLG001 and TSTANAM from each RXOBV3 step's
    RXOBV3.INP (RXOB3I maps TSTANAM NO_CHECK/WARNING/SKIP/ERROR to 0-3; RXOBV3
    drops a file at 2 and stops at 3)."""
    dirs = _rxobv3_dirs(pcf_text)
    if not dirs:
        return Rxobv3Naming(False, False, "the PCF runs no RXOBV3 step")
    modelled = stops = keep_code = bare_code = False
    why: list[str] = []
    seen: list[str] = []  # the TSTANAM values of the modelled steps
    for d in dirs:
        try:
            text = (opt_root / d / "RXOBV3.INP").read_text(errors="replace")
        except OSError:
            stops = True  # unread: fail closed
            why.append(f"{d}/RXOBV3.INP cannot be read")
            continue
        tstanam = (_inp_value(text, "TSTANAM") or "").upper()
        # A step not modelled below still stops on a day it finds no name
        # for, so its TSTANAM counts (unread: fail closed).
        step_stops = tstanam not in ("SKIP", "WARNING", "NO_CHECK")
        stanam = (_inp_value(text, "STANAM") or "").upper()
        info = _inp_value(text, "STAINFO")
        staflg = _inp_value(text, "STAFLG")
        # Only a step that stops on a missing ABB line makes the code need one.
        abb_stops = _step_abbupd(text, pcf_text) in ("ERROR", None)
        if stanam != "FILE_NAME":
            stops = stops or step_stops
            why.append(f"{d} names the station by {stanam or 'an unread STANAM'}")
            continue
        if info is None or staflg is None:
            stops = True
            why.append(f"{d}'s {'STAINFO' if info is None else 'STAFLG'} could not be read")
            continue
        if info == "":
            bare_code = bare_code or abb_stops  # RXOB3I sets TSTANAM 0; nothing renames
            why.append(f"{d} reads no station information file and keeps the code")
            continue
        base = _substitute(pcf_text, info.replace("\\", "/")).rsplit("/", 1)[-1]
        if sta is None or base.upper() != sta.name.upper():
            stops = stops or step_stops
            why.append(f"{d} renames through {base}, not the plan's STA")
            continue
        flags = (_inp_value(text, "FLG001") or "999").replace(",", " ").split()
        if staflg not in ("0", "") and "999" not in flags:
            stops = stops or step_stops
            why.append(f"{d} reads only TYPE 001 rows flagged {' '.join(flags)}")
            continue
        modelled = True
        if tstanam and tstanam not in seen:
            seen.append(tstanam)
        if tstanam in ("WARNING", "NO_CHECK"):
            keep_code = keep_code or abb_stops
        elif step_stops and tstanam != "ERROR":
            why.append(f"{d}'s TSTANAM could not be read")
        stops = stops or step_stops
    if modelled:
        why.append(f"RXOBV3 runs with TSTANAM {'/'.join(seen) or 'unread'}")
    return Rxobv3Naming(modelled, stops, "; ".join(why), keep_code, bare_code)


def _sta_has_type001(sta: Path) -> bool:
    """True also when the STA cannot be read: the check reports that itself."""
    try:
        return has_type001(read_station_file(sta))
    except OSError:
        return True


def scope_no_rename(findings: list[Finding], naming: Rxobv3Naming) -> list[Finding]:
    """sta_no_rename findings made warnings unless an RXOBV3 step stops on them."""
    if naming.stops:
        return findings
    return [
        Finding(f.file, f.kind, f.station, f"{f.detail} (warning only: {naming.why})", False)
        if f.kind == "sta_no_rename" and f.blocking
        else f
        for f in findings
    ]


def _step_abbupd(text: str, pcf_text: str) -> str | None:
    """One RXOBV3.INP's ABBUPD as it applies to ${V_CRDINF}.ABB: ERROR, UPDATE,
    UPDATE+, NONE (no table), OTHER (another table), or None (unread)."""
    table, upd = _ABBREV_RE.search(text), _ABBUPD_RE.search(text)
    # A 5.2-style panel writes Windows separators (${P}\\LUZON\\STA\\...).
    path = (table.group(1) or "").strip().replace("\\", "/") if table else None
    crdinf = pcf_variable(pcf_text, "V_CRDINF")
    # $(ABBINF) and the like are the PCF's V_ variables (stock LPD_APR reads
    # $(ABBINF).ABB): substitute them before comparing the file name.
    if path:
        path = _substitute(pcf_text, path)
    base = path.rsplit("/", 1)[-1].upper() if path else ""
    same = {"$(CRDINF).ABB", f"{crdinf}.ABB".upper() if crdinf else "$(CRDINF).ABB"}
    if path == "":
        return "NONE"  # no abbreviation table: ABBUPD is inactive
    if path is not None and base not in same:
        return "OTHER"
    # No ABBREV line read: take ABBUPD as written, so an ERROR panel still
    # blocks; failing open would let RXOBABBR stop the run.
    return upd.group(1).strip().upper() if upd else None


def rxobv3_abbupd(opt_root: Path, pcf_text: str) -> tuple[str, str]:
    """What RXOBV3 does with a station missing from the ABB, for this PCF.

    Returns (state, where): "ERROR" when any RXOBV3 step's RXOBV3.INP sets
    ABBUPD to ERROR and names the table the plan checks, `$(CRDINF).ABB`, so
    the run stops (PHSUP 2026 DOY 230); "UPDATE" when every step's sets UPDATE
    or UPDATE+, so RXOBV3 adds the line itself; "none" when the PCF has no
    RXOBV3 step or every step's ABBREV is blank (the panel makes ABBUPD active
    only with a table); "other" when a step reads another table; "unknown"
    when a step's file or ABBUPD line cannot be read. An ABBREV line that
    cannot be read leaves ABBUPD to decide, so an ERROR panel still blocks.
    ``where`` names the option directories.
    """
    dirs = _rxobv3_dirs(pcf_text)
    if not dirs:
        return "none", ""
    values: list[str | None] = []
    for d in dirs:
        try:
            text = (opt_root / d / "RXOBV3.INP").read_text(errors="replace")
        except OSError:
            values.append(None)
            continue
        values.append(_step_abbupd(text, pcf_text))
    where = ", ".join(dirs)
    if "ERROR" in values:
        return "ERROR", where
    if all(v == "NONE" for v in values):
        return "none", where
    if "OTHER" in values:
        return "other", where
    if all(v in ("UPDATE", "UPDATE+", "NONE") for v in values):
        return "UPDATE", where
    return "unknown", where


def scope_missing_abb(findings: list[Finding], abbupd: tuple[str, str]) -> list[Finding]:
    """missing_abb findings made warnings unless RXOBV3 runs with ABBUPD ERROR.

    station_files blocks on a missing ABB line, because that is what R2S_GEN's
    RXOBV3 does. Only the PCF says which RXOBV3.INP runs, so the plan scopes
    the finding here: a refusal must rest on the setting, not on a guess.
    """
    state, where = abbupd
    if state == "ERROR":
        return findings
    why = {
        "UPDATE": f"RXOBV3 ({where}) runs with ABBUPD UPDATE and adds the line itself",
        "none": (
            f"the PCF's RXOBV3 ({where}) reads no abbreviation table"
            if where
            else "the PCF runs no RXOBV3 step"
        ),
        "other": f"RXOBV3 ({where}) reads an abbreviation table other than ${{V_CRDINF}}.ABB",
        "unknown": f"ABBUPD could not be read from RXOBV3.INP in {where}",
    }[state]
    return [
        Finding(f.file, f.kind, f.station, f"{f.detail} (warning only: {why})", False)
        if f.kind == "missing_abb" and f.blocking
        else f
        for f in findings
    ]


def check_pcf(pcf_text: str) -> list[str]:
    """Dangling WAIT and jump references, as problems that block the run."""
    problems = [
        f"PCF line {w.line}: WAIT names {w.pid}, which is not defined"
        for w in find_dangling_waits(pcf_text)
    ]
    problems += [
        f"PCF line {j.line}: {j.keyword} names {j.pid or '(empty)'}, which is not defined"
        for j in find_dangling_jumps(pcf_text).dangling
    ]
    return problems


def fin_present(sol_dir: Path, year: int, doy: int, session_char: str = "0") -> bool:
    """scripts/' test for a solved day: any FIN_<year><session>.* file.

    Deliberately as broad as scripts/' `ls FIN_*`: it also matches a reference
    copy such as FIN_20230110.SNX.gz_REF, so --done fin keeps parity with them.
    """
    return any(sol_dir.glob(f"FIN_{year}{session_for(doy, session_char)}.*"))


def build_plan(
    year: int,
    doy_from: int,
    doy_to: int,
    *,
    done: Callable[[int], bool],
    coverage: Coverage | None,
    references: Iterable[str],
    min_references: int = MIN_REFERENCES,
    listed: Mapping[int, str] | None = None,
) -> RunPlan:
    """Decide which days in [doy_from, doy_to] to run.

    A day is excluded when it is already done, when it is listed by hand (with
    the reason), or when fewer than ``min_references`` reference stations have
    data that day. A day with no data at all is short. Order of precedence is
    that order: a solved day is reported as solved even if it is also short.

    ``coverage`` None skips the reference check and says so as a problem: a plan
    that never looked at the data must not read as one that found it complete.
    """
    last = days_in_year(year)
    if not 1 <= doy_from <= doy_to <= last:
        raise ValueError(f"day range {doy_from}-{doy_to} is not within 1-{last} of {year}")
    refs = {r.upper() for r in references}
    listed = dict(listed or {})
    plan = RunPlan(year=year, todo=[], excluded=[])
    if coverage is None:
        plan.problems.append("no datapool scan: reference-station coverage was not checked")
    elif not refs:
        plan.problems.append("empty reference set: reference-station coverage was not checked")

    for doy in range(doy_from, doy_to + 1):
        if coverage is not None:
            plan.station_counts[doy] = len(coverage.by_day.get(doy, set()))
        if done(doy):
            plan.excluded.append(Excluded(doy, "solved"))
        elif doy in listed:
            plan.excluded.append(Excluded(doy, "listed", listed[doy]))
        elif coverage is not None and refs:
            present = sorted(coverage.by_day.get(doy, set()) & refs)
            if len(present) < min_references:
                detail = f"{len(present)} reference station(s)" + (
                    f": {' '.join(present)}" if present else ""
                )
                plan.excluded.append(Excluded(doy, "short", detail))
            else:
                plan.todo.append(doy)
        else:
            plan.todo.append(doy)
    return plan


def format_plan(plan: RunPlan, *, label: str = "") -> str:
    """The plan as text, laid out like run_phref_year.sh --plan so the two diff."""
    lines = [f"year {plan.year}" + (f"   {label}" if label else "")]
    for a, b in plan.blocks:
        lines.append(f"  DOY {a:03d}-{b:03d}  ({b - a + 1} days)")
    lines.append(f"  total to process: {len(plan.todo)} days")
    by_reason: dict[str, list[Excluded]] = {}
    for e in plan.excluded:
        by_reason.setdefault(e.reason, []).append(e)
    lines.append(f"  already solved and kept: {len(by_reason.get('solved', []))}")
    for e in by_reason.get("short", []) + by_reason.get("listed", []):
        lines.append(f"  excluded DOY {e.doy:03d}  {e.reason}: {e.detail}")
    first = plan.busiest
    if first is not None:
        lines.append(
            f"  preflight: DOY {first:03d} first, the busiest day "
            f"({plan.station_counts[first]} stations)"
        )
    for d, v in plan.maxpar.items():
        lines.append(f"  ADDNEQ2 MAXPAR {d}: {v if v is not None else 'no MAXPAR line'}")
    for p in plan.problems:
        lines.append(f"  PROBLEM: {p}")
    for w in plan.warnings:
        lines.append(f"  WARNING: {w}")
    return "\n".join(lines)


def _env_path(name: str) -> Path:
    v = os.environ.get(name)
    if not v:
        raise SystemExit(f"${name} is not set; source LOADGPS.setvar first")
    return Path(v)


@dataclass
class PlannedRun:
    """A plan and what it was built from, as both CLIs print it."""

    plan: RunPlan
    pcf_path: Path
    pcf_text: str
    sol_dir: Path
    rinex_dir: Path  # V_RNXDIR: what the RINEX header check reads
    sta_file: Path | None  # ${V_REFDIR}/${V_STAINF}.STA: what it checks against
    sources: list[str]  # where the datapool and results directories came from
    label: str
    station_findings: list[Finding] = field(default_factory=list)  # station_files'


def format_station_findings(findings: Iterable[Finding]) -> str:
    """The station-file findings grouped by file and kind, for --check-stations."""
    findings = list(findings)
    if not findings:
        return "station files: no findings"
    lines = [f"station files: {len(findings)} finding(s)"]
    for f in sorted(findings, key=lambda f: (f.file, f.kind, f.station)):
        lines.append(f"  {'PROBLEM' if f.blocking else 'WARNING'}  {f.kind:<20} {f}")
    return "\n".join(lines)


def plan_from_env(
    *,
    campaign: str,
    year: int,
    pcf: str,
    doy_from: int,
    doy_to: int,
    listed: Mapping[int, str] | None = None,
    done_mode: str = "banked",
    session_char: str = "0",
    min_references: int = MIN_REFERENCES,
    sol_dir: Path | None = None,
) -> PlannedRun:
    """Build the plan from the environment LOADGPS.setvar exports ($U, $D, $S).

    This is what ``main`` prints and what run_year runs: one function, so the
    plan a person reads is the plan that runs. ``sol_dir`` overrides the PCF's
    V_RESULT + /SOL.
    """
    u, d, s = _env_path("U"), _env_path("D"), _env_path("S")
    pcf_path = u / "PCF" / f"{pcf}.PCF"
    pcf_text = pcf_path.read_text(errors="replace")

    problems: list[str] = []
    refinf = pcf_variable(pcf_text, "V_REFINF")
    refs: set[str] = set()
    if not refinf:
        problems.append(f"{pcf_path.name} has no V_REFINF: the reference set is unknown")
    else:
        fix = d / "REF54" / f"{refinf}.FIX"
        try:
            refs = fix_stations(fix.read_text(errors="replace"))
        except OSError as exc:
            problems.append(f"cannot read the reference set {fix}: {exc}")

    env = {**os.environ, "D": str(d), "S": str(s), "U": str(u)}
    datadir, data_from = rinex_dir(pcf_text, env, year, fallback=d / campaign)
    sources = [f"datapool: {datadir}  ({data_from})"]
    coverage = scan(datadir, year) if datadir.is_dir() else None
    if coverage is None:
        problems.append(f"no datapool directory {datadir}")
    sta = sta_file(pcf_text, env, year, fallback_dir=d / "REF54")
    if sta is None:
        problems.append(f"{pcf_path.name} has no V_STAINF: the RINEX headers cannot be checked")
    elif not sta.is_file():
        problems.append(f"no station information file {sta}: the RINEX headers cannot be checked")
    else:
        sources.append(f"STA:      {sta}")

    if sol_dir is None:
        resdir, res_from = result_dir(pcf_text, env, year, fallback=s / campaign / str(year))
        sol_dir = resdir / "SOL"
    else:
        res_from = "given"
    sources.append(f"results:  {sol_dir}  ({res_from})")
    if not sol_dir.is_dir():
        # run_year refuses this, and doesn't make the folder: a wrong year or PCF would
        # otherwise start a new, empty archive. Said here, before a preflight is queued.
        problems.append(
            f"no results folder {sol_dir}: make it if this is the campaign's first run of {year}"
        )
    sol = sol_dir
    sc = session_char
    # "none" treats no day as solved: a redo plans its day as if it had never
    # run, so the coverage and station-file checks see it (build_plan reports
    # a solved day as solved before it checks anything else).
    if done_mode == "none":
        done: Callable[[int], bool] = lambda doy: False  # noqa: E731
    elif done_mode == "banked":
        done = lambda doy: fin_banked(sol, year, doy, sc)  # noqa: E731
    else:
        done = lambda doy: fin_present(sol, year, doy, sc)  # noqa: E731
    plan = build_plan(
        year,
        doy_from,
        doy_to,
        done=done,
        coverage=coverage,
        references=refs,
        min_references=min_references,
        listed=listed,
    )
    plan.problems[:0] = problems
    plan.problems += check_pcf(pcf_text)
    findings: list[Finding] = []
    if sta is not None and sta.is_file():
        # Checked over the days that will run: a station missing from the CRD
        # on a day already solved costs this run nothing.
        naming = rxobv3_naming(u / "OPT", pcf_text, sta)
        findings, check_problems, check_sources = check_station_files_for_pcf(
            pcf_text, env, year, d / "REF54", sta, coverage, plan.todo,
            naming.by_file_name, naming.keep_code, naming.bare_code,
        )  # fmt: skip
        if not naming.by_file_name:
            check_sources.append(f"ABB names: any listed STA name passes ({naming.why})")
        elif not _sta_has_type001(sta):
            # D_STACRX's readcruxExit ends the program (exitrc 2).
            plan.problems.append(
                f"{sta.name} has no TYPE 001 section: RXOBV3 reads it and Bernese stops "
                "with 'missed TYPE 001'"
            )
        findings = scope_missing_abb(findings, rxobv3_abbupd(u / "OPT", pcf_text))
        findings = scope_no_rename(findings, naming)
        plan.problems += check_problems
        sources += check_sources
        plan.problems += [str(f) for f in findings if f.blocking]
        plan.warnings += [str(f) for f in findings if not f.blocking]
    plan.maxpar = addneq2_maxpar(u / "OPT", pcf_option_dirs(pcf_text))
    with_data = len(refs & set(coverage.stations if coverage else []))
    label = f"PCF {pcf}   references {refinf} ({with_data} with data)"
    return PlannedRun(plan, pcf_path, pcf_text, sol_dir, datadir, sta, sources, label, findings)


def parse_excludes(items: Iterable[str]) -> dict[int, str]:
    """``DOY:REASON`` (or a bare DOY) per item, as --exclude takes them."""
    listed = {}
    for item in items:
        doy, _, reason = item.partition(":")
        listed[int(doy)] = reason or "excluded by hand"
    return listed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Plan a multi-day BPE run. Runs nothing.")
    ap.add_argument("--campaign", required=True, help="campaign name, e.g. PHREF")
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--pcf", required=True, help="PCF name without .PCF, e.g. PHREF_DLY")
    ap.add_argument("--from", dest="doy_from", type=int, default=1)
    ap.add_argument("--to", dest="doy_to", type=int, default=None)
    ap.add_argument("--min-references", type=int, default=MIN_REFERENCES)
    ap.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="DOY:REASON",
        help="exclude a day by hand, with the reason; repeatable",
    )
    ap.add_argument(
        "--done",
        choices=("banked", "fin"),
        default="banked",
        help="banked: FIN plus the service's .done marker (default). "
        "fin: any FIN_* file, as scripts/ decides",
    )
    ap.add_argument("--session-char", default="0")
    ap.add_argument(
        "--check-stations",
        action="store_true",
        help="also list the station-file findings (STA, CRD, BLQ, ATL, ABB) by file and kind",
    )
    args = ap.parse_args(argv)

    run = plan_from_env(
        campaign=args.campaign,
        year=args.year,
        pcf=args.pcf,
        doy_from=args.doy_from,
        doy_to=args.doy_to or days_in_year(args.year),
        listed=parse_excludes(args.exclude),
        done_mode=args.done,
        session_char=args.session_char,
        min_references=args.min_references,
    )
    for line in run.sources:
        print(line)
    print(format_plan(run.plan, label=run.label))
    if args.check_stations:
        print(format_station_findings(run.station_findings))
    return 0 if run.plan.ok else 1


if __name__ == "__main__":
    sys.exit(main())
