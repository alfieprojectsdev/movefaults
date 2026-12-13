"""Station files (stage 4, read-only): where each station is listed in the eight files.

The file names come from the campaign's PCF (V_STAINF, V_CRDINF, V_BLQINF,
V_ATLINF, in V_REFDIR), as the BPE reads them. Adding a site and using a final
CRD as a priori are reviewed changes for later; nothing here writes.
"""

from __future__ import annotations

import re
from pathlib import Path

from bernese_workflow.run_plan import expand_bsw_path, pcf_variable
from bernese_workflow.station_files import blq_status, sta_names, sta_type002_rows

from .settings import Campaign, Settings
from .status import _pcf_text

FILES = ["STA", "CRD", "ABB", "ATL", "PLD", "VEL", "CLU", "BLQ"]
# One sentence for a BLQ header Bernese cannot read (out of column, lower case),
# on the coverage page and in the station tools alike.
HEADER_UNREAD = "its header is not two blanks and the code in capitals, where Bernese reads it"
_VAR = {"STA": "V_STAINF", "BLQ": "V_BLQINF", "ATL": "V_ATLINF"}  # the rest: V_CRDINF
_CODE = re.compile(r"^[A-Z0-9]{4}$")


def _first_code(tokens: list[str]) -> str | None:
    return tokens[0] if tokens and _CODE.match(tokens[0]) and not tokens[0].isdigit() else None


def plan_sta_names(text: str) -> dict[str, set[str]]:
    """Code -> full STA names as the plan reads them (TYPE 002's 16-column name
    field), for blq_status: stations_in joins two tokens, so a bare `PTAG`
    followed by its flag would read as `PTAG 001`."""
    return sta_names(sta_type002_rows(text))


def stations_in(ext: str, text: str) -> dict[str, set[str]]:
    """Station code -> the full names listed under it (BILI 12363M001, BILI BILI)."""
    out: dict[str, set[str]] = {}

    def add(tokens: list[str]) -> None:
        code = _first_code(tokens)
        if code:
            out.setdefault(code, set()).add(" ".join(tokens[:2]) if len(tokens) > 1 else code)

    lines = text.splitlines()
    if ext in ("CRD", "VEL", "PLD"):
        for line in lines[4:]:
            t = line.split()
            if len(t) > 2 and t[0].isdigit():
                add(t[1:])
    elif ext in ("ABB", "CLU"):
        for line in lines[4:]:
            if line.startswith("*"):
                continue
            add(line.split())
    elif ext == "STA":
        on = False
        for line in lines:
            if line.startswith("TYPE 001"):
                on = True
                continue
            if line.startswith("TYPE 002"):
                break
            if on and line[:1].isalnum() and not line.startswith("STATION"):
                add(line.split())
    elif ext in ("ATL", "BLQ"):
        for line in lines:
            if line.startswith("$$"):
                if "END TABLE" in line:
                    break
                continue
            t = line.split()
            if t and not re.match(r"^[-+.\d]", t[0]):
                add(t)
    return out


def refdir_of(s: Settings, c: Campaign, year: int) -> str:
    text = _pcf_text(s, c.pcf) or ""
    return expand_bsw_path(pcf_variable(text, "V_REFDIR") or "", s.env, year) or str(
        s.datapool / "REF54"
    )


def campaign_files(s: Settings, c: Campaign, year: int) -> dict[str, Path]:
    """The eight station files the campaign's PCF names, as the BPE reads them."""
    text = _pcf_text(s, c.pcf) or ""
    refdir = Path(refdir_of(s, c, year))
    crd = pcf_variable(text, "V_CRDINF") or c.name
    return {
        ext: refdir / f"{pcf_variable(text, _VAR.get(ext, 'V_CRDINF')) or crd}.{ext}"
        for ext in FILES
    }


def coverage(s: Settings, c: Campaign, year: int) -> dict:
    refdir = refdir_of(s, c, year)
    found: dict[str, dict[str, set[str]]] = {}
    plan_names: dict[str, set[str]] = {}
    files = {}
    blq_text = ""
    for ext, p in campaign_files(s, c, year).items():
        files[ext] = {"name": p.name, "present": p.is_file()}
        text = p.read_text(errors="replace") if p.is_file() else ""
        found[ext] = stations_in(ext, text) if p.is_file() else {}
        if ext == "STA":
            plan_names = plan_sta_names(text) if p.is_file() else {}
        if ext == "BLQ":
            blq_text = text
    codes = sorted(set().union(*[set(v) for v in found.values()]))
    # Every code with a block header before the marker, however written
    # (`  albu`, `   ALBU`, `  ALBU_ALBU`): a block that is there but unread
    # is described as such, not as missing.
    headed = set(found["BLQ"])
    for line in blq_text.splitlines():
        if line.startswith("$$ END TABLE"):  # blq_status's marker test
            break
        tok = line.split()
        if line.startswith("  ") and tok and not tok[0].startswith("$$"):
            if not re.match(r"^[-+.\d]", tok[0]):
                headed.add(tok[0].upper().split("_")[0][:4])
    rows = []
    for code in codes:
        cells = {}
        notes = []
        for ext in FILES:
            names = found[ext].get(code, set())
            cells[ext] = len(names)
            if len(names) > 1:
                notes.append(
                    f"{ext}: {len(names)} names share the code ({', '.join(sorted(names))})"
                )
        # The BLQ cell counts a block only where Bernese reads it: the plan's
        # rule (station_files.blq_status), name line included, so the page and
        # `bernese-run-year --plan` agree on which stations are covered.
        why = blq_status(blq_text, code, plan_names.get(code, set())) if blq_text else "absent"
        # `  LORE_LORE` is read by Bernese though stations_in does not list it.
        cells["BLQ"] = max(cells["BLQ"], 1) if why == "ok" else 0
        if code in found["STA"] and why == "absent" and code not in headed:
            notes.append("Not in the BLQ: ocean loading would fail (GTOCNL).")
        elif code in found["STA"] and why == "absent":
            notes.append(
                f"BLQ block not read by Bernese: {HEADER_UNREAD}. Ocean loading would fail (GTOCNL)."
            )
        elif code in found["BLQ"] and code not in found["STA"] and why != "ok":
            notes.append(
                "BLQ block not read by Bernese: "
                + (HEADER_UNREAD if why == "absent" else why)
                + "."
            )
        elif code in found["STA"] and why != "ok":
            notes.append(
                f"BLQ block not read by Bernese: {why}. Ocean loading would fail (GTOCNL)."
            )
        rows.append({"station": code, "cells": cells, "notes": notes})
    return {"campaign": c.name, "refdir": refdir, "files": files, "columns": FILES, "rows": rows}
