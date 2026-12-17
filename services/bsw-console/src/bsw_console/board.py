"""The run board: who holds gps3, until about when, and who is waiting.

Part 1 of docs/project_documentation/run_board_design.md: a display of records
that already exist, nothing more. It reads the run worker's state directory
(run_queue's queue/, active/, done/ and status.json) and the ledgers; it
writes nothing and the worker never reads anything it produces.

RUNNING NOW
The live run comes from the ledger (status.live_runs), the same place the BPE
lock pill gets it. Its owner is the ``submitted_by`` the worker tags onto
run_start; a run_start without it was started from the command line, and its
``user`` (the account that ran bernese-run-year) is shown instead. A request
in active/ whose run has not reached the ledger yet (the worker takes the BPE
lock, then claims, then plans before run_start) is shown as starting, and as
stranded when no worker holds worker.lock: a file a killed worker left behind.

ESTIMATED FINISH
From the run's own pace: days finished per second since run_start, applied to
the days still to run. Not from per-attempt seconds: days run in parallel
blocks, so an attempt's seconds overstate the wall time per day. No estimate
until the first block has finished (MAXSESS days, or every day when fewer),
because before that the pace is a guess. Rounded up to the hour: a run's busiest
days come first, so the estimate errs late, and a minute would claim precision
it does not have.

EXPIRY
The worker drops a queued request that has waited longer than its max age
(run_worker, MAX_AGE_DEFAULT_S, 24 h) while gps3 was free: time the machine
was busy (a run holding the BPE lock, the worker's own included, a BPE
running without it, or the worker halted) does not count. The worker records those spans in
busy.json (bernese_workflow.busy_log), and the board reads the same file, so
both count alike. While gps3 is busy a request's expiry is paused, and the
board says how much free time it has left. The max age is the one status.json
names (``max_age_s``), or the worker's default before it wrote one.

RESERVATIONS
Part 2: the reservations bsw_console/reservations.py shows, which the console
itself writes. They are notices and change nothing above.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import time
from pathlib import Path

from bernese_workflow import busy_log, run_queue
from bernese_workflow import reservations as rv
from bernese_workflow.run_worker import MAX_AGE_DEFAULT_S

from . import actions, reservations, status
from .settings import Settings

EXPIRED_SHOWN_S = 7 * 24 * 3600


def _ts(iso: object) -> float | None:
    """An ISO time from a request file as epoch seconds; None if it is not one."""
    try:
        t = dt.datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    if t.tzinfo is None:  # the worker reads a time with no zone as UTC, so the board does too
        t = t.replace(tzinfo=dt.UTC)
    return t.timestamp()


def _read(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def _what(req: dict) -> dict:
    """What a request asks for, in the fields the page shows."""
    if req.get("kind") == run_queue.REDO:
        days = [req.get("doy"), req.get("doy")]
    else:
        days = [req.get("from"), req.get("to")]
    return {
        "id": req.get("id"),
        "kind": req.get("kind"),
        "campaign": req.get("campaign"),
        "year": req.get("year"),
        "days": days if all(isinstance(d, int) for d in days) else [],
        "owner": req.get("submitted_by"),
        "reason": req.get("reason") or "",
    }


def estimate(started: float, done: int, to_run: int, block: int, now: float) -> float | None:
    """When a run should end, rounded up to the hour; None before its first block ends."""
    if done <= 0 or done < min(block, to_run) or now <= started:
        return None
    if done >= to_run:
        return None  # every day has an outcome: the run is ending, not running
    finish = now + (to_run - done) * (now - started) / done
    return math.ceil(finish / 3600) * 3600


def _max_age(worker_status: dict | None) -> float:
    v = (worker_status or {}).get("max_age_s")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
        return float(v)
    return MAX_AGE_DEFAULT_S


def _active(q: run_queue.Queue) -> dict | None:
    for p in q.active_files():
        req = _read(p)
        if req is not None and req.get("kind") in run_queue.RUN_KINDS:
            return req
    return None


def _ran(s: Settings, req: dict) -> bool:
    """Whether the request's run is already in its year's ledger (it has a run_start)."""
    try:
        c = s.campaign(str(req.get("campaign")))
    except KeyError:
        return False
    year = req.get("year")
    if not isinstance(year, int):
        return False
    entries = status.read_ledger(status.ledger_path(s, c, year))
    return any(e["event"] == "run_start" and e.get("request") == req.get("id") for e in entries)


def _running(s: Settings, q: run_queue.Queue, now: float, worker_alive: bool) -> dict | None:
    active = _active(q)
    runs = status.live_runs(s)
    # The worker's own run when it is running one: with another live run in the
    # ledger too (one on another host reads as live), the last in campaign order
    # would be a guess.
    mine = [r for r in runs if active is not None and r["start"].get("request") == active.get("id")]
    run = mine[-1] if mine else None
    if run is None and active is not None and (worker_alive or not runs):
        # Claimed, its run not in the ledger yet. A file left in active/ by a
        # worker that is gone (killed, the machine restarted) is not starting.
        # One whose run has already ended is the worker running its post-run
        # checks and recording the outcome: finishing, not starting.
        if not worker_alive:
            state = "stranded"
        elif _ran(s, active):
            state = "finishing"
        else:
            state = "starting"
        return {
            **_what(active),
            "state": state,
            "console": True,
            "started": None,
            "done": 0,
            "total": None,
            "estimated_finish": None,
        }
    if run is None:
        run = runs[-1] if runs else None
    if run is None:
        return None
    start = run["start"]
    console = "submitted_by" in start
    # The request's MAXSESS when the worker is running this run, else the
    # worker's default; a command-line run's own --maxsess is not in the ledger.
    block = run_queue.MAXSESS_DEFAULT
    if active and active.get("id") == start.get("request"):
        m = active.get("maxsess")
        if isinstance(m, int) and m > 0:
            block = m
    to_run = len(set(run["doys"]) - set(run["banked"]))
    done = len(run["finished"] - set(run["banked"]))
    doys = run["doys"]
    return {
        "id": start.get("request"),
        "kind": start.get("kind") or "run",
        "campaign": run["campaign"],
        "year": run["year"],
        "days": [min(doys), max(doys)] if doys else [],
        "owner": start.get("submitted_by") if console else start.get("user"),
        "reason": start.get("reason") or "",
        "state": run["state"],
        "console": console,
        "run": run["run"],
        "started": run["started"],
        "done": done,
        "total": to_run,
        "estimated_finish": estimate(run["started"], done, to_run, block, now),
    }


def board(s: Settings, now: float | None = None, user: str = "") -> dict:
    now = time.time() if now is None else now
    q = actions.queue(s)
    ws = actions.worker_status(s)
    worker = ws["status"]
    lock = status.lock_status(s)
    max_age = _max_age(worker)

    spans, open_at = busy_log.read(q.root / busy_log.BUSY_FILE)
    now_dt = dt.datetime.fromtimestamp(now, dt.UTC)
    paused = open_at is not None  # gps3 busy now: no waiting request is ageing
    waiting = []
    for p in q.pending():
        req = _read(p)
        if req is None or req.get("kind") not in run_queue.RUN_KINDS:
            continue  # the worker rejects the unreadable; a stop is not a wait
        queued = _ts(req.get("submitted"))
        left = None
        if queued is not None:
            since = dt.datetime.fromtimestamp(queued, dt.UTC)
            free = (now - queued) - busy_log.paused_s(spans, open_at, since, now_dt)
            left = max_age - free
        waiting.append(
            {
                **_what(req),
                "queued": queued,
                # When it expires if gps3 stays free from now; None while paused.
                "expires": now + left if left is not None and not paused else None,
                "expiry_paused": paused,
                "free_hours_left": left / 3600 if left is not None else None,
                "past_expiry": left is not None and left < 0,
            }
        )

    expired = []
    if q.done.is_dir():
        for p in q.done.glob("*.json"):
            try:
                if p.stat().st_mtime < now - EXPIRED_SHOWN_S:
                    continue  # finish() renames the file in as it records the outcome
            except FileNotFoundError:
                continue
            req = _read(p)
            if req is None or req.get("outcome") != "expired":
                continue
            if req.get("kind") not in run_queue.RUN_KINDS:
                continue  # an expired stop stopped nothing: there is nothing to queue again
            fin = _ts(req.get("finished"))
            if fin is None or fin < now - EXPIRED_SHOWN_S:
                continue
            expired.append({**_what(req), "queued": _ts(req.get("submitted")), "expired": fin})
    expired.sort(key=lambda x: x["expired"], reverse=True)

    return {
        "running": _running(s, q, now, ws["alive"]),
        # Who holds the BPE lock, for the page to name when nothing above is
        # running: then it is a BPE the service did not start.
        "lock_holder": lock["holder"] if lock["held"] else "",
        "waiting": waiting,
        "expired": expired,
        "max_age_hours": max_age / 3600,
        # Whether anything will take the waiting requests: no worker, or one
        # halted or blocked, starts none of them however free gps3 looks.
        "worker_alive": ws["alive"],
        "worker_state": (worker or {}).get("state"),
        # Part 2: who has said they will need gps3, and whether this user may say so.
        "reservations": reservations.shown(s, user, now_dt),
        "can_reserve": reservations.may_reserve(s, user) is None,
        "reservation_today": rv.today(now_dt).isoformat(),
        "reservation_max_days": rv.MAX_DAYS,
        "now": now,
    }
