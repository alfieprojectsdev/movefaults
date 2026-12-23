"""The Model page's API: preview, queueing a fit, and reading what it found.

The analysis worker and the fit are the real ones. Only the velocity field is made up,
because building one that crosses a fault from CRD files is the time series' own test.
"""

from __future__ import annotations

import dataclasses
import fcntl
import json
import math

import pytest
from bernese_workflow import analysis_queue
from bsw_console import modelling, timeseries
from bsw_console.main import create_app
from fastapi import HTTPException
from fastapi.testclient import TestClient

ME = {"X-Remote-User": "abc"}
ACROSS = (-1.1, -0.8, -0.5, -0.3, -0.1, -0.04, 0.03, 0.1, 0.3, 0.5, 0.8, 1.1)
SETTINGS = {
    "azimuth_deg": 90, "origin_lonlat": [122.0, 0.0], "halfwidth_km": 30, "reach_km": 150,
    "x0_km": 3, "literature_depth_km": [15, 10, 25], "n_samples": 100,
}  # fmt: skip
FORM = {"campaign": "LUZON", "reference": "REF0", "segment": "masbate", "settings": SETTINGS}


def field(east_deg=ACROSS) -> str:
    rows = ["# relative to REF0", "station,lon,lat,ve_mm_yr,vn_mm_yr,sig_ve,sig_vn,withheld"]
    for i, e in enumerate(east_deg):
        vn = 30 * math.atan(e * 111.3 / 15) / math.pi
        rows.append(f"S{i:03d},{122 + e},0,0,{vn},1,1,")
    return "\n".join([*rows, "LATE,122.2,0,0,0,1,1,only 0.2 yr"]) + "\n"


class Page:
    def __init__(self, tree) -> None:
        self.s, self.tree = tree.settings, tree
        self.http = TestClient(create_app(self.s))
        self.root = analysis_queue.analysis_queue(self.s.analysis_state).ensure().root

    def post(self, body: dict, url: str = "/api/models", headers=ME):
        with open(self.root / "worker.lock", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return self.http.post(url, json=body, headers=headers)

    def get(self, url: str, status: int = 200):
        r = self.http.get(url, headers=ME)
        assert r.status_code == status, r.text
        return r

    def fitted(self, **over) -> str:
        r = self.post(FORM | over)
        assert r.status_code == 202, r.text
        self.tree.run_worker(self.s)
        return r.json()["queued"]


@pytest.fixture
def page(conversion_tree, monkeypatch) -> Page:
    monkeypatch.setattr(timeseries, "field_export", lambda *a: ("f.csv", field()))
    return Page(conversion_tree)


def test_a_fit_from_the_form_to_the_result(page):
    job = page.fitted(reason="first look")
    d = page.get(f"/api/models/{job}").json()
    assert (d["state"], d["outcome"], d["name"], d["by"]) == ("done", "fitted", "Masbate", "abc")
    assert d["label"] == d["result"]["labels"][0] == "interim, pending team review"
    assert d["default_label"] == "literature, not fitted" and d["defaults"]["depth"]["source"]
    assert d["result"]["fits"]["locked"]["depth"] == 15 and d["reason"] == "first look"
    assert d["result"]["withheld"] == [{"station": "LATE", "reason": "only 0.2 yr"}]
    assert d["files"] == ["result.json", "picks.csv", "velocities.csv", "settings.json"]
    assert isinstance(d["settings"]["seed"], int)


def test_the_velocities_are_kept_with_the_run(page):
    job = page.fitted()
    r = page.get(f"/api/models/{job}/files/velocities.csv")
    assert r.text == field() and f"masbate_{job}_velocities.csv" in r.headers["content-disposition"]


def test_only_the_runs_own_files_are_served(page):
    job = page.fitted()
    page.get(f"/api/models/{job}/files/model.log", 404)
    page.get(f"/api/models/{job}/files/..%2F..%2Fstatus.json", 404)
    page.get("/api/models/nothing", 404)


def test_the_preview_says_what_could_be_fitted_and_queues_nothing(page, monkeypatch):
    r = page.post(FORM, "/api/models/preview")
    assert r.status_code == 200, r.text
    assert r.json()["coverage"][0]["tier"] == "rate-and-depth"
    assert len(r.json()["stations"]) == 12 and r.json()["withheld"][0]["station"] == "LATE"
    monkeypatch.setattr(timeseries, "field_export", lambda *a: ("f.csv", field((0.1, 0.4, 0.9))))
    r = page.post(FORM, "/api/models/preview")
    assert r.json()["coverage"][0]["tier"] == "neither"
    assert not list((page.root / "queue").glob("*")) and not (page.root / "tables").exists()


def test_the_field_s_own_warnings_are_shown_before_and_after_a_run(page, monkeypatch):
    text = "# warning: two datums\n" + field()
    monkeypatch.setattr(timeseries, "field_export", lambda *a: ("f.csv", text))
    assert page.post(FORM, "/api/models/preview").json()["field_notes"] == ["two datums"]
    d = page.get(f"/api/models/{page.fitted()}").json()
    assert d["result"]["field_notes"] == ["two datums"]


def test_the_list_holds_model_runs_only_and_the_defaults(page):
    job = page.fitted()
    d = page.get("/api/models").json()
    assert [j["id"] for j in d["jobs"]] == [job] and d["blocked_because"] == [
        "the analysis worker is not running on gps3, so nothing can be queued "
        "(sudo systemctl start bernese-analysis-worker)"
    ]
    assert {"masbate", "luzon-north"} <= {x["key"] for x in d["defaults"]["segments"]}
    assert page.get("/api/conversions").json()["jobs"] == []
    page.get(f"/api/conversions/{job}", 404)


def test_a_run_with_no_result_shows_what_was_printed(page, monkeypatch):
    monkeypatch.setattr(timeseries, "field_export", lambda *a: ("f.csv", "station,lon\nA,1\n"))
    d = page.get(f"/api/models/{page.fitted()}").json()
    assert d["outcome"] == "failed" and d["result"] is None
    assert any("no column lat" in line for line in d["log"])


@pytest.mark.parametrize(
    ("over", "status"),
    [
        ({"campaign": "NOPE"}, 404),
        ({"reference": "../x"}, 422),
        ({"segment": "atlantis"}, 422),
        ({"settings": SETTINGS | {"azimuth_deg": 400}}, 422),
        ({"settings": SETTINGS | {"velocities": "/etc/passwd"}}, 422),
        ({"settings": None}, 422),
        ({"drop": ["S001"]}, 422),
        ({"reason": 5}, 422),
    ],
)
def test_a_bad_form_is_refused_and_stores_nothing(page, over, status):
    for url in ("/api/models", "/api/models/preview"):
        assert page.post(FORM | over, url).status_code == status
    assert not (page.root / "tables").exists()


def test_a_field_that_is_not_there_is_the_field_s_own_answer(page, monkeypatch):
    def none(*a):
        raise HTTPException(409, "No daily final CRDs for LUZON.")

    monkeypatch.setattr(timeseries, "field_export", none)
    r = page.post(FORM)
    assert r.status_code == 409 and "CRD" in r.json()["detail"]


def test_who_may_run_and_read(page):
    assert page.http.post("/api/models", json=FORM, headers=ME).status_code == 503  # no worker
    assert page.post(FORM, headers={}).status_code == 403
    assert page.post(FORM, headers={"X-Remote-User": "xyz"}).status_code == 403
    assert page.post(FORM, "/api/models/preview", headers={}).status_code == 403
    assert page.http.get("/api/models").status_code == 403
    off = TestClient(create_app(dataclasses.replace(page.s, actions_enabled=False)))
    r = off.post("/api/models", json=FORM, headers=ME)
    assert r.status_code == 501 and r.json()["detail"].startswith("Modelling from this console")
    r = page.http.post("/api/models", content=json.dumps(FORM), headers=ME)
    assert r.status_code in (415, 503)


def test_another_fault_can_be_modelled(page):
    d = page.get(f"/api/models/{page.fitted(segment=modelling.OTHER)}").json()
    assert d["name"] == "Another fault" and d["defaults"] is None
