#!/usr/bin/env python3
"""Stage one year's daily observation files for a 5.4 run: links only, any year.

WHY NOT THE OTHER STAGING SCRIPTS
- stage_parity_2025.py is written around 2025 and the gps2 copy.
- stage_national_campaign.sh also installs the campaign's STA, BLQ and CRD from
  the as-fetched file-server metadata. Run against a campaign whose station
  files have since been corrected (PHSUP, PHNAT), it would replace them.

This one touches nothing but $D/<campaign>, and there only links for the year
and day range asked for. It never touches a regular file or another year.

WHAT IS STAGED
Every daily file for the year, one per station-day:

- RINEX 2 from --rinex2 (a folder of the file-server copy: `<year>/` up to
  2023, the top level from 2024), names `ssssddd0.yyo`, `.yyd`, `.yyd.gz`.
  Give --rinex2 more than once to stage from several folders: days converted on
  gps3 and accepted ($D/RINEX2/<year>) with the rest from the file-server copy.
- RINEX 3 long names from --rinex3 (default $D/RINEX3, where
  fetch_fiducial_obs.sh puts the IGS fiducials).

WHEN A STATION-DAY HAS MORE THAN ONE FILE
- RINEX 3 wins over RINEX 2, as RNX_COP's own priority list would have it and
  as the 2025 staging did.
- Among several --rinex2 folders, the one given FIRST wins, whatever the
  packing. So put $D/RINEX2/<year> first where an accepted day should replace the
  team's, last where it should only fill a gap. The stations and days where the
  order decided are printed. The next two rules hold inside one folder.
- One observation in several packings counts as one station-day (65 of 2024,
  one of 2023). The most direct packing is linked: `.24o` as it is, else the
  Hatanaka-compressed `.24d.gz`, else `.24o.gz`.
- Two files in the same packing (differing only in letter case, say) are
  ambiguous, and the script refuses rather than choose.

Only daily files are linked: session character `0` for RINEX 2, `_01D_` for
RINEX 3, as RNX_COP globs. RINEX 2 links take an upper-case station code,
because RNX_COP globs on the code it is given; the source bytes are untouched.

Usage:
    scripts/stage_year_obs.py --year 2023 --campaign PHSUP \\
        --rinex2 /srv/gnss-archive/datapool/PHIVOLCS/2023              # dry run
    scripts/stage_year_obs.py --year 2023 --campaign PHSUP --rinex2 ... --apply
    ... --exclude PALA --exclude MABN        # stations to leave out
    ... --rinex2 $D/RINEX2/2025 --rinex2 /srv/gnss-archive/datapool/PHIVOLCS

RUNNING IT AGAIN
A second run makes what is missing and leaves the rest. When its choices have
changed (a RINEX 3 file has arrived for a station-day linked as RINEX 2, or a
station is now excluded), the links it no longer chooses would run beside
their replacements, so it refuses until told to remove them with --prune. The
dry run reports the same refusals --apply would make.

A link that keeps its name but now has another source (a --rinex2 folder left
out this time, or the order changed) is repointed without --prune. Both runs name
those stations and days, with the folder the link pointed into before.
"""
from __future__ import annotations

import argparse
import collections
import os
import re
import sys
from pathlib import Path

Key = tuple[str, int]  # (station, day of year)


def patterns(year: int) -> tuple[re.Pattern, re.Pattern]:
    yy = f"{year % 100:02d}"
    rx2 = re.compile(rf"^([A-Za-z0-9]{{4}})(\d{{3}})0\.{yy}([oOdD])(\.gz|\.Z)?$")
    rx3 = re.compile(rf"^([A-Z0-9]{{4}})\S*_R_{year}(\d{{3}})\d{{4}}_01D_\S*[oO]\.(?i:rnx|crx)(\.gz|\.Z)?$")
    return rx2, rx3


def index_dir(directory: Path, pattern: re.Pattern) -> dict[Key, list[Path]]:
    found: dict[Key, list[Path]] = collections.defaultdict(list)
    for path in sorted(directory.iterdir()):
        if m := pattern.match(path.name):
            found[(m[1].upper(), int(m[2]))].append(path)
    return found


def first_folder_wins(
    folders: list[dict[Key, list[Path]]],
) -> tuple[dict[Key, list[Path]], dict[Key, list[int]]]:
    """(each station-day's files from the first folder holding it, and for the
    station-days in more than one folder, the numbers of all that hold it)."""
    merged: dict[Key, list[Path]] = {}
    holders: dict[Key, list[int]] = collections.defaultdict(list)
    for i, found in enumerate(folders):
        for key, files in found.items():
            merged.setdefault(key, files)
            holders[key].append(i)
    return merged, {key: held for key, held in holders.items() if len(held) > 1}


def day_list(doys: list[int]) -> str:
    """Sorted days as ranges: 001-003 007."""
    runs: list[list[int]] = []
    for d in doys:
        if runs and d == runs[-1][1] + 1:
            runs[-1][1] = d
        else:
            runs.append([d, d])
    return " ".join(f"{a:03d}" if a == b else f"{a:03d}-{b:03d}" for a, b in runs)


def _rank(name: str, pattern: re.Pattern) -> int:
    """Lower is preferred: an observation file as it is, then Hatanaka-compressed
    (the form thousands of 2025 station-days ran from), then a gzipped observation file."""
    m = pattern.match(name)
    if m[3] in "oO":
        return 0 if not m[4] else 2
    return 1


def one_rinex2(files: list[Path], pattern: re.Pattern) -> Path | None:
    """The file to link for a station-day, or None when the choice is not clear.

    Several files for one station-day are normally one observation in several
    packings (`.24o`, `.24d.gz`, `.24o.gz`); the most direct packing is taken.
    Two files in the same packing (names differing in letter case) are None.
    """
    best = min(_rank(f.name, pattern) for f in files)
    top = [f for f in files if _rank(f.name, pattern) == best]
    return top[0] if len(top) == 1 else None


def choose(
    rx2: dict[Key, list[Path]], rx3: dict[Key, list[Path]], rx2_pattern: re.Pattern,
    first: int, last: int, exclude: set[str],
) -> tuple[dict[str, Path], collections.Counter, list[tuple[Key, list[str]]]]:
    """(link name -> source, counts by kind, ambiguous station-days)."""
    links: dict[str, Path] = {}
    used: collections.Counter = collections.Counter()
    ambiguous: list[tuple[Key, list[str]]] = []
    for key in sorted(set(rx2) | set(rx3)):
        code, doy = key
        if not first <= doy <= last or code in exclude:
            continue
        if key in rx3:
            if len(rx3[key]) > 1:
                ambiguous.append((key, [p.name for p in rx3[key]]))
                continue
            links[rx3[key][0].name] = rx3[key][0]
            used["RINEX 3"] += 1
            if key in rx2:
                used["RINEX 2 left out for a RINEX 3 file"] += 1
            continue
        src = one_rinex2(rx2[key], rx2_pattern)
        if src is None:
            ambiguous.append((key, [p.name for p in rx2[key]]))
            continue
        links[code + src.name[4:]] = src
        used["RINEX 2"] += 1
        if len(rx2[key]) > 1:
            used["other packings of a staged file left out"] += len(rx2[key]) - 1
    return links, used, ambiguous


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--campaign", required=True, help="links go to $D/<campaign>")
    ap.add_argument("--rinex2", type=Path, required=True, action="append", metavar="FOLDER",
                    help="folder holding the year's RINEX 2 files (repeatable: for a "
                         "station-day in several, the folder given first wins)")
    ap.add_argument("--rinex3", type=Path, help="folder holding RINEX 3 long-name files [default: $D/RINEX3]")
    ap.add_argument("--from", dest="first", type=int, default=1)
    ap.add_argument("--to", dest="last", type=int, default=366)
    ap.add_argument("--exclude", action="append", default=[], metavar="CODE",
                    help="a station to leave out (repeatable)")
    ap.add_argument("--prune", action="store_true",
                    help="with --apply: remove links in $D/<campaign> for this year and day "
                         "range that this staging no longer chooses (links only, never files)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args(argv)
    if not 1 <= args.first <= args.last <= 366:
        ap.error("--from and --to are days of the year, with --from not after --to")

    if "D" not in os.environ:
        print("refusing: $D is not set; source LOADGPS.setvar first", file=sys.stderr)
        return 1
    datapool = Path(os.environ["D"])
    dest = datapool / args.campaign
    rinex3_dir = args.rinex3 or datapool / "RINEX3"
    for d in (*args.rinex2, rinex3_dir):
        if not d.is_dir():
            print(f"refusing: {d} is not a folder", file=sys.stderr)
            return 1
    # A link holds its target as text, read from the link's own folder: a
    # relative --rinex2 would make links that point nowhere.
    rinex2_dirs, rinex3_dir = [d.absolute() for d in args.rinex2], rinex3_dir.absolute()
    if len({d.resolve() for d in rinex2_dirs}) != len(rinex2_dirs):
        print("refusing: the same --rinex2 folder is given twice", file=sys.stderr)
        return 1
    rx2_pattern, rx3_pattern = patterns(args.year)
    exclude = {c.upper() for c in args.exclude}
    by_folder = [index_dir(d, rx2_pattern) for d in rinex2_dirs]
    if len(by_folder) > 1:
        # With one folder a wrong one shows as nothing staged. With several, the
        # others' files would hide it.
        for d, found in zip(rinex2_dirs, by_folder, strict=True):
            if not found:
                print(f"refusing: {d} holds no {args.year} daily RINEX 2 files", file=sys.stderr)
                return 1
    rx2, shared = first_folder_wins(by_folder)
    rx3 = index_dir(rinex3_dir, rx3_pattern)
    unknown = exclude - {code for code, _ in set(rx2) | set(rx3)}
    if unknown:
        # A mistyped code would otherwise print as excluded and still be staged.
        print(f"refusing: --exclude names no station with {args.year} files: "
              f"{' '.join(sorted(unknown))}", file=sys.stderr)
        return 1
    links, used, ambiguous = choose(rx2, rx3, rx2_pattern, args.first, args.last, exclude)
    matches = [rx2_pattern.match(n) or rx3_pattern.match(n) for n in links]
    stations = {m[1] for m in matches}
    per_day = collections.Counter(int(m[2]) for m in matches)
    print(f"{args.campaign} {args.year} DOY {args.first}-{args.last}: {len(links):,} station-days, "
          f"{len(stations)} stations, {len(per_day)} days "
          f"({min(per_day.values(), default=0)} to {max(per_day.values(), default=0)} a day)")
    for kind, n in sorted(used.items()):
        print(f"  {n:>7,}  {kind}")
    if len(by_folder) > 1:
        taken = collections.Counter(src.parent for src in links.values())
        for d in rinex2_dirs:
            print(f"  {taken[d]:>7,}  from {d}")
        # Name what the order decided: a wrong order would otherwise run the
        # other copy of these days and look the same.
        chosen = set(links.values())
        won: dict[int, dict[str, list[int]]] = collections.defaultdict(dict)
        for (code, doy), held in sorted(shared.items()):
            if chosen.intersection(rx2[code, doy]):
                won[held[0]].setdefault(code, []).append(doy)
        for i, stations_won in sorted(won.items()):
            print(f"  taken from {rinex2_dirs[i]} though a later folder has them too:")
            for code, doys in stations_won.items():
                print(f"    {code} DOY {day_list(doys)}")
    from_rinex3 = sorted({m[1] for n, m in zip(links, matches, strict=True) if rx3_pattern.match(n)})
    if from_rinex3:
        # RINEX 3 replaces RINEX 2 by four-character code alone: name them, so a
        # network station sharing a code with a file in the RINEX 3 folder shows.
        print(f"  RINEX 3 taken for: {' '.join(from_rinex3)}")
    if exclude:
        print(f"  excluded: {' '.join(sorted(exclude))}")
    for key, names in ambiguous:
        print(f"  AMBIGUOUS {key[0]} DOY {key[1]:03d}: {' '.join(names)}")
    if ambiguous:
        print("refusing: a station-day has more than one candidate file", file=sys.stderr)
        return 1
    if not links:
        print(f"refusing: no {args.year} daily files found", file=sys.stderr)
        return 1
    # What is already in the campaign's folder for this year and range. RNX_COP
    # takes everything there, so a link this staging no longer chooses would run
    # beside its replacement: two files for one station-day.
    there = sorted(dest.iterdir()) if dest.is_dir() else []
    blocked = [n for n in links if (dest / n).exists() and not (dest / n).is_symlink()]
    stale = [
        path for path in there
        if (m := rx2_pattern.match(path.name) or rx3_pattern.match(path.name))
        and args.first <= int(m[2]) <= args.last and path.name not in links
    ]
    stale_links = [p for p in stale if p.is_symlink()]
    stale_files = [p for p in stale if not p.is_symlink()]
    # A day accepted on gps3 and the team's copy can have the same link name, so
    # nothing goes stale when one replaces the other: name those days instead.
    repointed = {n for n, src in links.items()
                 if (dest / n).is_symlink() and (dest / n).resolve() != src.resolve()}
    moved: dict[tuple[Path, Path], dict[str, list[int]]] = collections.defaultdict(dict)
    for name, m in zip(links, matches, strict=True):
        if name in repointed:
            old = (dest / name).readlink().parent
            moved[old, links[name].parent].setdefault(m[1], []).append(int(m[2]))
    for (old, new), stations_moved in sorted(moved.items()):
        print(f"  links there now point into {old}; this staging takes them from {new}:")
        for code, doys in stations_moved.items():
            print(f"    {code} DOY {day_list(doys)}")
    if blocked:
        print(f"refusing: {len(blocked)} link names are regular files in {dest}, "
              f"e.g. {blocked[0]}", file=sys.stderr)
        return 1
    if stale_files:
        print(f"refusing: {len(stale_files)} regular files in {dest} for {args.year} DOY "
              f"{args.first}-{args.last} are not in this staging and would run too, "
              f"e.g. {stale_files[0].name}", file=sys.stderr)
        return 1
    if stale_links and not args.prune:
        print(f"refusing: {len(stale_links):,} links in {dest} for {args.year} DOY "
              f"{args.first}-{args.last} are not in this staging and would run too, "
              f"e.g. {stale_links[0].name}. --prune removes them", file=sys.stderr)
        return 1
    if not args.apply:
        if stale_links:
            print(f"  would remove {len(stale_links):,} links this staging no longer chooses")
        if repointed:
            print(f"  would repoint {len(repointed):,} links")
        print("Dry run: nothing written.")
        return 0

    dest.mkdir(parents=True, exist_ok=True)
    made = kept = 0
    for name, src in sorted(links.items()):
        link = dest / name
        if name in repointed:
            link.unlink()  # an earlier staging pointed it at another file
        elif link.is_symlink():
            kept += 1
            continue
        link.symlink_to(src)
        made += 1
    for path in stale_links:
        path.unlink()
    print(f"{dest}: {made:,} links made ({len(repointed):,} repointed), {kept:,} already there, "
          f"{len(stale_links):,} removed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
