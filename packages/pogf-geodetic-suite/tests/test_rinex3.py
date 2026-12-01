"""Tests for the RINEX 3 output of rinex-convert (gfzrnx, then relabel and check).

The relabelling and the value check run anywhere, on synthetic RINEX text. The
end-to-end cases need gfzrnx and the raw samples described in
``test_raw_to_rinex.py`` (``POGF_RAW_SAMPLES``), and skip elsewhere.
"""

import json
import os
from pathlib import Path

import pytest
from pogf_geodetic_suite.conversion import raw_to_rinex as rr
from pogf_geodetic_suite.conversion import rinex3 as r3


def _hdr(body: str, label: str) -> str:
    return body.ljust(60) + label + "\n"


# A gfzrnx-style RINEX 3.01 header: L1 L2 S1 S2 without attributes, and the
# placeholder phase-shift line gfzrnx writes.
RX3_HEADER = (
    _hdr("     3.01           OBSERVATION DATA    M", "RINEX VERSION / TYPE")
    + _hdr("E    3 C1  L1  S1", "SYS / # / OBS TYPES")
    + _hdr("G    7 C1C C2C C2W L1  L2  S1  S2", "SYS / # / OBS TYPES")
    + _hdr("G", "SYS / PHASE SHIFT")
    + _hdr("", "END OF HEADER")
)


def test_relabel_gives_gps_phase_and_snr_their_attribute():
    text, left = r3.relabel(RX3_HEADER)
    assert "G    7 C1C C2C C2W L1C L2W S1C S2W" in text
    assert left == ["E:C1", "E:L1", "E:S1"]  # Galileo: no known attribute, so reported
    assert "E    3 C1  L1  S1" in text  # and left alone
    shifts = [line[:60].rstrip() for line in text.splitlines() if "PHASE SHIFT" in line]
    assert shifts == ["G L1C", "G L2W"]


def test_relabel_keeps_column_positions():
    text, _ = r3.relabel(RX3_HEADER)
    line = next(line for line in text.splitlines() if line.startswith("G    7"))
    assert line[60:] == "SYS / # / OBS TYPES"
    assert [line[7 + 4 * k : 10 + 4 * k] for k in range(7)] == [
        "C1C",
        "C2C",
        "C2W",
        "L1C",
        "L2W",
        "S1C",
        "S2W",
    ]


def _f(value: str, lli: str = " ", ssi: str = " ") -> str:
    return value.rjust(14) + lli + ssi


# One epoch, two GPS satellites, RINEX 2 types L1 L2 C1 P2 S1 (one line each).
RX2 = (
    _hdr("     2.11           OBSERVATION DATA    G (GPS)", "RINEX VERSION / TYPE")
    + _hdr("     5    L1    L2    C1    P2    S1", "# / TYPES OF OBSERV")
    + _hdr("", "END OF HEADER")
    + " 21  2 24  0  0 30.0000000  0  2G10G12\n"
    + _f("106972546.132", " ", "8")
    + _f("83355236.581", " ", "8")
    + _f("20356198.520")
    + _f("20356199.540")
    + _f("51.000")
    + "\n"
    + _f("116314264.326", " ", "7")
    + _f("90634479.851", " ", "7")
    + _f("22133872.360")
    + _f("")
    + _f("46.500")
    + "\n"
)


def _rx3(g10_l1: str = "106972546.132", lli: str = " ", with_g12: bool = True) -> str:
    head = (
        _hdr("     3.01           OBSERVATION DATA    G", "RINEX VERSION / TYPE")
        + _hdr("G    5 L1C L2W C1C C2W S1C", "SYS / # / OBS TYPES")
        + _hdr("", "END OF HEADER")
    )
    epoch = f"> 2021 02 24 00 00 30.0000000  0 {2 if with_g12 else 1:2d}\n"
    g10 = (
        "G10"
        + _f(g10_l1, lli, "8")
        + _f("83355236.581", " ", "8")
        + _f("20356198.520")
        + _f("20356199.540")
        + _f("51.000")
        + "\n"
    )
    g12 = (
        "G12"
        + _f("116314264.326", " ", "7")
        + _f("90634479.851", " ", "7")
        + _f("22133872.360")
        + _f("")
        + _f("46.500")
        + "\n"
    )
    return head + epoch + g10 + (g12 if with_g12 else "")


def test_value_check_passes_when_every_value_carries_over():
    assert r3.compare(r3.parse_rinex2(RX2), r3.parse_rinex3(_rx3())) == []


@pytest.mark.parametrize(
    ("rx3", "expect"),
    [
        (_rx3(g10_l1="106972546.192"), "G10 L1C"),  # a value changed
        (_rx3(lli="1"), "G10 L1C"),  # a loss-of-lock flag changed
        (_rx3(with_g12=False), "G12"),  # a satellite dropped
    ],
)
def test_value_check_reports_differences(rx3, expect):
    problems = r3.compare(r3.parse_rinex2(RX2), r3.parse_rinex3(rx3))
    assert problems and expect in problems[0]


def test_rinex2_continuation_lines_for_many_satellites_and_types():
    types = ["L1", "L2", "C1", "P1", "C2", "P2", "S1", "S2"]  # two lines per satellite
    sats = [f"G{n:02d}" for n in range(1, 15)]  # 14: the list runs onto a second line
    text = (
        _hdr(f"{len(types):6d}" + "".join(t.rjust(6) for t in types), "# / TYPES OF OBSERV")
        + _hdr("", "END OF HEADER")
        + " 21  2 24  0  0  0.0000000  0 14"
        + "".join(sats[:12])
        + "\n"
        + " " * 32
        + "".join(sats[12:])
        + "\n"
    )
    for k, _ in enumerate(sats):
        values = [_f(f"{k}.{m:03d}") for m in range(len(types))]
        text += "".join(values[:5]) + "\n" + "".join(values[5:]) + "\n"
    obs = r3.parse_rinex2(text)
    assert len(obs) == 14
    key = next(k for k in obs if k[1] == "G14")
    assert obs[key]["S2"].strip() == "13.007"


def test_store_never_replaces_a_rinex3_day_of_other_sampling(tmp_path):
    new = tmp_path / "APAR00PHL_R_20210550000_01D_30S_GO.rnx"
    new.write_text("short day")
    out = tmp_path / "out"
    (out / "2021").mkdir(parents=True)
    whole = out / "2021" / "APAR00PHL_R_20210550000_01D_15S_MO.crx.gz"
    whole.write_text("whole day")
    dest, reason = rr._store(new, out, rr.Tools(teqc="teqc"), compress=False)
    assert reason and "not replaced" in reason
    assert dest == whole and whole.read_text() == "whole day"
    # A RINEX 2 file of the same day is a different product: it doesn't block.
    whole.unlink()
    (out / "2021" / "APAR0550.21d.gz").write_text("rinex 2")
    dest, reason = rr._store(new, out, rr.Tools(teqc="teqc"), compress=False)
    assert reason is None and dest.read_text() == "short day"


def test_convert_refuses_rinex3_without_gfzrnx_or_with_a_bad_country(tmp_path):
    raw = tmp_path / "APAR055a.m00"
    raw.write_bytes(b"")
    tools = rr.Tools(teqc="teqc", rnx2crx="RNX2CRX")
    with pytest.raises(rr.ConversionError, match="gfzrnx"):
        rr.convert([raw], "APAR", tmp_path / "o", tmp_path / "w", "ABC", tools, rinex3_out=True)
    tools.gfzrnx = "gfzrnx"
    with pytest.raises(rr.ConversionError, match="country"):
        rr.convert(
            [raw],
            "APAR",
            tmp_path / "o",
            tmp_path / "w",
            "ABC",
            tools,
            rinex3_out=True,
            country="PH",
        )


# ---------------------------------------------------------------- end to end

SAMPLES = Path(os.environ["POGF_RAW_SAMPLES"]) if os.environ.get("POGF_RAW_SAMPLES") else None


def _convert(tmp_path, station, names):
    if SAMPLES is None or not all((SAMPLES / n).is_file() for n in names):
        pytest.skip("POGF_RAW_SAMPLES does not hold the raw samples")
    gfzrnx = r3.find_gfzrnx()
    if gfzrnx is None:
        pytest.skip("gfzrnx not found")
    try:
        tools = rr.Tools(
            teqc=rr.find_tool("teqc"),
            runpkr00=rr.find_tool("runpkr00"),
            rnx2crx=rr.find_tool("RNX2CRX"),
            gfzrnx=gfzrnx,
        )
    except rr.ConversionError as e:
        pytest.skip(str(e))
    raws = [SAMPLES / n for n in names]
    out = tmp_path / "out"
    results = rr.convert(
        raws, station, out, tmp_path / "work", "TEST", tools, compress=False, rinex3_out=True
    )
    return results, out


def test_rinex3_of_the_joined_leica_day(tmp_path):
    results, out = _convert(tmp_path, "APAR", ["APAR055a.m00", "APAR055x.m10"])
    day = next(r for r in results if r.date == "2021-02-24")
    assert day.status == "ok"
    path = Path(day.output)
    assert path.name == "APAR00PHL_R_20210550000_01D_30S_GO.rnx"
    text = path.read_text()
    assert "G    7 C1C C2C C2W L1C L2W S1C S2W" in text
    assert len({k[0] for k in r3.parse_rinex3(text)}) == 2788
    assert r3.format_errors(path, r3.find_gfzrnx()) == []
    log = [json.loads(line) for line in (out / "conversions.jsonl").read_text().splitlines()]
    assert all(e["rinex_version"] == 3 and e["rinex3_command"] for e in log)
    assert log[0]["tool_versions"]["gfzrnx"].startswith("gfzrnx")


def test_rinex3_of_a_partial_mixed_day_is_named_daily_and_drops_galileo(tmp_path):
    (day,), _ = _convert(tmp_path, "PIVS", ["22841992.T02"])
    assert day.status == "ok"
    # starts at 08:44, but named as the day's file, so staging (_01D_) finds it
    assert Path(day.output).name == "PIVS00PHL_R_20111990000_01D_30S_MO.rnx"
    assert any("Galileo" in r for r in day.reasons)
    text = Path(day.output).read_text()
    assert "R    8 C1C C1P C2C C2P L1C L2P S1C S2P" in text


def test_value_check_ignores_a_satellite_with_no_values():
    # gfzrnx keeping (or dropping) an all-blank satellite is not a difference.
    blank = "G15" + _f("") * 5 + "\n"
    rx3 = _rx3().replace("30.0000000  0  2", "30.0000000  0  3") + blank
    assert r3.compare(r3.parse_rinex2(RX2), r3.parse_rinex3(rx3)) == []


def test_rinex2_cycle_slip_record_with_a_continued_satellite_list_is_skipped():
    sats = [f"G{n:02d}" for n in range(1, 14)]  # 13: the list runs onto a second line
    slip = (
        " 21  2 24  0  0  0.0000000  6 13"
        + "".join(sats[:12])
        + "\n"
        + " " * 32
        + sats[12]
        + "\n"
        + "".join(_f("1.000") + "\n" for _ in sats)
    )
    head, body = RX2.split("END OF HEADER\n")
    obs = r3.parse_rinex2(head + "END OF HEADER\n" + slip + body)
    assert sorted(k[1] for k in obs) == ["G10", "G12"]


def test_store_never_replaces_a_rinex3_day_of_another_country_code(tmp_path):
    new = tmp_path / "APAR00PHL_R_20210550000_01D_30S_GO.rnx"
    new.write_text("short day")
    (tmp_path / "out" / "2021").mkdir(parents=True)
    whole = tmp_path / "out" / "2021" / "APAR00PHI_R_20210550000_01D_30S_MO.crx.gz"
    whole.write_text("whole day")
    dest, reason = rr._store(new, tmp_path / "out", rr.Tools(teqc="teqc"), compress=False)
    assert reason and dest == whole
