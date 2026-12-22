"""The analysis worker: runs queued non-Bernese jobs, beside the BPE worker.

WHY A SECOND WORKER
The BPE worker (run_worker.py) runs one request at a time and a year of PHSUP
holds it for a day or more. A raw-to-RINEX conversion takes seconds to minutes
and runs no Bernese, so it must not wait behind one. This is a separate process
with its own state directory, lock and service: it never takes the BPE lock, and
a job that fails here cannot take a year run down. The design is
docs/project_documentation/analysis_jobs_design.md.

STATE DIRECTORY (default ~/.local/state/bernese-workflow/analysis)
  tmp/ queue/ active/ done/   run_queue.Queue's layout
  uploads/<upload id>/        raw files the console received
  jobs/<convert request id>/  that job's output:
      out/<year>/             the converted days, never read by a Bernese run
      out/conversions.jsonl   rinex-convert's record of every day
      convert.log             what rinex-convert printed
      decisions.jsonl         each day accepted or rejected, by whom and when
  worker.lock  status.json

ACCEPTING A DAY
Nothing converted becomes run input until a person accepts it. An accepted day
is copied to $D/RINEX2/<year>/, which stage_year_obs.py --rinex2 can read, and
recorded in $D/RINEX2/accepted.jsonl. The copy is made under a temporary name and
linked into place, so it is whole or absent, and a day already there in any form
is never replaced. The file is checked against the sha256 rinex-convert recorded.

THE FILE SERVER
gps3 never writes to it. `returns` lists accepted days the team's copy does not
hold yet, so a person can upload them; a day leaves the list by appearing there.

CRASH AND RESTART
A SIGTERM ends the running conversion, which has changed nothing outside its own
folder, and the job is recorded interrupted. On start, a convert left in active/
is recorded interrupted the same way. An accept or reject left there is run
again: a day already copied is recognised by its content and only recorded.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import getpass
import hashlib
import json
import logging
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import IO

from . import analysis_queue as aq
from . import team_rinex
from .analysis_queue import ACCEPT, CONVERT, ID, REJECT, InvalidRequest, analysis_queue
from .run_queue import Queue, now_utc, read_json, write_json_atomic

logger = logging.getLogger(__name__)

POLL_DEFAULT_S = 2.0
HEARTBEAT_S = 60.0
CONVERT_TIMEOUT_S = 30 * 60.0
KEEP_DAYS = 90
PRUNE_EVERY_S = 24 * 3600.0
WRITTEN = ("ok", "corrected")


class WorkerRunning(RuntimeError):
    """Another worker holds this state directory."""


class JobError(Exception):
    """A request that cannot be carried out. The message is its recorded detail."""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_jsonl(path: Path) -> list[dict]:
    """The file's records. A last line cut short by a crash is left out."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    out = []
    for line in text.splitlines():
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        # A crash can leave the last line without its newline; the new record
        # must not be joined to it, or both would be lost.
        if f.tell() and not _ends_with_newline(f):
            f.write(b"\n")
        f.write((json.dumps(record, sort_keys=True) + "\n").encode())
        f.flush()
        os.fsync(f.fileno())


def _ends_with_newline(f: IO[bytes]) -> bool:
    f.seek(-1, os.SEEK_END)
    return f.read(1) == b"\n"


# --- a convert job's days ----------------------------------------------------------------


def job_days(job: Path) -> dict[str, dict]:
    """Each dated day of a convert job: rinex-convert's record plus any decision.

    rinex-convert writes one line per day, and one with no date for a raw file
    it could read nothing from; those lines are left out here.
    """
    days = {r["date"]: dict(r) for r in read_jsonl(job / "out/conversions.jsonl") if r.get("date")}
    for d in read_jsonl(job / "decisions.jsonl"):
        if d.get("date") in days:
            days[d["date"]]["decision"] = d
    return days


def undecided(job: Path) -> list[str]:
    """Written days nobody has accepted or rejected."""
    return sorted(
        d for d, r in job_days(job).items() if r.get("status") in WRITTEN and "decision" not in r
    )


def accepted_log(rinex2: Path) -> Path:
    return rinex2 / "accepted.jsonl"


def pending_returns(rinex2: Path, archive: Path, crx2rnx: str) -> list[dict]:
    """Accepted days the team's copy of the file server does not hold yet.

    ``state`` is "missing", or "differs" when the team has the day with other
    observations (the comparison says how many epochs each has).
    """
    out = []
    for r in read_jsonl(accepted_log(rinex2)):
        day = dt.date.fromisoformat(r["date"])
        path = rinex2 / r["file"]
        try:
            found = team_rinex.compare(path, archive, r["station"], day, crx2rnx)
        except team_rinex.Unreadable as exc:
            out.append({**r, "state": "unreadable", "note": str(exc), "team": []})
            continue
        if any(c.same for c in found):
            continue
        out.append(
            {**r, "state": "differs" if found else "missing", "team": [c.as_dict() for c in found]}
        )
    return out


# --- the worker ------------------------------------------------------------------------------


class Worker:
    """Use as a context manager: entering takes worker.lock for the state directory."""

    def __init__(
        self,
        queue: Queue,
        datapool: Path,
        *,
        archive: Path = team_rinex.ARCHIVE_DEFAULT,
        converter: list[str] | None = None,
        crx2rnx: str | None = None,
        convert_timeout_s: float = CONVERT_TIMEOUT_S,
        poll_s: float = POLL_DEFAULT_S,
        clock: Callable[[], dt.datetime] = now_utc,
    ) -> None:
        self.queue = queue.ensure()
        self.root = queue.root
        self.uploads = self.root / "uploads"
        self.jobs = self.root / "jobs"
        for d in (self.uploads, self.jobs):
            d.mkdir(exist_ok=True)
        self.datapool = datapool
        self.rinex2 = datapool / "RINEX2"
        self.archive = archive
        self.converter = converter or [str(Path(sys.executable).parent / "rinex-convert")]
        self.crx2rnx = crx2rnx or default_crx2rnx()
        self.convert_timeout_s = convert_timeout_s
        self.poll_s = poll_s
        self.clock = clock
        self._fh: IO[str] | None = None
        self._child: subprocess.Popen[bytes] | None = None
        self._exit_reason: str | None = None
        self._last_status: tuple[dict, dt.datetime] | None = None
        self._last_prune: dt.datetime | None = None
        self.recovered = False

    def __enter__(self) -> Worker:
        fh = open(self.root / "worker.lock", "a+")  # noqa: SIM115 -- held while running
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            raise WorkerRunning(f"another analysis worker is running on {self.root}") from None
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"pid": os.getpid(), "host": socket.gethostname()}) + "\n")
        fh.flush()
        self._fh = fh
        return self

    def __exit__(self, *exc: object) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def request_exit(self, why: str) -> None:
        """Leave the loop, ending a running conversion first."""
        self._exit_reason = self._exit_reason or why
        self._kill_child()

    def _kill_child(self) -> None:
        child = self._child
        if child is not None and child.poll() is None:
            # The whole group: rinex-convert starts teqc and runpkr00.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def _status(self, state: str, **fields: object) -> None:
        body = {"state": state, "pid": os.getpid(), "host": socket.gethostname(), **fields}
        now = self.clock()
        if self._last_status is not None:
            last, at = self._last_status
            if last == body and 0 <= (now - at).total_seconds() < HEARTBEAT_S:
                return
        write_json_atomic(
            self.root / "status.json",
            {**body, "updated": now.isoformat()},
            tmp_dir=self.queue.tmp,
        )
        self._last_status = (body, now)

    # --- the loop --------------------------------------------------------------------------

    def recover(self) -> None:
        """Finish what a dead worker left in active/ (see CRASH AND RESTART)."""
        for path in self.queue.active_files():
            try:
                raw = read_json(path)
                fields = {k: v for k, v in raw.items() if k not in aq.WORKER_FIELDS}
                req = aq.validate(fields)
            except (InvalidRequest, ValueError, AttributeError) as exc:
                self.queue.reject(path, f"left in active/ and not a valid request: {exc}")
                continue
            if req["kind"] == CONVERT:
                self.queue.finish(
                    path, req, "interrupted",
                    "the worker stopped during this conversion; nothing outside its own "
                    "folder was changed. Submit it again",
                )  # fmt: skip
            else:
                self._run(path, req)
        self.recovered = True

    def step(self) -> str:
        """One pass. Returns exiting | idle | ran."""
        self.queue.clean_tmp()
        if self._exit_reason:
            self._status("exiting", reason=self._exit_reason, active=None)
            return "exiting"
        if not self.recovered:
            self.recover()
        for path in list(self.queue.pending()):
            try:
                req = aq.validate(read_json(path))
                if path.stem != req["id"]:
                    raise InvalidRequest(f"file name does not match its id {req['id']}")
            except FileNotFoundError:
                continue
            except (InvalidRequest, ValueError) as exc:
                logger.warning("rejected %s: %s", path.name, exc)
                self.queue.reject(path, str(exc))
                continue
            self._run(self.queue.claim(path), req)
            return "ran"
        self._status("idle", active=None)
        now = self.clock()
        if self._last_prune is None or (now - self._last_prune).total_seconds() > PRUNE_EVERY_S:
            self._last_prune = now
            self.prune()
        return "idle"

    def run_forever(self) -> None:
        while True:
            what = self.step()
            if what == "exiting":
                return
            if what == "idle":
                time.sleep(self.poll_s)

    def _run(self, active: Path, req: dict) -> None:
        req = {
            **req,
            "started": self.clock().isoformat(),
            "worker": {"pid": os.getpid(), "host": socket.gethostname()},
        }
        self.queue.update_active(active, req)
        self._status("running", active=req["id"], request=describe(req))
        logger.info("running %s: %s", req["id"], describe(req))
        fields: dict = {}
        try:
            outcome, detail, fields = {
                CONVERT: self._convert,
                ACCEPT: self._accept,
                REJECT: self._reject,
            }[req["kind"]](req)
        except JobError as exc:
            outcome, detail = "refused", str(exc)
        except Exception as exc:  # noqa: BLE001 -- recorded as the request's outcome
            logger.exception("request %s raised", req["id"])
            outcome, detail = "failed", f"{type(exc).__name__}: {exc}"
        self.queue.finish(active, req, outcome, detail, **fields)
        logger.info("%s: %s %s", req["id"], outcome, detail)

    # --- convert ---------------------------------------------------------------------------

    def _raw_files(self, upload_id: str) -> list[Path]:
        from pogf_geodetic_suite.conversion.raw_to_rinex import raw_kind

        folder = self.uploads / upload_id
        if folder.is_symlink() or not folder.is_dir():
            raise JobError(f"upload {upload_id} is not there")
        files = sorted(folder.iterdir())
        bad = [p.name for p in files if p.is_symlink() or not p.is_file() or raw_kind(p) is None]
        if bad:
            raise JobError(f"not raw files rinex-convert reads: {', '.join(bad)}")
        if not files:
            raise JobError(f"upload {upload_id} is empty")
        return files

    def _convert(self, req: dict) -> tuple[str, str, dict]:
        files = self._raw_files(req["upload_id"])
        raw_names = [p.name for p in files]
        job = self.jobs / req["id"]
        cmd = [
            *self.converter,
            req["station"],
            *(str(p) for p in files),
            "--out", str(job / "out"),
            "--work", str(job / "work"),
            "--operator", req["operator"],
        ]  # fmt: skip
        if req.get("year") is not None:
            cmd += ["--year", str(req["year"])]
        if req.get("sta") is not None:
            sta = self.datapool / "REF54" / f"{req['sta']}.STA"
            if not sta.is_file():
                raise JobError(f"{sta.name} is not in $D/REF54")
            cmd += ["--sta", str(sta)]
            if req.get("antenna_from_sta"):
                cmd.append("--antenna-from-sta")
        job.mkdir()
        timed_out = False
        with (job / "convert.log").open("wb") as log:
            self._child = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                cwd=job, start_new_session=True,
            )  # fmt: skip
            if self._exit_reason:  # a signal that arrived before the child existed
                self._kill_child()
            try:
                rc = self._child.wait(timeout=self.convert_timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._kill_child()
                rc = self._child.wait()
            finally:
                self._child = None
        shutil.rmtree(job / "work", ignore_errors=True)
        days = {d: r["status"] for d, r in sorted(job_days(job).items())}
        fields = {"days": days, "raw_files": raw_names}
        if self._exit_reason and rc < 0:
            return (
                "interrupted",
                f"{self._exit_reason} during the conversion; submit it again",
                fields,
            )
        if timed_out:
            minutes = self.convert_timeout_s / 60
            return "failed", f"stopped after {minutes:g} minutes; see convert.log", fields
        records = read_jsonl(job / "out/conversions.jsonl")
        # rinex-convert exits 0 (all written), 1 (some held) or 2, which is both
        # "nothing written" and "could not run". Only a record tells them apart.
        if rc not in (0, 1, 2) or not records:
            tail = (job / "convert.log").read_text(errors="replace").strip().splitlines()[-1:]
            return "failed", (tail[0] if tail else f"rinex-convert exited {rc}"), fields
        self._compare_with_team(job, req["station"])
        written = sum(r["status"] in WRITTEN for r in records)
        held = sum(r["status"] == "held" for r in records)
        return (
            "converted" if written else "nothing-written",
            f"{written} day(s) to accept, {held} held",
            fields,
        )

    def _compare_with_team(self, job: Path, station: str) -> None:
        """jobs/<id>/team.json: each written day against the team's copy. Advice only."""
        out: dict[str, object] = {}
        for date, r in job_days(job).items():
            if r["status"] not in WRITTEN:
                continue
            try:
                found = team_rinex.compare(
                    Path(r["output"]), self.archive, station, dt.date.fromisoformat(date),
                    self.crx2rnx,
                )  # fmt: skip
                out[date] = [c.as_dict() for c in found]
            except (OSError, team_rinex.Unreadable) as exc:
                out[date] = {"error": str(exc)}
        write_json_atomic(job / "team.json", out)

    # --- accept and reject -------------------------------------------------------------------

    def _job_for(self, req: dict) -> tuple[Path, dict[str, dict]]:
        found = self.queue.find(req["job"])
        if found is None or found[0] != "done":
            raise JobError(f"no finished conversion {req['job']}")
        of = read_json(found[1])
        if of.get("kind") != CONVERT or of.get("outcome") != "converted":
            raise JobError(f"{req['job']} is not a conversion that wrote any day")
        job = self.jobs / req["job"]
        return job, job_days(job)

    def _decide(self, req: dict, one: Callable[[Path, dict, dict], str]) -> tuple[str, str, dict]:
        """Apply ``one`` to each asked day. A day it refuses doesn't stop the others."""
        job, days = self._job_for(req)
        result: dict[str, str] = {}
        for date in req["dates"]:
            day = days.get(date)
            try:
                if day is None or day.get("status") not in WRITTEN:
                    raise JobError("not a day this conversion wrote")
                result[date] = one(job, day, req)
            except (JobError, OSError) as exc:
                result[date] = f"refused: {exc}"
        refused = {d: v for d, v in result.items() if v.startswith("refused")}
        done = len(result) - len(refused)
        verb = "accepted" if req["kind"] == ACCEPT else "rejected"
        detail = "; ".join([f"{done} day(s) {verb}", *(f"{d} {v}" for d, v in refused.items())])
        outcome = verb if not refused else "partly-" + verb if done else "refused"
        return outcome, detail, {"days": result}

    def _decision(self, day: dict, req: dict, decision: str) -> dict:
        return {
            "date": day["date"],
            "decision": decision,
            "by": req["submitted_by"],
            "at": self.clock().isoformat(),
            "request": req["id"],
            "reason": req.get("reason", ""),
        }

    def _reject(self, req: dict) -> tuple[str, str, dict]:
        def one(job: Path, day: dict, req: dict) -> str:
            made = day.get("decision")
            if made is None:
                append_jsonl(job / "decisions.jsonl", self._decision(day, req, "rejected"))
            elif made["decision"] != "rejected":
                raise JobError(f"already accepted by {made['by']}")
            return "rejected"

        return self._decide(req, one)

    def _accept(self, req: dict) -> tuple[str, str, dict]:
        return self._decide(req, self._accept_day)

    def _accept_day(self, job: Path, day: dict, req: dict) -> str:
        made = day.get("decision")
        if made is not None and made["decision"] == "rejected":
            raise JobError(f"rejected by {made['by']}; convert it again to use it")
        if day.get("rinex_version", 2) != 2:
            raise JobError("only RINEX 2 days are accepted")
        date = dt.date.fromisoformat(day["date"])
        src = Path(day["output"])
        if src.resolve().parent != (job / "out" / str(date.year)).resolve():
            raise JobError("the recorded output is not in this job's folder")
        if not src.is_file() or sha256(src) != day["output_sha256"]:
            raise JobError("the converted file is missing or changed since it was written")
        dest = self.rinex2 / str(date.year) / src.name
        # Any form of the day counts (plain or compressed, either case), as in
        # rinex-convert: a second file for one day would leave staging to choose.
        others = [
            p
            for p in team_rinex.find_copies(self.rinex2, day["station"], date)
            if p.name != dest.name
        ]
        if others:
            raise JobError(f"{others[0].name} is already in $D/RINEX2/{date.year}")
        self._place(src, dest, day["output_sha256"])
        rel = str(dest.relative_to(self.rinex2))
        log = accepted_log(self.rinex2)
        if not any(r.get("file") == rel for r in read_jsonl(log)):
            decision = self._decision(day, req, "accepted")
            append_jsonl(
                log,
                {
                    "station": day["station"],
                    "date": day["date"],
                    "file": rel,
                    "sha256": day["output_sha256"],
                    "epochs": day["epochs"],
                    "status": day["status"],
                    "raw_sha256": day["raw_sha256"],
                    "converted_by": day["operator"],
                    "job": req["job"],
                    "accepted_by": decision["by"],
                    "accepted_at": decision["at"],
                    "request": req["id"],
                },
            )
        if made is None:
            append_jsonl(job / "decisions.jsonl", self._decision(day, req, "accepted"))
        return "accepted"

    def _place(self, src: Path, dest: Path, digest: str) -> None:
        """Copy ``src`` to ``dest`` whole or not at all, never over another file."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.parent / f".{dest.name}.{os.getpid()}.tmp"
        try:
            with src.open("rb") as a, tmp.open("wb") as b:
                shutil.copyfileobj(a, b)
                b.flush()
                os.fsync(b.fileno())
            if sha256(tmp) != digest:
                raise JobError("the copy does not match the converted file")
            try:
                os.link(tmp, dest)  # unlike rename, fails if dest exists
            except FileExistsError:
                if sha256(dest) != digest:
                    raise JobError(
                        f"{dest.name} is already in $D/RINEX2/{dest.parent.name} with other content"
                    ) from None
        finally:
            tmp.unlink(missing_ok=True)

    # --- retention -------------------------------------------------------------------------------

    def prune(self) -> list[str]:
        """Delete jobs and uploads older than KEEP_DAYS. A job with a day still
        waiting for a decision is kept, with its upload."""
        cutoff = self.clock() - dt.timedelta(days=KEEP_DAYS)
        keep_uploads, removed = set(), []
        requests: dict[str, dict] = {}
        for folder in (self.queue.queue, self.queue.active, self.queue.done):
            for p in folder.glob("*.json"):
                try:
                    r = read_json(p)
                except (OSError, ValueError):
                    continue
                if isinstance(r, dict) and r.get("kind") == CONVERT:
                    requests[p.stem] = r
        for job in sorted(self.jobs.iterdir()):
            r = requests.get(job.name, {})
            if not ID.fullmatch(job.name):
                continue
            if self._older(job.name, cutoff) and not undecided(job):
                shutil.rmtree(job)
                removed.append(f"jobs/{job.name}")
            elif "upload_id" in r:
                keep_uploads.add(r["upload_id"])
        # An upload whose job has not run yet.
        keep_uploads |= {
            r["upload_id"] for r in requests.values() if "outcome" not in r and "upload_id" in r
        }
        for up in sorted(self.uploads.iterdir()):
            if (
                ID.fullmatch(up.name)
                and up.name not in keep_uploads
                and self._older(up.name, cutoff)
            ):
                shutil.rmtree(up)
                removed.append(f"uploads/{up.name}")
        if removed:
            logger.info("pruned after %d days: %s", KEEP_DAYS, ", ".join(removed))
        return removed

    @staticmethod
    def _older(req_id: str, cutoff: dt.datetime) -> bool:
        at = dt.datetime.strptime(req_id.split("-")[0], "%Y%m%dT%H%M%S.%fZ")
        return at.replace(tzinfo=dt.UTC) < cutoff


def default_crx2rnx() -> str:
    """CRX2RNX as rinex-convert finds its tools: PATH, ~/bin, the Bernese EXE folder."""
    from pogf_geodetic_suite.conversion.raw_to_rinex import find_tool

    return find_tool("CRX2RNX", required=False) or "CRX2RNX"


def describe(req: dict) -> str:
    who = req.get("submitted_by")
    if req.get("kind") == CONVERT:
        return f"convert {req['station']} upload {req['upload_id']} by {who}"
    return f"{req.get('kind')} {len(req.get('dates', []))} day(s) of {req.get('job')} by {who}"


# --- command line --------------------------------------------------------------------------------


def _login() -> str | None:
    try:
        return getpass.getuser()
    except (OSError, KeyError):
        return None


def import_files(queue: Queue, files: list[Path]) -> str:
    """Copy raw files into a new uploads/ folder and return its id (the command line's upload)."""
    from .run_queue import new_id

    names = [p.name for p in files]
    if len(set(names)) != len(names):
        raise InvalidRequest("two files share a name; convert them in separate jobs")
    uploads = queue.ensure().root / "uploads"
    uploads.mkdir(exist_ok=True)
    upload_id = new_id()
    tmp = uploads / f".{upload_id}.tmp"
    tmp.mkdir()
    try:
        for p in files:
            shutil.copyfile(p, tmp / p.name)
        os.rename(tmp, uploads / upload_id)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return upload_id


def _list(q: Queue, n: int) -> None:
    status = q.root / "status.json"
    if status.exists():
        print(f"worker:  {status.read_text().strip()}")
    done = sorted(q.done.glob("*.json"))[-n:] if q.done.is_dir() and n > 0 else []
    for where, paths in (
        ("active", q.active_files()),
        ("queued", list(q.pending())),
        ("done", done),
    ):
        for p in paths:
            try:
                r = read_json(p)
                what = describe(r) if r.get("kind") else ""
            except (OSError, ValueError, KeyError, AttributeError):
                print(f"  {where:7} {p.stem}  (unreadable)")
                continue
            tail = f"  -> {r['outcome']}: {r.get('detail', '')}" if "outcome" in r else ""
            print(f"  {where:7} {p.stem}  {what}{tail}")
            job = q.root / "jobs" / p.stem
            if r.get("kind") == CONVERT and (waiting := undecided(job)):
                print(f"          waiting for a decision: {', '.join(waiting)}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Run queued non-Bernese jobs (raw-to-RINEX conversion), or queue one."
    )
    ap.add_argument(
        "--state-dir", type=Path, default=None,
        help="the queue; default $BERNESE_ANALYSIS_STATE or "
        "~/.local/state/bernese-workflow/analysis",
    )  # fmt: skip
    sub = ap.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="run the worker loop (source LOADGPS.setvar first)")
    run.add_argument("--poll", type=float, default=POLL_DEFAULT_S)
    run.add_argument("--once", action="store_true", help="one pass, then exit")

    conv = sub.add_parser("convert", help="queue raw files of one continuous station")
    conv.add_argument("station")
    conv.add_argument("raw", nargs="+", type=Path)
    conv.add_argument("--operator", required=True, help="your initials, for the RINEX header")
    conv.add_argument("--year", type=int, help="the year the data is from (see rinex-convert)")
    conv.add_argument("--sta", help="STA file in $D/REF54 to check equipment against, e.g. PHSUP")
    conv.add_argument("--antenna-from-sta", action="store_true")
    for name, text in (("accept", "queue days into $D/RINEX2"), ("reject", "turn days down")):
        sp = sub.add_parser(name, help=text)
        sp.add_argument("job", help="the convert request's id")
        sp.add_argument("dates", nargs="+", help="YYYY-MM-DD")
    for name in ("convert", "accept", "reject"):
        sp = sub.choices[name]
        sp.add_argument("--by", default=_login(), help="who is asking (default: you)")
        sp.add_argument("--reason", default="", help="kept with the record; required to reject")

    ls = sub.add_parser("list", help="the queue, recent jobs and days waiting for a decision")
    ls.add_argument("-n", type=int, default=10)
    ret = sub.add_parser("returns", help="accepted days not yet in the team's copy of the server")
    ret.add_argument("--archive", type=Path, default=team_rinex.ARCHIVE_DEFAULT)
    args = ap.parse_args(argv)
    q = analysis_queue(args.state_dir)

    if args.cmd == "list":
        _list(q, args.n)
        return 0
    if args.cmd in ("convert", "accept", "reject"):
        try:
            if args.cmd == "convert":
                req = {
                    "station": args.station.upper(), "operator": args.operator,
                    "year": args.year, "sta": args.sta,
                    "antenna_from_sta": True if args.antenna_from_sta else None,
                }  # fmt: skip
                # Checked before the copy, so a refused request leaves no upload.
                aq.make_request(CONVERT, args.by, upload_id=aq.run_queue.new_id(), **req)
                req["upload_id"] = import_files(q, args.raw)
                made = aq.make_request(CONVERT, args.by, reason=args.reason, **req)
            else:
                kind = ACCEPT if args.cmd == "accept" else REJECT
                made = aq.make_request(
                    kind, args.by, job=args.job, dates=args.dates, reason=args.reason
                )
            print(q.submit(made))
        except (InvalidRequest, OSError) as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        return 0

    if not os.environ.get("D"):
        print("refused: $D not set: source LOADGPS.setvar first", file=sys.stderr)
        return 2
    datapool = Path(os.environ["D"])
    if args.cmd == "returns":
        rows = pending_returns(datapool / "RINEX2", args.archive, default_crx2rnx())
        for r in rows:
            team = "; ".join(
                f"theirs {c['epochs_theirs']} epochs, ours {c['epochs_ours']}" for c in r["team"]
            )
            print(f"{r['file']}  {r['state']}  accepted by {r['accepted_by']}  {team}".rstrip())
        print(f"{len(rows)} accepted day(s) not yet in {args.archive}")
        return 0

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    worker = Worker(q, datapool, poll_s=args.poll)

    def on_signal(signum: int, _frame: FrameType | None) -> None:
        worker.request_exit(signal.Signals(signum).name)

    old = {s: signal.signal(s, on_signal) for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)}
    try:
        with worker:
            if args.once:
                print(worker.step())
            else:
                worker.run_forever()
    except WorkerRunning as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 3
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    return 0


if __name__ == "__main__":
    sys.exit(main())
