"""Where each station code is, in words: "ABUY" is Abuyog, Leyte. Read-only.

Two files in data/network_inventory, read on each request so a correction needs
no restart:

- ``stations.csv``, the network inventory field-ops is seeded from. The town and
  province come from their own columns. About a third of the rows have those
  blank, but give both at the end of the site's name ("Pagudpud Municipal Hall,
  Pagudpud, Ilocos Norte"), so there the name's last two parts are used.
- ``other_sites.csv``, for stations the inventory does not hold: the IGS
  stations, from their site logs, and campaign sites once someone who knows them
  has given the place. The inventory wins where both have a code.

A code in neither file is left out of the answer, and the page says "place not
recorded". Nothing is worked out from coordinates: a wrong place is worse for
someone new than none.
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

from .settings import Settings

CODE = re.compile(r"[A-Z0-9]{4}")


def _rows(path: Path, needs: set[str]) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = needs - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"no column {', '.join(sorted(missing))}")
        # A short row gives None for the columns it lacks.
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]


def _from_inventory(row: dict[str, str]) -> str:
    town, province = row["municipality"], row["province"]
    if town and province:
        return f"{town}, {province}"
    parts = [p.strip() for p in row["name"].split(",") if p.strip()]
    if len(parts) >= 2:
        return ", ".join(parts[-2:])
    return town or province


def _from_other(row: dict[str, str]) -> str:
    return row["place"]


def places(s: Settings) -> dict:
    """``{"places": {code: {"place", "site"}}, "problem": ...}``.

    ``site`` is the inventory's full name for the site, or "". A file that can't
    be read is named in ``problem`` and the other is still used.
    """
    out: dict[str, dict[str, str]] = {}
    problems = []
    for name, needs, place_of in (
        ("other_sites.csv", {"station_code", "place"}, _from_other),
        ("stations.csv", {"station_code", "name", "municipality", "province"}, _from_inventory),
    ):
        try:
            rows = _rows(s.inventory_dir / name, needs)
        except (OSError, ValueError, csv.Error) as exc:
            problems.append(f"{name} could not be read ({type(exc).__name__})")
            continue
        for row in rows:
            code = row["station_code"].upper()
            place = place_of(row)
            if CODE.fullmatch(code) and place:
                out[code] = {"place": place, "site": row.get("name", "")}
    return {"places": out, "problem": "; ".join(problems) or None}
