"""The Model page: one interim profile fit at a time, through the analysis worker.

INTERIM, pending the team's review (docs/SETTLED.md section 3, 2026-12-23), and every
answer here says so. The console fits nothing itself. It takes the velocity field as it
stands, writes it as a table the worker can read, queues the request, and shows the
result the worker left. The fit and its rules are
pogf_geodetic_suite.modeling.interseismic; the settings are checked by its own code.

WHAT IS FITTED IS DECIDED BY THE STATIONS, not by the person: rate and depth, the rate
alone with the depth held at its literature value, or nothing. `preview` gives that
answer before anything is queued. No setting leaves out one station: the profile's
width and length choose them, and every one used is listed with its misfit.

A run keeps its own copy of the velocities, so it can be repeated after the field has
moved on. The gate is the Convert page's. Reading needs a sign-in, because the lists
name people.
"""

from __future__ import annotations

import io
import secrets
from typing import Any

from bernese_workflow import analysis_queue as aq
from bernese_workflow import run_queue
from bernese_workflow.analysis_queue import MODEL
from fastapi import HTTPException
from pogf_geodetic_suite.modeling import fault_defaults
from pogf_geodetic_suite.modeling.interseismic import INTERIM
from pogf_geodetic_suite.modeling.interseismic_run import (
    PICKS,
    RESULT,
    RunSettings,
    field_notes,
    preview,
    read_field,
)

from . import conversions, timeseries
from .conversions import RECENT, _found, _job_dir, _read, _sentence, _submit, _tail, _ts, queue
from .settings import Campaign, Settings

OTHER = "other"  # a fault the literature table doesn't hold
FILES = (RESULT, PICKS, "velocities.csv", "settings.json")
_WORDS = ("modelling", "model run")
_FORM = {"campaign", "reference", "segment", "settings", "reason"}
_SEGMENTS = {s["key"]: s for s in fault_defaults.as_dict()["segments"]}


def blocked_because(s: Settings, user: str) -> list[str]:
    return [m for _, m in conversions.gate_failures(s, user, *_WORDS)]


def gate(s: Settings, user: str) -> None:
    conversions.gate(s, user, *_WORDS)


# --- the form -----------------------------------------------------------------------------


def _form(s: Settings, body: dict) -> tuple[Campaign, str, str, dict[str, Any], str]:
    """(campaign, reference, segment, settings, reason), or a 4xx saying what is wrong."""
    if unknown := sorted(set(body) - _FORM):
        raise HTTPException(422, f"Unknown field(s): {', '.join(unknown)}.")
    try:
        c = s.campaign(str(body.get("campaign", "")))
    except KeyError:
        raise HTTPException(404, "No such campaign.") from None
    reference = body.get("reference")
    if not isinstance(reference, str) or not aq._STATION.fullmatch(reference):
        raise HTTPException(422, "Choose the reference station.")
    segment = body.get("segment")
    if segment != OTHER and segment not in _SEGMENTS:
        raise HTTPException(422, "Choose a fault segment.")
    settings = body.get("settings")
    if not isinstance(settings, dict):
        raise HTTPException(422, "The settings are missing.")
    # Recorded with the run, so it can be repeated exactly.
    settings = {"seed": secrets.randbelow(2**31), **settings}
    try:
        RunSettings.from_dict(settings)
    except ValueError as exc:
        raise HTTPException(422, _sentence(str(exc))) from None
    reason = body.get("reason", "")
    if not isinstance(reason, str):
        raise HTTPException(422, "The note must be text.")
    return c, reference, str(segment), settings, reason.strip()


def _table(s: Settings, c: Campaign, reference: str) -> str:
    """The velocity field as it stands now, as the Time series page exports it."""
    return timeseries.field_export(s, c, reference, "csv")[1]


def look(s: Settings, body: dict) -> dict:
    """Which stations a run would use, and what they could resolve. Queues nothing."""
    c, reference, _, settings, _ = _form(s, body)
    try:
        text = _table(s, c, reference)
        field, held = read_field(io.StringIO(text))
        found = preview(field, held, RunSettings.from_dict(settings))
        return {**found, "field_notes": field_notes(text)}
    except ValueError as exc:
        raise HTTPException(422, _sentence(str(exc))) from None


def submit(s: Settings, user: str, body: dict) -> dict:
    c, reference, segment, settings, reason = _form(s, body)
    text = _table(s, c, reference)
    table = run_queue.new_id()
    folder = aq.tables_dir(queue(s).ensure().root)
    try:
        folder.mkdir(exist_ok=True)
        # Named by the request only once it is whole.
        tmp = folder / f".{table}.tmp"
        tmp.write_text(text, encoding="utf-8")
        tmp.rename(folder / f"{table}.csv")
    except OSError as exc:
        raise HTTPException(500, f"The velocities could not be stored: {exc}") from None
    return _submit(
        s, MODEL, user, table=table, campaign=c.name, reference=reference,
        segment=segment, settings=settings, reason=reason,
    )  # fmt: skip


# --- reading ------------------------------------------------------------------------------


def _name(key: object) -> str:
    known = _SEGMENTS.get(str(key))
    return known["name"] if known else "Another fault"


def _summary(where: str, req: dict) -> dict:
    return {
        "id": req["id"],
        "state": {"queue": "queued", "active": "running"}.get(where, where),
        "segment": req.get("segment"),
        "name": _name(req.get("segment")),
        "campaign": req.get("campaign"),
        "reference": req.get("reference"),
        "by": req.get("submitted_by"),
        "submitted": _ts(req.get("submitted")),
        "finished": _ts(req.get("finished")),
        "outcome": req.get("outcome"),
        "detail": req.get("detail", ""),
        "reason": req.get("reason", ""),
    }


def listing(s: Settings, user: str) -> dict:
    q = queue(s)
    # Read in the order a job moves, and by id: see conversions.listing.
    jobs: dict[str, dict] = {}
    for where, folder in (("queue", q.pending), ("active", q.active_files)):
        for r in map(_read, folder()):
            if r and r.get("kind") == MODEL:
                jobs[r["id"]] = _summary(where, r)
    recent = 0
    for p in sorted(q.done.glob("*.json"), reverse=True) if q.done.is_dir() else []:
        if recent == RECENT:
            break
        r = _read(p)
        if r and r.get("kind") == MODEL:
            jobs[r["id"]] = _summary("done", r)
            recent += 1
    return {
        "label": INTERIM,
        "jobs": [jobs[i] for i in sorted(jobs, reverse=True)],
        "user": user,
        "blocked_because": blocked_because(s, user),
        "defaults": fault_defaults.as_dict(),
        "campaigns": [c.name for c in s.campaigns],
    }


def detail(s: Settings, user: str, job: str) -> dict:
    where, req = _found(s, job, MODEL)
    folder = _job_dir(s, job)
    result = _read(folder / RESULT) if where == "done" else None
    failed = where == "done" and result is None
    return {
        "label": INTERIM,
        **_summary(where, req),
        "settings": req.get("settings"),
        "defaults": _SEGMENTS.get(str(req.get("segment"))),
        "default_label": fault_defaults.LABEL,
        "read": fault_defaults.READ,
        "result": result,
        "files": [n for n in FILES if where == "done" and (folder / n).is_file()],
        "log": _tail(folder / "model.log") if failed else [],
    }


def file(s: Settings, job: str, name: str) -> tuple[str, bytes]:
    """(download name, content) of one of a finished run's files."""
    where, req = _found(s, job, MODEL)
    if where != "done" or name not in FILES:
        raise HTTPException(404, "No such file.")
    try:
        content = (_job_dir(s, job) / name).read_bytes()
    except OSError:
        raise HTTPException(404, "This run left no such file.") from None
    return f"{req['segment']}_{job}_{name}", content
