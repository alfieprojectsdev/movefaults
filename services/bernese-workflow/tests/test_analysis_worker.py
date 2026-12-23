"""Tests for the analysis worker: conversion jobs, accept and reject, crash recovery.

rinex-convert is replaced by a small script that writes the same files and
exit codes, so no teqc, raw data or gps3 is needed. Its own behaviour is tested
in packages/pogf-geodetic-suite/tests/test_raw_to_rinex.py.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import math
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from bernese_workflow import analysis_queue as aq
from bernese_workflow import analysis_worker as aw
from bernese_workflow import raw_uploads, run_queue, team_rinex
from bernese_workflow.analysis_queue import ACCEPT, CONVERT, MODEL, REJECT, InvalidRequest
from bernese_workflow.run_queue import Queue, read_json

# Reads "plan.json" beside the raw files' folder: what to write for each day.
FAKE = """
import gzip, hashlib, json, sys, time
from pathlib import Path
a = sys.argv[1:]
out, work = Path(a[a.index("--out") + 1]), Path(a[a.index("--work") + 1])
plan = json.loads(Path(__file__).with_name("plan.json").read_text())
work.mkdir(parents=True)
print("args", json.dumps(a), flush=True)
time.sleep(plan.get("sleep", 0))
if plan.get("die") and not plan.get("days"):
    print("rinex-convert: teqc not found"); sys.exit(2)
out.mkdir(parents=True, exist_ok=True)
for d in plan["days"]:
    rec = {"station": a[0], "date": d["date"], "status": d["status"], "epochs": d.get("epochs", 2880),
           "raw_files": ["x"], "output": None, "reasons": [], "raw_sha256": {"x": "0"},
           "operator": a[a.index("--operator") + 1], "output_sha256": None, "rinex_version": 2}
    if d["status"] in ("ok", "corrected"):
        p = out / d["date"][:4] / d["name"]
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(gzip.compress(d["text"].encode(), mtime=0))
        rec.update(output=str(p), output_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
    with (out / "conversions.jsonl").open("a") as f:
        f.write(json.dumps(rec) + "\\n")
if plan.get("die"):
    print("rinex-convert: No space left on device"); sys.exit(2)
sys.exit(plan.get("rc", 0))
"""


def rinex(epochs: int, comment: str = "") -> str:
    head = f"{comment:<60}COMMENT\n{'':60}END OF HEADER\n"
    lines = [
        f" 21  2 24  0 {i // 2:2d} {30 * (i % 2):2d}.0000000  0  1G01\n  {i}.000\n"
        for i in range(epochs)
    ]
    return head + "".join(lines)


OK_DAY = {"date": "2021-02-24", "status": "ok", "name": "APAR0550.21o.gz", "text": rinex(20)}
HELD = {"date": "2021-02-25", "status": "held"}


class Env:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.q = aq.analysis_queue(tmp / "state").ensure()
        self.datapool = tmp / "D"
        self.archive = tmp / "archive"
        for d in (self.datapool / "REF54", self.archive):
            d.mkdir(parents=True)
        self.fake = tmp / "fake.py"
        self.fake.write_text(FAKE)
        self.plan(days=[OK_DAY, HELD], rc=1)
        self.now = dt.datetime.now(dt.UTC)

    def plan(self, **kw) -> None:
        (self.tmp / "plan.json").write_text(json.dumps(kw))

    def worker(self, **kw) -> aw.Worker:
        return aw.Worker(
            self.q, self.datapool, archive=self.archive,
            converter=[sys.executable, str(self.fake)], crx2rnx="CRX2RNX-not-needed",
            clock=lambda: self.now, **kw,
        )  # fmt: skip

    def upload(self, *names: str) -> str:
        src = self.tmp / "pc"
        src.mkdir(exist_ok=True)
        files = []
        for n in names or ("APAR055a.m00",):
            (src / n).write_bytes(b"raw")
            files.append(src / n)
        return aw.import_files(self.q, files)

    def convert(self, **kw) -> dict:
        req = aq.make_request(
            CONVERT, "ABC", station="APAR", operator="ABC",
            **{"upload_id": kw.pop("upload_id", None) or self.upload(), **kw},
        )  # fmt: skip
        self.q.submit(req)
        return req

    def decide(self, kind: str, job: str, *dates: str, reason: str = "", by: str = "XY") -> dict:
        req = aq.make_request(kind, by, job=job, dates=list(dates), reason=reason)
        self.q.submit(req)
        return req

    def result(self, req: dict) -> dict:
        where, path = self.q.find(req["id"])
        assert where == "done"
        return read_json(path)

    def drain(self, w: aw.Worker | None = None) -> None:
        with w or self.worker() as w:
            while w.step() == "ran":
                pass

    @property
    def rinex2(self) -> Path:
        return self.datapool / "RINEX2"


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


# --- the two queues refuse each other's requests ------------------------------------------


def test_each_queue_refuses_the_others_kinds(tmp_path):
    bpe = Queue(tmp_path / "bpe")
    ana = aq.analysis_queue(tmp_path / "ana")
    start = run_queue.make_request(
        "start", "ABC", campaign="PHSUP", repr_prefix="PSD", pcf="X", year=2025,
        **{"from": 1, "to": 2},
    )  # fmt: skip
    conv = aq.make_request(
        CONVERT, "ABC", station="APAR", upload_id=run_queue.new_id(), operator="ABC"
    )
    with pytest.raises(InvalidRequest, match="kind"):
        ana.submit(start)
    with pytest.raises(InvalidRequest, match="kind"):
        bpe.submit(conv)
    bpe.submit(start)
    ana.submit(conv)


@pytest.mark.parametrize(
    "bad",
    [
        {"station": "../x"},
        {"station": "apar"},
        {"upload_id": "../../etc"},
        {"operator": "-O.dec"},
        {"sta": "../PHSUP"},
        {"year": True},
        {"antenna_from_sta": True},  # without sta
        {"antenna_from_sta": "yes", "sta": "PHSUP"},
        {"out": "/tmp/x"},
        {"outcome": "converted"},
    ],
)
def test_convert_request_refuses(bad):
    good = {"station": "APAR", "upload_id": run_queue.new_id(), "operator": "ABC"}
    aq.make_request(CONVERT, "ABC", **good)
    with pytest.raises(InvalidRequest):
        aq.make_request(CONVERT, "ABC", **{**good, **bad})


@pytest.mark.parametrize(
    "dates", [[], ["2021-2-4"], ["2021-02-30"], ["2021-02-24"] * 2, "2021-02-24", [20210224], ["20210224"]]
)  # fmt: skip
def test_accept_request_refuses_bad_dates(dates):
    with pytest.raises(InvalidRequest):
        aq.make_request(ACCEPT, "ABC", job=run_queue.new_id(), dates=dates)


def test_reject_needs_a_reason():
    with pytest.raises(InvalidRequest, match="reason"):
        aq.make_request(REJECT, "ABC", job=run_queue.new_id(), dates=["2021-02-24"], reason=" ")


# --- convert ----------------------------------------------------------------------------------


def test_convert_holds_its_days_and_writes_nothing_a_run_reads(env):
    req = env.convert()
    env.drain()
    r = env.result(req)
    assert (r["outcome"], r["detail"]) == ("converted", "1 day(s) to accept, 1 held")
    assert r["days"] == {"2021-02-24": "ok", "2021-02-25": "held"}
    job = env.q.root / "jobs" / req["id"]
    assert (job / "out/2021/APAR0550.21o.gz").is_file()
    assert not (job / "work").exists()
    assert aw.undecided(job) == ["2021-02-24"]
    assert not env.rinex2.exists()


def test_convert_passes_the_requests_options(env):
    (env.datapool / "REF54/PHSUP.STA").write_text("x")
    req = env.convert(sta="PHSUP", antenna_from_sta=True, year=2021)
    env.drain()
    log = (env.q.root / "jobs" / req["id"] / "convert.log").read_text()
    args = json.loads(log.splitlines()[0].removeprefix("args "))
    assert args[0] == "APAR"
    assert args[args.index("--sta") + 1] == str(env.datapool / "REF54/PHSUP.STA")
    assert args[args.index("--year") + 1] == "2021"
    assert "--antenna-from-sta" in args


def test_converter_that_cannot_run_is_failed_not_nothing_written(env):
    """rinex-convert exits 2 both when it wrote no day and when it could not run."""
    env.plan(die=True)
    broken = env.convert()
    env.drain()
    assert env.result(broken)["outcome"] == "failed"
    assert "teqc not found" in env.result(broken)["detail"]
    env.plan(days=[HELD], rc=2)
    none = env.convert()
    env.drain()
    assert env.result(none)["outcome"] == "nothing-written"


def test_converter_that_stops_partway_is_failed_and_waits_for_nobody(env):
    """The days it wrote can't be accepted, so they must not keep the job for ever."""
    env.plan(days=[OK_DAY], die=True)
    req = env.convert()
    env.drain()
    r = env.result(req)
    assert (r["outcome"], r["days"]) == ("failed", {"2021-02-24": "ok"})
    assert "No space left" in r["detail"]
    assert aw.waiting(env.q.root / "jobs" / req["id"], r) == []


def test_state_directory_may_be_relative(env, monkeypatch):
    monkeypatch.chdir(env.tmp)
    env.q = aq.analysis_queue("state")
    req = env.convert()
    env.drain()
    log = (env.q.root / "jobs" / req["id"] / "convert.log").read_text()
    args = json.loads(log.splitlines()[0].removeprefix("args "))
    assert Path(args[1]).is_absolute() and Path(args[args.index("--out") + 1]).is_absolute()


def test_upload_must_exist_and_hold_only_raw_files(env):
    gone = env.convert(upload_id=run_queue.new_id())
    mixed = env.upload()
    (env.q.root / "uploads" / mixed).chmod(0o755)
    (env.q.root / "uploads" / mixed / "notes.txt").write_text("not raw")
    odd = env.convert(upload_id=mixed)
    linked = env.upload()
    (env.q.root / "uploads" / linked).chmod(0o755)
    os.symlink("/etc/passwd", env.q.root / "uploads" / linked / "APAR056a.m00")
    link = env.convert(upload_id=linked)
    env.drain()
    assert "is not there" in env.result(gone)["detail"]
    assert "notes.txt" in env.result(odd)["detail"]
    assert "APAR056a.m00" in env.result(link)["detail"]
    assert {env.result(r)["outcome"] for r in (gone, odd, link)} == {"refused"}


def test_conversion_over_its_time_limit_is_stopped(env):
    env.plan(sleep=60, days=[])
    req = env.convert()
    t = time.monotonic()
    env.drain(env.worker(convert_timeout_s=0.3))
    assert time.monotonic() - t < 20
    assert env.result(req)["outcome"] == "failed"
    assert "stopped after" in env.result(req)["detail"]


def test_sigterm_ends_the_conversion_and_records_it(env):
    env.plan(sleep=60, days=[])
    req = env.convert()
    w = env.worker()

    def stop_once_running() -> None:
        while w._child is None:
            time.sleep(0.01)
        w.request_exit("SIGTERM")

    t = threading.Thread(target=stop_once_running)
    t.start()
    with w:
        assert w.step() == "ran"
        assert w.step() == "exiting"
    t.join()
    assert env.result(req)["outcome"] == "interrupted"


def test_invalid_file_in_the_queue_is_kept_and_the_next_job_runs(env):
    (env.q.queue / "00000000T000000.json").write_text('{"kind": "start"}')
    req = env.convert()
    env.drain()
    assert env.result(req)["outcome"] == "converted"
    assert list(env.q.done.glob("*.raw"))


def test_only_one_worker_per_state_directory(env):
    with env.worker(), pytest.raises(aw.WorkerRunning), env.worker():
        pass


# --- the team's copy ----------------------------------------------------------------------------


def test_team_comparison_reports_a_shorter_copy_and_ignores_headers(env):
    (env.archive / "2021").mkdir()
    (env.archive / "2021/APAR0550.21o").write_text(rinex(8, "team"))
    (env.archive / "apar0550.21o.gz").write_bytes(gzip.compress(rinex(20, "team").encode()))
    req = env.convert()
    env.drain()
    team = json.loads((env.q.root / "jobs" / req["id"] / "team.json").read_text())
    assert [(c["same"], c["epochs_ours"], c["epochs_theirs"]) for c in team["2021-02-24"]] == [
        (False, 20, 8),
        (True, 20, 20),
    ]


@pytest.mark.parametrize(
    "content", [b"not gzip", gzip.compress(b"x" * 99, mtime=0)[:10] + b"\xff" * 20]
)
def test_unreadable_team_copy_does_not_fail_the_job(env, content):
    (env.archive / "APAR0550.21o.gz").write_bytes(content)
    req = env.convert()
    env.drain()
    assert env.result(req)["outcome"] == "converted"
    team = json.loads((env.q.root / "jobs" / req["id"] / "team.json").read_text())
    assert "could not be read" in team["2021-02-24"][0]["note"]


def test_missing_archive_is_not_reported_as_the_team_having_no_copy(env):
    env.archive.rmdir()
    req = env.convert()
    env.drain()
    assert env.result(req)["outcome"] == "converted"
    team = json.loads((env.q.root / "jobs" / req["id"] / "team.json").read_text())
    assert "is not there" in team["2021-02-24"]["error"]
    env.decide(ACCEPT, req["id"], "2021-02-24")
    env.drain()
    (r,) = aw.pending_returns(env.rinex2, env.archive, "none")
    assert r["state"] == "unreadable" and "is not there" in r["note"]


def test_stop_during_the_team_comparison_keeps_the_conversion(env, monkeypatch):
    days = [OK_DAY, {**OK_DAY, "date": "2021-02-25", "name": "APAR0560.21o.gz"}]
    env.plan(days=days)
    req = env.convert()
    w = env.worker()
    calls = []

    def compare(*a):
        calls.append(a)
        w.request_exit("SIGTERM")
        return []

    monkeypatch.setattr(team_rinex, "compare", compare)
    with w:
        assert w.step() == "ran"
    assert len(calls) == 1
    assert env.result(req)["outcome"] == "converted"
    team = json.loads((env.q.root / "jobs" / req["id"] / "team.json").read_text())
    assert "stopping" in team["2021-02-25"]["error"]


# --- accept and reject ------------------------------------------------------------------------------


def converted(env: Env) -> str:
    req = env.convert()
    env.drain()
    return req["id"]


def test_accept_puts_the_day_where_staging_reads_and_records_who(env):
    job = converted(env)
    req = env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    assert env.result(req)["outcome"] == "accepted"
    made = env.rinex2 / "2021/APAR0550.21o.gz"
    assert made.read_bytes() == (
        env.q.root / "jobs" / job / "out/2021/APAR0550.21o.gz"
    ).read_bytes()  # fmt: skip
    (rec,) = aw.read_jsonl(env.rinex2 / "accepted.jsonl")
    assert (rec["accepted_by"], rec["converted_by"], rec["job"]) == ("XY", "ABC", job)
    assert [p.name for p in made.parent.iterdir()] == [made.name]  # no temporary left
    assert aw.undecided(env.q.root / "jobs" / job) == []


def test_accept_refuses_a_held_day_and_takes_the_others(env):
    job = converted(env)
    req = env.decide(ACCEPT, job, "2021-02-25", "2021-02-24", "2021-03-01")
    env.drain()
    r = env.result(req)
    assert r["outcome"] == "partly-accepted"
    assert r["days"]["2021-02-24"] == "accepted"
    assert r["days"]["2021-02-25"].startswith("refused")
    assert r["days"]["2021-03-01"].startswith("refused")


@pytest.mark.parametrize("name", ["APAR0550.21o.gz", "APAR0550.21d.gz", "apar0550.21o"])
def test_accept_never_replaces_a_day_already_there(env, name):
    job = converted(env)
    there = env.rinex2 / "2021" / name
    there.parent.mkdir(parents=True)
    there.write_bytes(b"someone else's day")
    req = env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    assert env.result(req)["outcome"] == "refused"
    assert there.read_bytes() == b"someone else's day"
    assert [p.name for p in there.parent.iterdir()] == [name]
    assert aw.undecided(env.q.root / "jobs" / job) == ["2021-02-24"]


def test_day_removed_and_accepted_again_is_recorded_with_its_new_content(env):
    first = converted(env)
    env.decide(ACCEPT, first, "2021-02-24")
    env.drain()
    (env.rinex2 / "2021/APAR0550.21o.gz").unlink()
    env.plan(days=[{**OK_DAY, "text": rinex(30)}])
    second = converted(env)
    env.decide(ACCEPT, second, "2021-02-24")
    env.drain()
    last = aw.read_jsonl(env.rinex2 / "accepted.jsonl")[-1]
    assert last["job"] == second
    assert last["sha256"] == aw.sha256(env.rinex2 / "2021/APAR0550.21o.gz")
    assert len(aw.pending_returns(env.rinex2, env.archive, "none")) == 1


def test_accept_refuses_a_file_changed_since_conversion(env):
    job = converted(env)
    (env.q.root / "jobs" / job / "out/2021/APAR0550.21o.gz").write_bytes(b"changed")
    req = env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    assert "changed" in env.result(req)["detail"]
    assert not (env.rinex2 / "2021").exists()


def test_reject_is_final_and_accepting_is_too(env):
    job = converted(env)
    env.decide(REJECT, job, "2021-02-24", reason="short day")
    late = env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    assert "rejected by XY" in env.result(late)["detail"]
    assert not env.rinex2.exists()
    other = converted(env)
    env.decide(ACCEPT, other, "2021-02-24")
    late = env.decide(REJECT, other, "2021-02-24", reason="changed my mind")
    env.drain()
    assert "already accepted" in env.result(late)["detail"]
    assert (env.rinex2 / "2021/APAR0550.21o.gz").is_file()


def test_day_copied_by_an_accept_that_failed_cannot_be_rejected(env, monkeypatch):
    """The copy is in $D/RINEX2, where runs read it, so 'rejected' would be untrue."""
    job = converted(env)
    acc = env.decide(ACCEPT, job, "2021-02-24")

    def full(path, record):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(aw, "append_jsonl", full)
        env.drain()
    assert env.result(acc)["outcome"] == "refused"
    rej = env.decide(REJECT, job, "2021-02-24", reason="no")
    again = env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    assert "already in $D/RINEX2" in env.result(rej)["detail"]
    assert env.result(again)["outcome"] == "accepted"
    assert len(aw.read_jsonl(env.rinex2 / "accepted.jsonl")) == 1


@pytest.mark.parametrize("kind", [ACCEPT, REJECT])
def test_nothing_is_decided_while_the_datapool_is_not_mounted(env, kind):
    """Its mount is nofail, so the worker can start without it."""
    job = converted(env)
    env.datapool.rename(env.tmp / "unmounted")
    req = env.decide(kind, job, "2021-02-24", reason="x")
    env.drain()
    assert env.result(req)["outcome"] == "refused"
    assert "mounted" in env.result(req)["detail"]
    assert not env.datapool.exists()
    assert aw.undecided(env.q.root / "jobs" / job) == ["2021-02-24"]


def test_accept_of_something_that_is_not_a_finished_conversion(env):
    job = converted(env)
    acc = env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    wrong = env.decide(ACCEPT, acc["id"], "2021-02-24")
    missing = env.decide(ACCEPT, run_queue.new_id(), "2021-02-24")
    env.drain()
    assert env.result(wrong)["outcome"] == env.result(missing)["outcome"] == "refused"


# --- crash recovery ----------------------------------------------------------------------------------


def test_convert_left_active_is_recorded_interrupted(env):
    req = env.convert()
    env.q.claim(env.q.queue / f"{req['id']}.json")
    env.drain()
    assert env.result(req)["outcome"] == "interrupted"


def test_convert_that_finished_before_the_crash_keeps_its_outcome(env):
    req = env.convert()
    path = env.q.claim(env.q.queue / f"{req['id']}.json")
    env.q.update_active(path, {**req, "outcome": "converted", "detail": "1 day(s)", "days": {}})
    env.drain()
    assert (env.result(req)["outcome"], env.result(req)["detail"]) == ("converted", "1 day(s)")


@pytest.mark.parametrize("got_to", ["claimed", "copied", "logged"])
def test_accept_left_active_is_finished_once(env, got_to):
    """Whatever the crash left done, the day ends copied and recorded exactly once."""
    job = converted(env)
    req = env.decide(ACCEPT, job, "2021-02-24")
    path = env.q.claim(env.q.queue / f"{req['id']}.json")
    env.q.update_active(path, {**req, "started": "x", "worker": {"pid": 1}})
    if got_to != "claimed":
        made = env.rinex2 / "2021/APAR0550.21o.gz"
        made.parent.mkdir(parents=True)
        made.write_bytes((env.q.root / "jobs" / job / "out/2021" / made.name).read_bytes())
    if got_to == "logged":
        aw.append_jsonl(
            env.rinex2 / "accepted.jsonl",
            {"file": "2021/APAR0550.21o.gz", "sha256": aw.sha256(made)},
        )
    env.drain()
    assert env.result(req)["outcome"] == "accepted"
    assert len(aw.read_jsonl(env.rinex2 / "accepted.jsonl")) == 1
    assert aw.undecided(env.q.root / "jobs" / job) == []


def test_record_cut_short_by_a_crash_does_not_swallow_the_next(tmp_path):
    p = tmp_path / "a.jsonl"
    p.write_text('{"a": 1}\n{"b": ')
    aw.append_jsonl(p, {"c": 3})
    assert aw.read_jsonl(p) == [{"a": 1}, {"c": 3}]


# --- returning days to the file server -----------------------------------------------------------------


def test_accepted_day_is_listed_until_the_team_has_it(env):
    job = converted(env)
    env.decide(ACCEPT, job, "2021-02-24")
    env.drain()

    def states() -> list[str]:
        return [r["state"] for r in aw.pending_returns(env.rinex2, env.archive, "none")]

    assert states() == ["missing"]
    (env.archive / "2021").mkdir()
    (env.archive / "2021/APAR0550.21o").write_text(rinex(8))
    assert states() == ["differs"]
    # Uploaded under another compression and with a re-written header: still that day.
    (env.archive / "2021/APAR0550.21o").write_text(rinex(20, "re-saved").replace("\n", "\r\n"))
    assert states() == []


def test_day_removed_from_rinex2_is_not_listed_as_one_to_upload(env, capsys, monkeypatch):
    job = converted(env)
    env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    (env.rinex2 / "2021/APAR0550.21o.gz").unlink()
    (r,) = aw.pending_returns(env.rinex2, env.archive, "none")
    assert r["state"] == "unreadable"
    monkeypatch.setenv("D", str(env.datapool))
    assert aw.main(["returns", "--archive", str(env.archive)]) == 0
    assert "no longer in" in capsys.readouterr().out


def test_returns_refuses_while_the_datapool_is_not_mounted(env, capsys, monkeypatch):
    """No accepted.jsonl to read is not "every day has reached the file server"."""
    converted(env)
    monkeypatch.setenv("D", str(env.tmp / "unmounted"))
    assert aw.main(["returns", "--archive", str(env.archive)]) == 2
    out = capsys.readouterr()
    assert "mounted" in out.err and "0 accepted" not in out.out


def test_returns_says_when_the_teams_copy_cannot_be_read(env, capsys, monkeypatch):
    job = converted(env)
    env.decide(ACCEPT, job, "2021-02-24")
    env.drain()
    (env.archive / "2021").mkdir()
    (env.archive / "2021/APAR0550.21o.gz").write_bytes(b"not gzip")
    monkeypatch.setenv("D", str(env.datapool))
    assert aw.main(["returns", "--archive", str(env.archive)]) == 0
    out = capsys.readouterr().out
    assert "could not be read" in out and "theirs 0 epochs" not in out


# --- raw files are never deleted -----------------------------------------------------------------------------


def test_nothing_the_worker_does_removes_or_changes_a_raw_file(env):
    """The maintainer's rule, 2026-12-22: not after conversion, and not by age."""

    def raw_files() -> dict[str, tuple[bytes, int]]:
        return {
            str(p.relative_to(env.q.root)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in (env.q.root / "uploads").rglob("*")
            if p.is_file()
        }

    accepted, rejected, unanswered = env.convert(), env.convert(), env.convert()
    before = raw_files()
    assert len(before) == 3
    env.drain()
    env.decide(ACCEPT, accepted["id"], "2021-02-24")
    env.decide(REJECT, rejected["id"], "2021-02-24", reason="short")
    env.drain()
    env.plan(die=True, days=[])
    failed = env.convert(upload_id=unanswered["upload_id"])
    interrupted = env.convert(upload_id=accepted["upload_id"])
    env.q.claim(env.q.queue / f"{interrupted['id']}.json")
    env.now += dt.timedelta(days=5000)
    env.drain()
    assert env.result(failed)["outcome"] == "failed"
    assert env.result(interrupted)["outcome"] == "interrupted"
    assert raw_files() == before
    for req in (accepted, rejected, unanswered):
        assert (env.q.root / "jobs" / req["id"] / "out/2021/APAR0550.21o.gz").is_file()


def test_an_upload_is_read_only(env):
    folder = env.q.root / "uploads" / env.upload()
    assert folder.stat().st_mode & 0o222 == 0
    assert (folder / "APAR055a.m00").stat().st_mode & 0o222 == 0


# --- command line -------------------------------------------------------------------------------------------


def test_command_line_queues_and_lists(env, capsys, monkeypatch):
    monkeypatch.delenv("D", raising=False)
    raw = env.tmp / "APAR055a.m00"
    raw.write_bytes(b"raw")
    state = ["--state-dir", str(env.q.root)]
    assert aw.main([*state, "convert", "apar", str(raw), "--operator", "ABC", "--by", "ABC"]) == 0
    job = Path(capsys.readouterr().out.strip()).stem
    env.drain()
    assert aw.main([*state, "list"]) == 0
    assert "waiting for a decision: 2021-02-24" in capsys.readouterr().out
    before = list((env.q.root / "uploads").iterdir())
    assert aw.main([*state, "convert", "toolong", str(raw), "--operator", "ABC"]) == 2
    long = ["--operator", "ABC", "--reason", "x" * 2001]
    assert aw.main([*state, "convert", "apar", str(raw), *long]) == 2
    notes = env.tmp / "notes.txt"
    notes.write_text("x")
    assert aw.main([*state, "convert", "apar", str(raw), str(notes), "--operator", "ABC"]) == 2
    assert list((env.q.root / "uploads").iterdir()) == before  # refused before the copy
    assert aw.main([*state, "reject", job, "2021-02-24", "--by", "ABC"]) == 2  # no reason
    assert aw.main([*state, "run", "--once"]) == 2  # $D not set


def test_list_shows_a_waiting_job_however_many_came_after(env, capsys):
    job = converted(env)
    env.plan(days=[HELD], rc=2)
    for _ in range(3):
        converted(env)
    assert aw.main(["--state-dir", str(env.q.root), "list", "-n", "2"]) == 0
    out = capsys.readouterr().out
    assert job in out and "waiting for a decision: 2021-02-24" in out
    assert out.count("  done ") == 3


def test_upload_is_a_checked_copy_that_leaves_the_original_alone(env, monkeypatch):
    raw = env.tmp / "APAR055a.m00"
    raw.write_bytes(b"raw")
    os.utime(raw, (1_000_000_000, 1_000_000_000))
    copy = env.q.root / "uploads" / aw.import_files(env.q, [raw]) / raw.name
    assert (copy.read_bytes(), copy.stat().st_mtime) == (b"raw", 1_000_000_000)

    write = raw_uploads._IncomingFile.write
    monkeypatch.setattr(raw_uploads._IncomingFile, "write", lambda f, data: write(f, data[:-1]))
    with pytest.raises(OSError, match="does not match"):
        aw.import_files(env.q, [raw])
    assert list((env.q.root / "uploads").iterdir()) == [copy.parent]
    assert raw.read_bytes() == b"raw"


def test_find_copies_looks_in_the_year_and_the_top_folder(tmp_path):
    day = dt.date(2025, 1, 2)
    (tmp_path / "2025").mkdir()
    a, b = tmp_path / "2025/AGUS0020.25d.Z", tmp_path / "AGUS0020.25o"
    a.touch()
    b.touch()
    (tmp_path / "AGUS0021.25o").touch()  # an hourly or second session, not the day
    assert team_rinex.find_copies(tmp_path, "AGUS", day) == [a, b]


def test_epochs_before_a_header_inside_the_observations_are_counted():
    """A team file made by joining files end to end has a second header partway."""
    epochs = [f" 21  2 24  0 {i:2d}  0.0000000  0  1G01\n" for i in range(3)]
    obs = epochs[0] + epochs[1] + f"{'':60}END OF HEADER\n" + epochs[2]
    assert team_rinex._epochs(obs.encode()) == 3


@pytest.mark.parametrize("folder", ["2022", "AGUS", "Old sites"])
def test_find_copies_looks_where_the_team_files_days_out_of_place(tmp_path, folder):
    there = tmp_path / folder / "AGUS0550.21d.gz"
    there.parent.mkdir()
    there.write_bytes(b"x")
    assert team_rinex.find_copies(tmp_path, "AGUS", dt.date(2021, 2, 24)) == [there]


# --- where raw files are kept: uploads/ may be a link to another disk ---------------------


def test_uploads_may_be_a_link_to_another_disk(env):
    disk = env.tmp / "archive-disk" / "raw-uploads"
    disk.mkdir(parents=True)
    (env.q.root / "uploads").symlink_to(disk)
    req = env.convert()
    env.drain()
    assert env.result(req)["outcome"] == "converted"
    assert [p.name for p in disk.iterdir()] == [req["upload_id"]]


def test_uploads_disk_not_mounted_refuses_and_fills_nothing_else(env, capsys):
    """The link points at nothing: no folder may be made for it on the system disk."""
    disk = env.tmp / "archive-disk" / "raw-uploads"
    disk.mkdir(parents=True)
    (env.q.root / "uploads").symlink_to(disk)
    waiting = env.convert()
    job = converted(env)
    disk.rename(env.tmp / "unmounted")
    with pytest.raises(raw_uploads.UploadsUnavailable, match="is its disk mounted"):
        env.upload()
    # The worker still starts, and an accept, which needs no upload, still runs.
    accept = env.decide(ACCEPT, job, "2021-02-24")
    late = env.convert(upload_id=waiting["upload_id"])
    env.drain()
    assert env.result(accept)["outcome"] == "accepted"
    assert "is its disk mounted" in env.result(late)["detail"]
    assert not disk.exists()


@pytest.mark.parametrize(
    "names", [["-x.T02"], ["a b.T02"], ["../a.T02"], [".a.T02"], ["a.T02", "A.T02"], ["a.txt"], []]
)
def test_raw_file_names_that_are_refused(names):
    with pytest.raises(InvalidRequest):
        raw_uploads.check_names(names)


def test_upload_that_does_not_finish_leaves_nothing(env):
    with pytest.raises(RuntimeError), raw_uploads.Incoming(env.q.root) as up:
        with up.file("a.T02") as f:
            f.write(b"raw")
        raise RuntimeError("the browser went away")
    assert list((env.q.root / "uploads").iterdir()) == []


def test_plain_name():
    names = ["BATU0010.25d.gz", "batu0010.25D.Z", "BATU0010.25o", "BATU0010.25o.gz"]
    assert [team_rinex.plain_name(n) for n in names] == [
        "BATU0010.25o", "batu0010.25O", "BATU0010.25o", "BATU0010.25o",
    ]  # fmt: skip


# --- profile fits -------------------------------------------------------------------------

SETTINGS = {
    "azimuth_deg": 90, "origin_lonlat": [122.0, 0.0], "halfwidth_km": 30, "reach_km": 150,
    "x0_km": 3, "literature_depth_km": [15, 10, 25], "n_samples": 100, "seed": 1,
}  # fmt: skip


def velocities(east_deg) -> str:
    """Stations along the equator, on a left-lateral fault that crosses it at 122 E."""
    rows = ["station,lon,lat,ve_mm_yr,vn_mm_yr,sig_ve,sig_vn"]
    for i, e in enumerate(east_deg):
        vn = 30 * math.atan(e * 111.3 / 15) / math.pi
        rows.append(f"S{i:03d},{122 + e},0,0,{vn},1,1")
    return "\n".join(rows) + "\n"


ACROSS = (-1.1, -0.8, -0.5, -0.3, -0.1, -0.04, 0.03, 0.1, 0.3, 0.5, 0.8, 1.1)


def model(env: Env, table: str | None = velocities(ACROSS), **kw) -> dict:
    tid = run_queue.new_id()
    if table is not None:
        path = aq.tables_dir(env.q.root) / f"{tid}.csv"
        path.parent.mkdir(exist_ok=True)
        path.write_text(table)
    req = aq.make_request(MODEL, "ABC", **{
        "table": tid, "campaign": "PHSUP", "reference": "PIMO", "segment": "masbate",
        "settings": SETTINGS, **kw,
    })  # fmt: skip
    env.q.submit(req)
    return req


def test_a_fit_runs_and_leaves_what_it_used_beside_its_result(env):
    req = model(env)
    env.drain()
    done = env.result(req)
    assert (done["outcome"], done["detail"]) == ("fitted", "fitted 12 stations")
    job = env.q.root / "jobs" / req["id"]
    assert {p.name for p in job.iterdir()} == {
        "velocities.csv", "settings.json", "result.json", "picks.csv", "model.log",
    }  # fmt: skip
    assert read_json(job / "result.json")["fits"]["locked"]["depth"] == 15
    assert read_json(job / "settings.json") == SETTINGS


def test_stations_that_resolve_nothing_are_an_answer_not_a_failure(env):
    req = model(env, velocities([0.1, 0.2, 0.3, 0.4, 0.5, 0.6]))
    env.drain()
    done = env.result(req)
    assert done["outcome"] == "not-resolvable" and "one side of the fault" in done["detail"]


def test_a_fit_that_cannot_run_says_why(env):
    lost, bad = model(env, None), model(env, "station,lon\nA,1\n")
    env.drain()
    assert env.result(lost)["outcome"] == "refused"
    assert env.result(bad)["outcome"] == "failed"
    assert "no column lat" in env.result(bad)["detail"]


def test_a_fit_that_takes_too_long_is_stopped(env):
    req = model(env)
    slow = [sys.executable, "-c", "import time; time.sleep(60)"]
    t = time.monotonic()
    env.drain(env.worker(modeler=slow, model_timeout_s=0.3))
    assert time.monotonic() - t < 20
    assert env.result(req)["outcome"] == "failed" and "stopped after" in env.result(req)["detail"]


def test_a_fit_left_by_a_dead_worker_is_interrupted(env):
    req = model(env)
    env.q.claim(next(iter(env.q.pending())))
    env.drain()
    assert env.result(req)["outcome"] == "interrupted" and "this fit" in env.result(req)["detail"]


def test_the_days_of_a_fit_cannot_be_accepted(env):
    req = model(env)
    env.drain()
    accept = env.decide(ACCEPT, req["id"], "2021-02-24")
    env.drain()
    assert env.result(accept)["outcome"] == "refused"


@pytest.mark.parametrize(
    "bad",
    [
        {"table": "../../etc/passwd"}, {"campaign": "../X"}, {"segment": "a/b"},
        {"reference": "pimo"}, {"settings": None}, {"settings": SETTINGS | {"out": "/tmp"}},
        {"settings": SETTINGS | {"n_samples": 10**9}}, {"out": "/tmp"},
    ],
)  # fmt: skip
def test_model_request_refuses(bad):
    good = {
        "table": run_queue.new_id(), "campaign": "PHSUP", "reference": "PIMO",
        "segment": "masbate", "settings": SETTINGS,
    }  # fmt: skip
    aq.make_request(MODEL, "ABC", **good)
    with pytest.raises(InvalidRequest):
        aq.make_request(MODEL, "ABC", **(good | bad))
