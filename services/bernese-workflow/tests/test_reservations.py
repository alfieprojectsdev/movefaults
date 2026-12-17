"""Reservations, the record: its checks, when it is in force, when it is shown.

Run board part 2 (docs/project_documentation/run_board_design.md). The console
writes these and bernese-notify mails them; neither is exercised here.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from bernese_workflow import reservations as rv

# 10:00 on 17 December 2026, Philippine time.
NOW = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.UTC)


def body(**over: object) -> dict:
    return {"from": "2026-12-20", "until": "2026-12-27", "what": "PHSUP 2025 full year", **over}


def test_a_reservation_keeps_its_fields_and_its_owner() -> None:
    r = rv.make("abc", body(note="please finish redos by Sunday"), NOW)
    assert (r["owner"], r["from"], r["until"]) == ("abc", "2026-12-20", "2026-12-27")
    assert (r["what"], r["note"]) == ("PHSUP 2025 full year", "please finish redos by Sunday")
    assert rv.valid_id(r["id"]) and r["made"] == NOW.isoformat()


@pytest.mark.parametrize(
    ("over", "says"),
    [
        ({"from": "20-12-2026"}, "from must be a date"),
        ({"from": None}, "from must be a date"),
        ({"until": "2026-02-30"}, "until must be a date"),
        ({"until": "2026-12-19"}, "on or after from"),
        ({"until": "2027-01-04"}, "at most 14 days"),
        ({"from": "2026-12-16", "until": "2026-12-18"}, "from cannot be in the past"),
        # Near date.max, bounds() and shown() would overflow on every read.
        ({"from": "9999-12-31", "until": "9999-12-31"}, "at most 366 days ahead"),
        ({"what": "  "}, "say what"),
        ({"what": "a\nb"}, "one line"),
        # Line breaks str.splitlines() honours: EmailMessage refuses them in a subject.
        ({"what": "a\u2028b"}, "one line"),
        ({"what": "a\x85b"}, "one line"),
        ({"note": "x" * 301}, "at most 300"),
        ({"note": 5}, "must be text"),
    ],
)
def test_the_form_is_checked(over: dict, says: str) -> None:
    with pytest.raises(rv.InvalidReservation, match=says):
        rv.make("abc", body(**over), NOW)


def test_fourteen_days_after_from_is_the_longest() -> None:
    assert rv.make("abc", body(until="2027-01-03"), NOW)["until"] == "2027-01-03"


def test_today_in_philippine_time_may_be_the_first_day() -> None:
    # 17:00 UTC on the 16th is already the 17th in Manila.
    late = dt.datetime(2026, 12, 16, 17, 0, tzinfo=dt.UTC)
    assert rv.make("abc", body(**{"from": "2026-12-17"}), late)["from"] == "2026-12-17"


def test_a_change_that_keeps_from_may_keep_a_first_day_already_past() -> None:
    was = rv.make("abc", body(**{"from": "2026-12-17", "until": "2026-12-20"}), NOW)
    later = NOW + dt.timedelta(days=2)
    changed = rv.fields(body(**{"from": "2026-12-17", "until": "2026-12-24"}), later, was=was)
    assert changed["until"] == "2026-12-24"
    with pytest.raises(rv.InvalidReservation, match="in the past"):
        rv.fields(body(**{"from": "2026-12-18", "until": "2026-12-24"}), later, was=was)


def test_in_force_from_midnight_on_from_to_midnight_after_until() -> None:
    r = rv.make("abc", body(**{"from": "2026-12-20", "until": "2026-12-21"}), NOW)
    pht = rv.PHT
    assert not rv.in_force(r, dt.datetime(2026, 12, 19, 23, 59, tzinfo=pht))
    assert rv.in_force(r, dt.datetime(2026, 12, 20, 0, 0, tzinfo=pht))
    assert rv.in_force(r, dt.datetime(2026, 12, 21, 23, 59, tzinfo=pht))
    assert not rv.in_force(r, dt.datetime(2026, 12, 22, 0, 0, tzinfo=pht))


def test_shown_for_seven_days_after_it_ends_and_never_once_withdrawn() -> None:
    r = rv.make("abc", body(**{"from": "2026-12-20", "until": "2026-12-21"}), NOW)
    end = dt.datetime(2026, 12, 22, 0, 0, tzinfo=rv.PHT)
    assert rv.shown(r, end + dt.timedelta(days=7) - dt.timedelta(seconds=1))
    assert not rv.shown(r, end + dt.timedelta(days=7))
    r["withdrawn"] = NOW.isoformat()
    assert not rv.shown(r, NOW) and not rv.in_force(r, end - dt.timedelta(hours=1))


def test_the_store_skips_what_it_cannot_trust(tmp_path: Path) -> None:
    store = rv.Store(tmp_path)
    good = rv.make("abc", body(), NOW)
    store.save(good)
    store.dir.joinpath("r-20261217T000000Z-00000000.json").write_text("{not json")
    renamed = {**rv.make("abc", body(), NOW)}
    store.dir.joinpath("r-20261217T000000Z-11111111.json").write_text(json.dumps(renamed))
    broken = {**rv.make("abc", body(), NOW), "what": "a\nb"}
    store.save(broken)
    # Written by hand or by an older console: its end overflows, so it is skipped
    # rather than failing the board, the Start warning and the notifier.
    far = {**rv.make("abc", body(), NOW), "from": "9999-12-20", "until": "9999-12-25"}
    store.save(far)
    assert [r["id"] for r in store.all()] == [good["id"]]
    with pytest.raises(KeyError):
        store.get("../../etc/passwd")
    with pytest.raises(KeyError):
        store.get(broken["id"])
    assert store.get(good["id"]) == good


def test_the_store_lists_in_force_and_shown_in_the_order_they_begin(tmp_path: Path) -> None:
    store = rv.Store(tmp_path)
    later = rv.make("abc", body(**{"from": "2026-12-28", "until": "2026-12-29"}), NOW)
    now_on = rv.make("def", body(**{"from": "2026-12-17", "until": "2026-12-18"}), NOW)
    gone = rv.make("ghi", body(**{"from": "2026-12-17", "until": "2026-12-17"}), NOW)
    for r in (later, now_on, gone):
        store.save(r)
    assert [r["id"] for r in store.shown(NOW)] == sorted([now_on["id"], gone["id"]]) + [later["id"]]
    assert {r["id"] for r in store.in_force(NOW)} == {now_on["id"], gone["id"]}
    assert store.shown(NOW + dt.timedelta(days=30)) == []
