#!/usr/bin/env python3
"""Merge ocean-loading (BLQ) station blocks into an existing Bernese BLQ file.

WHY THIS IS NEEDED
`LUZON.BLQ` covers the 135 local PHIVOLCS stations and none of the IGS
fiducials. With the fiducials staged, `GPSEDT` stops:

    *** SR GTOCNL: OCEAN LOADING CORRECTION VALUES NOT FOUND
                   STATION NAME : ALIC 50137M001
                   FILE NAME    : ${P}/LUZON/STA/LUZON.BLQ

No `.BLQ` anywhere in the 5.2 capture contains ALIC, so this is not a staging
mistake — the coefficients were never computed for those sites. They come from
the Chalmers/Onsala OTL service, which delivers by **email**, so acquiring them
is a manual step. This handles everything on either side of that step.

WHY IT DOES NOT JUST APPEND
Bernese matches BLQ stations by name, and a duplicate block is worse than a
missing one: GTOCNL takes the first block that matches and never reads the
rest, so an updated block appended below an old one has no effect, and
nothing in the file says which one is used. This refuses to add a station
that is already present unless `--replace` is given, and reports rather than
guessing.

New blocks are inserted BEFORE `$$ END TABLE`, so the marker stays the last
line as OLMPP writes it, and the incoming file's own header (everything above
its first station) is dropped rather than carried in mid-file. This is
tidiness, not a fix: an earlier version of this note said Bernese stops
reading at the marker, and that was wrong. GTOCNL reads the file to its end
(PHSUP 2026 DOY 230, 2026-12-10: AGUS's block moved below the marker gave
coordinates identical to production; docs/SETTLED.md).

Line endings are preserved: these files are CRLF, and rewriting them as LF is
an unnecessary change to a file other tools read.

Usage:
    scripts/merge_blq.py --blq <target.BLQ> --new <onsala-reply.txt>
    scripts/merge_blq.py --blq ... --new ... --apply
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

# A station name line in real Scherneck/Onsala BLQ output, verified against
# LUZON.BLQ rather than against the documented example:
#
#     "  ABUY               ABUY"          name REPEATED
#     "  ALBU     \t         ALBU"         and sometimes tab-separated
#
# A first attempt matched a single token and found ZERO stations in a file
# holding 135 -- the documented "  NAME" form is not what the service emits.
# Data rows also begin with two spaces, so the discriminator is the token count
# (1-2) plus a non-numeric first token; amplitude and phase rows carry 11
# numeric values. Files are CRLF, which splitlines() handles.
_NUMERIC_RE = re.compile(r"^[-.\d]")


def _station_name(line: str) -> str | None:
    """Return the site name if this is a station header line, else None."""
    if line.strip().startswith("$$") or not line.startswith("  "):
        return None
    tok = line.split()
    if not tok or len(tok) > 2 or _NUMERIC_RE.match(tok[0]):
        return None
    # The second token is whatever the CRD carries in that column: local sites
    # repeat the name ("ABUY ABUY"), IGS sites carry a DOMES ("ALIC 50137M001").
    # An earlier version required the two to be EQUAL, which held for all 135
    # local stations and rejected every fiducial the moment one was added --
    # a rule generalised from the only examples available at the time.
    # Any 1-2 token line with a non-numeric first token is a name line; data
    # rows carry 11 numeric values and $$ lines are excluded above.
    return tok[0].upper()


def parse_blocks(text: str) -> dict[str, list[str]]:
    """Split BLQ text into {station: [lines]} — the block plus its $$ comments.

    A block runs from its name line until the next name line, so leading $$
    comment lines that belong to a station travel with it.
    """
    lines = text.splitlines()
    blocks: dict[str, list[str]] = {}
    current: str | None = None
    buf: list[str] = []
    pending: list[str] = []

    for ln in lines:
        name = _station_name(ln)
        if name:
            if current:
                blocks[current] = buf
            current = name
            buf = pending + [ln]
            pending = []
        elif current is None and ln.strip().startswith("$$"):
            pending.append(ln)          # file header, kept out of any block
        elif current is not None:
            if ln.strip().startswith("$$") and _looks_like_header(ln):
                pending.append(ln)      # header for the NEXT station
            else:
                buf.append(ln)
    if current:
        blocks[current] = buf
    return blocks


def _looks_like_header(line: str) -> bool:
    """True for the $$ banner lines Onsala emits before each station block."""
    low = line.lower()
    return any(k in low for k in ("column order", "ocean loading", "scherneck", "olfg"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--blq", type=Path, required=True, help="target BLQ to merge into")
    ap.add_argument("--new", type=Path, required=True, help="Onsala reply containing new blocks")
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    ap.add_argument("--replace", action="store_true", help="overwrite stations already present")
    args = ap.parse_args()

    for f in (args.blq, args.new):
        if not f.is_file():
            print(f"FATAL: not found: {f}", file=sys.stderr)
            return 1

    target_text = args.blq.read_text(encoding="ascii", errors="replace")
    existing = parse_blocks(target_text)
    incoming = parse_blocks(args.new.read_text(encoding="ascii", errors="replace"))

    print(f"target   : {args.blq}  ({len(existing)} stations)")
    print(f"incoming : {args.new}  ({len(incoming)} stations)\n")

    if not incoming:
        print("No station blocks parsed from the reply. Check that it is the raw")
        print("BLQ text and not an HTML page or a quoted-printable email body.")
        return 1

    to_add, clash = [], []
    for name in incoming:
        (clash if name in existing else to_add).append(name)

    if to_add:
        print(f"will add ({len(to_add)}): {' '.join(sorted(to_add))}")
    if clash:
        verb = "will REPLACE" if args.replace else "already present, SKIPPING"
        print(f"{verb} ({len(clash)}): {' '.join(sorted(clash))}")
        if not args.replace:
            print("  (pass --replace to overwrite them)")

    # Position the key line. GTOCNL reads the name with FORMAT(2X,A4), then
    # re-reads with FORMAT(//,2X,A10): the "//" SKIPS TWO RECORDS, so the 10-char
    # key comes from the THIRD line after the name and must carry the station
    # name at columns 4-7 (the match is OLNAME == OLNUMB(2:5)).
    #
    # Onsala emits a "$$ NAME,   RADI TANG  lon/lat: ..." line that carries it,
    # but its position varies: three comment lines for interpolated sites
    # ("FES2004_PP ID:", "Computed by OLMPP", "$$ NAME,") and two for sites
    # needing none ("Complete FES2004", "$$ NAME,"). Padding must go BEFORE that
    # line, not after, or the read lands on a blank comment and the station is
    # silently unmatched.
    for name in list(incoming):
        blk = incoming[name]
        name_idx = next((i for i, ln in enumerate(blk) if _station_name(ln)), 0)
        key_idx = next(
            (i for i, ln in enumerate(blk)
             if ln.strip().startswith(f"$$ {name}") or ln.strip().startswith(f"$$ {name.lower()}")),
            None,
        )
        if key_idx is None:
            print(f"  WARNING {name}: no '$$ {name}, ...' key line found; "
                  f"GTOCNL will not match this station")
            continue
        want = name_idx + 3
        if key_idx < want:
            blk = blk[:key_idx] + ["$$"] * (want - key_idx) + blk[key_idx:]
            incoming[name] = blk
            print(f"  {name}: key line moved from position {key_idx - name_idx} to 3")
        elif key_idx > want:
            print(f"  WARNING {name}: key line at position {key_idx - name_idx}, "
                  f"expected 3")

    # Sanity-check each incoming block: 6 numeric rows, 11 columns each.
    bad = []
    for name in to_add + (clash if args.replace else []):
        rows = [ln for ln in incoming[name]
                if ln.strip() and not ln.strip().startswith("$$")
                and not _station_name(ln)]
        numeric = [r for r in rows if len(r.split()) == 11]
        if len(numeric) != 6:
            bad.append(f"{name}: {len(numeric)} rows of 11 values (expected 6)")
    if bad:
        print("\nMALFORMED BLOCKS — refusing:")
        for b in bad:
            print(f"  {b}")
        print("\nBernese needs 3 amplitude rows then 3 phase rows, 11 values each.")
        return 1
    print("\nall incoming blocks have 6 rows x 11 values")

    if not args.apply:
        print("\nDry run — nothing written. Re-run with --apply.")
        return 0

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = args.blq.with_suffix(f".BLQ.bak-{stamp}")
    shutil.copy2(args.blq, backup)

    # Detect from RAW BYTES. Path.read_text() uses universal newlines and has
    # already turned \r\n into \n by this point, so testing target_text for
    # "\r\n" is always False and silently rewrites a CRLF file as LF.
    crlf = b"\r\n" in args.blq.read_bytes()
    eol = "\r\n" if crlf else "\n"
    lines = target_text.splitlines()

    # Insert BEFORE the terminator, so it stays the file's last line. Bernese
    # reads past it (see the module docstring); this is the file's layout only.
    end_idx = next(
        (i for i, ln in enumerate(lines) if ln.strip().startswith("$$ END TABLE")),
        len(lines),
    )
    new_lines: list[str] = []
    for name in to_add:
        # Drop the reply's file-level header AND its terminators: a second
        # "$$ END TABLE" in mid-file would mislead a reader of the file, and
        # this script's own insertion point is the first one.
        blk = [ln.rstrip("\r") for ln in incoming[name]
               if not ln.strip().startswith(("$$ END TABLE", "$$ END HEADER"))]
        new_lines.extend(blk)
        new_lines.append("$$")
    merged_lines = lines[:end_idx] + new_lines + lines[end_idx:]

    if args.replace:
        for name in clash:
            old, new = existing[name], incoming[name]
            i = merged_lines.index(old[0])
            merged_lines[i:i + len(old)] = [ln.rstrip("\r") for ln in new]

    args.blq.write_text(eol.join(merged_lines) + eol, encoding="ascii")
    print(f"  inserted before line {end_idx + 1} ($$ END TABLE); line endings: "
          f"{'CRLF' if crlf else 'LF'}")
    merged = parse_blocks(args.blq.read_text(encoding="ascii", errors="replace"))
    print(f"\nwrote {args.blq}  ({len(existing)} -> {len(merged)} stations)")
    print(f"backup: {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
