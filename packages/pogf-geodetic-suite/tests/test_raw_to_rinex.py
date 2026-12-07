"""Tests for raw-to-RINEX conversion.

The pure checks run anywhere, on synthetic RINEX text. The end-to-end cases need
teqc, runpkr00 and RNX2CRX, and real raw files. Raw files are station data and
stay out of this repository, so those cases run only where
``POGF_RAW_SAMPLES`` names a folder holding them (gps3), and skip elsewhere:

    APAR055a.m00, APAR055x.m10   Leica, one folder of the archive
    22841992.T02                 Trimble NetR9, PIVS
    ISAB201603010000a.T00        Trimble NetRS, ISAB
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
