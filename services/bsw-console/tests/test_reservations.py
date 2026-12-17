"""Reservations on the console (run board part 2): who may make, change and
withdraw one, the board showing them, and the warning on Start, Redo and Queue
preflight, which asks and never refuses.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import fcntl
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from bernese_workflow import reservations as rv
from bernese_workflow import run_queue
from bsw_console import reservations
from bsw_console.main import create_app
from bsw_console.settings import Settings
from fastapi.testclient import TestClient

YEAR = 2025
ABC = {"X-Remote-User": "abc"}
DEF = {"X-Remote-User": "def"}
BOSS = {"X-Remote-User": "boss"}


@pytest.fixture
def s(bsw: Settings, tmp_path: Path) -> Settings:
    """Run buttons OFF: a reservation runs nothing, so it does not need them."""
    out = dataclasses.replace(
        bsw,
        operators=frozenset({"abc", "def", "boss"}),
        maintainer="boss",
        trusted_proxies=frozenset({"testclient"}),
        worker_state=tmp_path / "worker",
    )
    run_queue.Queue(out.worker_state).ensure()
    return out


@pytest.fixture
def on(s: Settings) -> Settings:
    return dataclasses.replace(s, actions_enabled=True)


@pytest.fixture
def worker(on: Settings) -> Iterator[None]:
    q = run_queue.Queue(on.worker_state)
    with open(q.root / "worker.lock", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _today(days: int = 0) -> str:
    return (rv.today() + dt.timedelta(days=days)).isoformat()


def _form(**over: object) -> dict:
    return {"from": _today(), "until": _today(6), "what": "PHSUP 2025 full year", **over}


def _make(c: TestClient, who: dict, **over: object) -> dict:
    r = c.post("/api/reservations", json=_form(**over), headers=who)
    assert r.status_code == 201, r.text
    return r.json()


def _on_disk(s: Settings, rid: str) -> dict:
    return json.loads((s.worker_state / "reservations" / f"{rid}.json").read_text())


def _queued(s: Settings) -> list[dict]:
    return [json.loads(p.read_text()) for p in run_queue.Queue(s.worker_state).pending()]


# --- making, changing, withdrawing ------------------------------------------------------


def test_an_operator_reserves_with_the_run_buttons_off(s: Settings) -> None:
    c = TestClient(create_app(s))
    made = _make(c, ABC, note="please finish redos by Sunday")
    assert made["owner"] == "abc" and made["in_force"] and made["mine"] and made["can_change"]
    rec = _on_disk(s, made["id"])
    assert (rec["owner"], rec["what"], rec["note"]) == (
        "abc", "PHSUP 2025 full year", "please finish redos by Sunday",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("headers", "says"),
    [({}, "Sign in first"), ({"X-Remote-User": "xyz"}, "not one of the console's operators")],
)
def test_only_a_signed_in_operator_may_reserve(s: Settings, headers: dict, says: str) -> None:
    r = TestClient(create_app(s)).post("/api/reservations", json=_form(), headers=headers)
    assert r.status_code == 403 and says in r.json()["detail"]
    assert not (s.worker_state / "reservations").exists()


def test_a_bad_form_is_422_and_says_why(s: Settings) -> None:
    r = TestClient(create_app(s)).post(
        "/api/reservations", json=_form(until=_today(15)), headers=ABC
    )
    assert r.status_code == 422 and "at most 14 days" in r.json()["detail"]


def test_a_cross_site_reservation_is_refused(s: Settings) -> None:
    c = TestClient(create_app(s))
    r = c.post(
        "/api/reservations",
        content=json.dumps(_form()),
        headers={**ABC, "content-type": "text/plain"},
    )
    assert r.status_code == 415


def test_the_owner_changes_it_and_the_change_is_recorded(s: Settings) -> None:
    c = TestClient(create_app(s))
    made = _make(c, ABC)
    r = c.post(
        f"/api/reservations/{made['id']}", json=_form(until=_today(10), note="later"), headers=ABC
    )
    assert r.status_code == 200, r.text
    rec = _on_disk(s, made["id"])
    assert (rec["until"], rec["note"], rec["changed_by"]) == (_today(10), "later", "abc")


def test_someone_else_cannot_change_or_withdraw_it_but_the_maintainer_can(s: Settings) -> None:
    c = TestClient(create_app(s))
    made = _make(c, ABC)
    r = c.post(f"/api/reservations/{made['id']}", json=_form(), headers=DEF)
    assert r.status_code == 403 and "Only abc or the maintainer" in r.json()["detail"]
    assert (
        c.post(f"/api/reservations/{made['id']}/withdraw", json={}, headers=DEF).status_code == 403
    )
    r = c.post(f"/api/reservations/{made['id']}/withdraw", json={}, headers=BOSS)
    assert r.status_code == 200, r.text
    rec = _on_disk(s, made["id"])
    assert rec["withdrawn_by"] == "boss"
    # Kept, not deleted, and not changed again once withdrawn.
    r = c.post(f"/api/reservations/{made['id']}", json=_form(), headers=ABC)
    assert r.status_code == 409


def test_without_a_maintainer_only_the_owner_may_change_it(s: Settings) -> None:
    s = dataclasses.replace(s, maintainer="")
    c = TestClient(create_app(s))
    made = _make(c, ABC)
    assert (
        c.post(f"/api/reservations/{made['id']}/withdraw", json={}, headers=BOSS).status_code == 403
    )


def test_a_maintainer_who_is_not_an_operator_may_still_withdraw_it(s: Settings) -> None:
    s = dataclasses.replace(s, operators=frozenset({"abc", "def"}))
    c = TestClient(create_app(s))
    made = _make(c, ABC)
    board = c.get("/api/reservations", headers=BOSS).json()["reservations"]
    assert board[0]["can_change"] is True
    r = c.post(f"/api/reservations/{made['id']}/withdraw", json={}, headers=BOSS)
    assert r.status_code == 200, r.text


def test_an_owner_taken_off_the_operators_may_still_withdraw_their_own(s: Settings) -> None:
    c = TestClient(create_app(s))
    made = _make(c, ABC)
    c = TestClient(create_app(dataclasses.replace(s, operators=frozenset({"def", "boss"}))))
    r = c.post(f"/api/reservations/{made['id']}/withdraw", json={}, headers=ABC)
    assert r.status_code == 200, r.text
    assert c.post(f"/api/reservations/{made['id']}/withdraw", json={}).status_code == 403


def test_an_unknown_or_malformed_id_is_404(s: Settings) -> None:
    c = TestClient(create_app(s))
    for rid in ("r-20261217T000000Z-00000000", "nope", "..%2F..%2Fstatus"):
        assert c.post(f"/api/reservations/{rid}/withdraw", json={}, headers=ABC).status_code == 404


# --- the board ------------------------------------------------------------------------


def test_the_board_shows_reservations_and_who_may_change_them(s: Settings) -> None:
    c = TestClient(create_app(s))
    made = _make(c, ABC, **{"from": _today(3), "until": _today(4)})
    b = c.get("/api/board", headers=DEF).json()
    (shown,) = b["reservations"]
    assert shown["id"] == made["id"] and not shown["in_force"]
    assert not shown["mine"] and not shown["can_change"]
    assert (
        b["can_reserve"] and b["reservation_today"] == _today() and b["reservation_max_days"] == 14
    )
    assert c.get("/api/board", headers=BOSS).json()["reservations"][0]["can_change"]
    c.post(f"/api/reservations/{made['id']}/withdraw", json={}, headers=ABC)
    assert c.get("/api/board", headers=DEF).json()["reservations"] == []


def test_the_board_says_a_non_operator_may_not_reserve(s: Settings) -> None:
    b = TestClient(create_app(s)).get("/api/board", headers={"X-Remote-User": "xyz"}).json()
    assert b["can_reserve"] is False


# --- the warning ----------------------------------------------------------------------


@pytest.fixture
def checks_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "bsw_console.actions.plans.build",
        lambda *a, **k: {"checks": [{"level": "ok", "title": "fine"}]},
    )


def _preflight_body(**over: object) -> dict:
    return {"campaign": "LUZON", "year": YEAR, "from": 35, "to": 36, **over}


def _redo_body(**over: object) -> dict:
    return {"campaign": "LUZON", "year": YEAR, "doy": 35, "reason": "wrong STA row", **over}


@pytest.mark.parametrize(
    ("url", "body"), [("/api/preflight", _preflight_body), ("/api/redo", _redo_body)]
)
def test_someone_elses_reservation_warns_and_queues_once_confirmed(
    on: Settings, worker, checks_pass, url: str, body
) -> None:
    c = TestClient(create_app(on))
    made = _make(c, ABC, note="please finish redos by Sunday")
    r = c.post(url, json=body(), headers=DEF)
    assert r.status_code == 409
    detail = r.json()["detail"]
    assert "reserved by abc" in detail["message"]
    (warned,) = detail["reservations"]
    assert (warned["id"], warned["owner"], warned["note"]) == (
        made["id"], "abc", "please finish redos by Sunday",
    )  # fmt: skip
    assert _queued(on) == []
    r = c.post(url, json=body(despite_reservations=[made["id"]]), headers=DEF)
    assert r.status_code == 202, r.text
    (req,) = _queued(on)
    assert req["submitted_by"] == "def" and "despite_reservations" not in req


def test_start_warns_too(on: Settings, worker, checks_pass, monkeypatch) -> None:
    monkeypatch.setattr("bsw_console.actions.preflight_done", lambda *a: {"ok": True})
    c = TestClient(create_app(on))
    made = _make(c, ABC)
    assert c.post("/api/runs/start", json=_preflight_body(), headers=DEF).status_code == 409
    r = c.post(
        "/api/runs/start", json=_preflight_body(despite_reservations=[made["id"]]), headers=DEF
    )
    assert r.status_code == 202, r.text


def test_the_owners_own_requests_get_no_warning(on: Settings, worker) -> None:
    c = TestClient(create_app(on))
    _make(c, ABC)
    assert c.post("/api/redo", json=_redo_body(), headers=ABC).status_code == 202


def test_a_reservation_not_yet_in_force_or_withdrawn_does_not_warn(on: Settings, worker) -> None:
    c = TestClient(create_app(on))
    _make(c, ABC, **{"from": _today(2), "until": _today(3)})
    gone = _make(c, ABC)
    c.post(f"/api/reservations/{gone['id']}/withdraw", json={}, headers=ABC)
    assert c.post("/api/redo", json=_redo_body(), headers=DEF).status_code == 202


def test_confirming_one_reservation_does_not_confirm_another(on: Settings, worker) -> None:
    c = TestClient(create_app(on))
    first = _make(c, ABC)
    second = _make(c, BOSS, what="PHREF 2026")
    r = c.post("/api/redo", json=_redo_body(despite_reservations=[first["id"]]), headers=DEF)
    assert r.status_code == 409
    assert {x["id"] for x in r.json()["detail"]["reservations"]} == {first["id"], second["id"]}
    ok = c.post(
        "/api/redo", json=_redo_body(despite_reservations=[first["id"], second["id"]]), headers=DEF
    )
    assert ok.status_code == 202


def test_the_warning_comes_after_the_gate(s: Settings) -> None:
    """With the run buttons off, a reservation changes nothing: still 501."""
    c = TestClient(create_app(s))
    _make(c, ABC)
    assert c.post("/api/redo", json=_redo_body(), headers=DEF).status_code == 501


def test_warn_reads_the_store_directly(on: Settings) -> None:
    rv.Store(on.worker_state).save(rv.make("abc", _form()))
    with pytest.raises(Exception) as exc:
        reservations.warn(on, "def", {})
    assert getattr(exc.value, "status_code", None) == 409
    reservations.warn(on, "abc", {})


def test_the_list_is_for_signed_in_users_only(s: Settings) -> None:
    c = TestClient(create_app(s))
    made = _make(c, ABC)
    assert c.get("/api/reservations").json() == {"signed_in": False, "reservations": []}
    (shown,) = c.get("/api/reservations", headers=DEF).json()["reservations"]
    assert shown["id"] == made["id"] and shown["in_force"]
