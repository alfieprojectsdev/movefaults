"""Reservations on the console: make, change, withdraw, and the warning on Start.

Part 2 of docs/project_documentation/run_board_design.md. The record and its
rules (dates, in force, shown) are bernese_workflow.reservations; this module is
who may do what, and the HTTP answers.

WHO
Any of the console's operators (BSW_CONSOLE_OPERATORS) may make one, whether or
not the run buttons are switched on: a reservation runs nothing. Only its owner
or the maintainer (BSW_CONSOLE_MAINTAINER, a username; unset, nobody else) may
change or withdraw it, operator or not: the maintainer need not be one, and an
owner taken off the list can still withdraw what they left behind.

THE WARNING
Start, Redo and Queue preflight, while someone else's reservation is in force,
answer 409 with the reservations, and queue nothing. The page shows them, and
the person may send the same request again naming the ids they have seen in
``despite_reservations``; then it is queued. It never refuses outright: the
decision stays with the person pressing the button. Their own reservations
raise no warning. A reservation that comes into force between the warning and
the second press is a new one, so it warns again.
"""

from __future__ import annotations

import datetime as dt

from bernese_workflow import reservations as rv
from bernese_workflow import run_queue
from bernese_workflow.run_queue import now_utc
from fastapi import HTTPException

from .settings import Settings

CONFIRM_FIELD = "despite_reservations"


def store(s: Settings) -> rv.Store:
    """In the worker's state directory, as the run buttons' queue is."""
    return rv.Store(run_queue.Queue(s.worker_state).root)


def may_reserve(s: Settings, user: str) -> str | None:
    """Why ``user`` may not make a reservation, or None."""
    if not user:
        return "Sign in first: every reservation is recorded with who made it."
    if user not in s.operators:
        return f"{user} is not one of the console's operators."
    return None


def may_change(s: Settings, user: str, r: dict) -> bool:
    return bool(user) and (user == r.get("owner") or (bool(s.maintainer) and user == s.maintainer))


def view(s: Settings, user: str, r: dict, now: dt.datetime) -> dict:
    """What the page shows of one reservation."""
    a, b = rv.bounds(r)
    return {
        "id": r["id"],
        "owner": r["owner"],
        "from": r["from"],
        "until": r["until"],
        "what": r["what"],
        "note": r.get("note", ""),
        "begins": a.timestamp(),
        "ends": b.timestamp(),
        "in_force": rv.in_force(r, now),
        "over": now >= b,
        "mine": r["owner"] == user,
        "can_change": may_change(s, user, r),
    }


def shown(s: Settings, user: str, now: dt.datetime | None = None) -> list[dict]:
    now = now or now_utc()
    return [view(s, user, r, now) for r in store(s).shown(now)]


def _gate(s: Settings, user: str) -> None:
    why = may_reserve(s, user)
    if why:
        raise HTTPException(403, why)


def create(s: Settings, user: str, body: dict, now: dt.datetime | None = None) -> dict:
    _gate(s, user)
    now = now or now_utc()
    try:
        r = rv.make(user, body, now)
    except rv.InvalidReservation as exc:
        raise HTTPException(422, _sentence(str(exc))) from None
    store(s).save(r)
    return view(s, user, r, now)


def _mine(s: Settings, user: str, rid: str) -> dict:
    # Not _gate: the maintainer need not be an operator, and an owner since
    # dropped from the operators must still be able to withdraw their own.
    # may_change below is the rule, the same one view() shows as can_change.
    if not user:
        raise HTTPException(403, "Sign in first: every reservation is recorded with who made it.")
    try:
        r = store(s).get(rid)
    except KeyError:
        raise HTTPException(404, "No such reservation.") from None
    if r.get("withdrawn"):
        raise HTTPException(409, f"This reservation was withdrawn by {r.get('withdrawn_by')}.")
    if not may_change(s, user, r):
        raise HTTPException(
            403, f"Only {r['owner']} or the maintainer can change this reservation."
        )
    return r


def change(s: Settings, user: str, rid: str, body: dict, now: dt.datetime | None = None) -> dict:
    now = now or now_utc()
    with store(s).locked():
        r = _mine(s, user, rid)
        if now >= rv.bounds(r)[1]:
            raise HTTPException(409, "This reservation is over; make a new one.")
        try:
            new = rv.fields(body, now, was=r)
        except rv.InvalidReservation as exc:
            raise HTTPException(422, _sentence(str(exc))) from None
        r.update(new, changed=now.isoformat(), changed_by=user)
        store(s).save(r)
    return view(s, user, r, now)


def withdraw(s: Settings, user: str, rid: str, now: dt.datetime | None = None) -> dict:
    now = now or now_utc()
    with store(s).locked():
        r = _mine(s, user, rid)
        r.update(withdrawn=now.isoformat(), withdrawn_by=user)
        store(s).save(r)
    return {"id": rid, "withdrawn": r["withdrawn"], "withdrawn_by": user}


def warn(s: Settings, user: str, body: dict, now: dt.datetime | None = None) -> None:
    """Raise 409 if someone else's reservation is in force and ``body`` has not named it."""
    now = now or now_utc()
    others = [r for r in store(s).in_force(now) if r["owner"] != user]
    if not others:
        return
    seen = body.get(CONFIRM_FIELD)
    seen = {x for x in seen if isinstance(x, str)} if isinstance(seen, list) else set()
    if all(r["id"] in seen for r in others):
        return
    names = ", ".join(sorted({r["owner"] for r in others}))
    raise HTTPException(
        409,
        {
            "message": f"gps3 is reserved by {names}. Confirm to queue it anyway.",
            "reservations": [view(s, user, r, now) for r in others],
        },
    )


def _sentence(text: str) -> str:
    text = text.strip()
    return (text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")) if text else text
