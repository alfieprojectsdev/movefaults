"""The Convert page's API: sending raw files, deciding on days, taking RINEX away.

The analysis worker is the real one; only rinex-convert is replaced (conftest.py).
"""

from __future__ import annotations

import dataclasses
import fcntl
import gzip
import io
import json
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from bernese_workflow import analysis_queue, run_queue
from bernese_workflow import analysis_worker as aw
from bsw_console import conversions
from bsw_console.main import create_app
from bsw_console.settings import Settings
from fastapi.testclient import TestClient

ME = {"X-Remote-User": "abc"}
OCTETS = {**ME, "Content-Type": "application/octet-stream"}
RAW = {"APAR055a.m00": b"raw one\n\x00\xff", "APAR056a.m00": b"raw two"}


class Page:
    def __init__(self, s: Settings, tree=None) -> None:
        self.s = s
        self.tree = tree
        self.http = TestClient(create_app(s))
        self.root = analysis_queue.analysis_queue(s.analysis_state).ensure().root

    @contextmanager
    def worker_up(self) -> Iterator[None]:
        with open(self.root / "worker.lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def send(self, form: dict | None = None, files: dict[str, bytes] = RAW, *, headers=OCTETS, body=None):
        line = {"station": "apar", "files": [{"name": n, "size": len(b)} for n, b in files.items()]}
        line.update(form or {})
        if body is None:
            body = json.dumps(line).encode() + b"\n" + b"".join(files.values())
        with self.worker_up():
            return self.http.post("/api/conversions", content=body, headers=headers)

    def post(self, url: str, body: dict, headers=ME):
        with self.worker_up():
            return self.http.post(url, json=body, headers=headers)

    def get(self, url: str) -> dict:
        r = self.http.get(url, headers=ME)
        assert r.status_code == 200, r.text
        return r.json()

    def converted(self) -> str:
        job = self.send().json()["queued"]
        self.tree.run_worker(self.s)
        return job

    def accepted(self) -> str:
        job = self.converted()
        r = self.post(f"/api/conversions/{job}/accept", {"dates": ["2021-02-24", "2021-02-25"]})
        assert r.status_code == 202, r.text
        self.tree.run_worker(self.s)
        return job

    def uploads(self) -> list[Path]:
        folder = self.root / "uploads"
        return sorted(folder.iterdir()) if folder.is_dir() else []

    def queued(self) -> list[Path]:
        return sorted((self.root / "queue").glob("*"))


@pytest.fixture
def page(conversion_tree) -> Page:
    return Page(conversion_tree.settings, conversion_tree)


# --- sending raw files --------------------------------------------------------------------


def test_raw_files_are_stored_whole_and_queued(page):
    r = page.send({"year": 2021, "sta": "LUZON", "antenna_from_sta": True, "reason": "backlog"})
    assert r.status_code == 202, r.text
    (upload,) = page.uploads()
    assert {p.name: p.read_bytes() for p in upload.iterdir()} == RAW
    assert {p.stat().st_mode & 0o777 for p in upload.iterdir()} == {0o444}, "read-only"
    (request,) = page.queued()
    req = json.loads(request.read_text())
    assert (req["kind"], req["station"], req["submitted_by"], req["operator"], req["upload_id"]) == (
        "convert", "APAR", "abc", "abc", upload.name,
    )  # fmt: skip
    assert (req["year"], req["sta"], req["antenna_from_sta"]) == (2021, "LUZON", True)


def test_a_body_in_small_pieces_is_put_together(page):
    line = json.dumps(
        {"station": "APAR", "files": [{"name": n, "size": len(b)} for n, b in RAW.items()]}
    ).encode() + b"\n"
    whole = line + b"".join(RAW.values())
    r = page.send(body=(whole[i : i + 3] for i in range(0, len(whole), 3)))
    assert r.status_code == 202, r.text
    assert {p.name: p.read_bytes() for p in page.uploads()[0].iterdir()} == RAW


@pytest.mark.parametrize(
    ("form", "files", "code"),
    [
        ({"station": "APARX"}, RAW, 422),
        ({"year": 99}, RAW, 422),
        ({"sta": "NOPE"}, RAW, 422),
        ({"sta": "../LUZON"}, RAW, 422),
        ({"operator": "two words"}, RAW, 422),
        ({"upload_id": "20261222T000000.000000Z-00000000"}, RAW, 422),
        ({}, {"notes.txt": b"x"}, 422),
        ({}, {"../a.T02": b"x"}, 422),
        ({}, {"a.T02": b""}, 422),
        ({}, {}, 422),
        ({"files": "a.T02"}, RAW, 422),
        ({"files": [{"name": "a.T02", "size": 200_000_001}]}, {}, 413),
        ({"files": [{"name": "a.T02", "size": 99}]}, {"a.T02": b"short"}, 400),
        ({"files": [{"name": "a.T02", "size": 1}]}, {"a.T02": b"too long"}, 422),
    ],
)  # fmt: skip
def test_a_refused_upload_stores_and_queues_nothing(page, form, files, code):
    r = page.send(form, files)
    assert r.status_code == code, r.text
    assert page.uploads() == [] and page.queued() == []


def test_an_upload_that_is_not_one_is_refused(page):
    assert page.send(body=b"no form here").status_code == 422
    assert page.send(body=b"[1]\n").status_code == 422
    assert page.send(headers={**ME, "Content-Type": "text/plain"}).status_code == 415
    assert page.send(headers={**OCTETS, "Origin": "https://elsewhere.example"}).status_code == 403
    assert page.uploads() == []


def test_uploads_are_refused_while_their_disk_is_missing_or_full(page, monkeypatch):
    (page.root / "uploads").symlink_to(page.root / "not-mounted")
    r = page.send()
    assert r.status_code == 503 and "is its disk mounted" in r.json()["detail"]
    (page.root / "uploads").unlink()
    monkeypatch.setattr(conversions, "KEEP_FREE_BYTES", 10**18)
    assert page.send().status_code == 507
    assert page.uploads() == []


def test_the_gate(page):
    url, body = "/api/conversions", b"{}\n"
    assert page.http.post(url, content=body, headers=OCTETS).status_code == 503  # no worker
    assert page.send(headers={"Content-Type": "application/octet-stream"}).status_code == 403
    assert page.send(headers={**OCTETS, "X-Remote-User": "zzz"}).status_code == 403
    off = Page(dataclasses.replace(page.s, actions_enabled=False))
    assert off.send().status_code == 501
    job = page.converted()
    for what in ("accept", "reject", "again"):
        r = page.post(f"/api/conversions/{job}/{what}", {}, headers={"X-Remote-User": "zzz"})
        assert r.status_code == 403
    assert "not running" in page.get("/api/conversions")["blocked_because"][0]


def test_reading_needs_a_sign_in(page):
    job = page.accepted()
    for url in (
        "/api/conversions", f"/api/conversions/{job}", "/api/file-server",
        f"/api/conversions/{job}/days/2021-02-24/rinex", "/api/file-server/APAR/missing.zip",
    ):  # fmt: skip
        assert page.http.get(url).status_code == 403, url


# --- what came out, and deciding on it -------------------------------------------------------


def test_a_job_from_queued_to_decided(page):
    job = page.send().json()["queued"]
    (row,) = page.get("/api/conversions")["jobs"]
    assert (row["id"], row["state"], row["station"], row["by"]) == (job, "queued", "APAR", "abc")
    (page.s.archive / "2021").mkdir()
    (page.s.archive / "2021" / "APAR0550.21o").write_text(page.tree.team_day(5))
    page.tree.run_worker(page.s)

    d = page.get(f"/api/conversions/{job}")
    assert (d["state"], d["outcome"], d["waiting"], d["held"]) == ("done", "converted", 2, 1)
    days = {x["date"]: x for x in d["day_list"]}
    assert [x["doy"] for x in d["day_list"]] == [55, 56, 57]
    assert days["2021-02-24"]["team"] == {
        "state": "differs", "note": "",
        "copies": [{"path": "2021/APAR0550.21o", "same": False, "epochs": 5, "ours": 20, "note": ""}],
    }  # fmt: skip
    assert days["2021-02-25"]["team"]["state"] == "none"
    held = days["2021-02-26"]
    assert held["reasons"] and not held["waiting"] and held["team"] is None
    assert d["raw_files"] == sorted(RAW)

    accept = page.post(f"/api/conversions/{job}/accept", {"dates": ["2021-02-24"]})
    reject = page.post(
        f"/api/conversions/{job}/reject", {"dates": ["2021-02-25"], "reason": "too short"}
    )
    assert (accept.status_code, reject.status_code) == (202, 202)
    pending = page.get(f"/api/conversions/{job}")["pending"]
    assert [(p["kind"], p["dates"]) for p in pending] == [
        ("convert-accept", ["2021-02-24"]), ("convert-reject", ["2021-02-25"]),
    ]  # fmt: skip
    page.tree.run_worker(page.s)
    d = page.get(f"/api/conversions/{job}")
    made = {x["date"]: x["decision"] for x in d["day_list"]}
    assert (made["2021-02-24"]["decision"], made["2021-02-24"]["by"]) == ("accepted", "abc")
    assert made["2021-02-25"]["reason"] == "too short"
    assert (d["waiting"], d["accepted"], d["rejected"], d["pending"]) == (0, 1, 1, [])
    assert (page.s.datapool / "RINEX2/2021/APAR0550.21o.gz").is_file()


@pytest.mark.parametrize(
    ("what", "body", "code"),
    [
        ("accept", {"dates": []}, 422),
        ("accept", {"dates": ["2021-02-26"]}, 409),  # held
        ("accept", {"dates": [["x"]]}, 409),
        ("accept", {"dates": ["2021-02-24"], "job": "x"}, 422),
        ("reject", {"dates": ["2021-02-24"]}, 422),  # no reason
        ("delete", {"dates": ["2021-02-24"]}, 404),
    ],
)
def test_decisions_that_are_refused(page, what, body, code):
    job = page.converted()
    assert page.post(f"/api/conversions/{job}/{what}", body).status_code == code
    assert page.queued() == []


def test_an_accept_the_worker_refused_is_shown(page):
    job = page.converted()
    there = page.s.datapool / "RINEX2/2021/APAR0550.21o"
    there.parent.mkdir(parents=True)
    there.write_text("another file for the day")
    page.post(f"/api/conversions/{job}/accept", {"dates": ["2021-02-24", "2021-02-25"]})
    page.tree.run_worker(page.s)
    d = page.get(f"/api/conversions/{job}")
    (answer,) = d["answered"]
    assert answer["outcome"] == "partly-accepted"
    assert "already in $D/RINEX2" in answer["detail"]
    assert d["waiting"] == 1


def test_convert_again_uses_the_same_raw_files(page):
    job = page.converted()
    before = page.uploads()
    r = page.post(f"/api/conversions/{job}/again", {"year": 2021})
    assert r.status_code == 202, r.text
    req = json.loads(page.queued()[0].read_text())
    assert (req["upload_id"], req["station"], req["year"]) == (before[0].name, "APAR", 2021)
    assert page.uploads() == before, "nothing is stored twice"
    assert page.post(f"/api/conversions/{req['id']}/again", {}).status_code == 409, "not finished"
    assert page.post(f"/api/conversions/{job}/again", {"upload_id": "x"}).status_code == 422


@pytest.mark.parametrize("job", ["nope", "..", "20261222T000000.000000Z-00000000"])
def test_no_such_conversion(page, job):
    assert page.http.get(f"/api/conversions/{job}", headers=ME).status_code == 404
    assert page.post(f"/api/conversions/{job}/accept", {"dates": ["2021-02-24"]}).status_code == 404


def test_a_waiting_job_is_listed_however_old(page, monkeypatch):
    first, second = page.converted(), page.converted()
    page.post(f"/api/conversions/{second}/reject", {"dates": ["2021-02-24", "2021-02-25"], "reason": "twice"})
    page.tree.run_worker(page.s)
    third = page.converted()
    monkeypatch.setattr(conversions, "RECENT", 1)
    assert [j["id"] for j in page.get("/api/conversions")["jobs"]] == [third, first]


def _worker_takes_it_mid_read(page, monkeypatch) -> None:
    """The worker claims each queued request just before the console reads its file."""
    real = conversions._read

    def read(path: Path):
        if path.parent.name == "queue" and path.exists():
            path.rename(page.root / "active" / path.name)
        return real(path)

    monkeypatch.setattr(conversions, "_read", read)


def test_a_job_the_worker_takes_mid_read_is_still_listed(page, monkeypatch):
    job = page.send().json()["queued"]
    _worker_takes_it_mid_read(page, monkeypatch)
    assert [(j["id"], j["state"]) for j in page.get("/api/conversions")["jobs"]] == [(job, "running")]


def test_a_decision_the_worker_takes_mid_read_is_still_pending(page, monkeypatch):
    job = page.converted()
    page.post(f"/api/conversions/{job}/accept", {"dates": ["2021-02-24"]})
    _worker_takes_it_mid_read(page, monkeypatch)
    assert [p["dates"] for p in page.get(f"/api/conversions/{job}")["pending"]] == [["2021-02-24"]]


def test_a_decision_carried_out_mid_read_is_never_lost(page, monkeypatch):
    """Seen as asked for, made, or both. As neither, the page would stop asking."""
    job = page.converted()
    page.post(f"/api/conversions/{job}/accept", {"dates": ["2021-02-24"]})
    real = aw.job_days
    calls = []

    def job_days(folder: Path):
        days = real(folder)
        calls.append(folder)
        if len(calls) == 2:  # the read that fills day_list
            page.tree.run_worker(page.s)
        return days

    monkeypatch.setattr(aw, "job_days", job_days)
    d = page.get(f"/api/conversions/{job}")
    decided = [x["date"] for x in d["day_list"] if x["decision"]]
    assert len(calls) > 2 and (d["pending"] or decided == ["2021-02-24"])


def test_raw_files_outlive_everything_the_page_can_do(page):
    job = page.accepted()
    page.post(f"/api/conversions/{job}/again", {})
    page.tree.run_worker(page.s)
    page.get("/api/file-server")
    (upload,) = page.uploads()
    assert {p.name: p.read_bytes() for p in upload.iterdir()} == RAW


# --- RINEX to take away -----------------------------------------------------------------------


def test_a_day_downloads_as_plain_rinex_accepted_or_not(page):
    job = page.converted()
    r = page.http.get(f"/api/conversions/{job}/days/2021-02-24/rinex", headers=ME)
    assert r.status_code == 200
    assert r.headers["content-disposition"] == 'attachment; filename="APAR0550.21o"'
    assert r.content.count(b"G01") == 20 and b"END OF HEADER" in r.content
    for date in ("2021-02-26", "2021-02-27", "x"):  # held, not in the job, not a day
        r = page.http.get(f"/api/conversions/{job}/days/{date}/rinex", headers=ME)
        assert r.status_code == 404


def test_a_changed_file_is_not_handed_out(page):
    job = page.converted()
    out = page.root / "jobs" / job / "out/2021/APAR0550.21o.gz"
    out.write_bytes(gzip.compress(b"something else"))
    r = page.http.get(f"/api/conversions/{job}/days/2021-02-24/rinex", headers=ME)
    assert r.status_code == 409


def test_new_days_and_replacements_are_apart_until_the_server_has_them(page):
    page.accepted()
    team = page.s.archive / "2021"
    team.mkdir()
    (team / "APAR0550.21o").write_text(page.tree.team_day(5))

    def states() -> dict[str, str]:
        return {r["file"]: r["state"] for r in page.get("/api/file-server")["rows"]}

    assert states() == {"APAR0550.21o": "differs", "APAR0560.21o": "missing"}
    for state, name in (("missing", "APAR0560.21o"), ("differs", "APAR0550.21o")):
        r = page.http.get(f"/api/file-server/APAR/{state}.zip", headers=ME)
        assert r.status_code == 200
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            assert z.testzip() is None and z.namelist() == [name]
            assert b"END OF HEADER" in z.read(name)
    # Uploaded by a person, and gps3's copy brought up to date:
    (team / "APAR0550.21o").write_text(page.tree.team_day(20))
    (team / "APAR0560.21o").write_text(page.tree.team_day(12))
    assert states() == {}
    for url in ("APAR/missing", "ZZZZ/missing", "APAR/all"):
        assert page.http.get(f"/api/file-server/{url}.zip", headers=ME).status_code == 404


def test_the_server_list_compares_a_day_once_until_a_file_changes(page, monkeypatch):
    page.accepted()
    team = page.s.archive / "2021"
    team.mkdir()
    (team / "APAR0550.21o").write_text(page.tree.team_day(20))
    seen: list[str] = []
    real = aw.team_rinex.compare

    def compare(ours, *a):
        seen.append(Path(ours).name)
        return real(ours, *a)

    monkeypatch.setattr(aw.team_rinex, "compare", compare)
    for _ in range(3):
        page.get("/api/file-server")
    assert seen.count("APAR0550.21o.gz") == 1
    (team / "APAR0550.21o").write_text(page.tree.team_day(5))
    rows = page.get("/api/file-server")["rows"]
    assert seen.count("APAR0550.21o.gz") == 2
    assert "APAR0550.21o" in [r["file"] for r in rows]


def test_the_server_list_says_when_the_disk_is_missing(page):
    s = dataclasses.replace(page.s, datapool=page.s.datapool / "not-mounted")
    r = TestClient(create_app(s)).get("/api/file-server", headers=ME)
    assert r.status_code == 503


def test_a_team_copy_that_could_not_be_read_is_tried_again(page, monkeypatch):
    page.accepted()
    team = page.s.archive / "2021"
    team.mkdir()
    (team / "APAR0550.21o").write_text(page.tree.team_day(20))
    real = aw.team_rinex.observations

    def broken(path: Path, crx2rnx: str) -> bytes:
        if path.is_relative_to(team):
            raise aw.team_rinex.Unreadable("disk error")
        return real(path, crx2rnx)

    monkeypatch.setattr(aw.team_rinex, "observations", broken)
    assert "APAR0550.21o" in [r["file"] for r in page.get("/api/file-server")["rows"]]
    monkeypatch.setattr(aw.team_rinex, "observations", real)
    assert "APAR0550.21o" not in [r["file"] for r in page.get("/api/file-server")["rows"]]


def test_a_team_copy_that_goes_away_mid_look_costs_only_its_day(page, monkeypatch):
    page.accepted()
    real = aw.team_rinex.find_copies

    def find_copies(archive: Path, station: str, day):
        found = real(archive, station, day)
        return [archive / "gone"] if f"{day}" == "2021-02-24" else found

    monkeypatch.setattr(aw.team_rinex, "find_copies", find_copies)
    rows = page.get("/api/file-server")["rows"]
    assert {r["file"]: r["state"] for r in rows} == {
        "APAR0550.21o": "unreadable", "APAR0560.21o": "missing",
    }  # fmt: skip


def test_an_upload_that_cannot_be_queued_says_the_files_are_stored(page, monkeypatch):
    def full(*_a, **_k):
        raise OSError("No space left on device")

    monkeypatch.setattr(run_queue.Queue, "submit", full)
    r = page.send()
    (upload,) = page.uploads()
    assert r.status_code == 500
    assert upload.name in r.json()["detail"] and "Don't send them again" in r.json()["detail"]


def test_a_changed_day_is_named_and_the_others_still_download(page):
    page.accepted()
    (changed,) = (page.s.datapool / "RINEX2/2021").glob("APAR0550*")
    changed.write_bytes(gzip.compress(b"edited by hand"))
    rows = {r["file"]: r for r in page.get("/api/file-server")["rows"]}
    assert rows["APAR0550.21o"]["state"] == "unreadable"
    assert "has changed since it was accepted" in rows["APAR0550.21o"]["note"]
    r = page.http.get("/api/file-server/APAR/missing.zip", headers=ME)
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert z.namelist() == ["APAR0560.21o"]
