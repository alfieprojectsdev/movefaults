"""Tests for the analysis worker: conversion jobs, accept and reject, crash recovery.

rinex-convert is replaced by a small script that writes the same files and
exit codes, so no teqc, raw data or gps3 is needed. Its own behaviour is tested
in packages/pogf-geodetic-suite/tests/test_raw_to_rinex.py.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest
from bernese_workflow import analysis_queue as aq
from bernese_workflow import analysis_worker as aw
from bernese_workflow import run_queue, team_rinex
from bernese_workflow.analysis_queue import ACCEPT, CONVERT, REJECT, InvalidRequest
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
if plan.get("die"):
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


def test_upload_must_exist_and_hold_only_raw_files(env):
    gone = env.convert(upload_id=run_queue.new_id())
    odd = env.convert(upload_id=env.upload("APAR055a.m00", "notes.txt"))
    linked = env.upload()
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


def test_unreadable_team_copy_does_not_fail_the_job(env):
    (env.archive / "APAR0550.21o.gz").write_bytes(b"not gzip")
    req = env.convert()
    env.drain()
    assert env.result(req)["outcome"] == "converted"
    team = json.loads((env.q.root / "jobs" / req["id"] / "team.json").read_text())
    assert "could not be read" in team["2021-02-24"][0]["note"]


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
        aw.append_jsonl(env.rinex2 / "accepted.jsonl", {"file": "2021/APAR0550.21o.gz"})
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


# --- retention ---------------------------------------------------------------------------------------------


def test_prune_keeps_a_job_still_waiting_for_a_decision(env):
    waiting, decided = env.convert(), env.convert()
    env.drain()
    env.decide(REJECT, decided["id"], "2021-02-24", reason="no")
    env.drain()
    w = env.worker()
    assert w.prune() == []
    env.now += dt.timedelta(days=aw.KEEP_DAYS + 1)
    assert sorted(w.prune()) == sorted(
        [f"jobs/{decided['id']}", f"uploads/{decided['upload_id']}"]
    )  # fmt: skip
    assert (env.q.root / "uploads" / waiting["upload_id"]).is_dir()
    assert (env.q.root / "jobs" / waiting["id"]).is_dir()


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
    assert list((env.q.root / "uploads").iterdir()) == before  # refused before the copy
    assert aw.main([*state, "reject", job, "2021-02-24", "--by", "ABC"]) == 2  # no reason
    assert aw.main([*state, "run", "--once"]) == 2  # $D not set


def test_find_copies_looks_in_the_year_and_the_top_folder(tmp_path):
    day = dt.date(2025, 1, 2)
    (tmp_path / "2025").mkdir()
    a, b = tmp_path / "2025/AGUS0020.25d.Z", tmp_path / "AGUS0020.25o"
    a.touch()
    b.touch()
    (tmp_path / "AGUS0021.25o").touch()  # an hourly or second session, not the day
    assert team_rinex.find_copies(tmp_path, "AGUS", day) == [a, b]
