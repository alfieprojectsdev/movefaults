"""station_files: a campaign's STA, BLQ, ATL and CRD read the way Bernese reads them.

Every case here is synthetic (station_fixtures.sta_text builds TYPE 002 rows in
Bernese's fixed columns), except the one test that reads the LUZON capture
already in config/bernese, which skips where that file is absent.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from bernese_workflow import station_files as sf
from pogf_geodetic_suite.qc.completeness import Coverage

from .station_fixtures import abb_text, atl_text, renaming_row, sta_text

REPO = Path(__file__).resolve().parents[3]
LUZON = REPO / "config" / "bernese" / "gpsuser52-luzon" / "STA"

T0 = "1980 01 06 00 00 00"
OPEN = "2099 12 31 00 00 00"


def _kinds(findings) -> list[tuple[str, str]]:
    return sorted((f.kind, f.station) for f in findings)


# --- STA TYPE 002 ---------------------------------------------------------------------------

# One station per defect, plus one healthy history. S01R is the gps3 case: a
# row left open to 2099, a second row duplicating a third, and a new receiver
# started while the first row was still open.
EVERY_CASE = [
    # S01R: open row, duplicate pair, new receiver while the open row runs
    ("S01R S01R", "2017 11 16 00 00 00", OPEN, "TRIMBLE NETR9"),
    ("S01R S01R", "2017 11 16 00 00 00", "2025 04 14 23 59 59", "TRIMBLE NETR9"),
    ("S01R S01R", "2017 11 16 00 00 00", "2025 04 14 23 59 59", "TRIMBLE NETR9"),
    ("S01R S01R", "2025 04 15 00 00 00", OPEN, "TRIMBLE ALLOY"),
    # OVLP: two closed windows that share a day
    ("OVLP OVLP", T0, "2021 11 23 23 59 59"),
    ("OVLP OVLP", "2021 11 23 00 00 00", OPEN),
    # REVS: FROM after its own TO
    ("REVS REVS", "2020 05 01 00 00 00", "2019 05 01 00 00 00"),
    # GOOD: the IGS convention, each end exactly the next start
    ("GOOD 12345M001", T0, "2012 07 25 00 00 00"),
    ("GOOD 12345M001", "2012 07 25 00 00 00", "2021 01 25 00 30 00", "TRIMBLE NETR9"),
    ("GOOD 12345M001", "2021 01 25 00 30 00", "", "TRIMBLE ALLOY"),
]


@pytest.mark.parametrize("newline", ["\r\n", "\n"], ids=["CRLF", "LF"])
def test_each_sta_defect_is_found_and_the_igs_convention_is_not(newline):
    findings = sf.check_sta(sta_text(EVERY_CASE, newline), "X.STA")
    assert _kinds(findings) == [
        ("sta_duplicate", "S01R S01R"),
        ("sta_open_then_later", "S01R S01R"),
        ("sta_overlap", "OVLP OVLP"),
        ("sta_overlap", "S01R S01R"),  # the open row against each of the duplicates,
        ("sta_overlap", "S01R S01R"),  # which start the same day
        ("sta_reversed", "REVS REVS"),
    ]
    by_kind = {f.kind: f for f in findings}
    # Line numbers are the file's, so the row can be found in an editor.
    assert by_kind["sta_duplicate"].detail == "line 14 repeats line 13 exactly"
    assert "line 12 is open (TO 2099 12 31 00 00 00) but line 15 starts 2025 04 15" in str(
        by_kind["sta_open_then_later"]
    )
    assert all(f.blocking for f in findings if f.kind != "sta_reversed")
    assert not by_kind["sta_reversed"].blocking


def test_crlf_and_lf_give_identical_findings():
    """CRLF is what real files carry. Reading must not depend on it, and the
    row text a duplicate is compared on must not carry the \\r."""
    crlf = sf.check_sta(sta_text(EVERY_CASE, "\r\n"), "X.STA")
    lf = sf.check_sta(sta_text(EVERY_CASE, "\n"), "X.STA")
    assert [str(f) for f in crlf] == [str(f) for f in lf]
    assert not any("\r" in str(f) for f in crlf)


def test_an_end_equal_to_the_next_start_is_not_an_overlap():
    rows = [
        ("AIRA 21742S001", T0, "2012 07 25 00 00 00"),
        ("AIRA 21742S001", "2012 07 25 00 00 00", "", "TRIMBLE NETR9"),
    ]
    assert sf.check_sta(sta_text(rows, "\r\n"), "X.STA") == []


def test_one_second_of_overlap_is_an_overlap():
    """The boundary test above could pass because nothing is ever flagged.
    One second earlier must be."""
    rows = [
        ("AIRA 21742S001", T0, "2012 07 25 00 00 00"),
        ("AIRA 21742S001", "2012 07 24 23 59 59", "", "TRIMBLE NETR9"),
    ]
    assert _kinds(sf.check_sta(sta_text(rows), "X.STA")) == [("sta_overlap", "AIRA 21742S001")]


def test_a_blank_to_followed_by_a_later_row_is_open_too():
    rows = [("PIMO PIMO", T0, ""), ("PIMO PIMO", "2024 01 01 00 00 00", "", "TRIMBLE ALLOY")]
    assert _kinds(sf.check_sta(sta_text(rows), "X.STA")) == [("sta_open_then_later", "PIMO PIMO")]


def test_stations_are_keyed_on_the_full_name_not_the_code():
    """BILI BILI and BILI 12363M001 are two stations: both open is no overlap."""
    rows = [("BILI BILI", T0, OPEN), ("BILI 12363M001", T0, OPEN)]
    assert sf.check_sta(sta_text(rows), "X.STA") == []


def test_an_unreadable_date_is_reported_not_read_as_open():
    """_sta_time gives None for a date that does not parse, the same as for a
    blank one. Read as open, hour 24 would invent an overlap or hide one."""
    rows = [("HR24 HR24", T0, "2099 12 31 24 00 00")]
    (f,) = sf.check_sta(sta_text(rows), "X.STA")
    assert f.kind == "sta_bad_date" and "TO '2099 12 31 24 00 00'" in f.detail
    assert not f.blocking


def test_a_station_file_with_no_rows_is_a_finding_not_a_pass():
    (f,) = sf.check_sta(sta_text([]), "X.STA")
    assert f.kind == "sta_empty" and f.blocking


def test_the_luzon_capture_reproduces_s01r_and_three_more():
    """The 5.2 LUZON capture in config/bernese is the file the gps3 scan read.
    Pinned here because it is the real layout, CRLF and all; if the capture is
    ever corrected, this test should change with it."""
    sta = LUZON / "LUZON.STA"
    if not sta.is_file():
        pytest.skip("LUZON capture not in this checkout")
    findings = sf.check_sta(sf.read_text(sta), "LUZON.STA")
    assert sorted({f.station for f in findings}) == [
        "BTUN BTUN",
        "S01R S01R",
        "SNFO SNFO",
        "SPAB SPAB",
    ]
    s01r = _kinds(f for f in findings if f.station == "S01R S01R")
    assert s01r == [
        ("sta_duplicate", "S01R S01R"),
        ("sta_open_then_later", "S01R S01R"),
        ("sta_overlap", "S01R S01R"),
        ("sta_overlap", "S01R S01R"),
    ]
    # AIRA's history has an end equal to the next start (2012 07 25): clean.
    assert not any(f.station.startswith("AIRA") for f in findings)


# --- BLQ ------------------------------------------------------------------------------------

BLQ_DATA = "  .01857 .00725 .00385 .00179 .00805 .00787 .00267 .00170 .00125 .00058 .00057"


def _blq_block(code: str, named: str | None = None) -> list[str]:
    """A block as OLMPP writes it: header, two comment lines, the name line
    GTOCNL checks (``named`` when it names another station), six data rows."""
    return [
        f"  {code}               {code}",
        "$$ FES2004_PP ID: 2026-08-06 03:48:24",
        "$$",
        f"$$ {named or code},                      RADI TANG  lon/lat:  127.3745   36.3994",
        *[BLQ_DATA] * 6,
    ]


def _blq(*sections: list[str], newline: str = "\r\n") -> str:
    lines = ["$$ Ocean loading displacement", "$$"]
    for i, codes in enumerate(sections):
        if i:
            lines.append("$$ END TABLE")
        for code in codes:
            lines += _blq_block(code)
    return newline.join(lines) + newline


def test_a_block_after_end_table_is_read():
    """GTOCNL reads past `$$ END TABLE`: PHSUP 2026 DOY 230 rerun with AGUS's
    block below the marker gave coordinates identical to production."""
    text = _blq(["AGUS", "PTAG"], ["CUSV", "PTAG"])
    assert sf.blq_status(text, "CUSV") == "ok"
    # PTAG's second block is the same as its first: nothing to report.
    assert sf.check_blq(text, "X.BLQ") == []


def test_a_later_block_with_other_coefficients_is_reported_as_never_read():
    """GTOCNL stops at the first block that matches, so an updated block
    appended below the old one does not take effect."""
    lines = _blq(["PTAG"], ["PTAG"]).split("\r\n")
    lines[17] = lines[17].replace(".01857", ".01858")  # the second block's first data row
    text = "\r\n".join(lines)
    (f,) = sf.check_blq(text, "X.BLQ")
    assert (f.kind, f.station, f.blocking) == ("blq_shadowed", "PTAG", False)
    assert f.detail.startswith("line 14: Bernese reads the block on line 3 first")
    # Spacing alone is not a difference.
    lines[17] = lines[17].replace(" .01858", "  .01857")
    assert sf.check_blq("\r\n".join(lines), "X.BLQ") == []


def test_a_blq_with_every_block_above_the_marker_is_clean():
    assert sf.check_blq(_blq(["AGUS", "CUSV"], []), "X.BLQ") == []


# --- ATL ------------------------------------------------------------------------------------


def _atl(*headers: str) -> str:
    body = "      0.2799      0.0188     -0.5784     -0.9437"
    return "".join(f"{h}\r\n{body}\r\n{body}\r\n{body}\r\n" for h in headers) + "\r\n"


def test_an_atl_header_that_is_not_the_sta_name_is_found():
    """check_atl names the stray header and never blocks: whether the run can
    read PTAG is check_atl_presence's question (tests below)."""
    names = {"PTAG": {"PTAG 22006M005"}, "AGUS": {"AGUS AGUS"}}
    text = _atl("PTAG", "AGUS AGUS", "ZIMM 14001M004")
    (f,) = sf.check_atl(text, "X.ATL", names)
    assert (f.kind, f.station, f.blocking) == ("atl_name", "PTAG", False)
    assert "header 'PTAG' is not the STA name 'PTAG 22006M005'" in f.detail


def test_an_atl_header_naming_another_crd_station_is_not_a_mismatch():
    """LUZON.ATL's BILI 12363M001 is the IGS fiducial; the STA has BILI BILI."""
    names = {"BILI": {"BILI BILI"}}
    text = _atl("BILI 12363M001", "BILI BILI")
    assert sf.check_atl(text, "X.ATL", names) != []  # without the CRD it cannot tell
    assert sf.check_atl(text, "X.ATL", names, other_stations=["BILI 12363M001"]) == []


# --- stations with RINEX ----------------------------------------------------------------------

CRD = (
    "                                                                 11-AUG-26 22:56\r\n"
    "LOCAL GEODETIC DATUM: IGS20             EPOCH: 2026-01-01 00:00:00\r\n"
    "\r\n"
    "NUM  STATION NAME           X (M)          Y (M)          Z (M)     FLAG\r\n"
    "\r\n"
    "  1  AGUS AGUS        -3442268.43853  5197451.98331  1343779.24890\r\n"
    "  2  PTAG             -3184318.48238  5291065.65065  1590418.29284    A\r\n"
)


def _coverage(by_day: dict[int, set[str]]) -> Coverage:
    cov = Coverage(year=2025)
    for doy, stations in by_day.items():
        for s in stations:
            cov.by_day[doy].add(s)
            cov.by_station[s].add(doy)
    return cov


def test_stations_with_rinex_missing_from_sta_crd_or_blq():
    sta = sta_text(
        [("AGUS AGUS", T0, OPEN), ("PTAG 22006M005", T0, OPEN), ("CUSV 21904S001", T0, OPEN)]
    )
    blq = _blq(["AGUS", "PTAG"], ["CUSV"])
    cov = _coverage({d: {"AGUS", "PTAG", "CUSV", "NEWS"} for d in (10, 11, 12, 20)})
    findings = sf.check_station_files(
        sta=("X.STA", sta), crd=("X.CRD", CRD), blq=("X.BLQ", blq), coverage=cov,
        days=[10, 11, 12],  # DOY 020 is not being run
    )  # fmt: skip
    got = {(f.kind, f.station): f.detail for f in findings if f.kind.startswith("missing")}
    assert got == {
        ("missing_sta", "NEWS"): "RINEX on DOY 010-012 but no TYPE 002 row",
        ("missing_crd", "NEWS"): "RINEX on DOY 010-012 but absent",
        ("missing_blq", "NEWS"): "RINEX on DOY 010-012 but absent",
        ("missing_crd", "CUSV"): "RINEX on DOY 010-012 but absent",
        # In the CRD by code, under a name Bernese will not look up.
        ("missing_crd", "PTAG"): "RINEX on DOY 010-012 but CRD names 'PTAG', "
        "STA names 'PTAG 22006M005'",
    }
    assert all(f.blocking for f in findings)
    assert [f.file for f in findings if f.station == "NEWS"] == ["X.STA", "X.CRD", "X.BLQ"]


def _windows(sta, cov, days):
    findings = sf.check_station_files(sta=("X.STA", sta), coverage=cov, days=days, year=2025)
    return {(f.kind, f.station): (f.detail, f.blocking) for f in findings if "window" in f.kind}


def test_rinex_on_a_day_no_sta_row_covers_blocks():
    # BLNA's shape: last row closed years before the data; MILA's: the row
    # starts after the first days with data.
    sta = sta_text(
        [
            ("BLNA BLNA", T0, "2020 11 25 00 00 00"),
            ("MILA MILA", T0, "2016 01 01 00 00 00"),
            ("MILA MILA", "2025 01 17 00 00 00", OPEN),
            ("GOOD GOOD", T0, OPEN),
        ]
    )
    cov = _coverage({d: {"BLNA", "MILA", "GOOD"} for d in range(9, 20)})
    got = _windows(sta, cov, range(9, 20))
    assert got == {
        ("sta_no_window", "BLNA"): (
            "RINEX on DOY 009-019 but no TYPE 002 row covers those days", True),
        ("sta_no_window", "MILA"): (
            "RINEX on DOY 009-016 but no TYPE 002 row covers those days", True),
    }  # fmt: skip


def test_rows_meeting_mid_day_cover_it_and_a_gap_mid_day_only_warns():
    sta = sta_text(
        [
            # equipment change at noon, the IGS convention: the day is covered
            ("SWAP SWAP", T0, "2025 01 10 12 00 00"),
            ("SWAP SWAP", "2025 01 10 12 00 00", OPEN),
            # six hours of DOY 010 with no row
            ("HOLE HOLE", T0, "2025 01 10 06 00 00"),
            ("HOLE HOLE", "2025 01 10 12 00 00", OPEN),
        ]
    )
    got = _windows(sta, _coverage({10: {"SWAP", "HOLE"}}), [10])
    assert got == {
        ("sta_part_window", "HOLE"): (
            "RINEX on DOY 010 but TYPE 002 rows cover only part of each day (warning only)",
            False),
    }  # fmt: skip


def test_a_row_closed_at_23_59_59_covers_its_day():
    # LUZON.STA's convention: close at 23:59:59, open the next row at 00:00:00.
    sta = sta_text(
        [
            ("ANTP ANTP", T0, "2025 01 10 23 59 59"),
            ("ANTP ANTP", "2025 01 11 00 00 00", OPEN),
            ("LAST LAST", T0, "2025 01 10 23 59 59"),
        ]
    )
    cov = _coverage({d: {"ANTP", "LAST"} for d in (10, 11)})
    assert _windows(sta, cov, [10, 11]) == {
        ("sta_no_window", "LAST"): (
            "RINEX on DOY 011 but no TYPE 002 row covers those days", True),
    }  # fmt: skip


def test_a_station_absent_from_the_sta_is_missing_sta_not_a_window_finding():
    sta = sta_text([("GOOD GOOD", T0, OPEN)])
    findings = sf.check_station_files(
        sta=("X.STA", sta), coverage=_coverage({5: {"NEWS"}}), days=[5], year=2025
    )
    assert _kinds(findings) == [("missing_sta", "NEWS")]


def test_days_not_being_run_are_not_checked_for_a_window():
    sta = sta_text([("ENDS ENDS", T0, "2025 01 15 00 00 00")])
    cov = _coverage({d: {"ENDS"} for d in (10, 20)})
    assert _windows(sta, cov, [10]) == {}


def test_a_blq_block_indented_one_column_is_named_as_such():
    sta = sta_text([("CALU CALU", T0, OPEN)])
    blq = _blq(["AGUS"], []).replace("$$ Ocean", " CALU               CALU\r\n$$ Ocean")
    (f,) = sf.check_station_files(
        sta=("X.STA", sta), blq=("X.BLQ", blq), coverage=_coverage({5: {"CALU"}}), days=[5]
    )
    assert (f.kind, f.detail) == ("missing_blq", "RINEX on DOY 005 but indented 1 column")


# --- the command line -----------------------------------------------------------------------


def test_the_cli_prints_findings_and_never_rewrites_a_file(tmp_path: Path, capsys):
    paths = {
        "sta": tmp_path / "X.STA",
        "blq": tmp_path / "X.BLQ",
        "atl": tmp_path / "X.ATL",
        "crd": tmp_path / "X.CRD",
    }
    paths["sta"].write_bytes(sta_text(EVERY_CASE, "\r\n").encode("ascii"))
    paths["blq"].write_bytes(_blq(["AGUS"], ["CUSV"]).encode("ascii"))
    paths["atl"].write_bytes(_atl("OVLP").encode("ascii"))
    paths["crd"].write_bytes(CRD.encode("ascii"))
    before = {k: (p.read_bytes(), p.stat().st_mtime_ns) for k, p in paths.items()}

    argv = [a for k, p in paths.items() for a in (f"--{k}", str(p))]
    assert sf.main(argv) == 1
    out = capsys.readouterr().out
    assert "PROBLEM: X.STA: S01R S01R: line 14 repeats line 13 exactly" in out
    assert "X.BLQ: CUSV" not in out  # after END TABLE, and read
    # No --rinex-dir: a station with no full-name ATL block blocks, as overlaps
    # do, and the bare header is its reason rather than a second finding.
    assert "PROBLEM: X.ATL: OVLP: no block under the STA name: header 'OVLP' != 'OVLP OVLP'" in out
    assert "is not the STA name 'OVLP OVLP'" not in out
    after = {k: (p.read_bytes(), p.stat().st_mtime_ns) for k, p in paths.items()}
    assert after == before, "a check must not touch the files it reads (CRLF included)"


def test_the_cli_exits_0_on_clean_files(tmp_path: Path, capsys):
    sta = tmp_path / "X.STA"
    sta.write_text(sta_text([("AGUS AGUS", T0, OPEN)]))
    assert sf.main(["--sta", str(sta)]) == 0
    assert "0 problem(s), 0 warning(s)" in capsys.readouterr().out


# --- review round ---------------------------------------------------------------------------


def test_a_0x85_byte_does_not_split_a_row(tmp_path: Path):
    """read_text decodes latin-1, where cp1252's ellipsis 0x85 becomes U+0085,
    and str.splitlines() breaks a line there. In a description column (past
    column 141) that shifts every later line number, so findings point at the
    wrong row; in a serial-number column (before 141) the row is dropped and
    its overlap goes unreported."""
    rows = [("NEL1 NEL1", T0, OPEN), ("NEL1 NEL1", "2024 01 01 00 00 00", "", "TRIMBLE ALLOY")]
    text = sta_text(rows, "\r\n")
    described = text.replace("    0.0000\r\n", "    0.0000  Brgy. Sto. Ni\x85o\r\n", 1)
    serial = text.replace(
        "LEICA GR50" + " " * 12 + " " * 20, "LEICA GR50" + " " * 12 + "12\x85" + " " * 17, 1
    )
    for variant in (described, serial):
        assert variant.count("\x85") == 1
        path = tmp_path / "X.STA"
        path.write_bytes(variant.encode("latin-1"))
        (f,) = sf.check_sta(sf.read_text(path), "X.STA")
        assert f.kind == "sta_open_then_later"
        assert f.detail.startswith("line 12 is open") and "but line 13 starts" in f.detail


def test_a_rinex_dir_that_does_not_exist_is_an_error_not_a_clean_scan(tmp_path: Path, capsys):
    sta = tmp_path / "X.STA"
    sta.write_text(sta_text([("AGUS AGUS", T0, OPEN)]))
    with pytest.raises(SystemExit) as e:
        sf.main(["--sta", str(sta), "--rinex-dir", str(tmp_path / "typo"), "--year", "2025"])
    assert e.value.code == 2
    assert "is not a directory" in capsys.readouterr().err


def test_an_empty_sta_is_one_finding_not_one_per_station():
    cov = _coverage({5: {"AGUS", "PTAG", "CUSV"}})
    findings = sf.check_station_files(sta=("X.STA", sta_text([])), coverage=cov, days=[5])
    assert _kinds(findings) == [("sta_empty", "-")]


def test_an_open_row_followed_by_several_is_one_finding_at_the_first_start():
    """PHNAT.STA's BTUN: one row open to 2099 and three later rows. Closing it at
    the first later start ends all three overlaps; a finding per later row would
    also advise closing it at the second and the third."""
    rows = [
        ("BTUN BTUN", T0, OPEN),
        ("BTUN BTUN", "2016 08 26 00 00 00", "2017 04 17 23 59 59", "TRIMBLE NETR9"),
        ("BTUN BTUN", "2017 04 18 00 00 00", "2019 08 19 23 59 59", "TRIMBLE ALLOY"),
        ("BTUN BTUN", "2019 08 20 00 00 00", OPEN, "LEICA GR50"),
    ]
    (f,) = sf.check_sta(sta_text(rows), "X.STA")
    assert f.kind == "sta_open_then_later" and f.blocking
    assert "but line 13 starts 2016 08 26 00 00 00; close line 12 there" in f.detail


def test_a_blq_header_with_an_underscore_name_is_read():
    """PHNAT.BLQ heads LORE and MONT as `  LORE_LORE` (OLMPP's form), and
    PHREF's GPSEST read both from it without a NOT FOUND."""
    text = (
        _blq(["AGUS"], [])
        .replace("  AGUS               AGUS", "  LORE_LORE")
        .replace("$$ AGUS,", "$$ LORE LORE,")  # PHNAT.BLQ line 920
    )
    assert sf.blq_status(text, "LORE") == "ok"
    assert sf.check_blq(text + "$$ END TABLE\r\n  MONT_MONT\r\n", "X.BLQ")[0].station == "MONT"


def _blq_with(*blocks: list[str]) -> str:
    lines = ["$$ Ocean loading displacement", "$$"]
    for b in blocks:
        lines += b
    return "\r\n".join(lines) + "\r\n"


# PHSUP 2026 DOY 230: DAE2's block was DAEJ's with the header changed, its name
# line still `$$ DAEJ,`; GTOCNL skipped it and stopped with NOT FOUND for DAE2.
COPIED = _blq_with(_blq_block("DAEJ"), _blq_block("DAE2", named="DAEJ"))


def test_a_block_whose_name_line_names_another_station_is_not_read():
    assert sf.blq_status(COPIED, "DAEJ") == "ok"
    assert sf.blq_status(COPIED, "DAE2") == (
        "the name line under its header (line 16) names 'DAEJ'"
    )
    (f,) = sf.check_blq(COPIED, "X.BLQ")
    assert (f.kind, f.station, f.blocking) == ("blq_name_line", "DAE2", False)
    assert f.detail.startswith("the name line under its header (line 16) names 'DAEJ', so Bernese")


def test_a_misnamed_block_blocks_a_station_with_data_once():
    sta = sta_text([("DAE2 23902M003", T0, OPEN), ("DAEJ 23902M002", T0, OPEN)])
    findings = sf.check_station_files(
        sta=("X.STA", sta), blq=("X.BLQ", COPIED), coverage=_coverage({5: {"DAE2"}}), days=[5]
    )
    (f,) = findings
    assert (f.kind, f.station, f.blocking) == ("missing_blq", "DAE2", True)
    assert f.detail == "RINEX on DOY 005 but the name line under its header (line 16) names 'DAEJ'"


def test_a_misnamed_block_for_a_station_without_data_only_warns():
    sta = sta_text([("DAE2 23902M003", T0, OPEN), ("DAEJ 23902M002", T0, OPEN)])
    findings = sf.check_station_files(
        sta=("X.STA", sta), blq=("X.BLQ", COPIED), coverage=_coverage({5: {"DAEJ"}}), days=[5]
    )
    assert [(f.kind, f.station, f.blocking) for f in findings] == [("blq_name_line", "DAE2", False)]


def test_a_correct_block_after_a_misnamed_one_is_read():
    text = _blq_with(_blq_block("DAE2", named="DAEJ"), _blq_block("DAE2"))
    assert sf.blq_status(text, "DAE2") == "ok"


def test_a_name_line_with_the_rest_of_the_station_name_is_read():
    """GTOCNL's other match: code + columns 3-12 of the name line = the
    station's 14-character name."""
    block = _blq_block("DAE2")
    block[3] = "$$ 23902M003   RADI TANG"
    text = _blq_with(block)
    assert sf.blq_status(text, "DAE2") != "ok"
    assert sf.blq_status(text, "DAE2", ["DAE2 23902M003"]) == "ok"
    assert sf.check_blq(text, "X.BLQ", {"DAE2": {"DAE2 23902M003"}}) == []


def test_a_correct_block_after_the_marker_is_read_after_a_misnamed_one():
    """The block above the marker is misnamed; GTOCNL reads on past the marker."""
    text = _blq_with(_blq_block("DAE2", named="DAEJ"), ["$$ END TABLE"], _blq_block("DAE2"))
    assert sf.blq_status(text, "DAE2") == "ok"
    (f,) = sf.check_blq(text, "X.BLQ")
    assert (f.kind, f.station, f.blocking) == ("blq_name_line", "DAE2", False)


def test_a_third_line_that_is_not_a_name_line_is_described_as_such():
    block = _blq_block("DAE2")
    del block[1:3]  # one comment line short: the third line is data
    text = _blq_with(block)
    assert "is not a `$$ <name>,` line" in sf.blq_status(text, "DAE2")


def test_without_a_datapool_scan_a_station_with_only_a_misnamed_block_blocks():
    """The ATL and ABB rule: with no scan, every STA station Bernese cannot read
    blocks. A misnamed block for a code outside the STA stays a warning."""
    sta = sta_text([("DAE2 23902M003", T0, OPEN)])
    text = _blq_with(
        _blq_block("DAE2", named="DAEJ"),
        _blq_block("DAE2", named="DAEJ"),  # a second copy: still one finding
        _blq_block("XXXX", named="YYYY"),
    )
    findings = sf.check_station_files(sta=("X.STA", sta), blq=("X.BLQ", text))
    assert sorted((f.kind, f.station, f.blocking) for f in findings) == [
        ("blq_name_line", "-", False),
        ("blq_name_line", "DAE2", True),
    ]
    assert next(f for f in findings if f.station == "-").detail.endswith(": XXXX")


def test_the_name_line_is_read_as_gtocnl_reads_it():
    """GTOCNL skips two lines whatever they hold, and its A10 read pads a short
    line with blanks: a blank comment line is fine, and for a bare STA name
    (`PTAG`, the PGN set) a bare `$$` name line completes the name."""
    blank_comment = _blq_block("DAE2")
    blank_comment[1] = ""
    assert sf.blq_status(_blq_with(blank_comment), "DAE2") == "ok"
    bare = _blq_block("PTAG")
    bare[3] = "$$"
    assert sf.blq_status(_blq_with(bare), "PTAG", ["PTAG"]) == "ok"
    assert sf.blq_status(_blq_with(bare), "PTAG", ["PTAG 22006M005"]) != "ok"


def test_a_header_line_duplicated_by_a_copy_is_not_read():
    """GTOCNL takes the first header, reads its third line below (a comment
    here), fails, and reads on after it: the second header is never seen."""
    block = _blq_block("DAE2")
    text = _blq_with([block[0], *block])
    assert sf.blq_status(text, "DAE2") != "ok"
    assert [f.station for f in sf.check_blq(text, "X.BLQ")] == ["DAE2"]


def test_a_block_cut_short_by_the_end_of_the_file_is_described_as_such():
    assert sf.blq_status("  DAE2\n$$ a\n$$ b\n", "DAE2") == (
        "the block headed on line 1 has no name line: it ends too soon"
    )


def test_a_name_line_without_a_blank_after_the_dollars_is_not_read_as_a_code():
    status = sf.blq_status("  DAE2\n$$ a\n$$ b\n$$DAEJ,\n", "DAE2")
    assert "is not a `$$ <name>,` line" in status


def test_a_misnamed_block_beside_an_indented_one_names_both():
    text = _blq_with(_blq_block("DAE2", named="DAEJ"), [" DAE2               DAE2"])
    assert sf.blq_status(text, "DAE2").endswith("; another block is indented 1 column")


def test_a_block_cut_short_by_the_marker_is_described_as_such():
    text = _blq_with(_blq_block("DAE2")[:2], ["$$ END TABLE"])
    assert sf.blq_status(text, "DAE2") == (
        "the block headed on line 3 has no name line: it ends too soon"
    )


def test_the_marker_between_a_header_and_its_name_line_is_read_past():
    """GTOCNL reads `$$ END TABLE` as a comment like any other: the name line
    is still the third line below the header."""
    block = _blq_block("AGUS")
    text = _blq_with([block[0], "$$ END TABLE", *block[2:]])
    assert sf.blq_status(text, "AGUS") == "ok"


def test_an_overlap_blocks_only_a_station_with_data_over_the_days_to_run() -> None:
    """LUZON 2026 solved 31/31 with BTUN, SNFO and SPAB overlaps in its STA; S01R's blocked.

    S01R's open row overlaps 2025-04-15 onward and S01R has RINEX in the run:
    it blocks. OVLP's overlap ended in 2021: warning. S01R in a run where it
    has no data: warning. No days to run at all: nothing can be affected.
    """
    sta = ("T.STA", sta_text(EVERY_CASE))

    def blocking(cov: dict[int, set[str]], days: list[int], year: int = 2025) -> set[str]:
        c = _coverage(cov)
        found = sf.check_station_files(sta=sta, coverage=c, days=days, year=year)
        return {f.station for f in found if f.blocking and f.kind.startswith("sta_")}

    assert blocking({152: {"S01R", "OVLP"}}, [152]) == {"S01R S01R"}
    assert blocking({152: {"OVLP"}}, [152]) == set()
    assert blocking({}, []) == set()
    # Without a datapool scan, every overlap still blocks (the CLI with no --rinex-dir).
    unscoped = sf.check_station_files(sta=sta, days=[152], year=2025)
    assert {f.station for f in unscoped if f.blocking} >= {"S01R S01R", "OVLP OVLP"}
    # A warning says why it is not blocking.
    c = _coverage({152: {"OVLP"}})
    ovlp = [
        f
        for f in sf.check_station_files(sta=sta, coverage=c, days=[152], year=2025)
        if f.station == "OVLP OVLP"
    ]
    assert ovlp and all("warning only" in f.detail for f in ovlp)


# --- ATL and ABB presence ---------------------------------------------------------------------

PRESENCE_STA = [
    ("AGUS AGUS", T0, OPEN),
    ("PTAG 22006M005", T0, OPEN),
    ("IDLE IDLE", T0, OPEN),  # in the STA, no RINEX in the run
]
NEWLINES = pytest.mark.parametrize("newline", ["\r\n", "\n"], ids=["CRLF", "LF"])


def _presence(newline, atl=None, abb=None, coverage=True):
    cov = _coverage({d: {"AGUS", "PTAG"} for d in (10, 11)}) if coverage else None
    return sf.check_station_files(
        sta=("X.STA", sta_text(PRESENCE_STA, newline)),
        atl=None if atl is None else ("X.ATL", atl_text(atl, newline)),
        abb=None if abb is None else ("X.ABB", abb_text(abb, newline)),
        coverage=cov,
        days=[10, 11],
        year=2025,
    )


@NEWLINES
def test_a_station_with_data_and_no_atl_block_blocks(newline):
    findings = _presence(newline, atl=["AGUS AGUS", "IDLE IDLE"])
    (f,) = [f for f in findings if f.blocking]
    assert (f.file, f.kind, f.station) == ("X.ATL", "missing_atl", "PTAG")
    assert f.detail == "RINEX on DOY 010-011 but absent"


@NEWLINES
def test_the_same_station_without_data_only_warns(newline):
    findings = _presence(newline, atl=["AGUS AGUS", "PTAG 22006M005"])
    (f,) = findings
    assert (f.kind, f.station, f.blocking) == ("missing_atl", "-", False)
    assert f.detail.endswith("(warning only): IDLE")


@NEWLINES
def test_a_full_name_mismatch_blocks_with_the_header_as_its_reason(newline):
    """The PHNAT.ATL of 2026-09-30: `PTAG` where GTATML looks up
    `PTAG 22006M005`, NOT FOUND at GPSEDT_P."""
    findings = _presence(newline, atl=["AGUS AGUS", "PTAG", "IDLE IDLE"])
    (f,) = findings
    assert (f.kind, f.station, f.blocking) == ("missing_atl", "PTAG", True)
    assert f.detail == "RINEX on DOY 010-011 but header 'PTAG' != 'PTAG 22006M005'"


RENAMED = [  # TYPE 001: marker OLDN renamed to the new name from 2025-01-12
    ("OLDN OLDN", T0, "2025 01 11 23 59 59", "OLDN*"),
    ("OLDN 99999M001", "2025 01 12 00 00 00", "", "OLDN*"),
]
RENAMED_ROWS = [
    ("OLDN OLDN", T0, "2025 01 11 23 59 59"),
    ("OLDN 99999M001", "2025 01 12 00 00 00", OPEN),
]


def _renamed(abb: list[str], days, renamings=RENAMED):
    return sf.check_station_files(
        sta=("X.STA", sta_text(RENAMED_ROWS, renamings=renamings)),
        abb=("X.ABB", abb_text(abb)),
        coverage=_coverage({d: {"OLDN"} for d in days}),
        days=days,
        year=2025,
    )


def test_a_renamed_station_needs_a_line_for_its_current_name():
    """RXOBV3 renames the marker through TYPE 001: after the rename only the
    new name will do, and a listed old name does not pass the station."""
    (f,) = _renamed(["OLDN OLDN"], [20])
    assert (f.kind, f.station, f.blocking) == ("missing_abb", "OLDN", True)
    assert f.detail == "RINEX on DOY 020 but no line for 'OLDN 99999M001'"


def test_a_rename_inside_the_run_blocks_only_the_days_after_it():
    (f,) = _renamed(["OLDN OLDN"], range(10, 16))
    assert f.detail == "RINEX on DOY 012-015 but no line for 'OLDN 99999M001'"
    (g,) = _renamed(["OLDN 99999M001"], range(10, 16))
    assert g.detail == "RINEX on DOY 010-011 but no line for 'OLDN OLDN'"
    assert _renamed(["OLDN OLDN", "OLDN 99999M001"], range(10, 16)) == []


def test_without_a_usable_renaming_one_listed_name_passes():
    """A TYPE 001 date that does not parse: the name cannot be told, so the
    check falls back to one listed name (sta_bad_date reports the date)."""
    bad = [("OLDN OLDN", T0, "2025 99 99 00 00 00", "OLDN*"), RENAMED[1]]
    assert _renamed(["OLDN OLDN"], [20], renamings=bad) == []


def test_overlapping_renamings_take_the_first_row_as_rxosta_does():
    """RXOSTA takes the first TYPE 001 row in file order that matches and
    overlaps the day; a listed second name does not help."""
    both = [("BILI 12363M001", T0, "", "BILI*"), ("BILI BILI", T0, "", "BILI*")]
    rows = [("BILI BILI", T0, OPEN), ("BILI 12363M001", T0, OPEN)]

    def check(abb):
        return sf.check_station_files(
            sta=("X.STA", sta_text(rows, renamings=both)),
            abb=("X.ABB", abb_text(abb)),
            coverage=_coverage({10: {"BILI"}}),
            days=[10],
            year=2025,
        )

    assert [f.detail for f in check(["BILI BILI"])] == [
        "RINEX on DOY 010 but no line for 'BILI 12363M001'"
    ]
    assert check(["BILI 12363M001"]) == []


def test_a_day_no_renaming_covers_is_its_own_problem():
    """Rows match but none overlaps DOY 13: RXOSTA reports the station not
    listed in TYPE 001, and R2S_GEN's TSTANAM ERROR stops the run."""
    gap = [RENAMED[0], ("OLDN 99999M001", "2025 01 15 00 00 00", "", "OLDN*")]
    (f,) = _renamed(["OLDN OLDN", "OLDN 99999M001"], [13], renamings=gap)
    assert (f.kind, f.blocking) == ("sta_no_rename", True)
    assert f.detail.startswith("RINEX on DOY 013 but no TYPE 001 row renames OLDN")


def test_blank_from_and_to_hold_every_day():
    assert _renamed(["OLDN 99999M001"], [20], renamings=[("OLDN 99999M001", "", "", "OLDN*")]) == []


@NEWLINES
def test_a_station_with_data_and_no_abb_line_blocks(newline):
    """PHSUP 2026 DOY 230: RXOBV3 stopped with `Station not found in
    abbreviation table` for DAE2 23902M003, reported here as a warning then."""
    findings = _presence(newline, abb=["AGUS AGUS"])
    (f,) = findings
    assert (f.file, f.kind, f.station, f.blocking) == ("X.ABB", "missing_abb", "PTAG", True)
    assert f.detail == "RINEX on DOY 010-011 but no line for 'PTAG 22006M005'"
    # A bare-code ABB line is not the station either: name_listed's rule.
    assert _presence(newline, abb=["AGUS AGUS", "PTAG"])[0].station == "PTAG"
    assert _presence(newline, abb=["AGUS AGUS", "PTAG 22006M005"]) == []


def test_a_stray_atl_header_beside_a_correct_block_only_warns():
    findings = _presence("\r\n", atl=["AGUS AGUS", "PTAG", "PTAG 22006M005", "IDLE IDLE"])
    (f,) = findings
    assert (f.kind, f.station, f.blocking) == ("atl_name", "PTAG", False)


def test_without_a_datapool_scan_every_station_missing_from_the_atl_or_abb_blocks():
    findings = _presence("\n", atl=["AGUS AGUS"], abb=["AGUS AGUS"], coverage=False)
    assert sorted((f.kind, f.station, f.blocking) for f in findings) == [
        ("missing_abb", "IDLE", True),
        ("missing_abb", "PTAG", True),
        ("missing_atl", "IDLE", True),
        ("missing_atl", "PTAG", True),
    ]


def test_a_code_with_two_sta_names_needs_a_block_under_one():
    rows = [("BILI BILI", T0, OPEN), ("BILI 12363M001", T0, OPEN)]
    findings = sf.check_station_files(
        sta=("X.STA", sta_text(rows)),
        atl=("X.ATL", atl_text(["BILI BILI"])),
        coverage=_coverage({10: {"BILI"}}),
        days=[10],
        year=2025,
    )
    assert findings == []


def test_the_luzon_capture_has_no_atl_or_abb_gaps():
    """All 151 STA names have a full-name ATL block and an ABB line."""
    if not (LUZON / "LUZON.ATL").is_file():
        pytest.skip("LUZON capture not in this checkout")
    findings = sf.check_station_files(
        sta=("LUZON.STA", sf.read_text(LUZON / "LUZON.STA")),
        atl=("LUZON.ATL", sf.read_text(LUZON / "LUZON.ATL")),
        abb=("LUZON.ABB", sf.read_text(LUZON / "LUZON.ABB")),
        crd=("LUZON.CRD", sf.read_text(LUZON / "LUZON.CRD")),
    )
    assert [f for f in findings if f.file in ("LUZON.ATL", "LUZON.ABB")] == []


# --- single-instant rows (FROM == TO) ---------------------------------------------------------


def test_a_single_instant_overlap_at_the_runs_first_midnight_blocks():
    """Two rows of one name valid only at 2025-04-15 00:00:00 (DOY 105), with
    RINEX that day. Their common window is that one instant; scoping must
    count it as inside DOY 105, not as ending where the run begins."""
    instant = "2025 04 15 00 00 00"
    rows = [("S01R S01R", instant, instant), ("S01R S01R", instant, instant, "TRIMBLE ALLOY")]
    findings = sf.check_station_files(
        sta=("X.STA", sta_text(rows)), coverage=_coverage({105: {"S01R"}}), days=[105], year=2025
    )
    (f,) = [f for f in findings if f.kind == "sta_overlap"]
    assert f.blocking, f
    # The day before is not touched by it.
    findings = sf.check_station_files(
        sta=("X.STA", sta_text(rows)), coverage=_coverage({104: {"S01R"}}), days=[104], year=2025
    )
    (f,) = [f for f in findings if f.kind == "sta_overlap"]
    assert not f.blocking, f


def test_an_open_row_then_a_later_single_instant_is_a_plain_overlap():
    """``sta_open_then_later`` advises closing the open row at the later row's
    FROM. For a single-instant row that advice does not clear the overlap:
    a row ending at an instant still overlaps a single-instant row there
    (``windows_overlap``). So report it as a plain overlap, and check that
    following the old advice really would have left one."""
    instant = "2025 04 15 00 00 00"
    rows = [
        ("S01R S01R", "2020 01 01 00 00 00", ""),
        ("S01R S01R", instant, instant, "TRIMBLE ALLOY"),
    ]
    assert _kinds(sf.check_sta(sta_text(rows), "X.STA")) == [("sta_overlap", "S01R S01R")]
    closed = [("S01R S01R", "2020 01 01 00 00 00", instant), rows[1]]
    assert _kinds(sf.check_sta(sta_text(closed), "X.STA")) == [("sta_overlap", "S01R S01R")]


def test_an_unreadable_date_after_the_row_that_covers_the_day_does_not_matter():
    """RXOSTA stops at the first row that covers the day, so a later row with a
    date that does not parse cannot change the name; nor can one whose FROM,
    which does parse, falls after the day."""
    later = [RENAMED[0], RENAMED[1], ("OLDN 99999M002", "2030 01 01 00 00 00", "2030 99 99 00 00 00", "OLDN*")]
    assert _kinds(_renamed(["OLDN OLDN"], [20], renamings=later)) == [("missing_abb", "OLDN")]
    first = [("OLDN 99999M002", "2030 01 01 00 00 00", "2030 99 99 00 00 00", "OLDN*"), *RENAMED]
    assert _kinds(_renamed(["OLDN OLDN"], [20], renamings=first)) == [("missing_abb", "OLDN")]
    assert _renamed(["OLDN 99999M001"], [20], renamings=first) == []


def test_without_rxostas_naming_any_listed_name_passes():
    """A PCF whose RXOBV3 names stations otherwise (STANAM MARKER_NAME, say):
    the name cannot be told from TYPE 001, so the check falls back."""
    findings = sf.check_station_files(
        sta=("X.STA", sta_text(RENAMED_ROWS, renamings=RENAMED)),
        abb=("X.ABB", abb_text(["OLDN OLDN"])),
        coverage=_coverage({20: {"OLDN"}}),
        days=[20],
        year=2025,
        rxosta_names=False,
    )
    assert findings == []


def test_an_empty_type001_section_leaves_every_day_unrenamed():
    """RXOSTA with no TYPE 001 rows finds no name for any file and, with
    TSTANAM ERROR, stops on the first: not the fallback of a STA with no
    section at all."""
    findings = sf.check_station_files(
        sta=("X.STA", sta_text(RENAMED_ROWS, type001_rows=True)),
        abb=("X.ABB", abb_text(["OLDN OLDN"])),
        coverage=_coverage({20: {"OLDN"}}),
        days=[20],
        year=2025,
    )
    assert _kinds(findings) == [("sta_no_rename", "OLDN")]


def test_a_day_no_renaming_covers_is_reported_without_an_abb():
    """RXOSTA's stop does not depend on the ABB, so neither does the finding."""
    gap = [RENAMED[0], ("OLDN 99999M001", "2025 01 15 00 00 00", "", "OLDN*")]
    (f,) = sf.check_station_files(
        sta=("X.STA", sta_text(RENAMED_ROWS, renamings=gap)),
        coverage=_coverage({13: {"OLDN"}}),
        days=[13],
        year=2025,
    )
    assert (f.file, f.kind, f.blocking) == ("X.STA", "sta_no_rename", True)


def test_without_tstanam_error_an_unrenamed_day_needs_the_bare_code():
    """TSTANAM WARNING: RXOSTA warns and keeps the file's 4-character code,
    which RXOBABBR then looks up in the ABB."""
    gap = [RENAMED[0], ("OLDN 99999M001", "2025 01 15 00 00 00", "", "OLDN*")]

    def check(abb):
        return sf.check_station_files(
            sta=("X.STA", sta_text(RENAMED_ROWS, renamings=gap)),
            abb=("X.ABB", abb_text(abb)),
            coverage=_coverage({13: {"OLDN"}}),
            days=[13],
            year=2025,
            keep_code=True,
        )

    missing, gap_f = sorted(check(["OLDN OLDN"]), key=lambda f: f.kind)
    assert missing.kind == "missing_abb" and "no line for 'OLDN'" in missing.detail
    assert gap_f.kind == "sta_no_rename"
    assert _kinds(check(["OLDN OLDN", "OLDN"])) == [("sta_no_rename", "OLDN")]


def test_type001_is_read_as_d_stacrx_reads_it():
    """D_STACRX reads TYPE 001 to its first blank line, and the old-name
    pattern as A16: rows after a stray blank line rename nothing."""
    text = sta_text(RENAMED_ROWS, renamings=RENAMED)
    first = renaming_row(*RENAMED[0])
    cut = text.replace(first + "\n", first + "\n\n", 1)
    assert [r.name for r in sf.sta_type001_rows(text)] == ["OLDN OLDN", "OLDN 99999M001"]
    assert [r.name for r in sf.sta_type001_rows(cut)] == ["OLDN OLDN"]
    long = renaming_row("OLDN OLDN", T0, "", "OLDN*") + "XXXX"
    assert sf.sta_type001_rows(text.replace(first, long, 1))[0].pattern == "OLDN*"


def test_a_step_with_no_station_information_needs_the_bare_code():
    def check(abb):
        return sf.check_station_files(
            sta=("X.STA", sta_text(RENAMED_ROWS, renamings=RENAMED)),
            abb=("X.ABB", abb_text(abb)),
            coverage=_coverage({20: {"OLDN"}}),
            days=[20],
            year=2025,
            bare_code=True,
        )

    (f,) = check(["OLDN 99999M001"])
    assert f.kind == "missing_abb" and "no line for 'OLDN'" in f.detail
    assert check(["OLDN 99999M001", "OLDN"]) == []



def test_a_row_closing_at_23_59_00_still_names_its_last_day():
    """LUZON.STA closes rows at 23:59:00: the old name holds through that day
    and the new one is needed from the next."""
    switch = [
        ("OLDN OLDN", T0, "2025 01 19 23 59 00", "OLDN*"),
        ("OLDN 99999M001", "2025 01 20 00 00 00", "", "OLDN*"),
    ]
    (f,) = _renamed(["OLDN OLDN"], [19, 20], renamings=switch)
    assert f.kind == "missing_abb" and "DOY 020 but no line for 'OLDN 99999M001'" in f.detail
