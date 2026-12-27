#!/usr/bin/env python3
"""
Refresh data/network_inventory/stations.csv from the team's site inventory sheet.

    refresh_station_inventory.py <export.xlsx>            show what would change
    refresh_station_inventory.py <export.xlsx> --write    and write it

Source: the "04 SiteMetaData" Google Sheet (File > Download > Microsoft Excel). Two
tabs are read: `Site_Info` (one row per site; only the continuous sites are taken)
and `Continuous (orig)` (the long site names). This replaces the stations half of
extract_network_inventory.py, which reads an older layout of the same sheet by line
number. equipment.csv is not touched.

Rules
-----
- Columns are found by their header, so a moved column is followed and a missing one
  stops the run.
- A blank (or "-") in the sheet never erases a value we hold. It is listed under "kept".
- station_corrections.csv holds the cells where the sheet is known to be wrong, with
  the reason. A correction names the sheet's value it replaces. Once the sheet says
  something else, the run stops: the sheet was edited, so someone decides again.
- A name built from the address, for a site with no long name, only fills a blank. It
  never replaces a name we hold.
- Rows that didn't come from the sheet (NAMRIA's Palawan sites) stay as they are.
- Vague dates ("2013 (?)") are left out of the date columns, never rounded to a day.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import sys
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

DATA = Path(__file__).resolve().parent.parent / "data" / "network_inventory"
SHEET_SOURCE = "phivolcs_inventory"
M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

# stations.csv column -> Site_Info header
COLUMNS = {
    "status": "status",
    "latitude": "latitude",
    "longitude": "longitude",
    "municipality": "city_municipality",
    "province": "province",
    "region": "region",
    "land_owner": "owner_of_land",
    "network": "network",
    "date_installed": "installation_date",
    "date_decommissioned": "decommissioned_date",
    "last_visit": "last_visit",
    "project": "project",
    "collaborator": "collaborator",
}
DATES = {"date_installed", "date_decommissioned", "last_visit"}
Row = dict[str, str]


def _month_styles(z: zipfile.ZipFile) -> set[int]:
    """The cell styles that show a date as month and year only."""
    if "xl/styles.xml" not in z.namelist():
        return set()
    root = ElementTree.fromstring(z.read("xl/styles.xml"))
    codes = {f.get("numFmtId"): f.get("formatCode", "").lower() for f in root.iter(f"{M}numFmt")}
    codes["17"] = "mmm-yy"  # built in, so never listed
    out = set()
    for i, xf in enumerate(root.iterfind(f"{M}cellXfs/{M}xf")):
        code = re.sub(r'"[^"]*"|\[[^\]]*\]', "", codes.get(xf.get("numFmtId"), ""))
        if "m" in code and "y" in code and "d" not in code:
            out.add(i)
    return out


def read_tab(book: Path, tab: str) -> list[list[str]]:
    """The tab's rows as text, blank cells included.

    Dates stay as Excel's day numbers, except where the sheet shows only month and year:
    that is what the person typed, and the number's day is made up.
    """
    with zipfile.ZipFile(book) as z:
        shared = [
            "".join(t.text or "" for t in si.iter(f"{M}t"))
            for si in ElementTree.fromstring(z.read("xl/sharedStrings.xml"))
        ]
        targets = {
            r.get("Id"): r.get("Target", "")
            for r in ElementTree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        }
        sheets = {
            s.get("name"): targets[s.get(REL)]
            for s in ElementTree.fromstring(z.read("xl/workbook.xml")).iter(f"{M}sheet")
        }
        if tab not in sheets:
            raise SystemExit(f"no tab {tab!r} in {book.name}; it has {', '.join(map(str, sheets))}")
        part = "xl/" + sheets[tab].lstrip("/").removeprefix("xl/")
        root = ElementTree.fromstring(z.read(part))
        months = _month_styles(z)
    out = []
    for row in root.iter(f"{M}row"):
        cells: list[str] = []
        for c in row.iter(f"{M}c"):
            col = 0
            for ch in re.match("[A-Z]+", c.get("r", "A")).group():
                col = col * 26 + ord(ch) - 64
            v = c.find(f"{M}v")
            if c.get("t") == "e":
                text = ""  # a formula that failed (#N/A, #REF!) says nothing about the site
            elif v is None:
                text = "".join(t.text or "" for t in c.iter(f"{M}t"))
            else:
                text = shared[int(v.text)] if c.get("t") == "s" else v.text or ""
                # A date typed as text is shown as typed, whatever the cell's format.
                typed = c.get("t") in ("s", "str")
                if not typed and int(c.get("s", "0")) in months and (d := as_date(text)):
                    text = f"{d:%B %Y}"
            cells += [""] * (col - len(cells))
            cells[col - 1] = text.strip()
        out.append(cells)
    return out


def table(rows: list[list[str]], needs: set[str], tab: str) -> list[Row]:
    header = rows[0]
    if missing := needs - set(header):
        raise SystemExit(f"tab {tab}: no column {', '.join(sorted(missing))}")
    return [{h: (r[i] if i < len(r) else "") for i, h in enumerate(header) if h} for r in rows[1:]]


def as_date(raw: str) -> date | None:
    """An Excel day number, 09/28/2017 or Sep 28, 2017; None for anything vaguer."""
    # Four digits are a year someone typed, not a day number.
    if re.fullmatch(r"\d{5}(\.\d+)?", raw):  # the fraction is a time of day
        return date(1899, 12, 30) + timedelta(days=int(float(raw)))
    for form in ("%m/%d/%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(raw, form).date()
        except ValueError:
            continue
    return None


def _coordinate(raw: str) -> str:
    return f"{float(raw):.7f}" if re.fullmatch(r"-?\d+(\.\d+)?", raw) else ""


def _period(raw: str) -> str:
    raw = re.sub(r"\.0+$", "", raw)
    d = as_date(raw) if re.fullmatch(r"\d{5}(\.\d+)?", raw) else None
    return f"{d:%B} {d.day}, {d.year}" if d else raw


def _name(address: str, municipality: str, province: str) -> str:
    """The address with its town and province, for a site with no long name."""
    if not address:
        return ""
    more = [p for p in (municipality, province) if p and p.lower() not in address.lower()]
    return ", ".join([address, *more])


def from_sheet(info: list[Row], names: list[Row]) -> dict[str, Row]:
    """Each continuous site as a stations.csv row, before corrections."""
    long_names = {r["SITE CODE"]: r for r in names if r["SITE CODE"]}
    out: dict[str, Row] = {}
    for r in info:
        code = r["site_code"]
        if not code or r["method"] != "Continuous":
            continue
        if code in out:
            raise SystemExit(f"{code} is in Site_Info twice as a continuous site")
        r = {k: "" if v == "-" else v for k, v in r.items()}
        row = {col: r[head] for col, head in COLUMNS.items()}
        for col in DATES:
            d = as_date(row[col])
            row[col] = d.isoformat() if d else ""
        # Both or neither: half a position, merged with the half we hold, is a place no one gave.
        lat, lon = _coordinate(r["latitude"]), _coordinate(r["longitude"])
        row["latitude"], row["longitude"] = (lat, lon) if lat and lon else ("", "")
        row["status"] = row["status"].lower().replace(" ", "_")
        n = {k: "" if v == "-" else v for k, v in long_names.get(code, {}).items()}
        row["name"] = n.get("LOCATION") or _name(
            r["address_line_1"], r["city_municipality"], r["province"]
        )
        row["period_constructed_raw"] = _period(n.get("PERIOD CONSTRUCTED", ""))
        out[code] = row | {
            "station_code": code,
            "monitoring_method": "continuous",
            "agency": "PHIVOLCS",
            "source": SHEET_SOURCE,
        }
        if not n.get("LOCATION"):
            out[code]["name_built"] = "yes"  # not a column: merge() reads it
    return out


def correct(sheet: dict[str, Row], corrections: list[Row]) -> None:
    for c in corrections:
        code, col = c["station_code"], c["column"]
        if code not in sheet or col not in sheet[code]:
            raise SystemExit(f"station_corrections.csv: no {code} {col} in the sheet")
        now = sheet[code][col]
        if now not in (c["sheet_value"], c["value"]):
            raise SystemExit(
                f"{code} {col}: the sheet now says {now!r}, not {c['sheet_value']!r}. "
                "Decide again, then update or remove the line in station_corrections.csv"
            )
        sheet[code][col] = c["value"]
        if col == "name":
            sheet[code].pop("name_built", None)


def merge(ours: list[Row], sheet: dict[str, Row]) -> tuple[list[Row], list[str], list[str]]:
    """(rows, changes, values kept because the sheet has a blank)."""
    fields = list(ours[0])
    changes, kept, rows = [], [], []
    held = {r["station_code"]: r for r in ours}
    for code in sorted(held.keys() | sheet.keys()):
        old, new = held.get(code), sheet.get(code)
        if new is None or (old and old["source"] != SHEET_SOURCE):
            assert old is not None
            if old["source"] == SHEET_SOURCE:
                kept.append(f"{code}: the whole row, no longer a continuous site in the sheet")
            rows.append(old)
            continue
        if old is None:
            changes.append(f"{code}: new site, {new['name'] or 'no name'}")
            rows.append({f: new[f] for f in fields})
            continue
        row = dict(old)
        for f in fields:
            if not new[f]:
                if old[f]:
                    kept.append(f"{code} {f}: {old[f]}")
            elif f == "name" and old[f] and new[f] != old[f] and "name_built" in new:
                kept.append(f"{code} name: {old[f]} (the sheet's address gives {new[f]})")
            elif new[f] != old[f]:
                changes.append(f"{code} {f}: {old[f] or '(blank)'} -> {new[f]}")
                row[f] = new[f]
        rows.append(row)
    return rows, changes, kept


def load(path: Path) -> list[Row]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Refresh stations.csv from the team's sheet.")
    ap.add_argument("export", type=Path, help="the sheet, downloaded as .xlsx")
    ap.add_argument("--write", action="store_true", help="write stations.csv")
    ap.add_argument("--data", type=Path, default=DATA, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)

    raw = read_tab(a.export, "Site_Info")
    # The sheet's method column has no header: it sits between status and lookup-network.
    header = raw[0]
    if "status" in header and header[header.index("status") + 1] == "":
        header[header.index("status") + 1] = "method"
    info = table(raw, {"site_code", "method", "address_line_1", *COLUMNS.values()}, "Site_Info")
    names = table(
        read_tab(a.export, "Continuous (orig)"),
        {"SITE CODE", "LOCATION", "PERIOD CONSTRUCTED"},
        "Continuous (orig)",
    )
    sheet = from_sheet(info, names)
    correct(sheet, load(a.data / "station_corrections.csv"))
    rows, changes, kept = merge(load(a.data / "stations.csv"), sheet)

    for title, lines in (("changes", changes), ("kept, blank in the sheet", kept)):
        print(f"== {title}: {len(lines)}")
        print("".join(f"   {x}\n" for x in lines), end="")
    placed = sum(1 for r in rows if r["latitude"] and r["longitude"])
    print(f"== {len(rows)} stations, {placed} with coordinates")
    if a.write:
        out = io.StringIO()
        w = csv.DictWriter(out, fieldnames=list(rows[0]))  # CRLF, as the file has always had
        w.writeheader()
        w.writerows(rows)
        (a.data / "stations.csv").write_bytes(out.getvalue().encode())
        print("   written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
