"""Tests for scripts/refresh_station_inventory.py: made-up sites in a made-up sheet."""

from __future__ import annotations

import csv
import importlib.util
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "refresh_station_inventory.py"
spec = importlib.util.spec_from_file_location("refresh_station_inventory", SCRIPT)
rsi = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rsi)

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
INFO = [
    "site_code",
    "status",
    "",
    "address_line_1",
    *(c for c in rsi.COLUMNS.values() if c != "status"),
]
NAMES = ["SITE CODE", "LOCATION", "PERIOD CONSTRUCTED"]
FIELDS = [
    "station_code", "status", "latitude", "longitude", "name", "municipality", "province",
    "region", "land_owner", "network", "date_installed", "date_decommissioned", "last_visit",
    "period_constructed_raw", "project", "collaborator", "monitoring_method", "agency", "source",
]  # fmt: skip
MONTH = 1  # the style that shows a date as month and year


def _site(code, **kw):
    row = {"site_code": code, "status": "Active", "": "Continuous"} | kw
    return [row.get(h, "") for h in INFO]


def _sheet(path, info, names):
    """A small .xlsx: text as shared strings, numbers as numbers, (number, style) styled."""
    strings: list[str] = []

    def cell(r, c, v):
        ref = f"{chr(65 + c)}{r}"
        if v == "":
            return ""
        if v == "#N/A":
            return f'<c r="{ref}" t="e"><v>{v}</v></c>'
        if isinstance(v, tuple):
            return f'<c r="{ref}" s="{v[1]}"><v>{v[0]}</v></c>'
        if not isinstance(v, str):
            return f'<c r="{ref}"><v>{v}</v></c>'
        strings.append(v)
        return f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>'

    def tab(rows):
        body = "".join(
            f'<row r="{r}">{"".join(cell(r, c, v) for c, v in enumerate(row))}</row>'
            for r, row in enumerate(rows, 1)
        )
        return f"<worksheet {NS}><sheetData>{body}</sheetData></worksheet>"

    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", tab([INFO, *info]))
        z.writestr("xl/worksheets/sheet2.xml", tab([NAMES, *names]))
        z.writestr(
            "xl/sharedStrings.xml",
            f"<sst {NS}>{''.join(f'<si><t>{escape(s)}</t></si>' for s in strings)}</sst>",
        )
        z.writestr(
            "xl/workbook.xml",
            f'<workbook {NS} xmlns:r="{R}"><sheets><sheet name="Site_Info" r:id="a"/>'
            '<sheet name="Continuous (orig)" r:id="b"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="a" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="b" Target="worksheets/sheet2.xml"/></Relationships>',
        )
        z.writestr(
            "xl/styles.xml",
            f'<styleSheet {NS}><numFmts><numFmt numFmtId="170" formatCode="mmmm yyyy"/></numFmts>'
            '<cellXfs><xf numFmtId="0"/><xf numFmtId="170"/></cellXfs></styleSheet>',
        )
    return path


def _data(tmp_path, rows, corrections=()):
    for name, fields, body in (
        ("stations.csv", FIELDS, rows),
        ("station_corrections.csv", ["station_code", "column", "sheet_value", "value", "why"], corrections),
    ):  # fmt: skip
        with (tmp_path / name).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields, restval="")
            w.writeheader()
            w.writerows(body)
    return tmp_path


def _held(code, **kw):
    return {"station_code": code, "source": rsi.SHEET_SOURCE, "status": "active"} | kw


def _run(tmp_path, info, names=(), rows=(), corrections=(), write=True):
    data = _data(tmp_path, rows, corrections)
    book = _sheet(tmp_path / "s.xlsx", info, names)
    rsi.main([str(book), "--data", str(data), *(["--write"] if write else [])])
    return {r["station_code"]: r for r in rsi.load(data / "stations.csv")}


def test_a_site_is_updated_added_and_never_blanked(tmp_path, capsys):
    out = _run(
        tmp_path,
        info=[
            _site(
                "AAAA", latitude=12.5, longitude=121.25, city_municipality="Newtown", province="-"
            ),
            _site("BBBB", address_line_1="School", city_municipality="Town", province="Prov"),
            [*_site("CCCC")[:2], "Campaign", *_site("CCCC")[3:]],
        ],
        rows=[_held("AAAA", municipality="Oldtown", province="Kept"), _held("ZZZZ", name="Gone")],
    )
    assert (out["AAAA"]["latitude"], out["AAAA"]["longitude"]) == ("12.5000000", "121.2500000")
    assert (out["AAAA"]["municipality"], out["AAAA"]["province"]) == ("Newtown", "Kept")
    assert out["BBBB"]["name"] == "School, Town, Prov"
    assert out["ZZZZ"]["name"] == "Gone"
    assert "CCCC" not in out
    said = capsys.readouterr().out
    assert "AAAA municipality: Oldtown -> Newtown" in said
    assert "AAAA province: Kept" in said
    assert "ZZZZ: the whole row" in said


def test_nothing_is_written_without_write(tmp_path):
    held = [_held("AAAA", municipality="Oldtown")]
    out = _run(tmp_path, [_site("AAAA", city_municipality="Newtown")], rows=held, write=False)
    assert out["AAAA"]["municipality"] == "Oldtown"


def test_a_row_from_another_source_stays_as_it_is(tmp_path):
    rows = [_held("AAAA", source="other", municipality="Theirs")]
    assert _run(tmp_path, [_site("AAAA", city_municipality="Ours")], rows=rows)["AAAA"][
        "municipality"
    ] == "Theirs"  # fmt: skip


def test_dates_keep_the_precision_someone_typed(tmp_path):
    out = _run(
        tmp_path,
        info=[
            _site("AAAA", installation_date=43000, last_visit="Sep 28, 2017"),
            _site("BBBB", installation_date=(45658, MONTH), last_visit="2013 (?)"),
            _site("CCCC", installation_date=2017),
        ],
        names=[["AAAA", "", (41579, MONTH)], ["BBBB", "", 2017.0], ["CCCC", "", 43000]],
        rows=[_held("AAAA")],
    )
    assert (out["AAAA"]["date_installed"], out["AAAA"]["last_visit"]) == (
        "2017-09-22",
        "2017-09-28",
    )
    assert [out[c]["date_installed"] for c in ("BBBB", "CCCC")] == ["", ""]
    assert out["BBBB"]["last_visit"] == ""
    assert [out[c]["period_constructed_raw"] for c in ("AAAA", "BBBB", "CCCC")] == [
        "November 2013", "2017", "September 22, 2017",
    ]  # fmt: skip


def test_a_date_typed_as_text_or_with_a_time_keeps_its_day(tmp_path, monkeypatch):
    out = _run(
        tmp_path,
        info=[_site("AAAA", last_visit=43000.75)],
        names=[["AAAA", "", 43000.5]],
        rows=[_held("BBBB")],
    )
    assert out["AAAA"]["last_visit"] == "2017-09-22"
    assert out["AAAA"]["period_constructed_raw"] == "September 22, 2017"
    # Every cell, text included, in the month-and-year style.
    monkeypatch.setattr(rsi, "_month_styles", lambda z: {0})
    out = _run(tmp_path, [_site("AAAA", last_visit="Sep 28, 2017")], rows=[_held("BBBB")])
    assert out["AAAA"]["last_visit"] == "2017-09-28"


def test_a_built_name_a_dash_or_half_a_position_replaces_nothing(tmp_path, capsys):
    held = {"latitude": "1.0000000", "longitude": "2.0000000", "name": "Long name"}
    out = _run(
        tmp_path,
        info=[
            _site("AAAA", address_line_1="School", latitude=12.5, longitude="121.25 E"),
            _site("BBBB", address_line_1="-", city_municipality="Town"),
            _site("CCCC", address_line_1="Hall", city_municipality="-", province="Prov"),
        ],
        names=[["BBBB", "-", "-"]],
        rows=[_held("AAAA", **held), _held("BBBB", name="Held", period_constructed_raw="2017")],
    )
    assert {k: out["AAAA"][k] for k in held} == held
    assert (out["BBBB"]["name"], out["BBBB"]["period_constructed_raw"]) == ("Held", "2017")
    assert out["CCCC"]["name"] == "Hall, Prov"
    assert "AAAA name: Long name (the sheet's address gives School)" in capsys.readouterr().out


def test_a_failed_formula_replaces_nothing(tmp_path, capsys):
    out = _run(tmp_path, [_site("AAAA", region="#N/A")], rows=[_held("AAAA", region="Kept")])
    assert out["AAAA"]["region"] == "Kept"
    assert "AAAA region: Kept" in capsys.readouterr().out


def test_a_correction_replaces_the_sheets_known_error(tmp_path):
    fix = {"station_code": "AAAA", "column": "municipality", "sheet_value": "Twon", "value": "Town"}
    for says in ("Twon", "Town"):  # known error, and the sheet since corrected
        got = _run(tmp_path, [_site("AAAA", city_municipality=says)], (), [_held("AAAA")], [fix])
        assert got["AAAA"]["municipality"] == "Town"


@pytest.mark.parametrize(
    "info, corrections, why",
    [
        ([("AAAA", "Elsewhere")], [("AAAA", "Twon")], "Decide again"),
        ([("AAAA", "Town")], [("BBBB", "Twon")], "no BBBB municipality"),
        ([("AAAA", "Town"), ("AAAA", "Town")], [], "twice"),
    ],
)
def test_it_stops_rather_than_guess(tmp_path, info, corrections, why):
    fixes = [
        {"station_code": c, "column": "municipality", "sheet_value": v, "value": "Town"}
        for c, v in corrections
    ]
    sites = [_site(c, city_municipality=m) for c, m in info]
    with pytest.raises(SystemExit, match=why):
        _run(tmp_path, sites, (), [_held("AAAA")], fixes)


def test_a_missing_column_or_tab_stops_the_run(tmp_path):
    with pytest.raises(SystemExit, match="no column needed"):
        rsi.table([["a"], ["1"]], {"needed"}, "T")
    with pytest.raises(SystemExit, match="no tab 'Other'"):
        rsi.read_tab(_sheet(tmp_path / "s.xlsx", [], []), "Other")
