"""Tests for the pre-BPE RINEX header validator (BRN-006)."""

from __future__ import annotations

import datetime as dt
import gzip as _gzip
import shutil
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from bernese_workflow.rinex_header_validator import (
    Mismatch,
    ValidationError,
    ValidationReport,
    _ant_types_match,
    _is_rinex_obs,
    _open_rinex_text,
    _parse_atx_antenna_types,
    _parse_rinex_headers,
    _parse_sta_type002,
    _resolve_station_code,
    _strip_compression_suffixes,
    read_stanam,
    validate_rinex_headers,
)

# ---------------------------------------------------------------------------
# Minimal RINEX 2 observation header (80-col fixed width)
# ---------------------------------------------------------------------------


def _rinex2_obs(
    marker: str = "BOST",
    receiver: str = "LEICA GR50",
    antenna: str = "LEIAR20      NONE",
) -> str:
    """Return a minimal RINEX 2 OBS file with correct 80-column fixed-width headers.

    RINEX column layout (0-indexed):
      0-19:  serial number (blank)
      20-39: receiver/antenna type  ← what the validator reads
      40-59: firmware / empty
      60-79: record label
    """
    lines = [
        "     2.11           OBSERVATION DATA    G (GPS)             RINEX VERSION / TYPE",
        f"{marker:<60}MARKER NAME         ",
        f"{'':20}{receiver:<20}{'1.00/5.00':<20}REC # / TYPE / VERS ",
        f"{'':20}{antenna:<20}{'':20}ANT # / TYPE        ",
        f"{'':60}END OF HEADER       ",
    ]
    return "\n".join(lines) + "\n"


def _write_rinex(tmp_path: Path, filename: str, content: str) -> Path:
    p = tmp_path / filename
    p.write_text(content, encoding="ascii")
    return p


# ---------------------------------------------------------------------------
# Minimal Bernese STA TYPE 002 content
# ---------------------------------------------------------------------------


def _make_sta_content(stations: list[dict]) -> str:
    """Generate minimal STA file content for TYPE 002 only."""
    header = (
        "PHIVOLCS CORS NETWORK                                           01-JAN-26 00:00\n"
        "--------------------------------------------------------------------------------\n\n"
        "FORMAT VERSION: 1.03\n"
        "TECHNIQUE:      GNSS\n\n"
        "TYPE 002: STATION INFORMATION\n"
        "-----------------------------\n\n"
        "STATION NAME          FLG          FROM                   TO         "
        "RECEIVER TYPE         RECEIVER SERIAL NBR   REC #   "
        "ANTENNA TYPE          ANTENNA SERIAL NBR    ANT #    NORTH      EAST      UP     "
        "AZIMUTH  LONG NAME  DESCRIPTION             REMARK\n"
        "****************      ***  YYYY MM DD HH MM SS  YYYY MM DD HH MM SS  "
        "********************  ********************  ******  "
        "********************  ********************  ******  ***.****  ***.****  ***.****  "
        "******  *********  **********************  ************************\n"
    )
    rows = []
    for s in stations:
        name = s["name"]
        sname = f"{name} 00000S000"
        rec = f"{s.get('receiver', 'LEICA GR50'):<20}"
        ant = f"{s.get('antenna', 'LEIAR20'):<20}"
        # Build a line that puts receiver at [69:89] and antenna at [121:141]
        # sname (16) + 6sp + 001 + 2sp + from(19) + 2sp + to(19) + 2sp + receiver(20) + 2sp + serial(20) + 2sp + 999999 + 2sp + antenna(20)
        from_s = s.get("from", "1980  1  1  0  0  0")
        to_s = s.get("to", "2099 12 31  0  0  0")
        assert len(from_s) == len(to_s) == 19
        row = (
            f"{sname:<16}      001  {from_s}  {to_s}  "
            f"{rec}  {'':20}  999999  "
            f"{ant}  {'NONE':20}  999999    0.0000    0.0000    0.0000          "
            f"{name[:4]}00PHL  PHIVOLCS CORS              "
        )
        rows.append(row)
    return header + "\n".join(rows) + "\n"


# ---------------------------------------------------------------------------
# RINEX header parsing
# ---------------------------------------------------------------------------


def test_parse_rinex_headers_extracts_rec_and_ant(tmp_path):
    _write_rinex(tmp_path, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))
    result = _parse_rinex_headers(tmp_path)
    assert "BOST" in result
    assert result["BOST"]["receiver"] == "LEICA GR50"
    assert result["BOST"]["antenna"] == "LEIAR20      NONE"


def test_parse_rinex_headers_uses_marker_name(tmp_path):
    """MARKER NAME header takes precedence over filename for station code."""
    _write_rinex(tmp_path, "XXXX001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))
    result = _parse_rinex_headers(tmp_path)
    # marker name "BOST" wins over filename prefix "XXXX"
    assert "BOST" in result
    assert "XXXX" not in result


def test_parse_rinex_headers_skips_non_rinex(tmp_path):
    (tmp_path / "readme.txt").write_text("not a RINEX file")
    (tmp_path / "data.T01").write_text("Trimble")
    result = _parse_rinex_headers(tmp_path)
    assert result == {}


def test_parse_rinex_headers_multiple_stations(tmp_path):
    _write_rinex(tmp_path, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))
    _write_rinex(
        tmp_path, "PBIS001a.23o", _rinex2_obs("PBIS", "TRIMBLE NETR9", "TRM57971.00  NONE")
    )
    result = _parse_rinex_headers(tmp_path)
    assert "BOST" in result
    assert "PBIS" in result
    assert result["PBIS"]["receiver"] == "TRIMBLE NETR9"


def test_parse_rinex_headers_detects_bernese_rxo(tmp_path):
    """Bernese campaign RAW/ holds .RXO RINEX Observation files — must be detected.

    Regression: .RXO was previously unrecognized, so a real campaign yielded an
    empty header set and the validator passed vacuously (defeating BRN-006).
    """
    _write_rinex(
        tmp_path,
        "BRST00FRA_20230100.RXO",
        _rinex2_obs("BRST", "SEPT POLARX5", "LEIAR25.R4   NONE"),
    )
    result = _parse_rinex_headers(tmp_path)
    assert "BRST" in result
    assert result["BRST"]["receiver"] == "SEPT POLARX5"


# ---------------------------------------------------------------------------
# STA TYPE 002 parsing
# ---------------------------------------------------------------------------


def test_parse_sta_type002_extracts_receiver_and_antenna(tmp_path):
    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content(
            [
                {"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"},
            ]
        ),
        encoding="ascii",
    )
    result = _parse_sta_type002(sta)
    assert "BOST" in result
    assert result["BOST"]["receiver"] == "LEICA GR50"
    assert result["BOST"]["antenna"] == "LEIAR20"


def test_parse_sta_type002_multiple_stations(tmp_path):
    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content(
            [
                {"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"},
                {"name": "PBIS", "receiver": "LEICA GR50", "antenna": "LEIAR20"},
            ]
        ),
        encoding="ascii",
    )
    result = _parse_sta_type002(sta)
    assert "BOST" in result and "PBIS" in result


def test_parse_sta_type002_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        _parse_sta_type002(tmp_path / "NONEXISTENT.STA")


# ---------------------------------------------------------------------------
# Antenna type comparison
# ---------------------------------------------------------------------------


def test_ant_types_match_exact():
    assert _ant_types_match("LEIAR20      NONE", "LEIAR20      NONE")


def test_ant_types_match_radome_tolerance():
    """RINEX includes radome; STA may store bare model name — still a match."""
    assert _ant_types_match("LEIAR20      NONE", "LEIAR20")


def test_ant_types_mismatch():
    assert not _ant_types_match("LEIAR20      NONE", "TRM57971.00  NONE")


def test_ant_types_match_both_empty():
    assert _ant_types_match("", "")


# ---------------------------------------------------------------------------
# ATX parsing
# ---------------------------------------------------------------------------


def test_parse_atx_antenna_types(tmp_path):
    atx = tmp_path / "igs14.atx"
    atx.write_text(
        "                                                            START OF ANTENNA    \n"
        "LEIAR20      NONE                        I14                TYPE / SERIAL NO    \n"
        "                                                            END OF ANTENNA      \n"
        "                                                            START OF ANTENNA    \n"
        "TRM57971.00  NONE                        I14                TYPE / SERIAL NO    \n"
        "                                                            END OF ANTENNA      \n",
        encoding="ascii",
    )
    types = _parse_atx_antenna_types(atx)
    assert "LEIAR20      NONE" in types
    assert "TRM57971.00  NONE" in types


# ---------------------------------------------------------------------------
# Full validation — matching case
# ---------------------------------------------------------------------------


def test_validate_matching_headers(tmp_path):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))

    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta)
    assert report.ok
    assert report.mismatches == []
    assert report.missing_from_sta == []


# ---------------------------------------------------------------------------
# Full validation — mismatch cases
# ---------------------------------------------------------------------------


def test_validate_receiver_mismatch(tmp_path):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "TRIMBLE NETR9", "LEIAR20      NONE"))

    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta)
    assert not report.ok
    assert len(report.mismatches) == 1
    m = report.mismatches[0]
    assert m.station == "BOST"
    assert m.field == "receiver"
    assert m.header_value == "TRIMBLE NETR9"
    assert m.sta_value == "LEICA GR50"


def test_validate_antenna_mismatch(tmp_path):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "TRM57971.00  NONE"))

    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta)
    assert not report.ok
    assert any(m.field == "antenna" for m in report.mismatches)


def test_validate_missing_from_sta(tmp_path):
    """RINEX data present for a station that has no STA TYPE 002 entry."""
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))

    sta = tmp_path / "EMPTY.STA"
    sta.write_text(
        _make_sta_content([]),  # no stations in STA
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta)
    assert not report.ok
    assert "BOST" in report.missing_from_sta
    assert not any("valid on" in w for w in report.warnings), "absent, not a window gap"


def test_validate_missing_from_raw_is_warning_not_error(tmp_path):
    """A station in STA with no data THIS session is a warning, not a failure.

    Deliberately staged with RINEX present for a DIFFERENT station. The earlier
    version used a completely empty RAW/, which conflated two distinct
    conditions — "this station has no data" (routine; stations drop in and out)
    and "there is no data at all" (a broken source path or session filter, and
    now a hard error). Proving the first with the second meant the test would
    have passed even if the scan were blind, which is precisely the defect this
    module was fixed for.
    """
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    # PGOO has data; BOST is in the STA but absent from this session.
    _write_rinex(raw_dir, "pgoo0010.24o", _rinex2_obs("PGOO", "LEICA GR50", "LEIAR20      NONE"))

    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content(
            [
                {"name": "PGOO", "receiver": "LEICA GR50", "antenna": "LEIAR20"},
                {"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"},
            ]
        ),
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta)
    assert report.ok  # not an error
    assert "BOST" in report.missing_from_raw
    assert not report.no_rinex_found


def test_validate_atx_missing(tmp_path):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))

    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )

    atx = tmp_path / "igs14.atx"
    atx.write_text(
        "                                                            START OF ANTENNA    \n"
        "TRM57971.00  NONE                        I14                TYPE / SERIAL NO    \n"
        "                                                            END OF ANTENNA      \n",
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta, atx_path=atx)
    assert not report.ok
    assert any("BOST" in entry for entry in report.atx_missing)


def test_validate_atx_no_substring_false_positive(tmp_path):
    """An ATX model that merely contains the header model as a substring is NOT a match.

    Regression: substring matching let header "LEIAR10" pass against an ATX that
    only had "LEIAR10R", masking a genuinely uncalibrated antenna.
    """
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR10      NONE"))

    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR10"}]),
        encoding="ascii",
    )

    atx = tmp_path / "igs20.atx"
    atx.write_text(
        "                                                            START OF ANTENNA    \n"
        "LEIAR10R     NONE                        I20                TYPE / SERIAL NO    \n"
        "                                                            END OF ANTENNA      \n",
        encoding="ascii",
    )

    report = validate_rinex_headers(raw_dir, sta, atx_path=atx)
    assert not report.ok
    assert any("BOST" in entry for entry in report.atx_missing)


# ---------------------------------------------------------------------------
# ValidationError formatting
# ---------------------------------------------------------------------------


def test_validation_error_message_contains_station_and_field():
    report = ValidationReport(
        mismatches=[Mismatch("BOST", "receiver", "TRIMBLE NETR9", "LEICA GR50")],
    )
    err = ValidationError(report)
    msg = str(err)
    assert "BOST" in msg
    assert "receiver" in msg
    assert "TRIMBLE NETR9" in msg
    assert "LEICA GR50" in msg


# ---------------------------------------------------------------------------
# LinuxBPEBackend.run() pre-flight integration
# ---------------------------------------------------------------------------


def test_linux_bpe_run_raises_validation_error_on_mismatch(tmp_path):
    from bernese_workflow.backends import LinuxBPEBackend

    backend = LinuxBPEBackend(
        bernese_root=tmp_path / "BERN54",
        user_dir=tmp_path / "GPSUSER",
        campaign_dir=tmp_path / "GPSDATA",
    )

    # Set up campaign with mismatched RINEX header
    campaign_path = tmp_path / "GPSDATA" / "TESTCAMP"
    raw_dir = campaign_path / "RAW"
    raw_dir.mkdir(parents=True)
    sta_dir = campaign_path / "STA"
    sta_dir.mkdir(parents=True)

    _write_rinex(raw_dir, "BOST001a.23o", _rinex2_obs("BOST", "TRIMBLE NETR9", "LEIAR20      NONE"))
    (sta_dir / "TESTCAMP.STA").write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )

    with pytest.raises(ValidationError) as exc_info:
        backend.run("TESTCAMP", 2023, "0100")

    assert "BOST" in str(exc_info.value)
    assert exc_info.value.report.mismatches[0].field == "receiver"


def _backend_with_mismatch(tmp_path, source, **kwargs):
    from bernese_workflow.backends import LinuxBPEBackend

    source.mkdir(parents=True)
    _write_rinex(source, "BOST0100.23o", _rinex2_obs("BOST", "TRIMBLE NETR9", "LEIAR20      NONE"))
    sta = tmp_path / "TESTCAMP.STA"
    sta.write_text(
        _make_sta_content([{"name": "BOST", "receiver": "LEICA GR50", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )
    return LinuxBPEBackend(
        bernese_root=tmp_path / "BERN54",
        user_dir=tmp_path / "GPSUSER",
        campaign_dir=tmp_path / "GPSDATA",
        rinex_source_dir=source,
        sta_file=sta,
        preflight_required=True,
        **kwargs,
    )


def test_a_header_mismatch_refuses_by_default(tmp_path):
    backend = _backend_with_mismatch(tmp_path, tmp_path / "DATAPOOL")
    with pytest.raises(ValidationError):
        backend._preflight_rinex("TESTCAMP", 2023, "0100")


def test_an_allowed_header_mismatch_is_logged_and_does_not_refuse(tmp_path, caplog):
    backend = _backend_with_mismatch(tmp_path, tmp_path / "DATAPOOL", allow_header_mismatches=True)
    with caplog.at_level("WARNING", logger="bernese_workflow.backends"):
        backend._preflight_rinex("TESTCAMP", 2023, "0100")
    assert "BOST" in caplog.text
    assert "continuing" in caplog.text


def test_allowing_mismatches_still_refuses_a_session_with_no_rinex(tmp_path):
    backend = _backend_with_mismatch(tmp_path, tmp_path / "DATAPOOL", allow_header_mismatches=True)
    with pytest.raises(ValidationError):
        backend._preflight_rinex("TESTCAMP", 2023, "0200")


def test_linux_bpe_run_skips_check_when_raw_missing(tmp_path):
    """If RAW/ doesn't exist, pre-flight check is skipped (warning logged)."""
    from bernese_workflow.backends import LinuxBPEBackend

    backend = LinuxBPEBackend(
        bernese_root=tmp_path / "BERN54",
        user_dir=tmp_path / "GPSUSER",
        campaign_dir=tmp_path / "GPSDATA",
    )

    # No RAW/ or STA set up — should not raise ValidationError
    # It will fail on the perl subprocess, so we mock that
    with patch("bernese_workflow.backends._run_bpe_process") as mock_run:
        mock_run.return_value = MagicMock(stdout="BPE finished", stderr="", returncode=0)
        result = backend.run("NORAW", 2023, "0100")

    # Reached here without ValidationError → pre-flight was correctly skipped
    assert result is not None


# ---------------------------------------------------------------------------
# Per-session filtering + non-vacuous guard (gaps #1, #12)
# ---------------------------------------------------------------------------


def test_parse_rinex_headers_filters_by_session(tmp_path):
    """A multi-day source dir yields only the requested session's stations."""
    # PLG2 present only on DOY 086; BOST on 087 — RINEX2 short names (chars 4:8 = session)
    _write_rinex(tmp_path, "plg20860.26o", _rinex2_obs("PLG2", "LEICA GR50", "LEIAR20      NONE"))
    _write_rinex(tmp_path, "bost0870.26o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))

    only_087 = _parse_rinex_headers(tmp_path, year=2026, session="0870")
    assert "BOST" in only_087
    assert "PLG2" not in only_087  # the intermittent station is filtered out

    only_086 = _parse_rinex_headers(tmp_path, year=2026, session="0860")
    assert "PLG2" in only_086
    assert "BOST" not in only_086


def test_parse_rinex_headers_session_filter_checks_rinex2_year(tmp_path):
    """A RINEX 2 short name carries its year in the extension, and it must match.

    LUZON January 2026 halted on DOY 005: the staged datapool still held 2025
    files, and GUNG0050.25o (its 2025 Leica receiver) was validated against
    GUNG's 2026 STA entry (a Trimble). The day number alone matched it.
    """
    leica = _rinex2_obs("GUNG", "LEICA GRX1200+GNSS", "LEIAT504        NONE")
    trimble = _rinex2_obs("GUNG", "TRIMBLE NETR9", "TRM57971.00     NONE")
    _write_rinex(tmp_path, "gung0050.25o", leica)
    _write_rinex(tmp_path, "gung0040.25o", leica)
    _write_rinex(tmp_path, "gung0040.26o", trimble)

    # Only last year's file exists for this day: nothing to validate, not a mismatch.
    assert _parse_rinex_headers(tmp_path, year=2026, session="0050") == {}
    # Both years exist: this year's header wins, whatever order the scan finds them in.
    this_year = _parse_rinex_headers(tmp_path, year=2026, session="0040")
    last_year = _parse_rinex_headers(tmp_path, year=2025, session="0040")
    assert this_year["GUNG"]["receiver"] == "TRIMBLE NETR9"
    assert last_year["GUNG"]["receiver"] == "LEICA GRX1200+GNSS"


def test_parse_rinex_headers_session_filter_matches_rinex3_longname(tmp_path):
    """RINEX 3 long names (YYYYDDD) also honour the session filter."""
    _write_rinex(
        tmp_path,
        "CUSV00THA_R_20260870000_01D_30S_MO.rnx",
        _rinex2_obs("CUSV", "SEPT POLARX5", "LEIAR25.R4   NONE"),
    )
    result = _parse_rinex_headers(tmp_path, year=2026, session="0870")
    assert "CUSV" in result
    # different session → excluded
    assert _parse_rinex_headers(tmp_path, year=2026, session="0880") == {}


def test_validate_no_rinex_found_is_error_when_required(tmp_path):
    """Empty/wrong source dir must NOT pass vacuously when require_stations=True.

    This is the empty-RAW/ defeat: validating before RNX_COP staged any data
    parsed zero stations and reported ok. With require_stations the report fails.
    """
    empty = tmp_path / "PGN"
    empty.mkdir()
    sta = tmp_path / "TEST.STA"
    sta.write_text(_make_sta_content([{"name": "BOST"}]), encoding="ascii")

    report = validate_rinex_headers(empty, sta, require_stations=True)
    assert not report.ok
    assert report.no_rinex_found
    assert "No RINEX" in str(ValidationError(report))


def test_validate_no_rinex_found_passes_only_when_explicitly_permitted(tmp_path):
    """An empty source passes ONLY when a caller opts out deliberately.

    require_stations defaulted to False until 2026-08-04, so the vacuous pass
    was what you got by accident and the safe behaviour had to be requested.
    That is now inverted: permissiveness is the thing you must ask for.
    """
    empty = tmp_path / "RAW"
    empty.mkdir()
    sta = tmp_path / "TEST.STA"
    sta.write_text(_make_sta_content([{"name": "BOST"}]), encoding="ascii")

    report = validate_rinex_headers(empty, sta, require_stations=False)
    assert report.ok
    assert not report.no_rinex_found

    # ...and the default is now the safe one.
    strict = validate_rinex_headers(empty, sta)
    assert not strict.ok
    assert strict.no_rinex_found


def test_linux_bpe_validates_datapool_source_per_session(tmp_path):
    """Backend with rinex_source_dir validates the DATAPOOL source, not empty RAW/.

    Reproduces the PLG2 hard-abort class: an intermittent station present in the
    source for this session but missing from STA must be caught pre-BPE.
    """
    from bernese_workflow.backends import LinuxBPEBackend

    source = tmp_path / "DATAPOOL" / "PGN"
    source.mkdir(parents=True)
    # PLG2 present for session 0860 but absent from STA → RXOBV3 would hard-abort
    _write_rinex(source, "plg20860.26o", _rinex2_obs("PLG2", "LEICA GR50", "LEIAR20      NONE"))

    campaign_path = tmp_path / "GPSDATA" / "PAGENET"
    (campaign_path / "RAW").mkdir(parents=True)  # empty, as it is pre-BPE
    sta_dir = campaign_path / "STA"
    sta_dir.mkdir(parents=True)
    (sta_dir / "PAGENET.STA").write_text(
        _make_sta_content([{"name": "BOST"}]),  # PLG2 deliberately absent
        encoding="ascii",
    )

    backend = LinuxBPEBackend(
        bernese_root=tmp_path / "BERN54",
        user_dir=tmp_path / "GPSUSER",
        campaign_dir=tmp_path / "GPSDATA",
        rinex_source_dir=source,
    )

    with pytest.raises(ValidationError) as exc_info:
        backend.run("PAGENET", 2026, "0860")
    assert "PLG2" in str(exc_info.value)


def test_linux_bpe_datapool_source_empty_for_session_raises(tmp_path):
    """require_stations: source with no RINEX for the session fails loudly, not vacuously."""
    from bernese_workflow.backends import LinuxBPEBackend

    source = tmp_path / "DATAPOOL" / "PGN"
    source.mkdir(parents=True)
    # data only for 0860, but we ask for 0870 → zero matches
    _write_rinex(source, "bost0860.26o", _rinex2_obs("BOST", "LEICA GR50", "LEIAR20      NONE"))

    campaign_path = tmp_path / "GPSDATA" / "PAGENET"
    sta_dir = campaign_path / "STA"
    sta_dir.mkdir(parents=True)
    (sta_dir / "PAGENET.STA").write_text(_make_sta_content([{"name": "BOST"}]), encoding="ascii")

    backend = LinuxBPEBackend(
        bernese_root=tmp_path / "BERN54",
        user_dir=tmp_path / "GPSUSER",
        campaign_dir=tmp_path / "GPSDATA",
        rinex_source_dir=source,
    )

    with pytest.raises(ValidationError) as exc_info:
        backend.run("PAGENET", 2026, "0870")
    assert "No RINEX" in str(exc_info.value)


def test_the_sta_file_given_is_the_one_headers_are_checked_against(tmp_path):
    """REPR_MODE (run_year): the base campaign has no STA/ and the private
    campaigns do not exist before the BPE, so the check reads the STA R2S_COP
    will copy, ${V_REFDIR}/${V_STAINF}.STA. Before, it found no STA and skipped."""
    from bernese_workflow.backends import LinuxBPEBackend

    source = tmp_path / "DATAPOOL" / "PGN"
    source.mkdir(parents=True)
    _write_rinex(source, "plg20860.26o", _rinex2_obs("PLG2", "LEICA GR50", "LEIAR20      NONE"))
    (tmp_path / "GPSDATA" / "PAGENET").mkdir(parents=True)  # no RAW/, no STA/
    ref = tmp_path / "DATAPOOL" / "REF54"
    ref.mkdir()
    (ref / "PGN.STA").write_text(_make_sta_content([{"name": "BOST"}]), encoding="ascii")

    backend = LinuxBPEBackend(
        bernese_root=tmp_path / "BERN54",
        user_dir=tmp_path / "GPSUSER",
        campaign_dir=tmp_path / "GPSDATA",
        rinex_source_dir=source,
        sta_file=ref / "PGN.STA",
    )
    with pytest.raises(ValidationError) as exc_info:
        backend._preflight_rinex("PAGENET", 2026, "0860")
    assert "PLG2" in str(exc_info.value)


def test_a_required_preflight_that_cannot_run_refuses_instead_of_skipping(tmp_path):
    from bernese_workflow.backends import LinuxBPEBackend

    source = tmp_path / "DATAPOOL" / "PGN"
    source.mkdir(parents=True)
    (tmp_path / "GPSDATA" / "PAGENET").mkdir(parents=True)
    kw = {
        "bernese_root": tmp_path / "BERN54",
        "user_dir": tmp_path / "GPSUSER",
        "campaign_dir": tmp_path / "GPSDATA",
        "rinex_source_dir": source,
        "sta_file": tmp_path / "DATAPOOL" / "REF54" / "PGN.STA",  # absent
    }
    LinuxBPEBackend(**kw)._preflight_rinex("PAGENET", 2026, "0860")  # warns, as before
    with pytest.raises(FileNotFoundError, match="PGN.STA"):
        LinuxBPEBackend(**kw, preflight_required=True)._preflight_rinex("PAGENET", 2026, "0860")


# ===========================================================================
# Task C2 — compressed and Hatanaka RINEX recognition
#
# These tests exist because the 128 that preceded them all passed while
# `_is_rinex_obs` was blind to every file in a real DATAPOOL. The fixtures
# above use uncompressed `.YYo`/`.rnx` names; the archive on gps3 contains
# 3,010 `.gz` and 20 `.Z` files and not one uncompressed observation file.
# A suite whose fixtures do not span the production filename space cannot
# fail on a matcher bug, however wrong the matcher is.
# ===========================================================================

# Real DATAPOOL on gps3 — used by the integration test below when present.
_GPS3_DATAPOOL = Path("/home/gps3/GPSDATA/DATAPOOL/PGN")
_GPS3_STA = Path("/home/gps3/GPSDATA/DATAPOOL/REF54/PGN.STA")


def _lzw_compress_small(data: bytes) -> bytes:
    """Encode `data` as a UNIX-compress (.Z) stream. Small inputs only.

    Nothing on a stock Ubuntu box can *write* .Z — `compress`/`ncompress` are
    not installed and GNU gzip only reads the format — so a `.Z` fixture has to
    be either committed as a binary blob or generated here. Generated wins: the
    real samples are ~1.6 MB, and a committed blob is opaque to review.

    The `compress` format pads the code stream to an 8-code boundary each time
    the code width grows, a bug-compatibility quirk that is awkward to
    reproduce. We avoid it rather than implement it: width starts at 9 bits and
    only grows once the dictionary reaches 512. Block mode reserves 256 as
    CLEAR so codes are issued from 257, leaving 255 entries of headroom — one
    per emitted code. Keep fixtures small and the width never changes.

    Verified round-tripping through GNU `gzip -dc` on gps3, 2026-08-03.
    """
    MAX_9BIT = 512
    dictionary: dict[bytes, int] = {bytes([i]): i for i in range(256)}
    next_code = 257
    w = b""
    codes: list[int] = []

    for byte in data:
        c = bytes([byte])
        wc = w + c
        if wc in dictionary:
            w = wc
            continue
        codes.append(dictionary[w])
        if next_code >= MAX_9BIT:
            raise ValueError(
                "fixture too large for the 9-bit-only encoder "
                f"(dictionary hit {next_code}); shorten it"
            )
        dictionary[wc] = next_code
        next_code += 1
        w = c
    if w:
        codes.append(dictionary[w])
    if next_code >= MAX_9BIT:
        raise ValueError("fixture too large for the 9-bit-only encoder")

    out = bytearray(b"\x1f\x9d")
    out.append(0x80 | 16)  # block mode | maxbits=16
    bitbuf = bitcount = 0
    for code in codes:
        bitbuf |= code << bitcount
        bitcount += 9
        while bitcount >= 8:
            out.append(bitbuf & 0xFF)
            bitbuf >>= 8
            bitcount -= 8
    if bitcount:
        out.append(bitbuf & 0xFF)
    return bytes(out)


def _crinex(rinex_text: str) -> str:
    """Wrap a RINEX header in CRINEX (Hatanaka) framing.

    The point of this fixture: a CRINEX file carries the original RINEX header
    VERBATIM after two CRINEX lines, and compacts only the observation records
    below END OF HEADER. So header validation needs decompression but never
    `crx2rnx`. Shape copied from a real PZAM0860.26d.gz on gps3.
    """
    return (
        "1.0                 COMPACT RINEX FORMAT"
        "                    CRINEX VERS   / TYPE\n"
        "RNX2CRX ver.4.0.7                       "
        "28-03-26 00:01      CRINEX PROG / DATE\n"
    ) + rinex_text


# --- name recognition -------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        # RINEX 2 short name, plain observation
        "pgsn0010.24o",
        "PGSN0010.24O",
        "pgsn0010.24o.gz",
        "PGSN0010.24O.Z",
        # RINEX 2 short name, Hatanaka
        "pgsn0010.24d",
        "PZAM0860.26d.gz",
        "GFCN0100.23D.Z",
        # RINEX 3 long name, plain
        "PGSN00PHL_R_20240010000_01D_30S_MO.rnx",
        "PGSN00PHL_R_20240010000_01D_30S_MO.rnx.gz",
        # RINEX 3 long name, Hatanaka
        "PGSN00PHL_R_20240010000_01D_30S_MO.crx",
        "CUSV00THA_R_20260860000_01D_30S_MO.crx.gz",
        # Generic / Bernese copy
        "something.obs",
        "PLG2_20260870.RXO",
        "PLG2_20260870.RXO.gz",
    ],
)
def test_is_rinex_obs_accepts_real_datapool_names(name):
    """Every form that actually occurs in a PAGENET/IGS DATAPOOL must match."""
    assert _is_rinex_obs(Path(name)), f"{name} should be recognised as RINEX OBS"


@pytest.mark.parametrize(
    "name",
    [
        # Navigation, meteorological, glonass — no REC/ANT records to read.
        "pgsn0010.24n",
        "pgsn0010.24n.gz",
        "PGSN0010.24N.Z",
        "pgsn0010.24m",
        "pgsn0010.24g",
        # Products that share the directory but are not observations.
        "COD22442.SP3.Z",
        "COD22442.CLK.Z",
        "COD22442.BIA.Z",
        "PGN.STA",
        # No extension at all, and bare compression.
        "README",
        "archive.gz",
    ],
)
def test_is_rinex_obs_rejects_non_observation_files(name):
    """Nav/met/product files must not be pulled into the station set."""
    assert not _is_rinex_obs(Path(name)), f"{name} should NOT be treated as RINEX OBS"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("PZAM0860.26d.gz", "PZAM0860.26d"),
        ("GFCN0100.23D.Z", "GFCN0100.23D"),
        ("CUSV00THA_R_20260860000_01D_30S_MO.crx.gz", "CUSV00THA_R_20260860000_01D_30S_MO.crx"),
        ("PGSN00PHL_R_20240010000_01D_30S_MO.rnx.gz", "PGSN00PHL_R_20240010000_01D_30S_MO.rnx"),
        ("pgsn0010.24o", "pgsn0010.24o"),  # nothing to strip
        ("weird.24o.gz.Z", "weird.24o"),  # right-to-left, repeatedly
        ("noextension", "noextension"),
    ],
)
def test_strip_compression_suffixes(name, expected):
    """Stripping is right-to-left and looping — one pass is not enough."""
    assert _strip_compression_suffixes(name) == expected


# --- reading through compression --------------------------------------------


def test_open_rinex_text_reads_plaintext(tmp_path):
    p = tmp_path / "pgsn0010.24o"
    p.write_text(_rinex2_obs("PGSN"), encoding="ascii")
    with _open_rinex_text(p) as fh:
        assert "MARKER NAME" in "".join(fh)


def test_open_rinex_text_reads_gzip(tmp_path):
    p = tmp_path / "pgsn0010.24o.gz"
    with _gzip.open(p, "wt", encoding="ascii") as fh:
        fh.write(_rinex2_obs("PGSN"))
    with _open_rinex_text(p) as fh:
        assert "MARKER NAME" in "".join(fh)


@pytest.mark.skipif(shutil.which("gzip") is None, reason="GNU gzip required to read .Z")
def test_open_rinex_text_reads_lzw_dot_z(tmp_path):
    """Python's gzip cannot read .Z; the validator must shell out to GNU gzip."""
    text = _rinex2_obs("PGSN")
    p = tmp_path / "pgsn0010.24o.Z"
    p.write_bytes(_lzw_compress_small(text.encode("ascii")))

    # Guard the premise: if Python could read it, the subprocess path would be
    # dead code and this test would be asserting nothing. BadGzipFile is the
    # specific failure — gzip magic is 1f 8b, LZW is 1f 9d.
    with pytest.raises(_gzip.BadGzipFile):
        with _gzip.open(p, "rt") as fh:
            fh.read()

    with _open_rinex_text(p) as fh:
        assert "MARKER NAME" in "".join(fh)


@pytest.mark.skipif(shutil.which("gzip") is None, reason="GNU gzip required to read .Z")
def test_lzw_fixture_is_readable_by_system_gzip(tmp_path):
    """The fixture generator must produce a stream GNU gzip actually accepts."""
    raw = _rinex2_obs("PGSN").encode("ascii")
    p = tmp_path / "x.Z"
    p.write_bytes(_lzw_compress_small(raw))
    proc = subprocess.run(["gzip", "-dc", str(p)], capture_output=True)
    assert proc.returncode == 0
    assert proc.stdout == raw


@pytest.mark.skipif(shutil.which("gzip") is None, reason="GNU gzip required to read .Z")
def test_open_rinex_text_early_exit_on_dot_z_is_not_an_error(tmp_path):
    """Stopping at END OF HEADER kills gzip with SIGPIPE; that must not raise.

    The validator reads a few hundred bytes of a multi-megabyte file, so the
    subprocess is always cut off mid-write. Its resulting 141 exit status is
    meaningless and must not be checked — the inverse of the swallowed-status
    bugs this project has hit repeatedly.
    """
    body = _rinex2_obs("PGSN")
    p = tmp_path / "pgsn0010.24o.Z"
    p.write_bytes(_lzw_compress_small(body.encode("ascii")))

    with _open_rinex_text(p) as fh:
        first = next(iter(fh))  # read ONE line, then abandon the stream
    assert "RINEX VERSION" in first  # context exit must not raise


# --- the header parser, end to end ------------------------------------------


def test_parse_rinex_headers_reads_compressed_and_hatanaka(tmp_path):
    """One session, four real-world encodings, four stations recovered."""
    src = tmp_path / "PGN"
    src.mkdir()

    (src / "paaa0010.24o").write_text(_rinex2_obs("PAAA"), encoding="ascii")

    with _gzip.open(src / "pbbb0010.24d.gz", "wt", encoding="ascii") as fh:
        fh.write(_crinex(_rinex2_obs("PBBB")))

    (src / "pccc0010.24o.Z").write_bytes(_lzw_compress_small(_rinex2_obs("PCCC").encode("ascii")))

    with _gzip.open(
        src / "PDDD00PHL_R_20240010000_01D_30S_MO.crx.gz", "wt", encoding="ascii"
    ) as fh:
        fh.write(_crinex(_rinex2_obs("PDDD")))

    # Must be ignored: navigation file for the same session.
    with _gzip.open(src / "paaa0010.24n.gz", "wt", encoding="ascii") as fh:
        fh.write(
            "     2.11           NAVIGATION DATA                         RINEX VERSION / TYPE\n"
        )

    headers = _parse_rinex_headers(src, year=2024, session="0010")
    assert set(headers) == {"PAAA", "PBBB", "PCCC", "PDDD"}
    assert headers["PBBB"]["receiver"] == "LEICA GR50"  # _rinex2_obs default
    assert headers["PDDD"]["antenna"] == "LEIAR20      NONE"


def test_hatanaka_header_needs_no_crx2rnx(tmp_path):
    """CRINEX stores the RINEX header verbatim — decompression alone suffices.

    Pinning this because it is the finding that kept C2 small: no RNXCMP build,
    no `hatanaka` package, no crx2rnx invocation anywhere in validation.
    """
    src = tmp_path / "PGN"
    src.mkdir()
    with _gzip.open(src / "pzam0860.26d.gz", "wt", encoding="ascii") as fh:
        fh.write(_crinex(_rinex2_obs("PZAM", "LEICA GR25", "LEIAR20      LEIM")))

    headers = _parse_rinex_headers(src, year=2026, session="0860")
    assert headers["PZAM"] == {"receiver": "LEICA GR25", "antenna": "LEIAR20      LEIM"}


def test_unreadable_member_warns_but_does_not_abort_the_scan(tmp_path):
    """One corrupt archive member must not fail validation of the other 676."""
    src = tmp_path / "PGN"
    src.mkdir()
    (src / "pgoo0010.24o").write_text(_rinex2_obs("PGOO"), encoding="ascii")
    (src / "pbad0010.24o.gz").write_bytes(b"\x1f\x8b\x08 truncated garbage")

    headers = _parse_rinex_headers(src, year=2024, session="0010")
    assert "PGOO" in headers


# --- integration against the real archive on gps3 ---------------------------


@pytest.mark.skipif(
    not _GPS3_DATAPOOL.is_dir() or not _GPS3_STA.is_file(),
    reason="real gps3 DATAPOOL not present (expected off-host)",
)
def test_real_gps3_datapool_is_visible_to_the_validator():
    """The regression that motivated C2, asserted against the real archive.

    Before the fix this returned zero stations for every session — the state
    that would have let a full BPE run proceed on unvalidated data.
    """
    headers = _parse_rinex_headers(_GPS3_DATAPOOL, year=2026, session="0860")
    assert len(headers) > 50, f"expected the DOY 086 network, got {len(headers)}"
    assert "PZAM" in headers  # RINEX 2 Hatanaka, gzipped
    assert "CUSV" in headers  # RINEX 3 long name, Hatanaka, gzipped
    assert all(h["receiver"] or h["antenna"] for h in headers.values())


# --- station-code resolution across mixed naming conventions ----------------


def _rinex2_with_markers(marker_name: str, marker_number: str) -> str:
    """RINEX 2 header carrying both MARKER NAME and MARKER NUMBER."""
    return (
        "     2.11           OBSERVATION DATA    M                   RINEX VERSION / TYPE\n"
        f"{marker_name:<60}MARKER NAME         \n"
        f"{marker_number:<60}MARKER NUMBER       \n"
        f"{'':20}{'LEICA GR50':<20}{'4.52':<20}REC # / TYPE / VERS \n"
        f"{'':20}{'LEIAR25.R4      LEIT':<20}{'':20}ANT # / TYPE        \n"
        f"{'':60}END OF HEADER       \n"
    )


@pytest.mark.parametrize(
    ("marker_name", "marker_number", "filename_code", "expected", "why"),
    [
        # PAGENET CORS: descriptive name, code in MARKER NUMBER.
        ("BOGO CITY", "PBOG", "PBOG", "PBOG", "MARKER NUMBER wins over descriptive name"),
        ("SAN FERNANDO", "PSNR", "PSNR", "PSNR", "multi-word name must not be truncated"),
        # IGS fiducial: code in MARKER NAME, DOMES in MARKER NUMBER.
        ("CUSV", "21904S001", "CUSV", "CUSV", "DOMES number is not a station code"),
        ("DAEJ", "23902M002", "DAEJ", "DAEJ", "MARKER NAME used when it is a bare code"),
        # Degenerate headers fall back to the filename.
        ("", "", "PZAM", "PZAM", "empty headers fall back to filename"),
        ("SOME LONG SITE NAME", "", "PTAG", "PTAG", "unusable name falls back to filename"),
    ],
)
def test_resolve_station_code(marker_name, marker_number, filename_code, expected, why):
    got = _resolve_station_code(
        filename_code=filename_code,
        marker_name=marker_name,
        marker_number=marker_number,
        source="test",
    )
    assert got == expected, why


def test_pagenet_descriptive_marker_name_does_not_shadow_station_code(tmp_path):
    """Regression: 'BOGO CITY' must resolve to PBOG, not BOGO.

    Taking MARKER NAME[:4] reported 9 of 72 real DOY 086 stations as absent from
    PGN.STA, on data that processes correctly. A validator that fails on good
    data gets disabled, which is worse than not having it.
    """
    src = tmp_path / "PGN"
    src.mkdir()
    with _gzip.open(src / "PBOG0860.26d.gz", "wt", encoding="ascii") as fh:
        fh.write(_crinex(_rinex2_with_markers("BOGO CITY", "PBOG")))

    headers = _parse_rinex_headers(src, year=2026, session="0860")
    assert "PBOG" in headers
    assert "BOGO" not in headers


def test_igs_and_pagenet_conventions_coexist_in_one_session(tmp_path):
    """Both naming schemes appear in the same campaign; both must resolve."""
    src = tmp_path / "PGN"
    src.mkdir()
    with _gzip.open(src / "PBOG0860.26d.gz", "wt", encoding="ascii") as fh:
        fh.write(_crinex(_rinex2_with_markers("BOGO CITY", "PBOG")))
    with _gzip.open(
        src / "CUSV00THA_R_20260860000_01D_30S_MO.crx.gz", "wt", encoding="ascii"
    ) as fh:
        fh.write(_crinex(_rinex2_with_markers("CUSV", "21904S001")))

    headers = _parse_rinex_headers(src, year=2026, session="0860")
    assert set(headers) == {"PBOG", "CUSV"}


def test_dot_directories_are_not_scanned(tmp_path):
    """Hand-quarantined data must not be resurrected by the recursive walk.

    gps3's DATAPOOL carries `.excluded_plg2/` holding the two intermittent PLG2
    files set aside during the training week. rglob descends into it, so the
    validator reported PLG2 missing from PGN.STA on DOY 086/088 — files that
    RNX_COP, which globs without recursing, will never stage.
    """
    src = tmp_path / "PGN"
    (src / ".excluded_plg2").mkdir(parents=True)
    (src / "pgoo0860.26o").write_text(_rinex2_obs("PGOO"), encoding="ascii")
    (src / ".excluded_plg2" / "plg20860.26o").write_text(_rinex2_obs("PLG2"), encoding="ascii")

    headers = _parse_rinex_headers(src, year=2026, session="0860")
    assert "PGOO" in headers
    assert "PLG2" not in headers, "quarantined station must stay quarantined"


def test_ordinary_subdirectories_are_still_scanned(tmp_path):
    """Only dot-directories are skipped; normal nesting still works."""
    src = tmp_path / "PGN"
    (src / "daily").mkdir(parents=True)
    (src / "daily" / "pgoo0860.26o").write_text(_rinex2_obs("PGOO"), encoding="ascii")

    headers = _parse_rinex_headers(src, year=2026, session="0860")
    assert "PGOO" in headers


# ---------------------------------------------------------------------------
# Equipment history: the STA entry that applies is the one valid on the day
# ---------------------------------------------------------------------------
# EXAMPLE.STA's WSRT changed antenna on 2023-12-07 12:00 (AOAD/M_T -> LEIAR25.R4).
# Validating 2023 day 010 against the LATEST entry refused a correct file, which
# stopped a real EXAMPLE run on finch (2026-10-27).

_WSRT_HISTORY = [
    {"name": "WSRT", "receiver": "SEPT POLARX5", "antenna": "AOAD/M_T",
     "from": "2018 12 17 00 00 00", "to": "2023 12 07 11 59 59"},
    {"name": "WSRT", "receiver": "SEPT POLARX5", "antenna": "LEIAR25.R4",
     "from": "2023 12 07 12 00 00", "to": " " * 19},
]  # fmt: skip


def _wsrt(tmp_path, antenna, year2):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(raw_dir, f"WSRT001a.{year2}o", _rinex2_obs("WSRT", "SEPT POLARX5", antenna))
    sta = tmp_path / "TEST.STA"
    sta.write_text(_make_sta_content(_WSRT_HISTORY), encoding="ascii")
    return raw_dir, sta


def test_a_day_before_an_equipment_change_is_checked_against_the_old_entry(tmp_path):
    raw_dir, sta = _wsrt(tmp_path, "AOAD/M_T        DUTD", "23")
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2023, 1, 10))
    assert report.ok, report.mismatches


def test_a_day_after_the_change_rejects_the_old_antenna(tmp_path):
    raw_dir, sta = _wsrt(tmp_path, "AOAD/M_T        DUTD", "24")
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2024, 1, 10))
    assert not report.ok
    assert report.mismatches[0].sta_value.startswith("LEIAR25.R4")


def test_on_the_day_of_a_change_either_entry_is_accepted(tmp_path):
    for antenna in ("AOAD/M_T        DUTD", "LEIAR25.R4      LEIT"):
        sub = tmp_path / antenna[:4].replace("/", "_")
        sub.mkdir()
        raw_dir, sta = _wsrt(sub, antenna, "23")
        assert validate_rinex_headers(raw_dir, sta, day=dt.date(2023, 12, 7)).ok, antenna


def test_a_day_no_entry_covers_is_reported_missing(tmp_path):
    raw_dir, sta = _wsrt(tmp_path, "AOAD/M_T        DUTD", "17")
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2017, 1, 10))
    assert report.missing_from_sta == ["WSRT"]
    # Known to the STA, so the report says it is a gap, not an unknown station.
    assert any("WSRT: no STA TYPE 002 entry valid on 2017-01-10" in w for w in report.warnings)


def test_the_session_sets_the_day_when_files_are_filtered_by_session(tmp_path):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(
        raw_dir, "WSRT0100.23o", _rinex2_obs("WSRT", "SEPT POLARX5", "AOAD/M_T        DUTD")
    )
    sta = tmp_path / "TEST.STA"
    sta.write_text(_make_sta_content(_WSRT_HISTORY), encoding="ascii")
    assert validate_rinex_headers(raw_dir, sta, year=2023, session="0100").ok


def test_without_a_day_the_latest_entry_is_used_as_before(tmp_path):
    raw_dir, sta = _wsrt(tmp_path, "AOAD/M_T        DUTD", "23")
    assert not validate_rinex_headers(raw_dir, sta).ok


def test_the_backend_preflight_uses_the_sessions_date_for_raw(tmp_path):
    """run() validates the campaign RAW/ unfiltered when no source dir is set; it
    must still judge each file by the session's STA entry, not the latest."""
    from bernese_workflow.backends import LinuxBPEBackend

    camp = tmp_path / "P" / "EXAMPLE"
    (camp / "STA").mkdir(parents=True)
    (camp / "RAW").mkdir()
    _write_rinex(
        camp / "RAW", "WSRT0100.23o", _rinex2_obs("WSRT", "SEPT POLARX5", "AOAD/M_T        DUTD")
    )
    (camp / "STA" / "EXAMPLE.STA").write_text(_make_sta_content(_WSRT_HISTORY), encoding="ascii")
    be = LinuxBPEBackend(tmp_path, tmp_path, tmp_path / "P")
    be._preflight_rinex("EXAMPLE", 2023, "0100")  # raises ValidationError on a mismatch


def test_overlapping_windows_are_accepted_but_reported(tmp_path):
    """LUZON.STA (gps3, 2026-10-27) has S01R entries whose windows overlap each
    other, not just meet at a change. Either entry may match, but the overlap is
    a data error in the STA and must be said, not resolved silently."""
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(
        raw_dir, "S01R0100.25o", _rinex2_obs("S01R", "TRIMBLE ALLOY", "LEIAR25.R4      LEIT")
    )
    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content(
            [
                {"name": "S01R", "receiver": "TRIMBLE NETR9", "antenna": "LEIAR25.R4",
                 "from": "2024 01 01 00 00 00", "to": "2025 12 31 23 59 59"},
                {"name": "S01R", "receiver": "TRIMBLE ALLOY", "antenna": "LEIAR25.R4",
                 "from": "2025 04 15 00 00 00", "to": " " * 19},
            ]
        ),
        encoding="ascii",
    )  # fmt: skip
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2025, 6, 1))
    assert report.ok
    assert any("S01R" in w and "overlap" in w for w in report.warnings), report.warnings


def test_a_change_day_is_not_reported_as_an_overlap(tmp_path):
    raw_dir, sta = _wsrt(tmp_path, "AOAD/M_T        DUTD", "23")
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2023, 12, 7))
    assert report.ok and report.warnings == []


def _s01r_two_rows(tmp_path, first_to, second_from, second_name="S01R"):
    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(
        raw_dir, "S01R0100.25o", _rinex2_obs("S01R", "TRIMBLE ALLOY", "LEIAR25.R4      LEIT")
    )
    content = _make_sta_content(
        [
            {"name": "S01R", "receiver": "TRIMBLE NETR9", "antenna": "LEIAR25.R4",
             "from": "2024 01 01 00 00 00", "to": first_to},
            {"name": "S01R", "receiver": "TRIMBLE ALLOY", "antenna": "LEIAR25.R4",
             "from": second_from, "to": " " * 19},
        ]
    )  # fmt: skip
    if second_name != "S01R":
        head, sep, last = content.rpartition("S01R 00000S000")
        content = head + f"{second_name:<14}" + last
    sta = tmp_path / "TEST.STA"
    sta.write_text(content, encoding="ascii")
    return raw_dir, sta


def test_an_igs_style_shared_boundary_is_not_an_overlap(tmp_path):
    """One row ends at the instant the next begins: the IGS convention. The
    header check used to call this an overlap while station_files did not;
    both now use rinex_header_validator.windows_overlap."""
    raw_dir, sta = _s01r_two_rows(tmp_path, "2025 04 15 00 00 00", "2025 04 15 00 00 00")
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2025, 4, 15))
    assert report.ok and report.warnings == [], report.warnings


def test_rows_under_two_full_names_are_not_an_overlap(tmp_path):
    """Bernese keys TYPE 002 on the full 16-column name; two names that share a
    code are two stations, as station_files treats them."""
    raw_dir, sta = _s01r_two_rows(
        tmp_path, "2025 12 31 23 59 59", "2025 04 15 00 00 00", second_name="S01R 99999M001"
    )
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2025, 6, 1))
    assert not any("overlap" in w for w in report.warnings), report.warnings
    # Not an overlap, but not silent either: the match accepts either name.
    assert any("2 STA TYPE 002 names are valid" in w for w in report.warnings), report.warnings


def test_both_checks_agree_on_the_same_rows(tmp_path):
    """The same STA through station_files and the header check: one verdict."""
    from bernese_workflow.rinex_header_validator import sta_type002_rows
    from bernese_workflow.station_files import _overlap

    cases = [
        ("2025 04 15 00 00 00", "2025 04 15 00 00 00", False),  # shared boundary
        ("2025 12 31 23 59 59", "2025 04 15 00 00 00", True),   # real overlap
        ("2025 04 14 23 59 59", "2025 04 15 00 00 00", False),  # gap of 1 s
    ]  # fmt: skip
    for i, (to, frm, expected) in enumerate(cases):
        d = tmp_path / str(i)
        d.mkdir()
        raw_dir, sta = _s01r_two_rows(d, to, frm)
        a, b = sta_type002_rows(sta.read_text())
        header_says = any(
            "overlap" in w
            for w in validate_rinex_headers(raw_dir, sta, day=dt.date(2025, 4, 15)).warnings
        )
        assert _overlap(a, b) is expected and header_says is expected, (to, frm)


def test_a_row_with_an_unparseable_date_is_not_an_overlap(tmp_path):
    """station_files reports such a row as sta_bad_date and leaves it out of
    its overlap check; the header check must not call it an overlap either
    (its None dates would otherwise read as open at both ends)."""
    from bernese_workflow.station_files import check_sta

    raw_dir, sta = _s01r_two_rows(tmp_path, "2025 04 14 00 00 00", "2025 99 99 00 00 00")
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2025, 3, 1))
    assert not any("overlap" in w for w in report.warnings), report.warnings
    kinds = {f.kind for f in check_sta(sta.read_text(), "TEST.STA")}
    assert "sta_bad_date" in kinds and "sta_overlap" not in kinds, kinds


# --- single-instant rows (FROM == TO) --------------------------------------
#
# A shared boundary between two ranges is not an overlap (the IGS convention,
# pinned above). A row whose FROM equals its TO has no extent of its own, so
# that rule cannot apply to it: its one instant is all it covers. These pin
# what the rule does with it.

_T = "2025 04 15 00 00 00"
_SINGLE_INSTANT_CASES = [
    # (row 1 from, to), (row 2 from, to), overlap?
    ((_T, _T), (_T, _T), True),  # two single instants at the same instant
    ((_T, _T), (_T, "2025 06 01 00 00 00"), True),  # instant at the other's start
    ((_T, _T), ("2025 01 01 00 00 00", _T), True),  # instant at the other's end
    ((_T, _T), ("2025 01 01 00 00 00", "2025 06 01 00 00 00"), True),  # inside a range
    ((_T, _T), ("2025 04 15 00 00 01", "2025 04 15 00 00 01"), False),  # 1 s apart
    (("2025 01 01 00 00 00", _T), (_T, "2025 06 01 00 00 00"), False),  # shared boundary
]
_CASE_IDS = [
    "same-instant",
    "instant-at-start",
    "instant-at-end",
    "instant-inside",
    "instants-1s-apart",
    "shared-boundary",
]


def _when(field):
    return dt.datetime(*(int(x) for x in field.split()))


@pytest.mark.parametrize(("one", "two", "expected"), _SINGLE_INSTANT_CASES, ids=_CASE_IDS)
def test_windows_overlap_on_single_instants(one, two, expected):
    from bernese_workflow.rinex_header_validator import windows_overlap

    a, b = [_when(x) for x in one], [_when(x) for x in two]
    # The rule is symmetric: which row comes first in the file cannot matter.
    assert windows_overlap(*a, *b) is expected
    assert windows_overlap(*b, *a) is expected


@pytest.mark.parametrize(("one", "two", "expected"), _SINGLE_INSTANT_CASES, ids=_CASE_IDS)
def test_both_checks_agree_on_single_instant_rows(tmp_path, one, two, expected):
    """Two rows of one full name with different receivers, so where they
    overlap they disagree. station_files and the header check: one verdict."""
    from bernese_workflow.rinex_header_validator import sta_type002_rows
    from bernese_workflow.station_files import _overlap, check_sta

    raw_dir = tmp_path / "RAW"
    raw_dir.mkdir()
    _write_rinex(
        raw_dir, "S01R1050.25o", _rinex2_obs("S01R", "TRIMBLE ALLOY", "LEIAR25.R4      LEIT")
    )
    sta = tmp_path / "TEST.STA"
    sta.write_text(
        _make_sta_content(
            [
                {"name": "S01R", "receiver": "TRIMBLE NETR9", "antenna": "LEIAR25.R4",
                 "from": one[0], "to": one[1]},
                {"name": "S01R", "receiver": "TRIMBLE ALLOY", "antenna": "LEIAR25.R4",
                 "from": two[0], "to": two[1]},
            ]
        ),
        encoding="ascii",
    )  # fmt: skip
    a, b = sta_type002_rows(sta.read_text())
    assert _overlap(a, b) is expected
    kinds = {f.kind for f in check_sta(sta.read_text(), "TEST.STA")}
    assert ("sta_overlap" in kinds) is expected, kinds
    report = validate_rinex_headers(raw_dir, sta, day=dt.date(2025, 4, 15))
    assert any("overlap" in w for w in report.warnings) is expected, report.warnings


# --- naming stations the way RXOBV3 will (STANAM) ----------------------------


def _user_dir_with_stanam(tmp_path: Path, stanam: str | None, pcf: str = "PHSUP_DLY") -> Path:
    """A GPSUSER with a PCF whose RXOBV3 steps run in R2S_GEN, and that panel."""
    user = tmp_path / "GPSUSER"
    (user / "PCF").mkdir(parents=True)
    (user / "PCF" / f"{pcf}.PCF").write_text(
        "PID SCRIPT   OPT_DIR   PID/SUB\n"
        "221  RXOBV3AP  R2S_GEN   CPU=ANY; WAIT=212\n"
        "222  RXOBV3_P  R2S_GEN   CPU=ANY; WAIT=221;  PARALLEL=221\n"
    )
    if stanam is not None:
        (user / "OPT" / "R2S_GEN").mkdir(parents=True)
        (user / "OPT" / "R2S_GEN" / "RXOBV3.INP").write_text(
            '  STAINFO 1 "./DUMMY/STA/$(STAINF).STA"\n'
            f'  STANAM 1 "{stanam}"\n'
            "  ## widget = combobox\n"
        )
    return user


def test_read_stanam_follows_the_pcf_to_its_rxobv3_panel(tmp_path):
    user = _user_dir_with_stanam(tmp_path, "FILE_NAME")
    assert read_stanam(user, "PHSUP_DLY") == "FILE_NAME"
    assert read_stanam(user, "PHSUP_DLY.PCF") == "FILE_NAME"


def test_read_stanam_is_none_when_it_cannot_be_read(tmp_path):
    user = _user_dir_with_stanam(tmp_path, None)
    assert read_stanam(user, "PHSUP_DLY") is None  # no panel
    assert read_stanam(user, "OTHER") is None  # no PCF


def test_file_name_mode_names_the_station_from_the_file(tmp_path):
    """MNAY 2025 DOY 289: MARKER NUMBER says MNA2, Bernese reads it as MNAY."""
    src = tmp_path / "RNX"
    src.mkdir()
    _write_rinex(src, "MNAY2890.25o", _rinex2_with_markers("MNAY", "MNA2"))
    assert set(_parse_rinex_headers(src, year=2025, session="2890")) == {"MNA2"}
    assert set(_parse_rinex_headers(src, year=2025, session="2890", name_from_file=True)) == {
        "MNAY"
    }


def test_preflight_names_stations_as_the_pcf_rxobv3_panel_does(tmp_path):
    """With STANAM FILE_NAME the MNA2 header is not a missing station."""
    from bernese_workflow.backends import LinuxBPEBackend

    src = tmp_path / "RNX"
    src.mkdir()
    _write_rinex(src, "MNAY2890.25o", _rinex2_with_markers("MNAY", "MNA2"))
    sta = tmp_path / "PHSUP.STA"
    sta.write_text(_make_sta_content([{"name": "MNAY", "antenna": "LEIAR25.R4"}]), encoding="ascii")

    def backend(stanam):
        sub = tmp_path / str(stanam)
        return LinuxBPEBackend(
            bernese_root=sub / "BERN54",
            user_dir=_user_dir_with_stanam(sub, stanam),
            campaign_dir=sub / "GPSDATA",
            pcf_file="PHSUP_DLY",
            rinex_source_dir=src,
            sta_file=sta,
            preflight_required=True,
        )

    backend("FILE_NAME")._preflight_rinex("PHSUP", 2025, "2890")
    with pytest.raises(ValidationError) as exc_info:
        backend("MARKER_DOMES")._preflight_rinex("PHSUP", 2025, "2890")
    assert exc_info.value.report.missing_from_sta == ["MNA2"]


def test_receiver_names_match_whatever_their_case(tmp_path):
    """TNML: headers 'Trimble NetR9', STA 'TRIMBLE NETR9'; it solves every day."""
    src = tmp_path / "RNX"
    src.mkdir()
    _write_rinex(src, "TNML0100.25o", _rinex2_obs("TNML", "Trimble NetR9", "LEIAR20      NONE"))
    sta = tmp_path / "X.STA"
    sta.write_text(
        _make_sta_content([{"name": "TNML", "receiver": "TRIMBLE NETR9", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )
    report = validate_rinex_headers(src, sta, year=2025, session="0100")
    assert report.ok, report.mismatches


def test_antenna_names_still_compare_case_sensitively(tmp_path):
    """No antenna differs by case alone in 2025, so that stays a mismatch."""
    src = tmp_path / "RNX"
    src.mkdir()
    _write_rinex(src, "TNML0100.25o", _rinex2_obs("TNML", "TRIMBLE NETR9", "Leiar20      NONE"))
    sta = tmp_path / "X.STA"
    sta.write_text(
        _make_sta_content([{"name": "TNML", "receiver": "TRIMBLE NETR9", "antenna": "LEIAR20"}]),
        encoding="ascii",
    )
    report = validate_rinex_headers(src, sta, year=2025, session="0100")
    assert [m.field for m in report.mismatches] == ["antenna"]
