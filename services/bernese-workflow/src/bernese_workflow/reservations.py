"""Reservations: notices that someone will need gps3 for a stretch of days.

Part 2 of docs/project_documentation/run_board_design.md. A reservation records
intent and nothing more. The worker never reads one, so it changes nothing about
what runs. The console writes them, shows them on the run board, and warns
anyone pressing Start, Redo or Queue preflight while someone else's is in force.
bernese-notify reads them to email a new one to every operator.

THE RECORD
One JSON file per reservation in <worker state>/reservations/, named by its id:

    id            r-<made, UTC>-<8 hex digits>, so sorting ids sorts by when made
    owner         the signed-in operator who made it
    from, until   dates, Philippine time, both included; until at most
                  MAX_DAYS after from
    what          one line: "PHSUP 2025 full year"
    note          one line, may be empty: "please finish redos by Sunday"
    made          when, UTC ISO
    changed, changed_by        the last change, if any
    withdrawn, withdrawn_by    if withdrawn; the file is kept

IN FORCE, SHOWN
In force from 00:00 Philippine time on ``from`` to 24:00 on ``until``. Shown
until SHOWN_AFTER_S past that end, then hidden, never deleted. A withdrawn one
is neither in force nor shown.

Philippine time is UTC+8 with no daylight saving, so a fixed offset is exact
and needs no time zone database.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import re
import secrets
from collections.abc import Iterator
from pathlib import Path

from .run_queue import now_utc, read_json, write_json_atomic

DIR = "reservations"
PHT = dt.timezone(dt.timedelta(hours=8), "PHT")
MAX_DAYS = 14
# How far ahead a reservation may begin. Also keeps every date far from
# date.max, where bounds() and shown() would overflow.
MAX_AHEAD_DAYS = 366
SHOWN_AFTER_S = 7 * 24 * 3600
MAX_WHAT = 120
MAX_NOTE = 300

_ID = re.compile(r"r-\d{8}T\d{6}Z-[0-9a-f]{8}")
_USER = re.compile(r"[A-Za-z0-9._-]{1,64}")
_FIELDS = ("from", "until", "what", "note")


def _breaks_line(c: str) -> bool:
    """A control character, or one of the Unicode line breaks str.splitlines()
    honours (NEL, LINE and PARAGRAPH SEPARATOR): EmailMessage refuses any of
    them in a header, so one in ``what`` would fail every mail of it."""
    return ord(c) < 32 or 127 <= ord(c) <= 159 or c in "\u2028\u2029"


class InvalidReservation(ValueError):
    """The message says what is wrong, for the person who filled the form."""


def today(now: dt.datetime | None = None) -> dt.date:
    return (now or now_utc()).astimezone(PHT).date()


def new_id(at: dt.datetime | None = None) -> str:
    t = (at or now_utc()).astimezone(dt.UTC)
    return "r-" + t.strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)


def valid_id(rid: object) -> bool:
    return isinstance(rid, str) and _ID.fullmatch(rid) is not None


def _date(body: dict, key: str) -> dt.date:
    v = body.get(key)
    if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        try:
            return dt.date.fromisoformat(v)
        except ValueError:
            pass
    raise InvalidReservation(f"{key} must be a date, YYYY-MM-DD")


def _line(body: dict, key: str, most: int, required: bool) -> str:
    v = body.get(key, "")
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise InvalidReservation(f"{key} must be text")
    v = v.strip()
    if any(_breaks_line(c) for c in v):
        raise InvalidReservation(f"{key} must be one line")
    if required and not v:
        raise InvalidReservation(f"say what the machine is reserved for ({key})")
    if len(v) > most:
        raise InvalidReservation(f"{key} is at most {most} characters")
    return v


def fields(body: dict, now: dt.datetime | None = None, *, was: dict | None = None) -> dict:
    """The form's fields, checked: from, until, what, note.

    A new reservation, or a change that moves ``from``, may not start before
    today. A change that keeps ``from`` may: a reservation already in force can
    still have its end or its note changed.
    """
    a = _date(body, "from")
    b = _date(body, "until")
    if b < a:
        raise InvalidReservation("until must be on or after from")
    if (b - a).days > MAX_DAYS:
        raise InvalidReservation(f"a reservation is at most {MAX_DAYS} days after its first day")
    t = today(now)
    moved = was is None or was.get("from") != a.isoformat()
    if moved and a < t:
        raise InvalidReservation("from cannot be in the past")
    if a > t + dt.timedelta(days=MAX_AHEAD_DAYS):
        raise InvalidReservation(f"from is at most {MAX_AHEAD_DAYS} days ahead")
    if b < t:
        raise InvalidReservation("until cannot be in the past")
    return {
        "from": a.isoformat(),
        "until": b.isoformat(),
        "what": _line(body, "what", MAX_WHAT, True),
        "note": _line(body, "note", MAX_NOTE, False),
    }


def make(owner: str, body: dict, now: dt.datetime | None = None) -> dict:
    if not _USER.fullmatch(owner or ""):
        raise InvalidReservation("a reservation needs a signed-in owner")
    now = now or now_utc()
    return {"id": new_id(now), "owner": owner, **fields(body, now), "made": now.isoformat()}


def bounds(r: dict) -> tuple[dt.datetime, dt.datetime]:
    """When it begins and ends: 00:00 PHT on from, 00:00 PHT the day after until."""
    a = dt.date.fromisoformat(r["from"])
    b = dt.date.fromisoformat(r["until"]) + dt.timedelta(days=1)
    return (
        dt.datetime.combine(a, dt.time(), PHT),
        dt.datetime.combine(b, dt.time(), PHT),
    )


def in_force(r: dict, now: dt.datetime) -> bool:
    if r.get("withdrawn"):
        return False
    a, b = bounds(r)
    return a <= now < b


def shown(r: dict, now: dt.datetime) -> bool:
    if r.get("withdrawn"):
        return False
    return now < bounds(r)[1] + dt.timedelta(seconds=SHOWN_AFTER_S)


def _readable(r: object) -> bool:
    """A file the console wrote, as far as reading it goes."""
    if not isinstance(r, dict) or not valid_id(r.get("id")):
        return False
    if not isinstance(r.get("owner"), str) or not _USER.fullmatch(r["owner"]):
        return False
    if not all(isinstance(r.get(k), str) for k in _FIELDS):
        return False
    # what goes into an email subject: a line break there would break the message
    if any(_breaks_line(c) for k in _FIELDS for c in r[k]):
        return False
    try:
        # shown() adds SHOWN_AFTER_S to the end: a date near date.max overflows
        bounds(r)[1] + dt.timedelta(seconds=SHOWN_AFTER_S)
    except (ValueError, OverflowError):
        return False
    return True


class Store:
    """The reservations/ directory under the worker's state directory."""

    def __init__(self, state_dir: Path) -> None:
        self.dir = Path(state_dir) / DIR

    def path(self, rid: str) -> Path:
        if not valid_id(rid):
            raise KeyError(rid)
        return self.dir / f"{rid}.json"

    def all(self) -> list[dict]:
        """Every readable reservation, oldest first. An unreadable file is skipped."""
        out = []
        if not self.dir.is_dir():
            return out
        for p in sorted(self.dir.glob("r-*.json")):
            try:
                r = read_json(p)
            except (OSError, ValueError):
                continue
            if _readable(r) and p.stem == r["id"]:
                out.append(r)
        return out

    def get(self, rid: str) -> dict:
        p = self.path(rid)
        try:
            r = read_json(p)
        except (OSError, ValueError):
            raise KeyError(rid) from None
        if not _readable(r) or r["id"] != rid:
            raise KeyError(rid)
        return r

    def save(self, r: dict) -> None:
        write_json_atomic(self.path(r["id"]), r)

    @contextlib.contextmanager
    def locked(self) -> Iterator[None]:
        """Hold the directory's lock around a read, change and save, so a change
        and a withdrawal made at the same moment cannot undo one another."""
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / ".lock", "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def shown(self, now: dt.datetime) -> list[dict]:
        """Not withdrawn and not long over, in the order they begin."""
        return sorted((r for r in self.all() if shown(r, now)), key=lambda r: (r["from"], r["id"]))

    def in_force(self, now: dt.datetime) -> list[dict]:
        return [r for r in self.shown(now) if in_force(r, now)]
