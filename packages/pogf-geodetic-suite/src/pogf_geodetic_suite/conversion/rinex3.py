"""A daily RINEX 2 file from ``rinex-convert`` to RINEX 3, with gfzrnx.

teqc writes only RINEX 2, so RINEX 3 output is a reformatting of the checked
RINEX 2 day: gfzrnx does the conversion, and this module fixes the labels gfzrnx
leaves incomplete and then checks every observation value. Used only where a run
needs RINEX 3 (``rinex-convert --rinex3``); RINEX 2 stays the default.

WHY THE LABELS ARE FIXED HERE

RINEX 2 names a phase observation ``L1`` or ``L2`` without saying which signal
was tracked. RINEX 3 adds a tracking attribute (``L1C``, ``L2W``). gfzrnx maps
the code observations itself (P2 to C2W, C2 to C2C, and so on) but cannot know
which signal a bare ``L2`` came from, so it writes RINEX 3.01 with ``L1``,
``L2``, ``S1`` and ``S2`` left without an attribute. Bernese 5.4 selects GPS
phase only by attribute (``OBSERV.SEL``: ``L1W L1C L1X``, ``L2W L2C ...``), so
those files would very likely have no usable phase.

The labels used here come from teqc's documentation, which is evidence but not
proof. teqc runs without ``+L2C_L2``, and its documented default puts the phase
and SNR of the C/A-code block in ``L1``/``S1`` and of the P2-code block in
``L2``/``S2``. That gives ``L1C``/``S1C`` and ``L2W``/``S2W`` for GPS.

**NOT YET FOR PRODUCTION: the L2 labels are unconfirmed.**
- **GPS ``L2`` without ``P2``.** On the APAR (Leica GRX1200PRO, 2020-21) and
  ISAB (Trimble NetRS, 2016) samples, 56-65% of GPS satellite-epochs have
  ``L2`` and ``C2`` (L2C code) but no ``P2``, about the share of satellites
  that broadcast L2C. That phase may come from L2C tracking (RINEX 3 ``L2X`` or
  ``L2L``), not ``L2W``. The PIVS NetR9 sample always has ``P2``.
- **GLONASS ``L2P``/``S2P``.** This is the same reading of the P-code block,
  but teqc documents its default for GPS only, so it is an inference.
- **``C2``, GPS L2C code.** It gets gfzrnx's own label, ``C2C``. RINEX 3 labels
  L2C code S, L or X, so ``C2C`` is gfzrnx's label, not the tracked signal.
  Bernese 5.4 prefers ``C2W`` (from ``P2``) for GPS code, which is missing on
  exactly those satellite-epochs.

The labels decide which biases Bernese applies, and the value check below
can't see them. They are to be settled by importing one day as RINEX 2 and as
RINEX 3 through Bernese 5.4 (RXOBV3) and comparing the results
(``rinex_conversion_design.md``).

These labels are for rinex-convert's own output only. Don't use them on RINEX 2
from elsewhere. Any observation type still without an attribute after
relabelling holds the day.

THE CHECK

The RINEX 2 and RINEX 3 files are both parsed here, independently of gfzrnx.
Every satellite in every epoch (event flags 0 and 1) must carry the same value
and the same LLI and signal strength under the mapped type, and the RINEX 3 file
must hold nothing the RINEX 2 file doesn't.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

# RINEX 2 code observations, as gfzrnx maps them (its manual, "RINEX-2 to
# RINEX-3/4"). Listed here only so the value check knows where each one goes.
CODE_MAP = {
    "G": {"C1": "C1C", "P1": "C1W", "C2": "C2C", "P2": "C2W"},
    "R": {"C1": "C1C", "P1": "C1P", "C2": "C2C", "P2": "C2P"},
}

# Phase and signal strength, which gfzrnx leaves without an attribute. See the
# module docstring for where these come from.
ATTRIBUTES = {
    "G": {"L1": "L1C", "S1": "S1C", "L2": "L2W", "S2": "S2W"},
    "R": {"L1": "L1C", "S1": "S1C", "L2": "L2P", "S2": "S2P"},
}

RX3_NAME = re.compile(r"^([A-Z0-9]{9})_R_(\d{4})(\d{3})0000_01D_\d\d[SMHDU]_[A-Z]O\.rnx$")

TIMEOUT_S = 1800

Epoch = tuple[int, int, int, int, int, int]  # y, m, d, h, min, 1e-7 s
Obs = dict[tuple[Epoch, str], dict[str, str]]  # (epoch, sat) -> type -> 16-char field


def find_gfzrnx() -> str | None:
    """``$GFZRNX_BIN``, else gfzrnx on PATH or in ~/bin, else the newest
    ~/gfzrnx/gfzrnx_*_lx64. ~/bin is not on PATH under cron, as for ``find_tool``."""
    env = os.environ.get("GFZRNX_BIN")
    if env:
        return env
    found = shutil.which("gfzrnx")
    if found:
        return found
    home_bin = Path.home() / "bin" / "gfzrnx"
    if home_bin.is_file():
        return str(home_bin)
    # Numerically, so gfzrnx_2.10 sorts after gfzrnx_2.9.
    builds = sorted(
        (Path.home() / "gfzrnx").glob("gfzrnx_*_lx64"),
        key=lambda p: [int(x) for x in re.findall(r"\d+", p.name)],
    )
    return str(builds[-1]) if builds else None


def gfzrnx_version(gfzrnx: str) -> str:
    try:
        r = subprocess.run(
            [gfzrnx, "-h"], capture_output=True, text=True, errors="replace", timeout=60
        )
    except subprocess.TimeoutExpired:
        return "unknown (gfzrnx -h timed out)"
    m = re.search(r"VERSION:\s*(\S+)", r.stdout + r.stderr)
    return m[1] if m else Path(gfzrnx).name


# --------------------------------------------------------------------------
# Header relabelling
# --------------------------------------------------------------------------


def relabel(text: str) -> tuple[str, list[str]]:
    """Give the attribute-less types in SYS / # / OBS TYPES their attribute.

    Also replaces gfzrnx's placeholder SYS / PHASE SHIFT line (the system letter
    alone, which gfzrnx's own ``-chk`` rejects as missing) with one line per
    phase type and the correction left blank: RINEX 3 for "not known". No
    correction was applied to these phases.

    Returns (new text, types still without an attribute, as "G:L5").
    """
    out, left = [], []
    system = ""
    types: dict[str, list[str]] = {}
    in_header = True
    for line in text.splitlines(keepends=True):
        label = line[60:] if in_header else ""
        if label.startswith("SYS / # / OBS TYPES"):
            if line[0] != " ":
                system = line[0]
            body = list(line[:60].ljust(60))
            for k in range(13):
                start = 7 + 4 * k
                code = "".join(body[start : start + 3])
                if not code.strip():
                    continue
                if code[2] == " ":
                    new = ATTRIBUTES.get(system, {}).get(code[:2])
                    if new is None:
                        left.append(f"{system}:{code.strip()}")
                    else:
                        body[start : start + 3] = list(new)
                types.setdefault(system, []).append("".join(body[start : start + 3]))
            line = "".join(body) + line[60:]
        elif label.startswith("SYS / PHASE SHIFT") and not line[1:60].strip():
            phases = [t for t in types.get(line[0], []) if t[0] == "L"]
            if phases:
                end = "\r\n" if line.endswith("\r\n") else "\n"
                out.extend(f"{line[0]} {t}".ljust(60) + "SYS / PHASE SHIFT" + end for t in phases)
                continue
        elif label.startswith("END OF HEADER"):
            in_header = False
        out.append(line)
    return "".join(out), left


# --------------------------------------------------------------------------
# Parsing, for the value check
# --------------------------------------------------------------------------


def _epoch(year: int, rest: list[str], sec: str) -> Epoch:
    mo, d, h, mi = (int(x) for x in rest)
    return (year, mo, d, h, mi, round(float(sec) * 10_000_000))


def _fields(data: str, n: int) -> list[str]:
    data = data.ljust(16 * n)
    return [data[16 * i : 16 * i + 16] for i in range(n)]


def _header_end(lines: list[str]) -> int:
    for i, line in enumerate(lines):
        if line[60:].startswith("END OF HEADER"):
            return i + 1
    raise ValueError("no END OF HEADER")


def parse_rinex2(text: str) -> Obs:
    lines = text.splitlines()
    types: list[str] = []
    for line in lines:
        if line[60:].startswith("# / TYPES OF OBSERV"):
            types += line[6:60].split()
        if line[60:].startswith("END OF HEADER"):
            break
    i = _header_end(lines)
    per_sat = (len(types) + 4) // 5
    obs: Obs = {}
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        flag = int(line[28])
        n = int(line[29:32])
        if flag == 6:  # cycle slip records: a satellite list, then n observation records
            i += 1 + max(n - 1, 0) // 12 + n * per_sat
            continue
        if flag > 1:  # event records 2-5: n header lines
            i += 1 + n
            continue
        yy = int(line[1:3])
        ep = _epoch(2000 + yy if yy < 80 else 1900 + yy, line[3:15].split(), line[15:26])
        sats = line[32:68]
        i += 1
        for _ in range((n - 1) // 12):
            sats += lines[i][32:68]
            i += 1
        for k in range(n):
            sat = sats[3 * k : 3 * k + 3]
            sat = ("G" + sat[1:] if sat[0] == " " else sat).replace(" ", "0")
            data = "".join(lines[i + j][:80].ljust(80) for j in range(per_sat))
            i += per_sat
            row = [f for j in range(per_sat) for f in _fields(data[80 * j : 80 * j + 80], 5)]
            values = {t: row[m] for m, t in enumerate(types)}
            obs[(ep, sat)] = {t: v for t, v in values.items() if v.strip()}
    return obs


def parse_rinex3(text: str) -> Obs:
    lines = text.splitlines()
    types: dict[str, list[str]] = {}
    system = ""
    for line in lines:
        if line[60:].startswith("SYS / # / OBS TYPES"):
            if line[0] != " ":
                system = line[0]
            types.setdefault(system, []).extend(line[7:60].split())
        if line[60:].startswith("END OF HEADER"):
            break
    i = _header_end(lines)
    obs: Obs = {}
    while i < len(lines):
        line = lines[i]
        if not line.startswith(">"):
            i += 1
            continue
        flag = int(line[31])
        n = int(line[32:35])
        i += 1
        if flag > 1:
            i += n
            continue
        ep = _epoch(int(line[2:6]), line[6:18].split(), line[18:29])
        for _ in range(n):
            rec = lines[i]
            i += 1
            sat = rec[:3].replace(" ", "0")
            t = types.get(sat[0], [])
            fields = _fields(rec[3:], len(t))
            obs[(ep, sat)] = {k: v for k, v in zip(t, fields, strict=True) if v.strip()}
    return obs


def _same(a: str, b: str) -> bool:
    """Value, LLI and signal strength equal; a blank flag and a 0 differ."""
    return a[:14].strip() == b[:14].strip() and a[14:16] == b[14:16]


def compare(rx2: Obs, rx3: Obs) -> list[str]:
    """Differences between the two files, as reasons; empty when they agree."""
    problems: list[str] = []
    # A satellite with no value at all is no observation, on either side.
    rx3 = {k: v for k, v in rx3.items() if v}

    def note(msg: str) -> None:
        if len(problems) < 5:
            problems.append(msg)
        elif len(problems) == 5:
            problems.append("(further differences not listed)")

    expected: Obs = {}
    for key, values in rx2.items():
        mapping = {**CODE_MAP.get(key[1][0], {}), **ATTRIBUTES.get(key[1][0], {})}
        mapped = {}
        for t, v in values.items():
            if t not in mapping:
                note(f"{key[1]} {t}: no RINEX 3 type for this observation")
                continue
            mapped[mapping[t]] = v
        if mapped:
            expected[key] = mapped
    for key in sorted(expected.keys() - rx3.keys()):
        note(f"{key[1]} at {key[0]} is in the RINEX 2 file but not the RINEX 3 file")
    for key in sorted(rx3.keys() - expected.keys()):
        note(f"{key[1]} at {key[0]} is in the RINEX 3 file but not the RINEX 2 file")
    for key in sorted(expected.keys() & rx3.keys()):
        want, got = expected[key], rx3[key]
        for t in sorted(want.keys() | got.keys()):
            if t not in got or t not in want or not _same(want[t], got[t]):
                note(f"{key[1]} {t} at {key[0]}: {want.get(t)!r} became {got.get(t)!r}")
    return problems


# --------------------------------------------------------------------------
# Conversion
# --------------------------------------------------------------------------


SYSTEM_NAMES = {"G": "GPS", "R": "GLONASS", "E": "Galileo", "C": "BeiDou", "J": "QZSS", "S": "SBAS"}


@dataclass
class Rinex3Result:
    path: Path | None
    held: list[str]  # reasons the day was not converted
    notes: list[str]  # what the file leaves out
    command: list[str]


def to_rinex3(rinex2: Path, work: Path, gfzrnx: str, *, country: str = "PHL") -> Rinex3Result:
    """Convert one daily RINEX 2 file and check it.

    The name is gfzrnx's daily form, ``SSSS00CCC_R_YYYYDDD0000_01D_30S_MO.rnx``,
    with 00 for the monument and receiver numbers. ``-sei in`` makes it a daily
    name even when the data start after midnight.

    Only GPS and GLONASS go into the file: they are the systems whose RINEX 2
    labels have a known RINEX 3 attribute. Other systems are left out and
    counted in the notes; the raw files still hold them.
    """
    # Latin-1 throughout: it maps every byte to one character and back, so a
    # non-ASCII byte in a header comment neither stops the parse nor changes
    # length (and shifts the header labels) when the file is written back.
    try:
        rx2 = parse_rinex2(rinex2.read_text(encoding="latin-1"))
    except (ValueError, IndexError) as e:
        return Rinex3Result(None, [f"could not parse the RINEX 2 day: {e}"], [], [])
    systems = Counter(sat[0] for _, sat in rx2)
    keep = "".join(sorted(s for s in systems if s in ATTRIBUTES))
    notes = [
        f"{n} {SYSTEM_NAMES.get(s, s)} satellite-epochs left out of the RINEX 3 file: "
        "no known RINEX 3 attribute for their RINEX 2 labels"
        for s, n in sorted(systems.items())
        if s not in ATTRIBUTES
    ]
    out = work / f"rx3_{rinex2.name}"
    out.mkdir()
    cmd = [
        gfzrnx,
        "-q",
        "-finp",
        str(rinex2),
        "-vosc",
        "3",
        "-satsys",
        keep,
        "-sei",
        "in",
        "-fout",
        f"{out}/::RX3::00,{country}",
    ]
    if not keep:
        return Rinex3Result(None, ["no GPS or GLONASS observations"], notes, cmd)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return Rinex3Result(None, [f"gfzrnx timed out after {TIMEOUT_S} s"], notes, cmd)
    files = [f for f in out.iterdir() if RX3_NAME.match(f.name)]
    if r.returncode != 0 or len(files) != 1:
        msg = f"gfzrnx exited {r.returncode} and wrote {len(files)} daily files: {r.stderr[:200]}"
        return Rinex3Result(None, [msg], notes, cmd)
    text, left = relabel(files[0].read_text(encoding="latin-1"))
    if left:
        return Rinex3Result(None, [f"no known RINEX 3 attribute for {', '.join(left)}"], notes, cmd)
    files[0].write_text(text, encoding="latin-1")
    kept = {k: v for k, v in rx2.items() if k[1][0] in keep}
    try:
        diff = compare(kept, parse_rinex3(text))
    except (ValueError, IndexError) as e:
        return Rinex3Result(None, [f"could not parse gfzrnx's RINEX 3 file: {e}"], notes, cmd)
    if diff:
        return Rinex3Result(
            None, ["the RINEX 3 file differs from the RINEX 2 day:", *diff], notes, cmd
        )
    errors = format_errors(files[0], gfzrnx)
    if errors:
        return Rinex3Result(None, ["gfzrnx -chk reports errors:", *errors[:5]], notes, cmd)
    return Rinex3Result(files[0], [], notes, cmd)


def format_errors(path: Path, gfzrnx: str) -> list[str]:
    """gfzrnx's extended format check: its error (E) and fatal (F) messages.

    Warnings are not counted: one always appears, because the header's MARKER
    NAME is the 4-character station and the file name carries 9 characters.
    """
    chk = path.with_name(path.name + ".chk")
    try:
        r = subprocess.run(
            [gfzrnx, "-finp", str(path), "-chk", "-f", "-fout", str(chk)],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return [f"timed out after {TIMEOUT_S} s"]
    finally:
        chk.unlink(missing_ok=True)
    found = []
    for line in (r.stdout + r.stderr).splitlines():
        cols = [c.strip() for c in line.split("|")]
        if len(cols) >= 6 and cols[1] in ("E", "F"):
            found.append(cols[5])
    if r.returncode != 0 and not found:
        found.append(f"gfzrnx -chk exited {r.returncode}")
    return found
