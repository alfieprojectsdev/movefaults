"""The place beside a station code: what the two files give, and what they don't."""

from __future__ import annotations

import csv

from bsw_console import places
from bsw_console.settings import INVENTORY

HEAD = "station_code,name,municipality,province\n"


def inventory(bsw, rows: str) -> dict:
    (bsw.inventory_dir / "stations.csv").write_text(HEAD + rows, encoding="utf-8")
    return places.places(bsw)["places"]


def test_the_columns_come_first_then_the_end_of_the_name(client):
    r = client.get("/api/station-places").json()
    assert r["problem"] is None
    assert r["places"] == {
        "ALBU": {
            "place": "Alpha, Example Province",
            "site": "Alpha Town Hall, Alpha, Example Province",
        },
        "SYN1": {
            "place": "Beta, Example Province",
            "site": "Beta Town Hall, Beta, Example Province",
        },
        "REF0": {"place": "Reference Town, Example", "site": ""},
    }


def test_the_columns_win_over_a_name_that_says_otherwise(bsw):
    # CEMB: its barangay moved from Makati to Taguig, and only the columns say so.
    got = inventory(bsw, 'AAAA,"Hall, Old City, Metro",New City,Metro\n')
    assert got["AAAA"]["place"] == "New City, Metro"


def test_a_site_with_no_place_is_left_out(bsw):
    got = inventory(bsw, "AAAA,,,\nBBBB,Hall only,,\nCCCC,,,Province\ntoolong,x,A,B\nDDDD\n")
    assert set(got) == {"CCCC", "REF0"}
    assert got["CCCC"]["place"] == "Province"


def test_the_inventory_wins_where_both_have_the_code(bsw):
    assert inventory(bsw, "REF0,,Town,Province\n")["REF0"]["place"] == "Town, Province"


def test_a_file_that_cannot_be_read_is_named_and_the_other_still_used(bsw):
    (bsw.inventory_dir / "stations.csv").unlink()
    r = places.places(bsw)
    assert set(r["places"]) == {"REF0"}
    assert "stations.csv" in r["problem"]
    (bsw.inventory_dir / "other_sites.csv").write_bytes(b"code,where\nREF0,x\n")
    r = places.places(bsw)
    assert r["places"] == {} and "other_sites.csv" in r["problem"]


def test_the_committed_files_give_every_named_site_a_place(bsw):
    bsw.inventory_dir = INVENTORY
    r = places.places(bsw)
    assert r["problem"] is None
    with (INVENTORY / "stations.csv").open(encoding="utf-8") as f:
        inventory_codes = {row["station_code"]: row["name"] for row in csv.DictReader(f)}
    with (INVENTORY / "other_sites.csv").open(encoding="utf-8") as f:
        other = [row["station_code"] for row in csv.DictReader(f)]
    assert {c for c, name in inventory_codes.items() if name} <= set(r["places"])
    # A code in both files would hide the second one's place.
    assert len(other) == len(set(other)) and not set(other) & set(inventory_codes)
    assert r["places"]["ABUY"]["place"] == "Abuyog, Leyte"
    assert r["places"]["PAGP"]["place"] == "Pagudpud, Ilocos Norte"
    assert r["places"]["PIMO"]["place"] == "Quezon City, Metro Manila"
