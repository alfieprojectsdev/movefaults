# Analysis jobs: running non-Bernese work from the console

**Status, 2026-12-23: all four build steps are built** (`analysis_queue.py`,
`analysis_worker.py`, `team_rinex.py`), with `convert`, `convert-accept`,
`convert-reject` and `model`. The service is installed by
`scripts/sudo/install_analysis_worker_gps3.sh`. The console's part is
`bsw_console/conversions.py` and its Convert page, and `bsw_console/modelling.py` and its Model
page. It is the piece that both the console's
Convert page (`rinex_conversion_design.md`) and the modelling pages
(`docs/SETTLED.md` section 3, 2026-11-13) stand on.

**Where the build differs from the design below:**
- **`convert-reject` was added.** Without it a day nobody wants would wait for a
  decision for ever.
- **Accept copies, it doesn't move.** `$D` is on another filesystem, and the job
  folder then still shows what was converted. The copy is linked into place, never
  over an existing day, in any form (`.d.gz`, `.o`, either case).
- **An accept left by a crash is run again, not left for a person.** A day already
  copied is recognised by its content and recorded once.
- **No `HALTED` file.** No job here leaves shared state half done.
- **One request sends an upload and its conversion** (`POST /api/conversions`), not
  `POST /api/uploads` followed by `POST /api/jobs`. The form is checked before any
  byte is stored, because an upload is kept for good even if its job is refused. The
  body is one line of JSON and then the files' bytes. A job's raw files can be
  converted again with other settings without sending them again.
- **No separate Jobs page.** The Convert page lists its own jobs. The Model page can
  do the same.
- **Raw files are on the archive disk** (maintainer's decision, 2026-12-22):
  `uploads/` is a link to `/srv/gnss-archive/raw-uploads`. While that disk is not
  mounted, an upload is refused (`raw_uploads.py`).
- **Accepted days still to be uploaded to the file server** are listed on the
  Convert page, new days apart from days that would replace the team's file, each
  with a zip of plain RINEX per station. The comparison is the worker's own
  (`pending_returns`).
- **Each written day is compared with the team's copy** (`jobs/<id>/team.json`),
  so the person accepting sees whether the team's is shorter, longer or the same.

- **One kind, `model`, not `model-profile`, `model-grid` and `model-bootstrap`.** The
  profile, the fit and 1000 resamples take a few seconds together, so there is nothing to
  gain from three requests. The console writes the velocities it showed into
  `tables/`, and the worker copies that table into the job's folder, so a result can
  always be traced to its velocities. Time limit: 10 minutes.
- **The preview is not a job.** Which stations are on a profile, and what they could
  resolve, is answered by the console at once.

**Staging accepted days** (2026-12-22): give `stage_year_obs.py` both folders,
`--rinex2 $D/RINEX2/<year> --rinex2 <the file-server copy's folder>`. For a
station-day in both, the folder given first wins, and the script prints which
stations and days that decided.

## The problem

The console starts work through one queue and one worker
(`run_worker_design.md`). That worker:

- runs **one request at a time**;
- holds the **BPE lock for the whole request**, and a year of PHSUP holds it
  for a day or more;
- knows four kinds: `start`, `preflight`, `redo`, `stop-after-current-day`.

A RINEX conversion takes seconds to minutes. A `pogf-modeling grid` takes
about 6 s for a million models, and a 1000-sample bootstrap takes under a
minute. Neither runs Bernese, so neither needs the BPE lock. Put in the
same queue, each would wait behind the year run for a day or more.

## Decision proposed: a second worker, its own queue

A separate **analysis worker**, `bernese-analysis-worker`, with its own state
directory, its own `worker.lock` and its own systemd unit. It never takes
the BPE lock. The BPE worker is not changed.

**Why a second process and not a thread in the BPE worker:**
- The BPE worker is the production path, and its crash recovery is built
  around one active request (`recover`, the redo manifest). Running a second
  request beside it means reworking that recovery. A second process leaves it
  as it is.
- Failure domains: a bad conversion or a model that runs out of memory takes
  down the analysis worker only. A year run keeps going.
- Each worker can be restarted on its own (`restart_bernese_worker_gps3.sh`
  gets an analysis twin).

**What it reuses:** the file queue in `run_queue.py` (tmp, queue, active,
done; atomic renames; validation on submit and on read). It's generalised
by giving `Queue` its kinds and validator as arguments, so the two workers
can't read each other's requests.

```
~/.local/state/bernese-workflow/worker/      BPE worker (unchanged)
~/.local/state/bernese-workflow/analysis/    analysis worker
    tmp/ queue/ active/ done/                same layout as the BPE queue
    uploads/<upload-id>/                     files the console received
    jobs/<request-id>/                       each job's output
    worker.lock  status.json  HALTED
```

## Request kinds

| Kind | Runs | Inputs (no paths in the request) | Output |
|---|---|---|---|
| `convert` | `rinex-convert` | station code, `upload_id`, operator | `jobs/<id>/` holding folder plus `conversions.jsonl` |
| `convert-accept` | moves days out of holding | `request_id` of the convert job, list of dates | `$D/RINEX2/<year>/`, with a record of who accepted |
| `model-profile` | `pogf-modeling profile` | velocity table id, azimuth, origin, half-width | `jobs/<id>/profile.csv` |
| `model-grid` | `pogf-modeling grid` | velocity table id, settings | `parameters.txt`, picks |
| `model-bootstrap` | `pogf-modeling bootstrap` | as grid, plus sample count | picks, 95% intervals, `settings.json` |

Rules shared with the BPE queue:
- **No field may carry a path.** The worker resolves every id under its own
  state directory. That includes `upload_id` and the velocity table id, which
  comes from the console's own velocity output.
- **Validated twice,** on submit and when the worker reads it.
- **Only named operators** (`BSW_CONSOLE_OPERATORS`) may submit, the same
  rule as Start. The request records who did.
- **No schedule.** A person starts each job (`docs/SETTLED.md` section 3).

`convert-accept` is a request, not something the console does itself. That
keeps every write into the DATAPOOL on the worker, so it is recorded and
there's only one writer.

## Limits

- **One job at a time** in the analysis worker. Jobs are short. Queueing
  them keeps memory and CPU predictable next to the BPE.
- **Run at low priority** (`nice 10`) so a bootstrap never slows the BPE.
- **A time limit per kind,** with the process group killed when it passes,
  as the BPE worker does: convert 30 min (and 5 min for one teqc call, so a file
  that hangs it is held and the others are converted), grid 10 min, bootstrap 60 min.
- **Uploads are capped** at the console. The BLQ check already reads a
  capped stream. A day of 15 s raw data is about 1.5 MB, so 200 MB per
  upload covers a month for one station.
- **Nothing is deleted.** Raw files from receivers are kept for good, converted or
  not (`docs/SETTLED.md` section 3, 2026-12-22), and so are the jobs' outputs. An
  upload is made read-only once it is copied and checked. This design first said 90
  days. Uploads are on the archive disk (19 TB free on 2026-12-22, about 1.5 MB a
  station-day).

## Crash and restart

Analysis jobs don't change shared state until the end:
- `convert` writes only to its own job folder.
- `convert-accept` moves files by rename, one day at a time, and writes its
  record after each one.
- The modelling kinds write only to their job folder.

So recovery is simpler than for a redo. An `active/` job found at start is
finished as `interrupted`, and its partial folder is kept for a person to
look at. A `convert-accept` that was interrupted is resumed: days already
moved are skipped, because the record says so. Nothing is rerun
automatically.

## Console

- **API:** `POST /api/uploads` (capped stream, returns `upload_id`);
  `POST /api/jobs` (`kind` + fields); `GET /api/jobs`, `GET /api/jobs/{id}`;
  `GET /api/jobs/{id}/files/{name}` for outputs, from an allowlist per kind.
- **Pages:**
  - **Jobs:** the list, with state, who submitted it and when, and the
    outcome.
  - **Convert:** upload, then each output day with its checks, then Accept or
    Reject per day.
  - **Model:** marked "interim, pending team review" (`docs/SETTLED.md`
    section 3, 2026-12-23). It offers the literature values of
    `modeling/fault_defaults.py` as editable defaults, each with its source and
    "literature, not fitted", and runs `modeling/interseismic.py`.
- **Gate:** the same `BSW_CONSOLE_ACTIONS` and operators gate as the run
  buttons. The console also checks that the analysis worker is running, as
  it does for the BPE worker.

## Build order

1. **`run_queue.Queue` takes its kinds and validator.** Tests show that a
   BPE-kind request in the analysis queue is refused, and the other way
   round.
2. **The analysis worker,** with `convert` and `convert-accept` only, plus
   its systemd unit and install script under `scripts/sudo/`. Tests run on a
   made-up raw file and a fake `rinex-convert`.
3. **Console API and Jobs page,** then the **Convert page.** reese-move can
   build both pages against a mock API, once the API in this note is agreed.
4. **The modelling kind and the Model page.** Built 2026-12-23. Not in it yet: a creep
   term, a second strand, campaign-only velocities, MCMC.

Before step 2, `rinex-convert` needs the fixes found by the 2026-12-08
comparison with the team's RINEX:
- it accepted dates 1024 weeks early (week rollover) as "ok";
- it writes one-epoch days as "ok";
- for continuous stations, it takes the antenna from the raw file instead
  of the STA file.

## Not in scope

- Running analysis jobs while a redo moves the same station's files: they
  touch different folders.
- VADASE: it stays separate (Grafana over TimescaleDB) under the same
  section 3 decision.
- Campaign-data conversion: it waits on field-ops logsheet heights.
