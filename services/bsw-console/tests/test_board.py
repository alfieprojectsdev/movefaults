"""The run board (part 1): who holds gps3, about until when, and who is waiting.

Display only: every answer here is read from the worker's state directory and
the ledger, as the worker and bernese-run-year write them.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import fcntl
import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from bernese_workflow import busy_log, run_queue
from bsw_console import board, status
from bsw_console.main import create_app
from bsw_console.settings import Settings
from fastapi.testclient import TestClient

YEAR = 2025
SIGNED_IN = {"X-Remote-User": "abc"}
HOUR = 3600.0


@pytest.fixture
def s(bsw: Settings, tmp_path: Path) -> Settings:
    out = dataclasses.replace(
        bsw,
        operators=frozenset({"abc"}),
        trusted_proxies=frozenset({"testclient"}),
        worker_state=tmp_path / "worker",
    )
    run_queue.Queue(out.worker_state).ensure()
    return out


def _q(s: Settings) -> run_queue.Queue:
    return run_queue.Queue(s.worker_state)


@pytest.fixture
def worker(s: Settings) -> Iterator[None]:
    """A live worker, as the console sees one: worker.lock held under flock."""
    with open(_q(s).root / "worker.lock", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _request(kind: str = run_queue.START, by: str = "abc", at: dt.datetime | None = None, **f):
    fields = {"campaign": "LUZON", "repr_prefix": "LZY", "pcf": "LUZON_DLY", "year": YEAR}
    if kind == run_queue.REDO:
        fields.update(doy=40, reason="ISAB re-dated")
    else:
        fields.update({"from": 35, "to": 60})
    fields.update(f)
    return run_queue.make_request(kind, by, at=at, **fields)


def _append(s: Settings, rows: list[dict]) -> None:
    path = status.ledger_path(s, s.campaign("LUZON"), YEAR)
    with path.open("a") as fh:
        for r in rows:
            fh.write(json.dumps({"v": 1, **r}) + "\n")


def _live_run(s: Settings, started: float, finished: list[int], **tags) -> None:
    """A run on another host (so the ledger calls it 'unknown', i.e. live), DOY 035-038."""
    rows = [
        {"ts": started, "event": "run_start", "run": "live1", "host": "elsewhere", "pid": 1,
         "campaign": "LUZON", "year": YEAR, "doys": [35, 36, 37, 38], "banked": [],
         "user": "gps3", **tags},
    ]  # fmt: skip
    for d in finished:
        rows += [
            {"ts": started + 1, "event": "attempt_start", "run": "live1", "doy": d,
             "session": f"{d:03d}0"},
            {"ts": started + 2, "event": "attempt_end", "run": "live1", "doy": d,
             "session": f"{d:03d}0", "outcome": "ok", "seconds": 1.0, "error": "", "note": ""},
        ]  # fmt: skip
    _append(s, rows)


def get(s: Settings, headers: dict | None = SIGNED_IN) -> dict:
    r = TestClient(create_app(s)).get("/api/board", headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def test_nobody_signed_in_sees_no_board(s: Settings) -> None:
    assert get(s, headers=None) == {"signed_in": False}


def test_an_idle_machine_has_nothing_running_or_waiting(s: Settings) -> None:
    b = get(s)
    assert b["signed_in"] is True
    assert (b["running"], b["waiting"], b["expired"], b["lock_holder"]) == (None, [], [], "")
    assert b["max_age_hours"] == 24
    assert b["worker_alive"] is False  # no worker.lock held in this test


def test_a_live_worker_is_reported(s: Settings, worker: None) -> None:
    assert get(s)["worker_alive"] is True


def test_waiting_requests_show_owner_and_expiry_oldest_first(s: Settings) -> None:
    now = dt.datetime.now(dt.UTC)
    old = _request(run_queue.REDO, by="xyz", at=now - dt.timedelta(hours=30))
    new = _request(at=now - dt.timedelta(hours=1))
    for r in (new, old):
        _q(s).submit(r)
    w = get(s)["waiting"]
    assert [x["id"] for x in w] == [old["id"], new["id"]]
    assert (w[0]["owner"], w[0]["kind"], w[0]["days"], w[0]["reason"]) == (
        "xyz", "redo", [40, 40], "ISAB re-dated",
    )  # fmt: skip
    assert w[0]["expires"] == pytest.approx(w[0]["queued"] + 24 * HOUR)
    # 30 h of free time and still in queue/: the worker drops it at its next look.
    assert w[0]["past_expiry"] is True and w[0]["expiry_paused"] is False
    assert w[1]["past_expiry"] is False and w[1]["days"] == [35, 60]


def test_a_stop_request_and_an_unreadable_file_are_not_waiting(s: Settings) -> None:
    _q(s).submit(run_queue.make_request(run_queue.STOP, "abc"))
    (_q(s).queue / "junk.json").write_text("{not json")
    assert get(s)["waiting"] == []


def test_a_max_age_in_status_json_is_used(s: Settings) -> None:
    (_q(s).root / "status.json").write_text(json.dumps({"state": "idle", "max_age_s": 48 * HOUR}))
    _q(s).submit(_request())
    b = get(s)
    assert b["max_age_hours"] == 48 and b["worker_state"] == "idle"
    (w,) = b["waiting"]
    assert w["expires"] == pytest.approx(w["queued"] + 48 * HOUR)


def _busy(s: Settings, spans: list[tuple[dt.datetime, dt.datetime]], open_at=None) -> None:
    (_q(s).root / busy_log.BUSY_FILE).write_text(json.dumps({
        "spans": [[a.isoformat(), b.isoformat()] for a, b in spans],
        "open": open_at.isoformat() if open_at else None,
    }))  # fmt: skip


def test_time_gps3_was_busy_does_not_count_towards_expiry(s: Settings) -> None:
    """Read from the worker's busy.json, as the worker reads it: a request
    30 h old that spent 10 h of it behind a run has 4 h of free time left."""
    now = dt.datetime.now(dt.UTC)
    req = _request(at=now - dt.timedelta(hours=30))
    _q(s).submit(req)
    _busy(s, [(now - dt.timedelta(hours=20), now - dt.timedelta(hours=10))])
    (w,) = get(s)["waiting"]
    assert w["past_expiry"] is False and w["expiry_paused"] is False
    assert w["free_hours_left"] == pytest.approx(4, abs=0.01)
    assert w["expires"] == pytest.approx(time.time() + 4 * HOUR, abs=60)


def test_while_gps3_is_busy_expiry_is_paused(s: Settings) -> None:
    now = dt.datetime.now(dt.UTC)
    _q(s).submit(_request(at=now - dt.timedelta(hours=30)))
    _busy(s, [], open_at=now - dt.timedelta(hours=12))  # busy for the last 12 h, and still
    (w,) = get(s)["waiting"]
    assert w["expiry_paused"] is True and w["expires"] is None
    assert w["free_hours_left"] == pytest.approx(6, abs=0.01)
    assert w["past_expiry"] is False


def _done(s: Settings, req: dict, outcome: str, finished: dt.datetime) -> Path:
    path = _q(s).done / f"{req['id']}.json"
    path.write_text(json.dumps({**req, "outcome": outcome, "finished": finished.isoformat()}))
    os.utime(path, (finished.timestamp(), finished.timestamp()))
    return path


def test_requests_expired_in_the_last_week_are_shown_newest_first(s: Settings) -> None:
    now = dt.datetime.now(dt.UTC)
    a = _done(s, _request(run_queue.REDO, by="xyz"), "expired", now - dt.timedelta(days=2))
    b = _done(s, _request(), "expired", now - dt.timedelta(hours=3))
    _done(s, _request(), "expired", now - dt.timedelta(days=8))
    _done(s, _request(), "ok", now - dt.timedelta(hours=1))
    # A stop request expires too (the worker reads stops through the same
    # check), but it is not a run that was dropped and could be queued again.
    _done(s, run_queue.make_request(run_queue.STOP, "abc"), "expired", now - dt.timedelta(hours=1))
    e = get(s)["expired"]
    assert [x["id"] for x in e] == [b.stem, a.stem]
    assert e[1]["owner"] == "xyz"


def test_a_console_run_names_who_asked_and_estimates_its_finish(s: Settings) -> None:
    req = _request(maxsess=2)
    (_q(s).active / f"{req['id']}.json").write_text(json.dumps(req))
    _live_run(s, time.time() - HOUR, [35, 36], request=req["id"], kind="start",
              submitted_by="abc", reason="")  # fmt: skip
    r = get(s)["running"]
    assert (r["owner"], r["console"], r["kind"], r["days"]) == ("abc", True, "start", [35, 38])
    assert (r["done"], r["total"], r["run"]) == (2, 4, "live1")
    # Two days an hour, two to go: about an hour from now, rounded up to the hour.
    f = r["estimated_finish"]
    assert f % HOUR == 0 and time.time() + HOUR <= f <= time.time() + 2 * HOUR + 60


def test_a_command_line_run_names_its_account(s: Settings) -> None:
    _live_run(s, time.time() - HOUR, [35])
    r = get(s)["running"]
    assert (r["owner"], r["console"], r["kind"], r["id"]) == ("gps3", False, "run", None)
    # One day finished of a first block of six: too early to say.
    assert r["estimated_finish"] is None


def test_a_claimed_request_not_yet_in_the_ledger_is_starting(s: Settings, worker: None) -> None:
    req = _request(run_queue.REDO)
    (_q(s).active / f"{req['id']}.json").write_text(json.dumps(req))
    r = get(s)["running"]
    assert (r["state"], r["owner"], r["id"], r["days"]) == ("starting", "abc", req["id"], [40, 40])


def test_a_claimed_request_whose_run_has_ended_is_finishing(s: Settings, worker: None) -> None:
    # Between run_end and finish(): the worker runs the post-run checks.
    req = _request()
    (_q(s).active / f"{req['id']}.json").write_text(json.dumps(req))
    _live_run(s, time.time() - HOUR, [35, 36, 37, 38], request=req["id"], kind="start",
              submitted_by="abc", reason="")  # fmt: skip
    _append(s, [{"ts": time.time(), "event": "run_end", "run": "live1"}])
    assert status.live_runs(s) == []
    assert get(s)["running"]["state"] == "finishing"


def test_a_request_left_in_active_by_a_dead_worker_is_stranded(s: Settings) -> None:
    req = _request(run_queue.REDO)
    (_q(s).active / f"{req['id']}.json").write_text(json.dumps(req))
    assert get(s)["running"]["state"] == "stranded"


def test_the_workers_own_run_is_shown_over_another_live_one(s: Settings, worker: None) -> None:
    req = _request(maxsess=2)
    (_q(s).active / f"{req['id']}.json").write_text(json.dumps(req))
    _live_run(s, time.time() - HOUR, [35, 36], request=req["id"], kind="start",
              submitted_by="abc", reason="")  # fmt: skip
    # An earlier year, so later in live_runs' order, with a run another host left open.
    path = status.ledger_path(s, s.campaign("LUZON"), YEAR - 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(
        {"v": 1, "ts": time.time(), "event": "run_start", "run": "stale", "host": "elsewhere",
         "pid": 1, "campaign": "LUZON", "year": YEAR - 1, "doys": [1], "banked": [],
         "user": "finch"}
    ) + "\n")  # fmt: skip
    assert [r["run"] for r in status.live_runs(s)][-1] == "stale"
    r = get(s)["running"]
    assert (r["run"], r["owner"]) == ("live1", "abc")


def test_a_day_put_back_when_the_queue_resumed_is_not_finished(s: Settings) -> None:
    _live_run(s, time.time() - HOUR, [35])
    # DOY 036 closed not_run when the queue stopped at an earlier failure, then started again.
    t = time.time()
    _append(s, [
        {"ts": t, "event": "attempt_end", "run": "live1", "doy": 36, "session": "0360",
         "outcome": "not_run", "seconds": 0.0, "error": "", "note": "not started; resumed"},
        {"ts": t, "event": "attempt_start", "run": "live1", "doy": 36, "session": "0360"},
    ])  # fmt: skip
    (run,) = status.live_runs(s)
    assert run["finished"] == {35}
    assert get(s)["running"]["done"] == 1


def test_the_lock_pill_still_reads_the_live_run(s: Settings) -> None:
    _live_run(s, time.time() - HOUR, [35, 36])
    run = TestClient(create_app(s)).get("/api/lock").json()["run"]
    assert (run["run"], run["doys"], run["done"], run["total"]) == ("live1", [35, 38], 2, 4)


def test_the_lock_pill_counts_banked_days_out_as_the_board_does(s: Settings) -> None:
    _live_run(s, time.time() - HOUR, [35])
    path = status.ledger_path(s, s.campaign("LUZON"), YEAR)
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    for r in rows:
        if r["event"] == "run_start" and r.get("run") == "live1":
            r["banked"] = [37, 38]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    run = TestClient(create_app(s)).get("/api/lock").json()["run"]
    assert (run["done"], run["total"]) == (1, 2)
    r = get(s)["running"]
    assert (r["done"], r["total"]) == (1, 2)


@pytest.mark.parametrize(
    ("done", "to_run", "block", "expected"),
    [
        (0, 10, 6, None),  # nothing finished
        (5, 10, 6, None),  # first block not finished
        (3, 3, 6, None),  # every day has an outcome: ending, not running
        (6, 12, 6, 4 * HOUR),  # 6 days in 2 h, 6 to go: 2 h more
        (2, 3, 6, None),  # fewer days than a block: the first block is all of them
    ],
)
def test_estimate(done: int, to_run: int, block: int, expected: float | None) -> None:
    got = board.estimate(started=0.0, done=done, to_run=to_run, block=block, now=2 * HOUR)
    assert got == expected


def test_the_estimate_rounds_up_to_the_hour() -> None:
    got = board.estimate(started=0.0, done=6, to_run=7, block=6, now=HOUR)
    assert got == 2 * HOUR  # 1 h + 10 min, rounded up
