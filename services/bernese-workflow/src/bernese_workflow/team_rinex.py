"""Compare a converted RINEX 2 day with the team's copy of the same day.

Two questions need this:
- before a person accepts a converted day: does the team already have that day,
  and is theirs shorter, longer or the same?
- after: has the accepted day reached the file server yet? The file server is
  the system of record and gps3 never writes to it (docs/SETTLED.md), so a person
  uploads the day. This says when that has happened, so nobody has to tick a box.

The team's copy is read from gps3's own copy of the file server
(/srv/gnss-archive/datapool/PHIVOLCS), never from the server. That copy is only
as new as its last transfer (scripts/transfer_phivolcs_datapool.py).
"""

from __future__ import annotations

import datetime as dt
import gzip
import subprocess
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path

ARCHIVE_DEFAULT = Path("/srv/gnss-archive/datapool/PHIVOLCS")
_END = b"END OF HEADER"


class Unreadable(Exception):
    """A RINEX file that could not be decompressed or has no header, or a missing archive."""


@dataclass
class Comparison:
    """``same``: the observations are identical (headers may differ)."""

    path: str
    same: bool
    epochs_ours: int
    epochs_theirs: int
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def find_copies(archive: Path, station: str, day: dt.date) -> list[Path]:
    """The team's files for a station-day: <year>/ or, for recent years, loose at the top.

    Some days are elsewhere (seen 2026-12-22): 105 of BATU's 2025 days are only in 2026/,
    and BLNA/ and "Old sites"/ (2010 to 2019) hold days of every year together.

    Names are tried one by one: the top folder holds tens of thousands of files,
    so listing it for every day would be slow.
    """
    doy, yy = f"{day:%j}0", f"{day:%y}"
    out = []
    folders = (f"{day.year}", "", f"{day.year + 1}", station.upper(), "Old sites")
    for folder in (archive / name for name in folders):
        for code in dict.fromkeys((station.upper(), station.lower())):
            for kind in "odOD":
                for z in ("", ".gz", ".Z"):
                    p = folder / f"{code}{doy}.{yy}{kind}{z}"
                    if p.is_file():
                        out.append(p)
    return out


def uncompressed(path: Path, crx2rnx: str) -> bytes:
    """A RINEX 2 file's plain text, whatever it is packed in (.gz, .Z, Hatanaka)."""
    data = path.read_bytes()
    name = path.name
    if name.endswith(".gz"):
        data, name = gzip.decompress(data), name[:-3]
    elif name.endswith(".Z"):
        # gzip reads compress(1) files; Python's gzip module doesn't.
        r = subprocess.run(["gzip", "-dc"], input=data, capture_output=True)
        if r.returncode != 0:
            raise Unreadable(f"{path.name}: {r.stderr.decode(errors='replace').strip()[:200]}")
        data, name = r.stdout, name[:-2]
    if name[-1] in "dD":
        r = subprocess.run([crx2rnx, "-", "-"], input=data, capture_output=True)
        # CRX2RNX exits 2 on a warning, with its output complete.
        if r.returncode not in (0, 2):
            raise Unreadable(f"{path.name}: {r.stderr.decode(errors='replace').strip()[:200]}")
        data = r.stdout
    return data


def plain_name(name: str) -> str:
    """The name ``uncompressed`` content goes by: BATU0010.25d.gz is BATU0010.25o."""
    name = name.removesuffix(".gz").removesuffix(".Z")
    return name[:-1] + {"d": "o", "D": "O"}.get(name[-1], name[-1])


def observations(path: Path, crx2rnx: str) -> bytes:
    """Everything after the header, uncompressed, with line ends and padding normalised."""
    try:
        data = uncompressed(path, crx2rnx)
    except (OSError, EOFError, zlib.error) as exc:
        raise Unreadable(f"{path.name}: {exc}") from None
    head, sep, rest = data.partition(_END)
    if not sep:
        raise Unreadable(f"{path.name}: no END OF HEADER")
    lines = rest.split(b"\n")[1:]  # the rest of the END OF HEADER line itself
    return b"\n".join(line.rstrip() for line in lines).rstrip()


def _epochs(obs: bytes) -> int:
    from pogf_geodetic_suite.conversion.raw_to_rinex import obs_epochs

    # obs_epochs skips to the first END OF HEADER. The file's own is already gone, and
    # one inside the observations (files joined end to end) would hide what is before it.
    return len(obs_epochs("END OF HEADER\n" + obs.decode("latin-1")))


def compare(
    ours: Path, archive: Path, station: str, day: dt.date, crx2rnx: str
) -> list[Comparison]:
    """``ours`` against each of the team's copies of the day; empty when they have none."""
    if not archive.is_dir():  # not mounted, or a wrong path: that is not "they have none"
        raise Unreadable(f"{archive} is not there, so the team's copy can't be checked")
    copies = find_copies(archive, station, day)
    if not copies:
        return []
    mine = observations(ours, crx2rnx)
    n = _epochs(mine)
    out = []
    for p in copies:
        try:
            theirs = observations(p, crx2rnx)
        except Unreadable as exc:
            out.append(Comparison(str(p), False, n, 0, f"could not be read: {exc}"))
            continue
        out.append(Comparison(str(p), theirs == mine, n, _epochs(theirs)))
    return out
