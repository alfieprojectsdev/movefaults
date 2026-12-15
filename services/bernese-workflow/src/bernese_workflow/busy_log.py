"""When gps3 was busy, so that a waiting request does not age while it was.

WHY
The worker drops a request still queued ``max_age`` after it was submitted.
Behind a run that holds the machine for a day or more, everything queued
expired unseen: 62 PHSUP 2023 redos in November 2026. The limit was meant for
a request nobody acted on through a day of free machine time, not for "the
machine was busy" (docs/project_documentation/run_board_design.md, part 3.1).

WHAT COUNTS AS BUSY
What the worker itself sees, between polls:
- it is running a request (from claiming it to finishing it);
- the BPE lock is held by someone else (another bernese-run-year, a recovery);
- a BPE is running without the lock (an orphan), so it starts nothing;
- the worker is halted (its HALTED file): it starts nothing until a person
  clears it, and what was queued should not expire meanwhile.
Idle and exiting are not busy. Nothing else writes this file.

THE FILE
``<state>/busy.json``: closed spans, and the start of an open one. It is
written only when busy starts or ends, never on a plain poll. An open span
left by a worker that died stays open until the next worker closes it, so the
time it was down counts as busy: requests then expire later, never earlier.
Spans that ended more than ``KEEP_S`` ago are dropped when one closes.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from .run_queue import write_json_atomic

BUSY_FILE = "busy.json"
# A request queued longer than this is not waiting on anything this file could
# explain; spans older than it are dropped to keep the file small.
KEEP_S = 60 * 24 * 3600.0


def _at(text: object) -> dt.datetime | None:
    if not isinstance(text, str):
        return None
    try:
        t = dt.datetime.fromisoformat(text)
    except ValueError:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=dt.UTC)


def read(path: Path) -> tuple[list[tuple[dt.datetime, dt.datetime]], dt.datetime | None]:
    """(closed spans, start of the open span or None). A missing or unreadable
    file reads as never busy: expiry is then the plain age, as before."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError, UnicodeDecodeError):
        return [], None
    if not isinstance(raw, dict):
        return [], None
    spans = []
    for item in raw.get("spans") or []:
        if isinstance(item, list) and len(item) == 2:
            a, b = _at(item[0]), _at(item[1])
            if a is not None and b is not None and b > a:
                spans.append((a, b))
    return spans, _at(raw.get("open"))


def paused_s(
    spans: list[tuple[dt.datetime, dt.datetime]],
    open_at: dt.datetime | None,
    since: dt.datetime,
    now: dt.datetime,
) -> float:
    """Seconds between ``since`` and ``now`` during which the machine was busy.

    An open span counts up to ``now``. Spans do not overlap (one opens only
    when none is open), so their overlaps add up.
    """
    total = 0.0
    every = list(spans) + ([(open_at, now)] if open_at is not None else [])
    for a, b in every:
        lo, hi = max(a, since), min(b, now)
        if hi > lo:
            total += (hi - lo).total_seconds()
    return total


class BusyLog:
    """The worker's side: open a span when busy starts, close it when busy ends."""

    def __init__(self, root: Path, tmp_dir: Path | None = None) -> None:
        self.path = root / BUSY_FILE
        self.tmp_dir = tmp_dir
        self.spans, self.open_at = read(self.path)

    def _save(self) -> None:
        write_json_atomic(
            self.path,
            {
                "spans": [[a.isoformat(), b.isoformat()] for a, b in self.spans],
                "open": self.open_at.isoformat() if self.open_at is not None else None,
            },
            tmp_dir=self.tmp_dir,
        )

    def set(self, busy: bool, now: dt.datetime) -> None:
        """Record that the machine is (or is not) busy as of ``now``; writes only on a change."""
        if busy and self.open_at is None:
            self.open_at = now
            self._save()
        elif not busy and self.open_at is not None:
            if now > self.open_at:
                self.spans.append((self.open_at, now))
            self.open_at = None
            horizon = now - dt.timedelta(seconds=KEEP_S)
            self.spans = [(a, b) for a, b in self.spans if b >= horizon]
            self._save()

    def paused_s(self, since: dt.datetime, now: dt.datetime) -> float:
        return paused_s(self.spans, self.open_at, since, now)
