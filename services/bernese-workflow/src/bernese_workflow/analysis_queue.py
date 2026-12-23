"""Requests for the analysis worker: work that is not a Bernese run.

The queue itself is run_queue.Queue (one JSON file per request, moved by
rename). This module holds what differs from the BPE queue: the state
directory, the kinds and their fields. The design is
docs/project_documentation/analysis_jobs_design.md.

KINDS
convert         one station's uploaded raw files through rinex-convert, into
                jobs/<request id>/. Nothing a Bernese run reads is written.
convert-accept  days of a finished convert job, copied into $D/RINEX2/<year>/,
                where stage_year_obs.py --rinex2 can take them.
convert-reject  days of a finished convert job a person decided not to use.
model           one interim profile fit (pogf-modeling interseismic), into
                jobs/<request id>/. Nothing else reads or changes with it.

No field may carry a path. ``upload_id``, ``table`` and ``job`` are ids the worker
looks up under its own state directory, and ``sta`` is a file name looked up in
$D/REF54.
"""

from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path

from . import run_queue
from .run_queue import InvalidRequest, Queue, validate_common

DEFAULT_STATE = Path.home() / ".local/state/bernese-workflow/analysis"

CONVERT, ACCEPT, REJECT = "convert", "convert-accept", "convert-reject"
MODEL = "model"
KINDS = (CONVERT, ACCEPT, REJECT, MODEL)
MAX_DATES = 400  # more than a year of days in one decision is a mistake

# Written by the worker, never by a submitter.
WORKER_FIELDS = frozenset(
    {"started", "worker", "outcome", "detail", "finished", "days", "raw_files"}
)

ID = run_queue._ID
_STATION = re.compile(r"[A-Z0-9]{4}")
# rinex-convert's own rule for --operator: RINEX gives the field 20 characters.
_OPERATOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")
_STA = re.compile(r"[A-Za-z0-9_]{1,32}")
_CAMPAIGN = re.compile(r"[A-Z0-9_]{1,32}")
_SEGMENT = re.compile(r"[a-z0-9-]{1,32}")

_COMMON = {"v", "id", "kind", "submitted", "submitted_by", "reason"}
_FIELDS = {
    CONVERT: _COMMON | {"station", "upload_id", "operator", "year", "sta", "antenna_from_sta"},
    ACCEPT: _COMMON | {"job", "dates"},
    REJECT: _COMMON | {"job", "dates"},
    MODEL: _COMMON | {"table", "campaign", "reference", "segment", "settings"},
}


def default_state_dir() -> Path:
    v = os.environ.get("BERNESE_ANALYSIS_STATE")
    return Path(v) if v else DEFAULT_STATE


def _matching(req: dict, key: str, pattern: re.Pattern[str], what: str) -> str:
    v = req.get(key)
    if not isinstance(v, str) or not pattern.fullmatch(v):
        raise InvalidRequest(f"{key} must be {what}, got {v!r}")
    return v


def _dates(req: dict) -> list[str]:
    v = req.get("dates")
    if not isinstance(v, list) or not v or len(v) > MAX_DATES:
        raise InvalidRequest(f"dates must be a list of 1 to {MAX_DATES} days")
    for d in v:
        try:
            ok = isinstance(d, str) and dt.date.fromisoformat(d).isoformat() == d
        except ValueError:
            ok = False
        if not ok:
            raise InvalidRequest(f"dates must be YYYY-MM-DD, got {d!r}")
    if len(set(v)) != len(v):
        raise InvalidRequest("dates holds a day twice")
    return v


def _model_settings(v: object) -> None:
    """The numbers of a fit. The rules are the fit's own, so they can't differ from it."""
    # Imported here: it loads numpy and pandas, which the rest of the queue doesn't need.
    from pogf_geodetic_suite.modeling.interseismic_run import RunSettings

    try:
        RunSettings.from_dict(v)
    except ValueError as exc:
        raise InvalidRequest(str(exc)) from None


def validate(req: object) -> dict:
    """Return the request if the analysis worker may act on it, else raise InvalidRequest."""
    req = validate_common(req, KINDS, WORKER_FIELDS)
    kind = req["kind"]
    unknown = sorted(req.keys() - _FIELDS[kind])
    if unknown:
        raise InvalidRequest(f"a {kind} request has no field {', '.join(unknown)}")
    if kind == CONVERT:
        _matching(req, "station", _STATION, "4 capital letters or digits")
        _matching(req, "upload_id", ID, "an upload id")
        _matching(req, "operator", _OPERATOR, "initials (letters or digits)")
        year = req.get("year")
        if year is not None and (
            isinstance(year, bool) or not isinstance(year, int) or not 1980 <= year <= 2100
        ):
            raise InvalidRequest(f"year must be an integer in 1980..2100, got {year!r}")
        if req.get("sta") is not None:
            _matching(req, "sta", _STA, "a STA file's name, without folder or extension")
        from_sta = req.get("antenna_from_sta", False)
        if not isinstance(from_sta, bool):
            raise InvalidRequest(f"antenna_from_sta must be true or false, got {from_sta!r}")
        if from_sta and req.get("sta") is None:
            raise InvalidRequest("antenna_from_sta needs sta")
        return req
    if kind == MODEL:
        _matching(req, "table", ID, "a velocity table's id")
        _matching(req, "campaign", _CAMPAIGN, "a campaign's name")
        _matching(req, "reference", _STATION, "4 capital letters or digits")
        _matching(req, "segment", _SEGMENT, "a segment's key")
        _model_settings(req.get("settings"))
        return req
    _matching(req, "job", ID, "a convert request's id")
    _dates(req)
    if kind == REJECT and not req.get("reason", "").strip():
        raise InvalidRequest("a rejection needs a reason: it is kept with the day's record")
    return req


def make_request(
    kind: str, submitted_by: str, *, at: dt.datetime | None = None, **fields: object
) -> dict:
    """A new, validated request. Fields given as None are left out."""
    t = at or run_queue.now_utc()
    req: dict = {
        "v": run_queue.REQUEST_VERSION,
        "id": run_queue.new_id(t),
        "kind": kind,
        "submitted": t.isoformat(),
        "submitted_by": submitted_by,
    }
    req.update({k: v for k, v in fields.items() if v is not None})
    return validate(req)


def tables_dir(root: Path) -> Path:
    """Where a submitter puts the velocity table a model request names, as <id>.csv."""
    return root / "tables"


def analysis_queue(root: Path | str | None = None) -> Queue:
    """The analysis worker's queue, which refuses any BPE request."""
    return Queue(root if root is not None else default_state_dir(), validator=validate)
