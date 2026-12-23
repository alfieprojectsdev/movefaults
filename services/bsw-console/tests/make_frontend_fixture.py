"""Write the API responses the frontend smoke test renders.

    uv run python services/bsw-console/tests/make_frontend_fixture.py

The responses come from the synthetic tree in conftest.py. Its one real file
is the LZY250360 protocol file that bernese-workflow's tests already commit, so
nothing new from a real campaign lands in the repo. Re-run it when a response
shape changes.
"""

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from bernese_workflow import analysis_queue, raw_uploads  # noqa: E402
from bsw_console.main import create_app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from conftest import build, conversion_settings, run_analysis_worker, team_day  # noqa: E402

REPO = HERE.parents[2]
OUT = HERE.parent / "frontend" / "src" / "__fixtures__" / "api.json"
URLS = [
    "/api/session",
    "/api/lock",
    "/api/board",
    "/api/campaigns",
    "/api/campaigns/LUZON/years/2025/days",
    "/api/campaigns/LUZON/years/2025/runs",
    "/api/campaigns/LUZON/years/2025/days/35",
    "/api/campaigns/LUZON/years/2025/days/36/failure",
    "/api/campaigns/LUZON/years/2025/days/35/redo",
    "/api/campaigns/LUZON/years/2025/plan?start=35&end=40",
    "/api/known-errors",
    "/api/campaigns/LUZON/years/2025/station-files",
    "/api/campaigns/LUZON/years/2025/station-files/onsala-request",
    "/api/campaigns/LUZON/years/2025/station-files/apriori-preview",
    "/api/campaigns/LUZON/years/2025/inventory",
    "/api/campaigns/LUZON/time-series",
    "/api/campaigns/LUZON/time-series/SYN1",
    "/api/campaigns/LUZON/velocity-field",
    "/api/station-places",
    "/api/equipment-report",
    "/api/stations/ALBU/equipment",
]


def conversions(tree: Path) -> dict:
    """The Convert page: one finished job, and one day accepted that the team has shorter."""
    s = conversion_settings(build(tree), tree)
    (s.archive / "2021").mkdir()
    (s.archive / "2021" / "APAR0550.21o").write_text(team_day(5))
    q = analysis_queue.analysis_queue(s.analysis_state)
    with raw_uploads.Incoming(q.ensure().root) as up:
        with up.file("APAR055a.m00") as f:
            f.write(b"raw")
        upload = up.finish()
    job = analysis_queue.make_request("convert", "abc", station="APAR", upload_id=upload, operator="abc")
    q.submit(job)
    run_analysis_worker(s)
    q.submit(analysis_queue.make_request("convert-accept", "abc", job=job["id"], dates=["2021-02-24"]))
    run_analysis_worker(s)
    client = TestClient(create_app(s), headers={"X-Remote-User": "abc"})
    urls = {
        "/api/conversions": "/api/conversions",
        "/api/conversions/job": f"/api/conversions/{job['id']}",
        "/api/file-server": "/api/file-server",
    }
    return {name: client.get(url).raise_for_status().json() for name, url in urls.items()}


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        client = TestClient(create_app(build(Path(tmp))))
        data = {}
        for url in URLS:
            r = client.get(url)
            r.raise_for_status()
            data[url.split("?")[0]] = json.loads(
                r.text.replace(tmp, "/srv/bsw").replace(str(REPO), ".")
            )
        data["/api/plans"] = {"plans": []}
    with tempfile.TemporaryDirectory() as tmp:
        text = json.dumps(conversions(Path(tmp)))
        data |= json.loads(text.replace(tmp, "/srv/bsw"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1) + "\n")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
