"""The Convert page: raw receiver files to daily RINEX, through the analysis worker.

The console converts nothing itself. It stores the raw files a person sends, queues
requests for `bernese-analysis-worker` (bernese_workflow.analysis_queue) and shows
what came out. The design is docs/project_documentation/analysis_jobs_design.md.

THE GATE
Sending files, Accept, Reject and Convert again pass the same checks as the run
buttons (actions.py), in the same order: actions switched on (501), someone signed
in (403), one of the operators (403), and the analysis worker running (503). Reading
needs a sign-in, because the lists name people.

SENDING RAW FILES
One POST carries everything: a line of JSON (the form, and each file's name and size)
and then the files' bytes, one after another. So the form is checked before any byte
is stored, and an upload is whole or absent (bernese_workflow.raw_uploads). The body is
application/octet-stream, which a page on another site can't send without a preflight
this server never grants, as with JSON.

RAW FILES ARE NEVER DELETED, converted or not. Nothing here removes one. To convert the
same files with other settings (a year, a STA file), Convert again uses the upload
already on gps3.

NO PATHS
The browser names a request id, a date or an accepted file from the server's own list.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
import threading
import zipfile
from collections.abc import AsyncIterator, Iterable, Iterator
from pathlib import Path
from typing import Any

from bernese_workflow import analysis_queue as aq
from bernese_workflow import analysis_worker as aw
from bernese_workflow import raw_uploads, run_queue, team_rinex
from bernese_workflow.analysis_queue import ACCEPT, CONVERT, REJECT, InvalidRequest
from fastapi import HTTPException
from fastapi.concurrency import run_in_threadpool

from .settings import Settings
from .status import flock_held

MAX_UPLOAD_BYTES = 200_000_000  # about 130 station-days of 15 s raw data
MAX_FILES = 400
MAX_FORM_BYTES = 128 * 1024  # the JSON line: 400 names and sizes fit
KEEP_FREE_BYTES = 5_000_000_000  # an upload never takes the last of a disk
RECENT = 30  # finished jobs listed; one still waiting for a decision is always listed

_FORM = {"station", "operator", "year", "sta", "antenna_from_sta", "reason"}


def queue(s: Settings) -> run_queue.Queue:
    return aq.analysis_queue(s.analysis_state)


def rinex2(s: Settings) -> Path:
    return s.datapool / "RINEX2"


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "?")) else ".")


# --- the gate ----------------------------------------------------------------------------


def gate_failures(
    s: Settings, user: str, doing: str = "converting", job: str = "conversion"
) -> list[tuple[int, str]]:
    """THE GATE, as (status, message) pairs in order; empty when ``user`` may act.
    The Model page passes the same one, with its own words."""
    if not s.actions_enabled:
        return [(501, f"{doing} from this console is switched off (BSW_CONSOLE_ACTIONS)")]
    out: list[tuple[int, str]] = []
    if not user:
        out.append((403, f"nobody is signed in: every {job} is recorded with who asked"))
    elif user not in s.operators:
        out.append((403, f"{user} is not one of the console's operators"))
    if not flock_held(queue(s).root / "worker.lock"):
        out.append(
            (503, "the analysis worker is not running on gps3, so nothing can be queued "
                  "(sudo systemctl start bernese-analysis-worker)")
        )  # fmt: skip
    return out


def gate(s: Settings, user: str, *words: str) -> None:
    for code, msg in gate_failures(s, user, *words):
        raise HTTPException(code, _sentence(msg))


def _submit(s: Settings, kind: str, user: str, **fields: Any) -> dict:
    try:
        req = aq.make_request(kind, user, **fields)
        queue(s).submit(req)
    except InvalidRequest as exc:
        raise HTTPException(422, _sentence(str(exc))) from None
    except OSError as exc:  # the queue is on the system disk, not where raw files are kept
        raise HTTPException(500, f"The request could not be queued: {exc}") from None
    return {"queued": req["id"], "kind": kind, "by": user}


# --- reading ------------------------------------------------------------------------------


def _read(path: Path) -> dict | None:
    try:
        r = run_queue.read_json(path)
    except (OSError, ValueError):  # moved on since it was listed, or damaged
        return None
    return r if isinstance(r, dict) else None


def _found(s: Settings, job: str, kind: str = CONVERT) -> tuple[str, dict]:
    """(queue | active | done, the request) or 404."""
    if aq.ID.fullmatch(job):
        for _ in range(2):  # it may move on between find and read
            at = queue(s).find(job)
            req = _read(at[1]) if at else None
            if at and req and req.get("kind") == kind:
                return at[0], req
    raise HTTPException(404, f"No such {'conversion' if kind == CONVERT else 'model run'}.")


def _job_dir(s: Settings, job: str) -> Path:
    return queue(s).root.resolve() / "jobs" / job


def sta_files(s: Settings) -> list[str]:
    """STA files in $D/REF54 a conversion can be checked against."""
    try:
        names = [p.stem for p in (s.datapool / "REF54").glob("*.STA")]
    except OSError:
        return []
    return sorted(n for n in names if aq._STA.fullmatch(n))


def _summary(s: Settings, where: str, req: dict) -> dict:
    job = _job_dir(s, req["id"])
    days = aw.job_days(job) if where == "done" else {}
    made = [d.get("decision", {}).get("decision") for d in days.values()]
    return {
        "id": req["id"],
        "state": {"queue": "queued", "active": "running"}.get(where, where),
        "station": req.get("station"),
        "by": req.get("submitted_by"),
        "submitted": _ts(req.get("submitted")),
        "finished": _ts(req.get("finished")),
        "outcome": req.get("outcome"),
        "detail": req.get("detail", ""),
        "days": len(days),
        "held": sum(d.get("status") == "held" for d in days.values()),
        "accepted": made.count("accepted"),
        "rejected": made.count("rejected"),
        "waiting": len(aw.waiting(job, req)) if where == "done" else 0,
    }


def _ts(iso: object) -> float | None:
    try:
        return dt.datetime.fromisoformat(str(iso)).timestamp()
    except ValueError:
        return None


def listing(s: Settings, user: str) -> dict:
    q = queue(s)
    # A job moves queue -> active -> done while this reads. Each folder is listed only
    # once the one before it has been read, so a job is seen at least once, and by id,
    # so one seen twice is shown where it was last. A job missed would drop off the
    # page, which stops asking when it shows nothing unfinished.
    jobs: dict[str, dict] = {}
    for where, folder in (("queue", q.pending), ("active", q.active_files)):
        for r in map(_read, folder()):
            if r and r.get("kind") == CONVERT:
                jobs[r["id"]] = _summary(s, where, r)
    recent = 0
    for p in sorted(q.done.glob("*.json"), reverse=True) if q.done.is_dir() else []:
        r = _read(p)
        if not r or r.get("kind") != CONVERT:
            continue
        # An old job is read further only if its days could still be decided on.
        if recent < RECENT or r.get("outcome") == aw.CONVERTED:
            one = _summary(s, "done", r)
            if recent < RECENT or one["waiting"]:
                jobs[one["id"]] = one
        recent += 1
    return {
        "jobs": [jobs[i] for i in sorted(jobs, reverse=True)],
        "user": user,
        "blocked_because": [m for _, m in gate_failures(s, user)],
        "sta_files": sta_files(s),
        "max_bytes": MAX_UPLOAD_BYTES,
        "max_files": MAX_FILES,
    }


def _team(entry: object, archive: Path) -> dict:
    """What team.json says of a day, for the page. ``state``: none, same, differs, unknown."""
    if isinstance(entry, dict):
        return {"state": "unknown", "note": str(entry.get("error", "")), "copies": []}
    if not isinstance(entry, list):
        return {"state": "unknown", "note": "not compared", "copies": []}
    copies = [
        {
            "path": _relative(c.get("path", ""), archive),
            "same": bool(c.get("same")),
            "epochs": c.get("epochs_theirs"),
            "ours": c.get("epochs_ours"),
            "note": c.get("note", ""),
        }
        for c in entry
        if isinstance(c, dict)
    ]
    state = "none" if not copies else "same" if any(c["same"] for c in copies) else "differs"
    return {"state": state, "note": "", "copies": copies}


def _relative(path: str, folder: Path) -> str:
    return str(Path(path).relative_to(folder)) if Path(path).is_relative_to(folder) else path


def detail(s: Settings, user: str, job: str) -> dict:
    where, req = _found(s, job)
    folder = _job_dir(s, job)
    # Before the days: a decision carried out in between then shows as both asked for and
    # made. Read after them, it would show as neither, and the page would stop asking.
    pending, answered = _decisions_on(s, job)
    team = _read(folder / "team.json") or {}
    waiting = set(aw.waiting(folder, req)) if where == "done" else set()
    # While the job is still converting its records are half written: show none.
    records = aw.job_days(folder) if where == "done" else {}
    days = [
        {
            "date": date,
            "doy": dt.date.fromisoformat(date).timetuple().tm_yday,
            "status": r.get("status"),
            "epochs": r.get("epochs"),
            "raw_files": r.get("raw_files", []),
            "reasons": r.get("reasons", []),
            "file": team_rinex.plain_name(Path(r["output"]).name) if r.get("output") else None,
            "team": _team(team.get(date), s.archive) if r.get("status") in aw.WRITTEN else None,
            "decision": {
                k: r["decision"].get(k) for k in ("decision", "by", "at", "reason")
            } if r.get("decision") else None,
            "waiting": date in waiting,
        }
        for date, r in sorted(records.items())
    ]  # fmt: skip
    # Raw files rinex-convert read nothing from: one record each, with no date.
    unread = [
        {"raw_files": r.get("raw_files", []), "reasons": r.get("reasons", [])}
        for r in (aw.read_jsonl(folder / "out/conversions.jsonl") if where == "done" else [])
        if not r.get("date")
    ]
    return {
        **_summary(s, where, req),
        "user": user,
        "settings": {k: req.get(k) for k in ("operator", "year", "sta", "antenna_from_sta")},
        "reason": req.get("reason", ""),
        "raw_files": req.get("raw_files", []),
        "day_list": days,
        "unread": unread,
        "log": _tail(folder / "convert.log") if where == "done" else [],
        "pending": pending,
        "answered": answered,
        "blocked_because": [m for _, m in gate_failures(s, user)],
        "sta_files": sta_files(s),
    }


def _tail(path: Path, lines: int = 200) -> list[str]:
    try:
        return path.read_text(errors="replace").splitlines()[-lines:]
    except OSError:
        return []


def _decisions_on(s: Settings, job: str) -> tuple[list[dict], list[dict]]:
    """(accept and reject requests still to be carried out, those answered with a refusal)."""
    q = queue(s)

    def ours(paths: Iterable[Path]) -> Iterator[dict]:
        for p in paths:
            r = _read(p)
            if r and r.get("kind") in (ACCEPT, REJECT) and r.get("job") == job:
                yield r

    # active/ is listed after queue/ has been read, as in listing().
    waiting = {r["id"]: r for folder in (q.pending, q.active_files) for r in ours(folder())}
    pending = [
        {"kind": r["kind"], "by": r["submitted_by"], "dates": r["dates"]}
        for r in waiting.values()
    ]
    # Ids sort by time, and a decision comes after its job.
    later = sorted(p for p in q.done.glob("*.json") if p.stem > job) if q.done.is_dir() else []
    answered = [
        {
            "kind": r["kind"], "by": r["submitted_by"], "at": _ts(r.get("finished")),
            "outcome": r.get("outcome"), "detail": r.get("detail", ""),
        }
        for r in ours(later)
        if r.get("outcome") not in ("accepted", "rejected")
    ]  # fmt: skip
    return pending, answered


# --- sending raw files --------------------------------------------------------------------


class _Body:
    """The request's body, read as asked for: a line, then so many bytes at a time."""

    def __init__(self, chunks: AsyncIterator[bytes]) -> None:
        self.chunks, self.buffer, self.ended = chunks, b"", False

    async def _more(self) -> bool:
        async for chunk in self.chunks:
            if chunk:
                self.buffer += chunk
                return True
        self.ended = True
        return False

    async def line(self, limit: int) -> bytes:
        while b"\n" not in self.buffer:
            if len(self.buffer) > limit or not await self._more():
                raise HTTPException(422, "The upload does not start with its form.")
        line, _, self.buffer = self.buffer.partition(b"\n")
        return line

    async def take(self, size: int) -> AsyncIterator[bytes]:
        while size:
            if not self.buffer and not await self._more():
                raise HTTPException(400, "The upload stopped before the last file was whole.")
            part, self.buffer = self.buffer[:size], self.buffer[size:]
            size -= len(part)
            yield part

    async def at_end(self) -> bool:
        return not self.buffer and not await self._more()

    async def drain(self, limit: int) -> None:
        """Read what is left and drop it, so that the browser, still sending, gets the
        answer and not a broken connection."""
        limit -= len(self.buffer)
        self.buffer = b""
        while limit > 0 and await self._more():
            limit -= len(self.buffer)
            self.buffer = b""


def _files(form: dict) -> list[tuple[str, int, float | None]]:
    given = form.pop("files", None)
    if not isinstance(given, list) or len(given) > MAX_FILES:
        raise HTTPException(422, f"Send 1 to {MAX_FILES} raw files.")
    out = []
    for f in given:
        name, size = (f.get("name"), f.get("size")) if isinstance(f, dict) else (None, None)
        if not isinstance(name, str) or type(size) is not int:
            raise HTTPException(422, "Each file needs a name and a size.")
        if size <= 0:
            raise HTTPException(422, f"{name[:128]} is empty.")
        ms = f.get("modified")  # the browser's File.lastModified
        ok = type(ms) in (int, float) and 0 < ms < 4e12
        out.append((name, size, ms / 1000 if ok else None))
    if sum(size for _, size, _ in out) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"One upload is at most {MAX_UPLOAD_BYTES // 10**6} MB.")
    try:
        raw_uploads.check_names([name for name, _, _ in out])
    except InvalidRequest as exc:
        raise HTTPException(422, _sentence(str(exc))) from None
    return out


def _settings(s: Settings, user: str, form: dict) -> dict:
    """The form's fields for a convert request, checked as the queue will check them."""
    unknown = sorted(form.keys() - _FORM)
    if unknown:
        raise HTTPException(422, f"Unknown field(s): {', '.join(unknown)}.")
    fields = {k: v for k, v in form.items() if v is not None and v != ""}
    if isinstance(fields.get("station"), str):
        fields["station"] = fields["station"].strip().upper()
    fields.setdefault("operator", user)
    try:
        aq.make_request(CONVERT, user, upload_id=run_queue.new_id(), **fields)
    except InvalidRequest as exc:
        raise HTTPException(422, _sentence(str(exc))) from None
    if "sta" in fields and fields["sta"] not in sta_files(s):
        raise HTTPException(422, f"{fields['sta']}.STA is not in $D/REF54.")
    return fields


async def receive(s: Settings, user: str, chunks: AsyncIterator[bytes]) -> dict:
    """Store an upload and queue its conversion. The caller has passed gate()."""
    body = _Body(chunks)
    try:
        try:
            form = json.loads(await body.line(MAX_FORM_BYTES))
        except ValueError:
            form = None
        if not isinstance(form, dict):
            raise HTTPException(422, "The upload does not start with its form.")
        files = _files(form)
        fields = _settings(s, user, form)
        root = queue(s).ensure().root
        total = sum(size for _, size, _ in files)
        try:
            free = shutil.disk_usage(raw_uploads.uploads_dir(root)).free
            if free - total < KEEP_FREE_BYTES:
                raise HTTPException(507, "The disk for raw files is almost full. Nothing was stored.")
            with raw_uploads.Incoming(root) as up:
                for name, size, modified in files:
                    with up.file(name, modified) as out:
                        async for part in body.take(size):
                            out.write(part)
                if not await body.at_end():
                    raise HTTPException(422, "The upload holds more than the files it names.")
                upload_id = await run_in_threadpool(up.finish)
        except raw_uploads.UploadsUnavailable as exc:
            raise HTTPException(503, _sentence(str(exc))) from None
        except OSError as exc:
            raise HTTPException(500, f"The files could not be stored: {exc}") from None
    except HTTPException:
        await body.drain(MAX_UPLOAD_BYTES)
        raise
    try:
        return {**_submit(s, CONVERT, user, upload_id=upload_id, **fields), "files": len(files)}
    except HTTPException as exc:
        # Sent again, the same files would be kept for good a second time.
        raise HTTPException(
            exc.status_code,
            f"{exc.detail} The raw files are stored on gps3 as upload {upload_id}, but no "
            "conversion is queued. Don't send them again: tell the maintainer.",
        ) from None


def again(s: Settings, user: str, job: str, form: dict) -> dict:
    """Convert a finished job's raw files again, with this form's settings."""
    where, req = _found(s, job)
    if where != "done":
        raise HTTPException(409, "This conversion has not finished yet.")
    fields = _settings(s, user, {"station": req.get("station"), **form})
    # From the job's own record: the browser never names an upload.
    return _submit(s, CONVERT, user, upload_id=req["upload_id"], **fields)


def decide(s: Settings, user: str, job: str, kind: str, body: dict) -> dict:
    """Queue an accept or a reject for days of a finished conversion."""
    if body.keys() - {"dates", "reason"}:
        raise HTTPException(422, "Send dates and a reason only.")
    where, req = _found(s, job)
    waiting = set(aw.waiting(_job_dir(s, job), req)) if where == "done" else set()
    dates = body.get("dates")
    if not isinstance(dates, list) or not dates:
        raise HTTPException(422, "Choose at least one day.")
    if late := [d for d in dates if not isinstance(d, str) or d not in waiting]:
        raise HTTPException(409, f"Not waiting for a decision: {', '.join(map(str, late[:5]))}.")
    return _submit(s, kind, user, job=job, dates=dates, reason=body.get("reason", ""))


# --- RINEX to take away ---------------------------------------------------------------------


def _plain(path: Path, sha256: object, crx2rnx: str) -> bytes:
    """The file's plain RINEX, once its content is what was recorded."""
    try:
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
            raise HTTPException(409, f"{path.name} has changed since it was converted.")
        return team_rinex.uncompressed(path, crx2rnx)
    except (OSError, EOFError, team_rinex.Unreadable) as exc:
        raise HTTPException(409, f"{path.name} could not be read: {exc}") from None


def day_file(s: Settings, job: str, date: str) -> tuple[str, bytes]:
    """(name, plain RINEX 2) of one written day, accepted or not, to look at or to keep."""
    where, _ = _found(s, job)
    folder = _job_dir(s, job)
    r = aw.job_days(folder).get(date) if where == "done" else None
    if not r or r.get("status") not in aw.WRITTEN or not r.get("output"):
        raise HTTPException(404, "This conversion wrote no such day.")
    path = Path(r["output"])
    if not path.resolve().is_relative_to(folder / "out"):
        raise HTTPException(409, "The recorded file is not in this conversion's folder.")
    return team_rinex.plain_name(path.name), _plain(path, r["output_sha256"], aw.default_crx2rnx())


class ServerList:
    """Accepted days that aren't on the file server yet, as gps3's copy of it shows.

    Comparing a day unpacks two files, and every accepted day is compared on every
    look, so answers are kept for as long as none of the files involved changes.
    """

    def __init__(self) -> None:
        self._known: dict[tuple, list[team_rinex.Comparison]] = {}
        self._digests: dict[tuple, str] = {}
        self._lock = threading.Lock()  # two people asking at once: one works, one waits

    def _compare(
        self, ours: Path, archive: Path, station: str, day: dt.date, crx2rnx: str
    ) -> list[team_rinex.Comparison]:
        copies = team_rinex.find_copies(archive, station, day)
        if not copies:  # quick, and the answer that changes when the file is uploaded
            return team_rinex.compare(ours, archive, station, day, crx2rnx)
        try:
            key = tuple(
                (str(p), st.st_size, st.st_mtime_ns) for p in (ours, *copies) for st in [p.stat()]
            )
        except OSError as exc:  # replaced or removed since it was found: this day only
            raise team_rinex.Unreadable(str(exc)) from None
        if key in self._known:
            return self._known[key]
        found = team_rinex.compare(ours, archive, station, day, crx2rnx)
        # A copy that could not be read (a tool missing, a disk error) may be readable
        # next time with the file unchanged, so that answer is not kept.
        if not any(c.note for c in found):
            self._known[key] = found
        return found

    def rows(self, s: Settings) -> list[dict]:
        if not s.datapool.is_dir():
            raise HTTPException(503, f"$D ({s.datapool}) is not there; is its disk mounted?")
        with self._lock:
            rows = aw.pending_returns(rinex2(s), s.archive, aw.default_crx2rnx(), self._compare)
            return [self._as_accepted(rinex2(s), r) for r in rows]

    def _as_accepted(self, folder: Path, row: dict) -> dict:
        """``row``, or the same row as unreadable when its file isn't the one accepted.

        Found only while a zip is being sent, one such day would break the station's
        whole download, and nothing on the page would say which day or why.
        """
        if row["state"] == "unreadable":
            return row
        path = folder / row["file"]
        try:
            st = path.stat()
            key = (str(path), st.st_size, st.st_mtime_ns)
            if key not in self._digests:
                self._digests[key] = aw.sha256(path)
        except OSError as exc:
            return {**row, "state": "unreadable", "note": str(exc), "team": []}
        if self._digests[key] == row["sha256"]:
            return row
        note = f"{row['file']} has changed since it was accepted"
        return {**row, "state": "unreadable", "note": note, "team": []}

    def view(self, s: Settings) -> dict:
        rows = [
            {
                "station": r["station"],
                "date": r["date"],
                "doy": dt.date.fromisoformat(r["date"]).timetuple().tm_yday,
                "file": team_rinex.plain_name(Path(r["file"]).name),
                "epochs": r["epochs"],
                "state": r["state"],
                "note": r.get("note", ""),
                "team": _team(r["team"], s.archive)["copies"],
                "accepted_by": r["accepted_by"],
                "accepted_at": _ts(r["accepted_at"]),
            }
            for r in sorted(self.rows(s), key=lambda r: (r["station"], r["date"]))
        ]
        return {"rows": rows}

    def archive(self, s: Settings, station: str, state: str) -> Iterator[bytes]:
        """A zip of one station's days in one list, as plain RINEX, made as it is sent."""
        rows = [r for r in self.rows(s) if (r["station"], r["state"]) == (station, state)]
        if not rows:
            raise HTTPException(404, f"No {state} day of {station} is waiting for the file server.")
        return _zip([(rinex2(s) / r["file"], r["sha256"]) for r in rows], aw.default_crx2rnx())


class _Pipe:
    """What ZipFile writes to: the bytes wait here until they are sent."""

    def __init__(self) -> None:
        self.waiting = bytearray()

    def write(self, data: bytes) -> int:
        self.waiting += data
        return len(data)

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out, self.waiting = bytes(self.waiting), bytearray()
        return out


def _zip(files: list[tuple[Path, str]], crx2rnx: str) -> Iterator[bytes]:
    # A file that can't be read raises here, mid-download: the browser then reports a
    # failed download, which a zip that left the day out would not.
    pipe = _Pipe()
    with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED) as z:  # type: ignore[call-overload]
        for path, digest in sorted(files):
            info = zipfile.ZipInfo(team_rinex.plain_name(path.name))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, _plain(path, digest, crx2rnx))
            yield pipe.take()
    yield pipe.take()


STATES = re.compile(r"missing|differs")
