"""
BPE backend implementations for Bernese GNSS Software 5.4.

BPEBackend is a typing.Protocol — any class satisfying the three-method
interface is accepted without inheritance.
"""

from __future__ import annotations

import datetime
import logging
import os
import re
import signal
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from .campaign_models import CampaignConfig

logger = logging.getLogger(__name__)

# GEN/ holds the session table (SESSIONS.SES) + general files; its omission was
# readiness gap #2 — BPE aborts early without a session table.
_SUBDIRS = ("ATM", "BPE", "GEN", "GRD", "OBS", "ORB", "ORX", "OUT", "RAW", "SOL", "STA")


@dataclass
class BPEResult:
    success: bool
    stations_survived: int | None  # count after PID 221/222 RXOBV3
    ambiguity_fixing_rate: float | None  # from PID 443 AMBXTR, 0.0-1.0
    helmchk_failed: bool  # PID 513 reference station motion
    comparf_failed: bool  # PID 514 daily repeatability
    output_files: dict[str, Path] = field(default_factory=dict)
    raw_log: str = ""


def _session_date(year: int, session: str) -> datetime.date:
    """The calendar day of a Bernese session (DOY in its first three characters)."""
    return datetime.date(year, 1, 1) + datetime.timedelta(days=int(session[:3]) - 1)


class BPEBackend(Protocol):
    def prepare_campaign(
        self, campaign_name: str, year: int, session: str, **kwargs: object
    ) -> None: ...
    def run(self, campaign_name: str, year: int, session: str) -> BPEResult: ...
    def collect_outputs(self, campaign_name: str, year: int, session: str) -> dict[str, Path]: ...


@dataclass
class SessionsResult:
    """What one multi-session BPE call reported.

    ``statuses`` maps each session the server knew about, as "<yy><ssss>", to
    its state in <PCF>.RUN (finished | error | running | waiting). A session
    missing from it was never started. It is evidence, not the verdict: a day
    is done only when its FIN is on disk (run_year checks that).
    """

    success: bool
    raw_log: str = ""
    statuses: dict[str, str] = field(default_factory=dict)


def repr_campaign_name(prefix: str, year: int, session: str) -> str:
    """The private campaign BSW's server creates for a session in REPR_MODE.

    MENU/server.cpp: REPR_MODE_CAMPAIGN + YEAR + SESSION, YEAR as two digits.
    """
    return f"{prefix}{year % 100:02d}{session}"


# "Session 253460: finished", one line per session in <PCF>.RUN.
_RUN_STATUS = re.compile(r"^\s*Session\s+(\d{6}):\s*(\w+)", re.M)


def parse_run_status(text: str) -> dict[str, str]:
    """<PCF>.RUN as {"<yy><ssss>": state}; the last line for a session wins."""
    return {m[1]: m[2].lower() for m in _RUN_STATUS.finditer(text)}


_KILL_GRACE_SEC = 10
# How long a driver's group may take to empty on its own after a normal exit.
# BSW 5.4's server sends QUIT and exits without waiting for the client, which
# then removes its temp user area and writes the PRT tail; that takes seconds.
_DRAIN_SEC = 30


def _group_exists(pgid: int) -> bool:
    """Does any process still belong to group *pgid*? EPERM means one does."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _group_drains(pgid: int, seconds: float) -> bool:
    """Wait up to *seconds* for group *pgid* to empty without being signalled."""
    deadline = time.monotonic() + seconds
    while _group_exists(pgid):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)
    return True


def _kill_group(proc: subprocess.Popen[str]) -> bool:
    """SIGTERM the process's whole group, then SIGKILL whatever is left.

    Returns True once the group is empty. Returns False, and logs an error, if
    a member survived SIGKILL's grace (uninterruptible sleep, e.g. a hung NFS
    read) or the group could not be signalled at all. Never raises: it runs
    while another exception is propagating, and must not replace it.

    The driver was started with start_new_session=True, so its pid *is* the
    group id. Using proc.pid directly (rather than os.getpgid) still reaches the
    jobs after the leader has been reaped, and cannot resolve a recycled pid to
    some unrelated process's group.

    The grace period applies to the whole group, not just the leader: a group is
    only escalated to SIGKILL if some member is still alive after the grace.
    """
    pgid = proc.pid
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return True
        except PermissionError:
            logger.error("Not permitted to signal BPE process group %s", pgid)
            return False
        deadline = time.monotonic() + _KILL_GRACE_SEC
        while True:
            proc.poll()  # reap the leader, or it answers killpg(0) as a zombie
            if not _group_exists(pgid):
                return True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.1)
    logger.error("BPE process group %s still has members after SIGKILL", pgid)
    return False


def _run_bpe_process(
    cmd: list[str], *, env: dict[str, str], timeout: float
) -> subprocess.CompletedProcess[str]:
    """Run a BPE driver in its own process group; kill the group if anything raises.

    BPE jobs are started by the CPU file as `echo '<COMMAND> ...' | sh &`, so
    they are grandchildren of the driver, in its process group. subprocess.run
    kills only the direct child on timeout, which leaves the BPE server and its
    jobs running unsupervised. A new session gives the driver a group of its
    own, so one killpg reaches all of them, and the caller's group is untouched.

    The group is also cleared after a normal return: a job that does not hold
    the output pipe lets communicate() return as soon as the driver exits, and
    would otherwise keep running into the next session. It is given
    _DRAIN_SEC to exit on its own first, because the last BPE client is
    normally still finishing (temp-area cleanup, PRT tail) when the driver
    returns; only a job still there after that is warned about and killed.

    stdin is /dev/null: a headless BPE has nothing to read, and must not block
    on, or consume, whatever the caller's fd 0 happens to be.
    """
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except BaseException as exc:
        _kill_group(proc)
        try:
            # Bounded: a process that left the group could still hold the pipe.
            stdout, stderr = proc.communicate(timeout=_KILL_GRACE_SEC)
        except subprocess.TimeoutExpired:
            logger.error("BPE output pipe still open after killing group %s", proc.pid)
            for pipe in (proc.stdout, proc.stderr):
                if pipe is not None:
                    pipe.close()
        else:
            # Keep the partial BPE log for diagnosis, as subprocess.run does.
            if isinstance(exc, subprocess.TimeoutExpired):
                # Decoded text replaces communicate()'s partial bytes, which
                # typeshed's `bytes | None` does not allow for.
                exc.stdout, exc.stderr = stdout, stderr  # type: ignore[assignment]
        raise
    # communicate() has reaped the leader, so the pgid cannot have been recycled
    # while any member is left. A member that outlasts the drain is orphaned.
    # The run still returns its result: the driver itself finished, and the
    # warning is the record that something outlived it.
    try:
        drained = _group_drains(proc.pid, _DRAIN_SEC)
    except BaseException:
        # Interrupted while waiting (Ctrl-C, a signal turned into an exception):
        # do not leave the jobs running just because the wait was cut short.
        _kill_group(proc)
        raise
    if not drained:
        logger.warning(
            "BPE driver %s exited but jobs in its process group were still running "
            "after %ss; killing them",
            proc.pid,
            _DRAIN_SEC,
        )
        _kill_group(proc)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def _parse_bpe_output(log_text: str) -> BPEResult:
    """
    Parse Bernese BPE stdout log into a BPEResult.

    Patterns are intentionally lenient — missing lines produce None/False
    rather than raising, because BPE logs vary across versions and failure
    modes may truncate output before quality-gate lines are emitted.
    """
    success = bool(re.search(r"BPE\s+finished", log_text, re.IGNORECASE))

    m = re.search(r"Stations\s+accepted\s*:\s*(\d+)", log_text, re.IGNORECASE)
    stations_survived = int(m.group(1)) if m else None

    ambiguity_fixing_rate: float | None = None
    m = re.search(r"Fixing\s+rate\s*:\s*([\d.]+)\s*%", log_text, re.IGNORECASE)
    if m:
        ambiguity_fixing_rate = float(m.group(1)) / 100.0
    else:
        m = re.search(r"Fixing\s+rate\s*:\s*([\d.]+)", log_text, re.IGNORECASE)
        if m:
            v = float(m.group(1))
            # Values > 1.0 are already in percentage form despite missing '%'
            ambiguity_fixing_rate = v / 100.0 if v > 1.0 else v

    helmchk_failed = bool(re.search(r"HELMCHK\s*:\s*failed", log_text, re.IGNORECASE))
    comparf_failed = bool(re.search(r"COMPARF\s*:\s*failed", log_text, re.IGNORECASE))

    return BPEResult(
        success=success,
        stations_survived=stations_survived,
        ambiguity_fixing_rate=ambiguity_fixing_rate,
        helmchk_failed=helmchk_failed,
        comparf_failed=comparf_failed,
        raw_log=log_text,
    )


def compute_maxpar(
    n_stations: int,
    *,
    per_station: int = 4,
    margin: int = 500,
    floor: int = 1000,
) -> int:
    """Size the ADDNEQ2 MAXPAR parameter from a network's station count.

    Heuristic from the R740 readiness eval (gap #10): ``MAXPAR ≈ N_sta×4 + margin``,
    floored at Bernese's 1000 default. A ~270-station PAGENET network → ~1580, well
    above the 1000 that silently truncates large solves. This is the readiness-doc
    rule of thumb (coordinates + troposphere dominate the parameter count), NOT a
    derived upper bound — validate against a real full-network solve before trusting
    it unattended.
    """
    if n_stations < 0:
        raise ValueError(f"n_stations must be >= 0, got {n_stations}")
    return max(floor, n_stations * per_station + margin)


# A Bernese .CRD data line: leading record index, then a 4-char station code.
_CRD_STATION_RE = re.compile(r"^\s*\d+\s+[A-Z0-9]{4}\b")


def _count_crd_stations(crd_path: Path) -> int:
    """Best-effort station count from a Bernese .CRD file.

    Counts data rows (``<idx> <CODE> ...``); header/comment lines don't match the
    index+code shape. Returns 0 on a missing/unreadable file so callers fall back
    to a default rather than crashing the run.
    """
    try:
        text = crd_path.read_text(encoding="ascii", errors="replace")
    except OSError:
        return 0
    return sum(1 for line in text.splitlines() if _CRD_STATION_RE.match(line))


class LinuxBPEBackend:
    """
    Invokes Bernese BPE via the Perl startBPE.pm API on Linux.

    bernese_root = $X  (Bernese install, e.g. ~/BERN54)
    user_dir     = $U  (user env dir,     e.g. ~/GPSUSER)
    campaign_dir = $P  (campaigns root,   e.g. ~/GPSDATA)
    """

    def __init__(
        self,
        bernese_root: str | Path,
        user_dir: str | Path,
        campaign_dir: str | Path,
        timeout_sec: int = 7200,
        rinex_source_dir: str | Path | None = None,
        pcf_file: str = "RNX2SNX",
        cpu_file: str = "USER",
        driver_script: str | Path | None = None,
        max_par: int | None = None,
        sta_file: str | Path | None = None,
        preflight_required: bool = False,
        allow_header_mismatches: bool = False,
    ) -> None:
        self.bernese_root = Path(bernese_root).expanduser()
        self.user_dir = Path(user_dir).expanduser()
        self.campaign_dir = Path(campaign_dir).expanduser()
        self.timeout_sec = timeout_sec
        # BPE run parameters (gap #3 / readiness task E). Training proved the real
        # PAGENET pipeline runs a NON-default PCF (PAGENET / PAGENET_DLY) against the
        # shipping USER.CPU — not the "RNX2SNX"/"PCF" hardcode the stub carried. These
        # are now injectable so the orchestrator can drive any PCF/CPU without editing
        # the backend.  CPU_FILE default is "USER" because USER.CPU is what Bernese
        # ships and what startBPE resolves; there is no "PCF.CPU".
        self.pcf_file = pcf_file
        self.cpu_file = cpu_file
        # Headless driver (parameterized stock rnx2snx_pcs.pl). Default keeps the
        # stock name; pagenet_pcs.pl-style drivers additionally read the PCF from
        # argv[2], which stock drivers harmlessly ignore.
        self.driver_script = Path(driver_script).expanduser() if driver_script is not None else None
        # ADDNEQ2 MAXPAR override (gap #10). None ⇒ size from the campaign CRD
        # station count at run() via compute_maxpar(); an explicit int wins over that.
        self.max_par = max_par
        # DATAPOOL RINEX source ($D/$V_RNXDIR, e.g. ~/GPSDATA/DATAPOOL/PGN).
        # When set, pre-flight validation reads RINEX headers HERE (per session)
        # instead of the campaign RAW/, which is empty until RNX_COP runs inside
        # the BPE. Validating empty RAW/ pre-BPE passes vacuously — the gap this closes.
        self.rinex_source_dir = (
            Path(rinex_source_dir).expanduser() if rinex_source_dir is not None else None
        )
        # The STA the BPE will use. R2S_COP copies ${V_REFDIR}/${V_STAINF}.STA into
        # the campaign, so before the BPE (and always for REPR_MODE, whose private
        # campaigns do not exist yet) that file is the one to check against. None:
        # the campaign's own STA/<campaign>.STA.
        self.sta_file = Path(sta_file).expanduser() if sta_file is not None else None
        # True: a check that cannot run (no source dir, no STA) raises instead of
        # logging a warning and letting the BPE start unchecked.
        self.preflight_required = preflight_required
        # True: disagreements between the headers and the STA are logged, not
        # refused. For a run that must process what another run processed. A
        # session with no RINEX at all is still refused.
        self.allow_header_mismatches = allow_header_mismatches

    def prepare_campaign(
        self,
        campaign_name: str,
        year: int,
        session: str,
        config: CampaignConfig | None = None,
        sessions_template: str | Path | None = None,
        prefetch_products: bool = False,
        product_ac: str = "COD",
        **kwargs: object,
    ) -> None:
        """Create campaign subdirectories, stage the GEN/SESSIONS.SES session
        table, and — if *config* is provided — generate the Bernese input files
        (STA, CRD, ABB, VEL, CLU, BLQ).

        File generation order: subdirs → SESSIONS.SES → (IGS products) → STA → CRD →
        ABB → VEL → CLU → BLQ. BLQ download is skipped when config.download_blq is False.

        SESSIONS.SES is written unconditionally (independent of *config*) because
        BPE aborts without it (gap #2). Pass *sessions_template* to copy an exact
        install file (e.g. $X/SUPGUI/PAN/SESSIONS.SES) instead of the built-in
        daily template.

        When *prefetch_products* is set, IGS orbit/clock products for the session are
        pre-downloaded into ORB/ via ``igs_downloader`` (Option B — replaces the retired
        in-BPE FTP_DWLD step) and a pre-flight existence check runs; a missing/incomplete
        product set raises here, BEFORE the BPE is launched.
        """
        from .campaign_builder import (
            generate_abb,
            generate_clu,
            generate_crd,
            generate_sta,
            generate_vel,
            stage_atx,
            stage_sessions_ses,
        )

        campaign_path = self.campaign_dir / campaign_name
        for subdir in _SUBDIRS:
            (campaign_path / subdir).mkdir(parents=True, exist_ok=True)
        logger.info("Campaign subdirs created: %s", campaign_path)

        # Session table (gap #2) — always, even without a CampaignConfig.
        stage_sessions_ses(
            campaign_path / "GEN",
            Path(sessions_template).expanduser() if sessions_template is not None else None,
        )

        # IGS products (Option B): pre-download + verify before any BPE run. DOY is the
        # first three chars of the Bernese session id (e.g. "0870" → 087).
        if prefetch_products:
            from .campaign_builder import prefetch_igs_products, verify_igs_products

            doy = int(session[:3])
            orb_dir = campaign_path / "ORB"
            prefetch_igs_products(orb_dir, year, doy, ac=product_ac)
            missing = verify_igs_products(orb_dir, year, doy, ac=product_ac)
            if missing:
                raise RuntimeError(
                    f"IGS products incomplete for {year}/{doy:03d} (AC={product_ac}) after "
                    f"prefetch — refusing to prepare campaign: missing {missing}"
                )
            logger.info("IGS products verified for %s/%03d", year, doy)

        if config is None:
            return

        sta_dir = campaign_path / "STA"

        # 1. STA
        (sta_dir / f"{campaign_name}.STA").write_text(
            generate_sta(config.stations), encoding="ascii"
        )
        # 2+3. CRD + ABB
        (sta_dir / f"{campaign_name}.CRD").write_text(
            generate_crd(config.stations, ref_frame=config.ref_frame, epoch=config.epoch),
            encoding="ascii",
        )
        (sta_dir / f"{campaign_name}.ABB").write_text(
            generate_abb(config.stations), encoding="ascii"
        )
        # 4. ATX staging (ATM/)
        if config.atx_source is not None:
            stage_atx(Path(config.atx_source), campaign_path / "ATM")
        # 5. VEL
        (sta_dir / f"{campaign_name}.VEL").write_text(
            generate_vel(config.stations, ref_frame=config.ref_frame),
            encoding="ascii",
        )
        # 6. CLU
        (sta_dir / f"{campaign_name}.CLU").write_text(
            generate_clu(config.stations), encoding="ascii"
        )
        # 7. BLQ
        if config.download_blq:
            from .campaign_builder import download_blq

            download_blq(
                config.stations,
                sta_dir / f"{campaign_name}.BLQ",
                model=config.blq_model,
            )

        logger.info("Campaign files generated in %s", sta_dir)

    def _stanam(self, read_stanam) -> str | None:
        """RXOBV3's STANAM for this backend's PCF, read once and warned about once."""
        if not hasattr(self, "_stanam_value"):
            self._stanam_value = read_stanam(self.user_dir, self.pcf_file)
            if self._stanam_value is None:
                logger.warning(
                    "cannot read RXOBV3's STANAM for PCF %s under %s; the header "
                    "check names stations from their headers",
                    self.pcf_file,
                    self.user_dir,
                )
        return self._stanam_value

    def _preflight_rinex(self, campaign_name: str, year: int, session: str) -> None:
        """Validate a session's RINEX headers against the STA; raise ValidationError."""
        from .rinex_header_validator import (
            PreflightUnavailable,
            ValidationError,
            read_stanam,
            validate_rinex_headers,
        )

        campaign_path = self.campaign_dir / campaign_name
        sta_path = self.sta_file or campaign_path / "STA" / f"{campaign_name}.STA"

        # Validate the DATAPOOL source (per session) when configured — that is
        # where RINEX lives pre-BPE. Fall back to the campaign RAW/ only when no
        # source dir is set (legacy behaviour; note RAW/ is empty until RNX_COP).
        # Session filtering + the non-vacuous guard apply ONLY to the source-dir
        # path: RAW/ (legacy) is validated unfiltered, as before.
        if self.rinex_source_dir is not None:
            validate_dir: Path = self.rinex_source_dir
            filter_year: int | None = year
            filter_session: str | None = session
            require_stations = True
        else:
            validate_dir = campaign_path / "RAW"
            filter_year = None
            filter_session = None
            require_stations = False

        if validate_dir.exists() and sta_path.exists():
            raw_dir = validate_dir
            atm_dir = campaign_path / "ATM"
            if atm_dir.exists():
                # resolve() deduplicates on case-insensitive filesystems (e.g. macOS)
                # where *.atx and *.ATX would otherwise match the same file twice.
                seen: dict[Path, Path] = {}
                for p in list(atm_dir.glob("*.atx")) + list(atm_dir.glob("*.ATX")):
                    seen.setdefault(p.resolve(), p)
                atx_candidates = sorted(seen.values())
            else:
                atx_candidates = []

            if len(atx_candidates) == 1:
                atx_path: Path | None = atx_candidates[0]
            elif len(atx_candidates) > 1:
                logger.warning(
                    "Multiple ATX files found in %s — skipping ATX coverage check. "
                    "Remove stale files to enable ATX validation: %s",
                    atm_dir,
                    [p.name for p in atx_candidates],
                )
                atx_path = None
            else:
                atx_path = None

            report = validate_rinex_headers(
                raw_dir,
                sta_path,
                atx_path=atx_path,
                year=filter_year,
                session=filter_session,
                require_stations=require_stations,
                # The session's date picks each station's STA entry, also when
                # RAW/ is validated unfiltered: an equipment change is otherwise
                # judged against the latest entry and a correct file refused.
                day=_session_date(year, session),
                # Name stations the way this PCF's RXOBV3 will, or a file whose
                # headers name another station is checked against the wrong one.
                name_from_file=self._stanam(read_stanam) == "FILE_NAME",
            )
            if not report.ok:
                error = ValidationError(report, session=session)
                if self.allow_header_mismatches and not report.no_rinex_found:
                    logger.warning("continuing, header mismatches allowed: %s", error)
                    return
                raise error
        elif self.preflight_required:
            raise PreflightUnavailable(
                f"pre-flight RINEX header check cannot run for {campaign_name}: "
                f"{validate_dir if not validate_dir.exists() else sta_path} not present",
                session=session,
            )
        else:
            logger.warning(
                "Pre-flight RINEX header check skipped for %s (source %s or STA %s not present)",
                campaign_name,
                validate_dir,
                sta_path,
            )

    def _bpe_env(
        self, campaign_name: str, year: int, session: str
    ) -> tuple[dict[str, str], int | None]:
        """The environment a BPE driver runs with, and the MAXPAR it carries (or None)."""
        campaign_path = self.campaign_dir / campaign_name

        # MAXPAR: explicit constructor override wins; otherwise size from the
        # campaign CRD station count (gap #10). Left unset when neither is available
        # so the panel/PCF default stands rather than injecting a guessed number.
        maxpar = self.max_par
        if maxpar is None:
            crd_path = campaign_path / "STA" / f"{campaign_name}.CRD"
            n_sta = _count_crd_stations(crd_path)
            if n_sta > 0:
                maxpar = compute_maxpar(n_sta)

        env_overrides = {
            # Bernese path variables required by Perl scripts
            "X": str(self.bernese_root),
            "U": str(self.user_dir),
            "P": str(self.campaign_dir),
            # BPE session parameters (parameterized — gap #3 / task E)
            "PCF_FILE": self.pcf_file,
            "CPU_FILE": self.cpu_file,
            "BPE_CAMPAIGN": campaign_name,
            "YEAR": str(year),
            "SESSION": session,
        }
        if maxpar is not None:
            # Exported as a BPE variable so ADDNEQ2 panel templates can pick it up.
            env_overrides["MAXPAR"] = str(maxpar)

        env = {**os.environ, **env_overrides}
        return env, maxpar

    def run(self, campaign_name: str, year: int, session: str) -> BPEResult:
        self._preflight_rinex(campaign_name, year, session)
        script = self.driver_script or (self.user_dir / "SCRIPT" / "rnx2snx_pcs.pl")
        env, maxpar = self._bpe_env(campaign_name, year, session)

        logger.info(
            "Starting BPE: perl %s %s %s pcf=%s cpu=%s maxpar=%s",
            script,
            year,
            session,
            self.pcf_file,
            self.cpu_file,
            maxpar,
        )
        try:
            # PCF passed as argv[2] for pagenet_pcs.pl-style drivers; stock
            # rnx2snx_pcs.pl ignores the extra argument.
            proc = _run_bpe_process(
                ["perl", str(script), str(year), session, self.pcf_file],
                env=env,
                timeout=self.timeout_sec,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"BPE timed out after {self.timeout_sec}s for campaign {campaign_name}; "
                "its process group was sent SIGTERM, then SIGKILL "
                "(any member that survived is logged)"
            ) from exc

        combined = proc.stdout + "\n" + proc.stderr
        result = _parse_bpe_output(combined)
        result.output_files = self.collect_outputs(campaign_name, year, session)

        if not result.success:
            logger.error("BPE did not finish cleanly for %s. See raw_log.", campaign_name)
        else:
            logger.info(
                "BPE finished: stations=%s fixing_rate=%s helmchk_failed=%s",
                result.stations_survived,
                result.ambiguity_fixing_rate,
                result.helmchk_failed,
            )
        return result

    def run_sessions(
        self,
        campaign_name: str,
        year: int,
        first_session: str,
        n_sessions: int,
        *,
        maxsess: int,
        repr_prefix: str,
    ) -> SessionsResult:
        """Run ``n_sessions`` consecutive sessions in one BPE, in parallel, each
        in its own campaign ``${P}/<repr_prefix><yy><ssss>`` (BSW REPR_MODE).

        The driver is config/bernese/gpsuser/SCRIPT/sessions_pcs.pl. Private
        campaigns are KEPT on success as well as on error: the caller deletes a
        session's campaign once it has banked the day (run_year). After the
        first failed session the server starts no new one and lets the running
        ones finish (NEXTSESS=0), so a call ends early rather than going on past
        a failure.

        Every session's RINEX is validated before the BPE starts, as run() does
        for one: a bad header refuses the whole call (ValidationError).
        """
        if n_sessions < 1 or maxsess < 1:
            raise ValueError(f"n_sessions and maxsess must be >= 1, got {n_sessions}, {maxsess}")
        doy0 = int(first_session[:3])
        char = first_session[3:]
        for i in range(n_sessions):
            self._preflight_rinex(campaign_name, year, f"{doy0 + i:03d}{char}")

        script = self.driver_script or (self.user_dir / "SCRIPT" / "sessions_pcs.pl")
        env, maxpar = self._bpe_env(campaign_name, year, first_session)
        # Each wave of maxsess sessions may take as long as one session alone.
        timeout = self.timeout_sec * -(-n_sessions // maxsess)
        status_file = self.campaign_dir / campaign_name / "BPE" / f"{self.pcf_file}.RUN"
        started = time.time()
        cmd = [
            "perl",
            str(script),
            str(year),
            first_session,
            self.pcf_file,
            str(n_sessions),
            str(maxsess),
            campaign_name,
            repr_prefix,
        ]
        logger.info(
            "Starting BPE: %s sessions from %s %s, maxsess=%s, repr=%s, pcf=%s, maxpar=%s",
            n_sessions,
            year,
            first_session,
            maxsess,
            repr_prefix,
            self.pcf_file,
            maxpar,
        )
        try:
            proc = _run_bpe_process(cmd, env=env, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(
                f"BPE timed out after {timeout}s for {n_sessions} sessions of {campaign_name} "
                f"from {first_session}; its process group was sent SIGTERM, then SIGKILL "
                "(any member that survived is logged)"
            ) from exc

        statuses: dict[str, str] = {}
        try:
            # Only this call's status file counts; an older one describes another run.
            if status_file.stat().st_mtime >= started - 1:
                statuses = parse_run_status(status_file.read_text(errors="replace"))
        except FileNotFoundError:
            pass
        ok = proc.returncode == 0 and all(v == "finished" for v in statuses.values())
        return SessionsResult(
            success=ok and bool(statuses),
            raw_log=proc.stdout + "\n" + proc.stderr,
            statuses=statuses,
        )

    def run_continuous(
        self, campaign_name: str, year: int, session: str
    ) -> tuple[BPEResult, BPEResult]:
        """Two-pass BPE for continuous GPS campaigns.

        Pass 1: standard BPE run (float + fixed solution).
        Pass 2: BPE run using the output CRD from pass 1 as the a priori
                coordinate file, replacing the campaign CRD before re-running.

        Returns a tuple of (pass1_result, pass2_result).  Raises if pass 1
        does not succeed (no point running pass 2 with bad a priori coords).
        """
        logger.info("Continuous GPS: starting pass 1 for %s", campaign_name)
        result1 = self.run(campaign_name, year, session)

        if not result1.success:
            raise RuntimeError(
                f"Continuous GPS pass 1 failed for {campaign_name}; "
                "aborting pass 2.  Check raw_log on the returned BPEResult."
            )

        # Promote the pass-1 output CRD → input CRD for pass 2
        sta_dir = self.campaign_dir / campaign_name / "STA"
        snx_path = result1.output_files.get("sinex")
        if snx_path is None:
            raise RuntimeError(
                f"Continuous GPS pass 1 produced no SINEX for {campaign_name}; cannot seed pass 2."
            )

        # Bernese writes the final coordinates to OUT/*.CRD as well (FIN_*.CRD).
        # Look for it and overwrite the STA CRD so pass 2 uses updated coords.
        out_dir = self.campaign_dir / campaign_name / "OUT"
        crd_candidates = sorted(out_dir.glob("FIN_*.CRD"))
        if crd_candidates:
            import shutil

            dest_crd = sta_dir / f"{campaign_name}.CRD"
            shutil.copy2(crd_candidates[-1], dest_crd)
            logger.info("Pass-2 seed CRD: %s → %s", crd_candidates[-1], dest_crd)
        else:
            logger.warning("No FIN_*.CRD found in OUT/; pass 2 will reuse the original CRD")

        logger.info("Continuous GPS: starting pass 2 for %s", campaign_name)
        result2 = self.run(campaign_name, year, session)
        return result1, result2

    def collect_outputs(self, campaign_name: str, year: int, session: str) -> dict[str, Path]:
        out_dir = self.campaign_dir / campaign_name / "OUT"
        result: dict[str, Path] = {}

        for key, suffix in (("sinex", "*.SNX"), ("nq0", "*.NQ0")):
            matches = sorted(out_dir.glob(suffix))
            if len(matches) == 1:
                result[key] = matches[0]
            elif len(matches) > 1:
                raise RuntimeError(
                    f"Ambiguous {suffix} outputs for campaign {campaign_name!r} "
                    f"(year={year}, session={session}): found {[str(m) for m in matches]}. "
                    "Clean the OUT/ directory before collecting outputs."
                )

        return result


class WindowsBPEBackend:
    """Windows BPE backend stub — satisfies BPEBackend Protocol, not yet implemented."""

    def prepare_campaign(
        self, campaign_name: str, year: int, session: str, **kwargs: object
    ) -> None:
        raise NotImplementedError("WindowsBPEBackend is not yet implemented")

    def run(self, campaign_name: str, year: int, session: str) -> BPEResult:
        raise NotImplementedError("WindowsBPEBackend is not yet implemented")

    def collect_outputs(self, campaign_name: str, year: int, session: str) -> dict[str, Path]:
        raise NotImplementedError("WindowsBPEBackend is not yet implemented")
