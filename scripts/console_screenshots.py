#!/usr/bin/env python3
"""Retake the BSW console screenshots in the work instruction.

    (cd services/bsw-console/frontend && npm ci && npm run build)
    uv run --extra dev --extra bsw-console --with playwright==1.64.1 \
        python scripts/console_screenshots.py

Run it when a screen the instruction shows has changed. It needs Playwright's
Chromium (`uv run --with playwright==1.64.1 playwright install chromium`).

THE DATA IS THE TEST SUITE'S, NOT GPS3'S. This repository is public, so anything in
an image is published. The console runs here on the test suite's made-up tree
(services/bsw-console/tests/conftest.py) plus a made-up time series below, in a
scratch folder, on a free port, with its own state, signed in as "demo". It never
reads gps3's data and cannot queue a real run or write to the real decision record.
Two things on screen are real: the Failure page's protocol file is the HELMR1 failure
captured from LZY250360, a fixture already committed under
services/bernese-workflow/tests/fixtures/bpe_errors, with gps3's paths in it, and the
Known errors page lists the entries of config/bernese/bpe_errors.yaml, with made-up
counts. The Convert page's days come from the test suite's stand-in converter, and the
Model page's velocities from a made-up fault in the sea.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime
import fcntl
import json
import math
import random
import shutil
import socket
import sys
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import Page, sync_playwright

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(REPO / "services/bsw-console/tests"),
    str(REPO / "services/bernese-workflow/tests"),
]

from bernese_workflow import analysis_queue, run_queue  # noqa: E402
from bernese_workflow import reservations as rv  # noqa: E402
from bsw_console import timeseries  # noqa: E402
from bsw_console.main import create_app  # noqa: E402
from bsw_console.plan import PRODUCTS  # noqa: E402
from bsw_console.settings import Settings  # noqa: E402
from station_fixtures import abb_text, atl_text, sta_text  # noqa: E402

from conftest import build, conversion_settings, run_analysis_worker  # noqa: E402

SCRATCH = Path("/tmp/bsw-console-demo")  # fixed, so the paths on screen do not change
USER = "demo"
REF = (-3186000.0, 5345000.0, 1640000.0)
# Made-up stations, so the map has a network to show: latitude, longitude. They are
# not real sites. Three are inside the 5 degree ring around REF0, three outside, and
# FAR1 and FAR2 are far enough from the rest to need "All stations" on the map.
OTHERS = {
    "SYN2": (16.4, 120.6),
    "SYN3": (13.2, 123.4),
    "SYN4": (10.6, 122.9),
    "SYN5": (7.2, 125.5),
    "FAR1": (24.5, 127.5),
    "FAR2": (1.3, 127.0),
}
# Made-up velocities for them, so the velocity field has arrows to draw: east and
# north in mm/yr relative to REF0, then the daily scatter in metres. The scatter is
# far larger than a real station's on purpose, so the error ellipses are big enough to
# see in the picture. They describe no real motion.
MOTION = {
    "SYN2": (-18.0, 9.0, 0.03),
    "SYN3": (12.0, -6.0, 0.05),
    "SYN4": (25.0, 14.0, 0.09),
    "SYN5": (-8.0, -20.0, 0.06),
    "FAR1": (40.0, -15.0, 0.04),
    "FAR2": (-30.0, 22.0, 0.12),
}
EQ = 2024.5
SPIKE = (2025, 100)
YEAR = 2025
HEAD = (
    "SYNTHETIC NETWORK\n" + "-" * 80 + "\nLOCAL GEODETIC DATUM: IGS20\n\n"
    " NUM  STATION NAME           X (M)          Y (M)          Z (M)     FLAG     SYSTEM\n\n"
)


def _row(i: int, name: str, xyz: tuple[float, float, float]) -> str:
    x, y, z = xyz
    return f"{i:3d}  {name} 00000S000  {x:>15.5f} {y:>15.5f}  {z:>15.5f}    A   G\n"


def _xyz(lat: float, lon: float) -> tuple[float, float, float]:
    """A point on a sphere: near enough for a station that only has to sit on a map."""
    la, lo, radius = math.radians(lat), math.radians(lon), 6378000.0
    return (
        radius * math.cos(la) * math.cos(lo),
        radius * math.cos(la) * math.sin(lo),
        radius * math.sin(la),
    )


def time_series(savedisk: Path, root: Path) -> Path:
    """Three years of noisy daily positions for a made-up station, one step at an
    earthquake and one large spike, beside REF0, which does not move, and OTHERS,
    which drift at MOTION. Seeded, so a retake draws the same plot; the others draw
    from their own generator, so SYN1's series is the one it always was."""
    rng = random.Random(20261105)
    drift = random.Random(20261116)

    def others_at(t: float) -> dict[str, tuple[float, float, float]]:
        out = {}
        for code, (lat, lon) in OTHERS.items():
            ve, vn, scatter = MOTION[code]
            east = ve / 1000.0 * (t - 2023) + drift.gauss(0, scatter)
            north = vn / 1000.0 * (t - 2023) + drift.gauss(0, scatter / 2)
            out[code] = _xyz(
                lat + north / 111195.0, lon + east / (111195.0 * math.cos(math.radians(lat)))
            )
        return out

    for old in ("2020", "2021"):
        shutil.rmtree(savedisk / "LUZON" / old, ignore_errors=True)
    for year in (2023, 2024, 2025):
        sta = savedisk / "LUZON" / str(year) / "STA"
        sta.mkdir(parents=True, exist_ok=True)
        for doy in range(1, 366):
            if rng.random() < 0.04:  # a real series has gaps
                continue
            t = year + doy / 365.25
            dy, dz = 0.022 * (t - 2023), -0.006 * (t - 2023)
            if t >= EQ:
                dy, dz = dy + 0.018, dz - 0.007
            if (year, doy) == SPIKE:
                dy += 0.12
            dy += rng.gauss(0, 0.0022)
            dz += rng.gauss(0, 0.0035)
            # Degrees from REF0, so their labels on the map do not overlap.
            xyz = (REF[0] + 300000.0, REF[1] - 200000.0 + dy, REF[2] + 125000.0 + dz)
            rows = [("REF0", REF), ("SYN1", xyz), *others_at(t).items()]
            (sta / f"FIN_{year}{doy:03d}0.CRD").write_text(
                HEAD + "".join(_row(i, name, at) for i, (name, at) in enumerate(rows, 1)),
                encoding="ascii",
            )
    offsets = root / "offsets"
    offsets.write_text(f"# synthetic\nSYN1  {EQ:.4f}  EQ\n", encoding="utf-8")
    return offsets


def more_days(savedisk: Path) -> None:
    """Fill the calendar: copies of the one solved fixture day."""
    sol = savedisk / "LUZON" / str(YEAR) / "SOL"
    for name in ("FIN_20250350.SNX.gz", "FIN_20250350.NQ0.gz"):
        for doy in [*range(1, 35), *range(38, 120)]:
            shutil.copy(sol / name, sol / name.replace("20250350", f"{YEAR}{doy:03d}0"))


def plan_inputs(s: Settings) -> None:
    """What the Plan page checks, so its screen shows a plan that could run: every
    product, three reference stations with RINEX, and one day short of them. NEW1 is
    in no RINEX and missing from the BLQ, so Station files has a real gap to show."""
    ref = s.datapool / "REF54"
    observed = ["ALBU", "BILI", "IGS1", "IGS2", "IGS3"]
    full = {code: f"{code} 00000M001" for code in [*observed, "NEW1"]}
    (ref / "IGS20.FIX").write_text(
        "IGS20: synthetic reference set\n-----\n\nStation name\n****************\n"
        + "".join(f"{full[c]}\n" for c in ("IGS1", "IGS2", "IGS3"))
    )
    (ref / "LUZON.STA").write_text(
        "TYPE 001: RENAMING OF STATIONS\n\nSTATION NAME\n*****\n"
        + "".join(f"{name}  001\n" for name in full.values())
        + "\n"
        + sta_text([(name, "2000 01 01 00 00 00", "") for name in full.values()])
    )
    (ref / "LUZON.CRD").write_text(
        "SYNTHETIC\n----\nLOCAL GEODETIC DATUM: IGS20\n\nNUM  STATION NAME\n\n"
        + "".join(f"{i:3d}  {name}  1.0 2.0 3.0    A\n" for i, name in enumerate(full.values(), 1))
    )
    (ref / "LUZON.ABB").write_text(abb_text(list(full.values())))
    (ref / "LUZON.ATL").write_text(atl_text(list(full.values())))
    (ref / "LUZON.BLQ").write_text(
        "$$ synthetic\n"
        + "".join(
            f"  {c}               {c}\n$$ FES2004_PP ID\n$$\n$$ {c},  RADI TANG\n  .01 .02\n"
            for c in observed
        )
        + "$$ END TABLE\n"
    )
    (ref / "LUZON.CLU").write_text(abb_text(list(full.values())))
    for ext in ("PLD", "VEL"):
        (ref / f"LUZON.{ext}").write_text(
            "SYNTHETIC\n----\n\nNUM  STATION NAME\n\n"
            + "".join(f"{i:3d}  {name}  1.0\n" for i, name in enumerate(full.values(), 1))
        )
    (s.gpsuser / "OPT" / "R2S_FIN").mkdir(parents=True, exist_ok=True)
    (s.gpsuser / "OPT" / "R2S_FIN" / "ADDNEQ2.INP").write_text('MAXPAR 1 "3000"\n')
    rinex = s.datapool / "LUZON"
    rinex.mkdir(exist_ok=True)
    for doy in range(35, 41):
        here = observed[:-1] if doy == 38 else observed  # one day short of a reference
        for code in here:
            (rinex / f"{code.lower()}{doy:03d}0.{YEAR % 100}o").write_text("x\n")
        for _, folder, pattern in PRODUCTS:
            (s.datapool / folder).mkdir(exist_ok=True)
            (s.datapool / folder / pattern.format(y=YEAR, d=f"{doy:03d}")).write_text("x\n")


# A made-up fault running north at 122E on the equator, in the sea, for the Model page:
# station longitudes, and velocities of a fault slipping 30 mm/yr locked to 15 km, with
# a fixed scatter. It is entered as "Another fault", so no real fault's name or published
# values stand beside made-up results.
FAULT_LON = 122.0
ACROSS = (-1.1, -0.8, -0.5, -0.3, -0.1, -0.04, 0.03, 0.1, 0.3, 0.5, 0.8, 1.1)
SCATTER = (0.6, -0.9, 0.4, 1.1, -0.7, 0.3, -1.0, 0.8, -0.4, 0.9, -0.6, 0.2)


def made_up_field(*_args) -> tuple[str, str]:
    """Stands in for the time series' velocity export, which has no fault to cross."""
    rows = ["# relative to REF0", "station,lon,lat,ve_mm_yr,vn_mm_yr,sig_ve,sig_vn,withheld"]
    for i, (east, off) in enumerate(zip(ACROSS, SCATTER, strict=True), 1):
        vn = 30 * math.atan(east * 111.3 / 15) / math.pi + off
        rows.append(f"MD{i:02d},{FAULT_LON + east:.3f},0,0,{vn:.3f},1,1,")
    rows.append(f"MD13,{FAULT_LON + 0.2:.3f},0,0,0,1,1,only 0.2 yr")
    return "made_up.csv", "\n".join(rows) + "\n"


def made_up_places(folder: Path) -> None:
    """A place for each made-up station, but NEW1, which shows a code with none on file."""
    codes = [*OTHERS, "BILI", "IGS1", "IGS2", "IGS3", *(f"MD{i:02d}" for i in range(1, 14))]
    with (folder / "other_sites.csv").open("a") as f:
        for i, code in enumerate(codes):
            f.write(f'{code},"Example Town {i + 1}, Example Province",made up\n')


def clear_scratch() -> None:
    """Remove SCRATCH. The console write-protects the raw files it stores, here only
    this script's made-up ones, so their folders are opened first."""
    for folder in SCRATCH.glob("analysis/uploads/*"):
        folder.chmod(0o755)
    shutil.rmtree(SCRATCH, ignore_errors=True)


def settings() -> Settings:
    dist = REPO / "services/bsw-console/frontend/dist"
    if not (dist / "index.html").is_file():
        raise SystemExit(f"no frontend build in {dist}: see this script's header")
    clear_scratch()
    SCRATCH.mkdir(parents=True)
    s = build(SCRATCH)
    offsets = time_series(s.savedisk, SCRATCH)
    more_days(s.savedisk)
    plan_inputs(s)
    s = conversion_settings(s, SCRATCH)
    made_up_places(s.inventory_dir)
    return dataclasses.replace(
        s,
        ts_offsets=offsets,
        trusted_proxies=frozenset({"127.0.0.1"}),
        static_dir=dist,
        # The buttons as gps3 has them. Nothing here presses Start, and this
        # queue is in the scratch folder, so nothing would run if it did.
        actions_enabled=True,
        operators=frozenset({USER}),
        worker_state=SCRATCH / "worker",
    )


def pretend_worker(s: Settings):
    """Hold worker.lock, which is how the console knows a worker is alive."""
    s.worker_state.mkdir(parents=True, exist_ok=True)
    fh = open(s.worker_state / "worker.lock", "w")  # noqa: SIM115
    fcntl.flock(fh, fcntl.LOCK_EX)
    return fh


def analysis_worker_up(s: Settings):
    """Hold the analysis worker's lock, as pretend_worker does the run worker's."""
    root = analysis_queue.analysis_queue(s.analysis_state).ensure().root
    fh = open(root / "worker.lock", "a+")  # noqa: SIM115
    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fh


def serve(s: Settings) -> tuple[str, uvicorn.Server]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(s), host="127.0.0.1", port=port, proxy_headers=False, log_level="warning"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            return f"http://127.0.0.1:{port}", server
        if not thread.is_alive():
            break
        time.sleep(0.1)
    raise SystemExit("the console did not start")


def open_route(page: Page, url: str, route: str) -> None:
    """Load the route from nothing. Going from one hash route to another is not a
    navigation: goto returns at once, networkidle has already fired, and the previous
    page is still on screen, so a wait for its text would pass and shoot the wrong page."""
    page.goto("about:blank")
    page.goto(f"{url}/{route}")


def shoot(page: Page, url: str, route: str, out: Path, wait_for: str, click_day: int = 0) -> None:
    open_route(page, url, route)
    page.get_by_text(wait_for).first.wait_for(timeout=20000)
    page.wait_for_load_state("networkidle")
    if click_day:
        page.locator(f'[aria-label*="DOY {click_day:03d}"]').first.click()
        page.wait_for_timeout(300)
    page.screenshot(path=out, full_page=True)
    print(f"{out}  {out.stat().st_size // 1024} KB")


def pick_station(page: Page, code: str) -> None:
    """The Station dropdown. "Reference station" matches the label too, and comes first."""
    page.locator("label", has_text="Station").locator("select").last.select_option(code)


def map_shots(page: Page, url: str, out: Path) -> None:
    """The map with its ring around a nearby reference, then a far reference: every
    station orange and the warning above the plot. Nothing here records a decision."""
    open_route(page, url, f"#/c/LUZON/{YEAR}/time-series")
    # SYN5 is outside the ring, and far enough from REF0 for both labels to read.
    pick_station(page, "SYN5")
    page.wait_for_selector("[data-testid=ts-plot] canvas", timeout=20000)
    page.wait_for_load_state("networkidle")
    panel = page.get_by_role("region", name="Map of the stations")
    page.wait_for_timeout(600)  # the map's move to its opening view is animated
    panel.screenshot(path=out / "station_map.png")
    pick_station(page, "SYN1")
    page.locator("label", has_text="Reference station").locator("select").select_option("FAR1")
    panel.get_by_role("button", name="All stations").click()
    banner = page.locator(".banner.warn").first
    banner.wait_for(timeout=20000)
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    # From the top of the map down to the warning, which is the distance between them.
    top, bottom = panel.bounding_box(), banner.bounding_box()
    scrolled = page.evaluate("window.scrollY")
    page.screenshot(
        path=out / "reference_warning.png",
        full_page=True,
        clip={
            "x": 0,
            "y": top["y"] + scrolled - 12,
            "width": page.viewport_size["width"],
            "height": bottom["y"] + bottom["height"] - top["y"] + 24,
        },
    )
    print(out / "station_map.png", out / "reference_warning.png")


def field_shot(page: Page, url: str, out: Path) -> None:
    """The velocity field over the map: every made-up station's arrow and ellipse
    relative to REF0, with the scale arrow. Read-only."""
    open_route(page, url, f"#/c/LUZON/{YEAR}/time-series")
    page.get_by_role("button", name="Velocity field").click()
    page.get_by_role("heading", name="Velocity field · relative to REF0").wait_for(timeout=20000)
    page.wait_for_load_state("networkidle")
    panel = page.get_by_role("region", name="Map of the stations")
    panel.get_by_role("button", name="All stations").click()
    page.wait_for_timeout(700)  # the move is animated, and the arrows follow the zoom
    panel.screenshot(path=out / "velocity_field.png")
    print(out / "velocity_field.png")


def equipment_shot(page: Page, url: str, out: Path) -> None:
    """The panel with one station chosen. Its disagreement is the test suite's."""
    open_route(page, url, f"#/c/LUZON/{YEAR}/stations")
    panel = page.locator("section[aria-labelledby=equipment]")
    panel.locator("select").select_option("ALBU")
    panel.get_by_text("Visits").wait_for(timeout=20000)
    panel.screenshot(path=out / "equipment.png")
    print(out / "equipment.png")


def redo_shot(page: Page, url: str, out: Path) -> None:
    """The form filled in and ready. It stops short of the button."""
    open_route(page, url, f"#/c/LUZON/{YEAR}/day/35/redo")
    page.get_by_text("What will be moved").wait_for(timeout=20000)
    page.wait_for_load_state("networkidle")
    page.locator("form textarea").fill("Example: the ocean loading file was corrected.")
    page.locator("form input").first.fill("035")
    page.screenshot(path=out / "redo.png", full_page=True)
    print(out / "redo.png")


def time_series_shots(page: Page, url: str, out: Path) -> None:
    """The decision form on the flagged spike, then the whole page once it is
    recorded, on this scratch console, so the ring and the not-published fit show."""
    open_route(page, url, f"#/c/LUZON/{YEAR}/time-series")
    pick_station(page, "SYN1")
    page.wait_for_selector("[data-testid=ts-plot] canvas", timeout=20000)
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name=str(SPIKE[0]), exact=True).click()
    box = page.locator(".u-over").first.bounding_box()
    epoch = f"{SPIKE[0]}-{SPIKE[1]:03d}"
    # The button shows one year across the panel, and a click picks the nearest epoch.
    middle = box["x"] + box["width"] * (SPIKE[1] - 1) / 365.0
    for dx in (0, 1, -1, 2, -2, 3, -3, 4, -4):
        page.mouse.move(middle + dx, box["y"] + box["height"] / 2)
        page.wait_for_timeout(100)
        page.mouse.click(middle + dx, box["y"] + box["height"] / 2)
        page.locator("#ts-decide").wait_for(timeout=20000)
        if epoch in page.locator("#ts-decide").inner_text():
            break
    else:
        raise SystemExit(f"could not click {epoch}")
    # The buttons need /api/session, which may not have answered yet.
    page.get_by_role("button", name="Confirm outlier").wait_for(timeout=20000)
    # The plot with the popup beside its point, which is what the image is for.
    page.locator('[data-testid="ts-plot"]').locator("..").screenshot(
        path=out / "outlier_decision.png"
    )
    page.get_by_role("button", name="Confirm outlier").click()
    # The velocity row, which comes with the reload. The same words are in the plot's
    # help text, on screen all along, so waiting for them alone shoots the page too early.
    page.locator("th", has_text="not published").wait_for(timeout=20000)
    page.get_by_role("button", name="All years").click()
    page.wait_for_timeout(300)
    page.screenshot(path=out / "time_series.png", full_page=True)
    print(out / "outlier_decision.png", out / "time_series.png")


def answered(r) -> dict:
    if not r.ok:
        raise SystemExit(f"{r.url}: {r.status} {r.text()}")
    return r.json()


def carry_out(s: Settings, held):
    """Let the real analysis worker do what is queued, then stand in for it again."""
    held.close()
    run_analysis_worker(s)
    return analysis_worker_up(s)


def convert_shots(page: Page, url: str, out: Path, s: Settings, held):
    """The Convert page with one station decided and one waiting, then the waiting one's
    days. The worker is the real one; the converter is the test suite's stand-in."""
    jobs = {}
    for code in ("SYN2", "SYN1"):
        raw = {f"{code}{d}.T02": b"made up" for d in ("055", "056", "057")}
        form = {
            "station": code,
            "operator": USER,
            "sta": "LUZON",
            "files": [{"name": n, "size": len(b)} for n, b in raw.items()],
        }
        body = json.dumps(form).encode() + b"\n" + b"".join(raw.values())
        r = page.request.post(
            f"{url}/api/conversions",
            data=body,
            headers={"Content-Type": "application/octet-stream"},
        )
        jobs[code] = answered(r)["queued"]
        held = carry_out(s, held)
    dates = {"dates": ["2021-02-24", "2021-02-25"]}
    answered(page.request.post(f"{url}/api/conversions/{jobs['SYN2']}/accept", data=dates))
    held = carry_out(s, held)
    shoot(page, url, "#/convert", out / "convert.png", "New days (2)")
    open_route(page, url, f"#/convert/{jobs['SYN1']}")
    page.get_by_label("All days to decide on").check(timeout=20000)
    page.wait_for_load_state("networkidle")
    page.screenshot(path=out / "convert_days.png", full_page=True)
    print(out / "convert_days.png")
    return held


def model_shots(page: Page, url: str, out: Path, s: Settings, held):
    """The form after Check the stations, then the fitted run, on the made-up fault."""
    open_route(page, url, "#/model")
    page.get_by_label("Fault segment").select_option("other")
    page.get_by_label("Velocities from").select_option("LUZON")
    page.locator('select:has(option[value="REF0"])').select_option("REF0")
    for label, value in (
        ("Crosses the fault at longitude", f"{FAULT_LON:g}"),
        ("and latitude", "0"),
        ("Direction, degrees from north", "90"),
        ("Locking depth, km", "14"),
        ("Lowest plausible", "7"),
        ("Highest plausible", "21"),
        ("Note (optional)", "Example with made-up stations"),
    ):
        page.get_by_label(label).fill(value)
    page.get_by_role("button", name="Check the stations").click()
    run = page.get_by_role("button", name="Run the fit")
    run.wait_for(timeout=60000)
    page.screenshot(path=out / "model.png", full_page=True)
    run.click()
    page.wait_for_url("**/#/model/*", timeout=20000)
    held = carry_out(s, held)
    page.get_by_role("heading", name="Fitted models").wait_for(timeout=60000)
    page.wait_for_load_state("networkidle")
    page.screenshot(path=out / "model_run.png", full_page=True)
    print(out / "model.png", out / "model_run.png")
    return held


def board_shot(page: Page, url: str, out: Path, s: Settings) -> None:
    """The run board with a reservation in force and a preflight waiting. Written
    straight to the scratch folder, so nobody is emailed. Last: they show elsewhere too."""
    open_route(page, url, f"#/c/LUZON/{YEAR}/plan?from=35&to=40")
    page.get_by_role("button", name="Queue preflight").click(timeout=20000)
    said = page.locator("section[aria-labelledby=checks] .banner[role=status]").last
    said.wait_for(timeout=20000)
    if "queued as" not in said.inner_text():
        raise SystemExit(f"the preflight was not queued: {said.inner_text()}")
    now = run_queue.now_utc()
    today = rv.today(now)
    until = today + datetime.timedelta(days=3)
    form = {"from": f"{today}", "until": f"{until}", "what": "LUZON 2025 full year", "note": ""}
    rv.Store(run_queue.Queue(s.worker_state).root).save(rv.make("abc", form, now))
    open_route(page, url, f"#/c/LUZON/{YEAR}/run")
    panel = page.get_by_role("region", name="Who is using gps3")
    panel.get_by_text("Waiting (1)").wait_for(timeout=20000)
    panel.screenshot(path=out / "run_board.png")
    print(out / "run_board.png")


def page_shots(page: Page, url: str, out: Path) -> None:
    """Every page the Bernese processing and time series sections show."""
    base = f"#/c/LUZON/{YEAR}"
    shoot(page, url, "#/", out / "campaigns.png", "Recent activity")
    shoot(
        page,
        url,
        "#/known-errors",
        out / "known_errors.png",
        "The list the run looks failures up in",
    )
    shoot(page, url, base, out / "calendar.png", "Fixed", click_day=36)
    shoot(
        page,
        url,
        f"{base}/plan?from=35&to=40",
        out / "plan.png",
        "Checks before the run",
    )
    shoot(page, url, f"{base}/run", out / "runs.png", "solved")
    shoot(page, url, f"{base}/day/35", out / "day.png", "HELMCHK RMS")
    shoot(page, url, f"{base}/day/36/failure", out / "failure.png", "PID and script")
    shoot(page, url, f"{base}/stations", out / "station_files.png", "BLQ")
    equipment_shot(page, url, out)
    redo_shot(page, url, out)
    map_shots(page, url, out)
    field_shot(page, url, out)
    time_series_shots(page, url, out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", type=Path, default=REPO / "docs/images/bsw_console")
    ap.add_argument(
        "--new-pages",
        action="store_true",
        help="only the Convert, Model and run board images, which take a few seconds",
    )
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    s = settings()
    worker = pretend_worker(s)
    analysis = analysis_worker_up(s)
    timeseries.field_export, real_export = made_up_field, timeseries.field_export
    url, server = serve(s)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1400, "height": 800},
                color_scheme="light",
                extra_http_headers={"X-Remote-User": USER},
            )
            page = context.new_page()
            if not args.new_pages:
                page_shots(page, url, args.out)
            analysis = convert_shots(page, url, args.out, s, analysis)
            analysis = model_shots(page, url, args.out, s, analysis)
            board_shot(page, url, args.out, s)
            browser.close()
    finally:
        server.should_exit = True
        worker.close()
        analysis.close()
        timeseries.field_export = real_export
        clear_scratch()
    return 0


if __name__ == "__main__":
    sys.exit(main())
