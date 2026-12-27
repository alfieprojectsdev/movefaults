"""Tests for raw-to-RINEX conversion.

The pure checks run anywhere, on synthetic RINEX text. The end-to-end cases need
teqc, runpkr00 and RNX2CRX, and real raw files. Raw files are station data and
stay out of this repository, so those cases run only where
``POGF_RAW_SAMPLES`` names a folder holding them (gps3), and skip elsewhere:

    APAR055a.m00, APAR055x.m10   Leica, one folder of the archive
    22841992.T02                 Trimble NetR9, PIVS
    ISAB201603010000a.T00        Trimble NetRS, ISAB
    94951000.t00                 Trimble 5700 past a week rollover, MSBT (dated 1998,
                                 recorded 2017-11-24)
"""

import datetime as dt
import json
import os
from collections import Counter
from pathlib import Path

import pytest
from pogf_geodetic_suite.conversion import raw_to_rinex as rr

D = dt.date


# ---------------------------------------------------------------- file names


@pytest.mark.parametrize(
    ("name", "kind", "doy", "date"),
    [
        ("APAR055a.m00", "leica", 55, None),
        ("APAR055x.m10", "leica", 55, None),
        ("22841992.T02", "trimble", 199, None),
        ("68511430.T01", "trimble", 143, None),
        ("ISAB201603010000a.T00", "trimble", 61, D(2016, 3, 1)),
        ("MAR2______202406020000A.T02", "trimble", 154, D(2024, 6, 2)),
        ("68511430.tgd", "trimble", 143, None),
    ],
)
def test_name_date_and_kind(name, kind, doy, date):
    assert rr.raw_kind(Path(name)) == kind
    nd = rr.name_date(Path(name))
    assert nd == rr.NameDate(doy=doy, date=date)


def test_unknown_names():
    assert rr.raw_kind(Path("notes.txt")) is None
    assert rr.name_date(Path("random.T02")) is None
    assert rr.name_date(Path("APAR999a.m00")) is None  # DOY out of range


def test_daily_file_date():
    assert rr.daily_file_date("APAR0550.21o") == D(2021, 2, 24)
    assert rr.daily_file_date("APAR0550.20o") == D(2020, 2, 24)
    assert rr.daily_file_date("PIVS1990.11o") == D(2011, 7, 18)
    assert rr.daily_file_date("APAR0551.21o") is None  # not a daily session


def test_gps_week():
    assert rr.gps_week(D(2011, 7, 18)) == 1645
    assert rr.gps_week(D(2016, 3, 1)) == 1886


# ---------------------------------------------------------------- RINEX text

OBS = """\
     2.11           OBSERVATION DATA    G (GPS)             RINEX VERSION / TYPE
                                                            END OF HEADER
 21  2 24  0  0  0.0000000  0  2G01G02
  1.0 2.0
  3.0 4.0
 21  2 24  0  0 30.0000000  1  1G01
  1.0 2.0
 21  2 24  0  1  0.0000000  4  1
RINEX FILE SPLICE                                           COMMENT
 21  2 24  0  0 30.0000000  0  1G01
  1.0 2.0
"""

NAV = """\
     2.10           N: GPS NAV DATA                         RINEX VERSION / TYPE
                                                            END OF HEADER
20 11  7 18 10  0  0.0 5.081295967102D-05 3.410605131648D-13 0.000000000000D+00
    4.600000000000D+01-8.125000000000D+00 5.692022809883D-09-1.689008583747D+00
 4 11  7 19  0  0  0.0 1.0D-05 0.0D+00 0.0D+00
    1.0D+00 2.0D+00 3.0D+00 4.0D+00
 5 96  1  1  0  0  0.0 1.0D-05 0.0D+00 0.0D+00
"""


def test_obs_epochs_counts_distinct_flag_0_and_1_only():
    epochs = rr.obs_epochs(OBS)
    # 00:00:00 and 00:00:30 (twice, flags 1 and 0); the flag-4 record is not an epoch
    assert len(epochs) == 2


@pytest.mark.parametrize(
    "name, code",
    [
        ("CLYN201503020000A.T02", "CLYN"),
        ("MAR2______202406020000A.T02", "MAR2"),
        ("clyn055a.m00", "CLYN"),
        ("22841992.T02", None),  # a receiver's serial number
        ("5049K72284201107180000A.T02", None),
        ("2284201107180000A.T02", None),  # the serial's last four digits
        ("2284055a.m00", None),
        ("notes.T02", None),
    ],
)
def test_name_code(name, code):
    assert rr.name_code(Path(name)) == code


def _day(seconds):
    return {f" 21  2 24 {s // 3600:2d} {s % 3600 // 60:2d} {s % 60:2d}.0000000" for s in seconds}


def test_short_day_is_measured_at_the_days_own_interval():
    assert rr.short_day(_day(range(0, 86400, 30))) is None
    assert rr.short_day(_day(range(0, 86400, 15))) is None
    assert rr.short_day(_day(range(0, 86400, 30)[:2788])) is None  # a few minutes missing
    assert rr.short_day(_day(range(3600, 18030, 30))) == (
        "part of a day: 481 of 2,880 epochs at 30 s, from 01:00 to 05:00 GPS time"
    )
    # hourly files with one missing are not mistaken for another interval
    gap = _day(s for s in range(0, 86400, 30) if not 3600 <= s < 18000)
    assert "2,400 of 2,880 epochs at 30 s" in rr.short_day(gap)
    assert rr.short_day(_day([0])) is None


@pytest.mark.parametrize("fraction", ["0001000", "0006000", "0010000"])
def test_short_day_with_two_tags_for_each_epoch(fraction):
    day = _day(range(0, 86400, 30))
    assert rr.short_day(day | {e[:-7] + fraction for e in day}) is None
    half = _day(range(0, 43200, 30))
    assert "1,440 of 2,880 epochs at 30 s" in rr.short_day(half | {e[:-7] + fraction for e in half})


def test_ephemeris_dates_ignores_continuation_lines():
    assert rr.ephemeris_dates(NAV) == Counter(
        {D(2011, 7, 18): 1, D(2011, 7, 19): 1, D(1996, 1, 1): 1}
    )


# ---------------------------------------------------------------- date checks


def test_ephemerides_support_within_a_day():
    ephem = Counter({D(2016, 3, 1): 162, D(2016, 3, 2): 12})
    assert rr.ephemerides_support(D(2016, 3, 1), ephem)
    assert rr.ephemerides_support(D(2016, 2, 29), ephem)
    # ten weeks early, as ISAB's 2023 files were: no ephemeris near it
    assert not rr.ephemerides_support(D(2015, 12, 22), ephem)


def test_name_supports_full_date_and_doy():
    full = rr.NameDate(doy=61, date=D(2016, 3, 1))
    assert rr.name_supports(D(2016, 3, 2), full)
    assert not rr.name_supports(D(2015, 12, 22), full)
    doy_only = rr.NameDate(doy=55)
    assert rr.name_supports(D(2020, 2, 24), doy_only)  # same DOY, any year
    assert rr.name_supports(D(2021, 2, 24), doy_only)
    assert rr.name_supports(D(2021, 2, 25), doy_only)  # ran past midnight
    assert not rr.name_supports(D(2021, 6, 1), doy_only)
    assert rr.name_supports(D(2022, 1, 1), rr.NameDate(doy=365))  # wraps the year
    assert rr.name_supports(D(2021, 2, 24), None) is None


def test_name_supports_wraps_by_the_length_of_the_names_year():
    # DOY 365 of leap 2020 is 30 December: two days before 2021-01-01
    assert not rr.name_supports(D(2021, 1, 1), rr.NameDate(doy=365))
    assert rr.name_supports(D(2021, 1, 1), rr.NameDate(doy=366))  # 31 December 2020
    assert rr.name_supports(D(2020, 12, 31), rr.NameDate(doy=1))


def test_convert_refuses_bad_operator_and_duplicate_names(tmp_path):
    tools = rr.Tools(teqc="teqc", rnx2crx="RNX2CRX")
    a, b = tmp_path / "a" / "APAR055a.m00", tmp_path / "b" / "APAR055a.m00"
    for p in (a, b):
        p.parent.mkdir()
        p.write_bytes(b"")
    with pytest.raises(rr.ConversionError, match="operator"):
        rr.convert([a], "APAR", tmp_path / "out", tmp_path / "w", "-week", tools)
    with pytest.raises(rr.ConversionError, match="share a name"):
        rr.convert([a, b], "APAR", tmp_path / "out", tmp_path / "w", "ABC", tools)
    with pytest.raises(rr.ConversionError, match="RNX2CRX"):
        rr.convert([a], "APAR", tmp_path / "out", tmp_path / "w", "ABC", rr.Tools(teqc="teqc"))


def test_store_never_replaces_an_existing_day(tmp_path):
    rinex = tmp_path / "APAR0550.21o"
    rinex.write_text("short day")
    out = tmp_path / "out"
    (out / "2021").mkdir(parents=True)
    (out / "2021" / "APAR0550.21o").write_text("whole day")
    dest, reason = rr._store(rinex, out, rr.Tools(teqc="teqc"), compress=False)
    assert reason and "not replaced" in reason
    assert dest.read_text() == "whole day"


def test_a_1024_week_error_fails_the_name_check():
    # 1024 weeks moves the day of year by about 228 days
    real = D(2011, 7, 18)
    wrong = real - dt.timedelta(weeks=1024)
    assert not rr.name_supports(wrong, rr.NameDate(doy=real.timetuple().tm_yday))


def test_correction_week_needs_agreement():
    assert rr.correction_week(Counter({D(2016, 3, 1): 162, D(2016, 3, 2): 12})) == 1886
    assert rr.correction_week(Counter()) is None
    # a file appended a year later: ephemerides split between two years
    split = Counter({D(2020, 2, 24): 188, D(2021, 2, 24): 178})
    assert rr.correction_week(split) is None


# ---------------------------------------------------------------- end to end

SAMPLES = Path(os.environ["POGF_RAW_SAMPLES"]) if os.environ.get("POGF_RAW_SAMPLES") else None


def _tools():
    try:
        return rr.Tools(
            teqc=rr.find_tool("teqc"),
            runpkr00=rr.find_tool("runpkr00"),
            rnx2crx=rr.find_tool("RNX2CRX"),
        )
    except rr.ConversionError as e:
        pytest.skip(str(e))


def _sample(name):
    if SAMPLES is None or not (SAMPLES / name).is_file():
        pytest.skip(f"POGF_RAW_SAMPLES does not hold {name}")
    return SAMPLES / name


def _convert(tmp_path, station, names, **kw):
    raws = [_sample(n) for n in names]
    tools = _tools()
    # A fixed today: the wall clock would hold PIVS 2011 as rollover-ambiguous from 2031.
    kw.setdefault("today", TODAY)
    return rr.convert(
        raws, station, tmp_path / "out", tmp_path / "work", "TEST", tools, compress=False, **kw
    )


def _epochs(path):
    return len(rr.obs_epochs(Path(path).read_text()))


def test_leica_segments_are_joined_not_overwritten(tmp_path):
    results = _convert(tmp_path, "APAR", ["APAR055a.m00", "APAR055x.m10"])
    by_date = {r.date: r for r in results}
    # the 5.2 script kept only the last segment: 98 epochs
    assert by_date["2021-02-24"].status == "ok"
    assert _epochs(by_date["2021-02-24"].output) == 2788
    # the receiver appended to the same file name a year later: a genuine day
    assert by_date["2020-02-24"].status == "ok"
    assert _epochs(by_date["2020-02-24"].output) == 2880
    log = [
        json.loads(line) for line in (tmp_path / "out/conversions.jsonl").read_text().splitlines()
    ]
    assert {e["date"] for e in log} == {"2020-02-24", "2021-02-24"}
    assert all(len(next(iter(e["raw_sha256"].values()))) == 64 for e in log)
    for e in log:
        assert e["output_sha256"] == rr.sha256(Path(e["output"]))
        assert e["tool_versions"]["teqc"].startswith("teqc")


def test_trimble_netr9(tmp_path):
    (r,) = _convert(tmp_path, "PIVS", ["22841992.T02"])
    assert (r.date, r.status) == ("2011-07-18", "ok")


def test_a_wrong_week_is_corrected_from_the_ephemerides(tmp_path):
    (r,) = _convert(tmp_path, "ISAB", ["ISAB201603010000a.T00"], week=1876)
    assert (r.date, r.status, r.week) == ("2016-03-01", "corrected", 1886)
    assert "1876 to 1886" in r.reasons[0]


# ------------------------------------------------- rollover, short days, STA

TODAY = D(2026, 12, 8)


def test_a_day_a_rollover_could_produce_is_held_without_year():
    # MSBT's 5700 wrote 2017-11-24 as 1998-04-10: 1024 weeks later has passed.
    assert rr.rollover_ambiguous(D(1998, 4, 10), TODAY)
    assert "--year" in rr.year_problem(D(1998, 4, 10), None, TODAY)
    # 2010 + 1024 weeks is in 2029: no receiver could have written it yet.
    assert not rr.rollover_ambiguous(D(2010, 1, 1), TODAY)
    assert rr.year_problem(D(2010, 1, 1), None, TODAY) is None


def test_year_allows_one_year_either_side():
    assert rr.year_problem(D(2017, 11, 24), 2018, TODAY) is None
    assert rr.year_problem(D(2019, 1, 1), 2018, TODAY) is None
    assert "--year says 2018" in rr.year_problem(D(1998, 4, 10), 2018, TODAY)


def test_rollover_week_finds_1024_or_2048_weeks():
    week, shift = rr.rollover_week([D(1998, 4, 10), D(1998, 4, 11)], 2018)
    assert D(1998, 4, 10) + shift == D(2017, 11, 24)
    assert week == rr.gps_week(D(2017, 11, 24))
    _, shift = rr.rollover_week([D(1998, 4, 10)], 2037)
    assert shift == 2 * rr.ROLLOVER
    assert rr.rollover_week([D(1998, 4, 10)], 2005) is None
    assert rr.rollover_week([], 2018) is None


def _sta_line(name, start, end, rec, ant):
    line = f"{name:<16}{'':6}001  {start}  {end}  {rec:<20}  {'':30}{ant:<20}"
    assert line[27:46] == start and line[69:89].rstrip() == rec and line[121:141].rstrip() == ant
    return line


STA = "\n".join(
    [
        "TYPE 001: RENAMING OF STATIONS",
        "MABN MABN             001  1980 01 06 00 00 00  2099 12 31 00 00 00  MABN*",
        "TYPE 002: STATION INFORMATION",
        _sta_line("MABN MABN", "1980 01 06 00 00 00", "2015 06 30 23 59 59",
                  "LEICA GRX1200GGPRO", "LEIAS10         NONE"),
        _sta_line("MABN MABN", "2015 07 01 00 00 00", "2099 12 31 00 00 00",
                  "LEICA GR25", "LEIAR20         LEIM"),
        _sta_line("OTHR OTHR", "1980 01 06 00 00 00", "2099 12 31 00 00 00",
                  "TRIMBLE NETR9", "TRM59800.00     NONE"),
        "TYPE 003: HANDLING OF STATION PROBLEMS",
        _sta_line("MABN MABN", "1980 01 06 00 00 00", "2099 12 31 00 00 00",
                  "NOT TYPE 002", "NOT TYPE 002"),
    ]
)  # fmt: skip


def test_sta_equipment_reads_only_the_stations_type_002_rows():
    rows = rr.read_sta_equipment(STA, "MABN")
    assert [(r.receiver, r.antenna) for r in rows] == [
        ("LEICA GRX1200GGPRO", "LEIAS10         NONE"),
        ("LEICA GR25", "LEIAR20         LEIM"),
    ]
    assert rr.read_sta_equipment(STA, "NONE") == []


def test_sta_entry_must_cover_the_whole_day():
    rows = rr.read_sta_equipment(STA, "MABN")
    assert rr.sta_entry_for(D(2015, 4, 10), rows).receiver == "LEICA GRX1200GGPRO"
    assert rr.sta_entry_for(D(2015, 7, 1), rows).receiver == "LEICA GR25"
    assert rr.sta_entry_for(D(1979, 1, 1), rows) is None


def test_a_blank_sta_to_is_still_in_place():
    # A station's current entry usually leaves TO blank (19 rows of PHSUP.STA).
    line = _sta_line("AIRA 21742S001", "2021 01 25 01 00 00", " " * 19,
                     "TRIMBLE ALLOY", "TRM59800.00     SCIS")  # fmt: skip
    (row,) = rr.read_sta_equipment(f"TYPE 002: STATION INFORMATION\n{line}\n", "AIRA")
    assert rr.sta_entry_for(D(2026, 12, 8), [row]).receiver == "TRIMBLE ALLOY"
    assert rr.sta_entry_for(D(2021, 1, 25), [row]) is None  # starts at 01:00


def test_header_equipment_and_antenna_comparison():
    header = (
        f"{'0220279495':<20}{'LEICA GRX1200GGPRO':<20}{'8.20':<20}REC # / TYPE / VERS\n"
        f"{'00000000':<20}{'LEIAX1202GG':<20}{'':20}ANT # / TYPE\n"
        f"{'':60}END OF HEADER\n"
    )
    assert rr.header_equipment(header) == ("LEICA GRX1200GGPRO", "LEIAX1202GG")
    assert rr._same_antenna("LEIAX1202GG", "LEIAX1202GG     NONE")
    assert not rr._same_antenna("LEIAX1202GG", "LEIAS10         NONE")
    assert not rr._same_antenna("LEIAR20         NONE", "LEIAR20         LEIM")


def test_a_rolled_over_receiver_is_held_then_redated_with_year(tmp_path):
    held = _convert(tmp_path / "a", "MSBT", ["94951000.t00"])
    assert all(r.status == "held" for r in held)
    assert any("--year" in reason for r in held for reason in r.reasons)
    results = _convert(tmp_path / "b", "MSBT", ["94951000.t00"], expect_year=2018)
    by_date = {r.date: r for r in results}
    assert by_date["2017-11-24"].status == "corrected"
    assert "rollover" in by_date["2017-11-24"].reasons[0]
    # the file's last epoch, alone at 00:00:00 the next day, is not a day
    assert by_date["2017-11-25"].status == "skipped"
    assert "not a day" in by_date["2017-11-25"].reasons[-1]


def test_a_survey_stopped_partway_holds_the_file(tmp_path, monkeypatch):
    """teqc had written one day when it was stopped; the days after it are unknown."""
    teqc = tmp_path / "teqc"
    day = f"{'':60}END OF HEADER\\n" + "".join(
        f" 21  2 24  0 {i:2d}  0.0000000  0  1G01\\n" for i in range(20)
    )
    teqc.write_text(
        f"#!/bin/sh\ncase \"$*\" in *+obs*) printf '{day}' > APAR0550.21o; exec sleep 30;; esac\n"
    )
    teqc.chmod(0o755)
    monkeypatch.setattr(rr, "TOOL_TIMEOUT_S", 1)
    source = tmp_path / "APAR055a.m00"
    source.write_bytes(b"raw")
    raw = rr.RawFile(source, "leica", "0", rr.name_date(source), source=source)
    work = tmp_path / "work"
    work.mkdir()
    rr.check_raw(raw, "APAR", work, rr.Tools(teqc=str(teqc)), today=dt.date(2026, 12, 22))
    assert list(raw.days) == [dt.date(2021, 2, 24)]
    assert any("timed out" in p for p in raw.problems)


def test_an_unpack_stopped_partway_is_not_read(tmp_path, monkeypatch):
    runpkr00 = tmp_path / "runpkr00"
    runpkr00.write_text("#!/bin/sh\necho short > 22841992.tgd\nexec sleep 30\n")
    runpkr00.chmod(0o755)
    monkeypatch.setattr(rr, "TOOL_TIMEOUT_S", 1)
    source = tmp_path / "22841992.T02"
    source.write_bytes(b"raw")
    raw = rr.RawFile(source, "trimble", "0", rr.name_date(source))
    work = tmp_path / "work"
    work.mkdir()
    rr._unpack(raw, work, rr.Tools(teqc="none", runpkr00=str(runpkr00)))
    assert raw.source is None
    assert any("timed out" in p for p in raw.problems)


def test_a_day_stopped_while_being_written_is_held(tmp_path, monkeypatch):
    """Every epoch line is there, but the last epoch's observations may not be."""
    lines = [f" 21  2 24  0 {i:2d}  0.0000000  0  1G01" for i in range(20)]
    day = f"{'':60}END OF HEADER\\n" + "".join(f"{line}\\n" for line in lines)
    teqc = tmp_path / "teqc"
    teqc.write_text(f"#!/bin/sh\nprintf '{day}' > APAR0550.21o\nexec sleep 30\n")
    teqc.chmod(0o755)
    monkeypatch.setattr(rr, "TOOL_TIMEOUT_S", 1)
    source = tmp_path / "APAR055a.m00"
    date = dt.date(2021, 2, 24)
    raw = rr.RawFile(source, "leica", "0", rr.name_date(source), source=source)
    raw.days = {date: {line[:26] for line in lines}}
    path, reasons, _ = rr.write_day(date, [raw], "APAR", "AP", tmp_path, rr.Tools(teqc=str(teqc)))
    assert path is None
    assert "timed out" in reasons[0]
