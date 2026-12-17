# Run board: who is using gps3, until when, and who is waiting

**Status, 2026-12-17: parts 1, 3.1 and 2 built** (`bsw_console/board.py`, `GET /api/board`,
the panel at the top of the Run page; the expiry pause in `bernese_workflow/busy_log.py`
and `run_worker.py`; reservations in `bernese_workflow/reservations.py`,
`bsw_console/reservations.py` and `notify.py`). Alfie
asked for it on 2026-12-10, after asking whether the BPE lock already covers staff
who need the machine for a long run.

## The problem

gps3 runs one BPE at a time. The run worker (`run_worker_design.md`) holds the
machine-wide BPE lock for the whole of a request, and a request started while
another holds it waits in the queue. Two runs therefore cannot collide. That
is the machine's side, and it is solved.

The people's side is not:

- **Nobody can see who holds the machine, for what, or until when.** The
  console's `/api/lock` reports the live run (campaign, year, days done of
  days planned, start time) but not who started it, and nothing estimates
  when it will end. A second operator learns only that their request is
  waiting.
- **There is no advance notice.** Someone about to run a full year cannot
  tell the others to finish their redos first, except outside the console.
- **Waiting requests expire.** The worker drops a queued request older than
  `MAX_AGE_DEFAULT_S` (24 hours) with outcome `expired`. A year of PHSUP holds
  the lock for a day or more, so everything queued behind it can expire
  unseen. This happened in November 2026: 62 PHSUP 2023 redos expired behind
  the 2023 year run and had to be resubmitted
  (memory `project-misdated-rinex-isab-oras`).

The use case: an operator needs gps3 for about a week for a full-year run,
and wants the others to know beforehand so they can wrap up their own runs.

## What already exists

- Every request carries `submitted_by`, a console operator's username
  (`run_queue.make_request`), and the console only queues for a signed-in
  operator (`actions.gate_failures`).
- `queue/`, `active/` and `done/` in the worker's state directory hold every
  request, its kind, campaign, year and days, and in `done/` its outcome,
  including `expired`.
- The ledger records each day's attempt and each run's start and end.
- Email notifications already go to the run's operator and the maintainer
  when a run starts, every few hours, and when it ends (`notify`).

Everything in part 1 below is a display of these. Part 2 adds one new kind of
record. Part 3 changes the worker.

## The design

### 1. "Now running" and the queue, on the Run page

A panel at the top of the Run page, shown to every signed-in user:

- **Running now:** who started it (`submitted_by` of the request in
  `active/`), what it is (kind, campaign, year, day range), days done of days
  planned, the start time, and an estimated finish.
- **Waiting:** each queued request, oldest first, with its owner, what it is,
  when it was queued, and when it will expire if it is still waiting then.
- **Recently expired:** requests that expired in the last 7 days, with their
  owner, so an expiry is seen and not only found in `done/`.

**Estimated finish:** from the run's own pace so far (days finished per hour
since `run_start`), not from per-day attempt seconds. Days run in parallel
blocks (MAXSESS 6), so the seconds recorded per attempt (median 852 s for
PHSUP 2026) overstate the wall time per day. The estimate is shown only after
the first block has finished, is labelled an estimate, and gives a time to
the hour: a run's busiest days come first, so it errs late.

Replayed over the three longest runs that finished every day (PHPAR 2025, PHSUP
2023 and 2025, 294 to 358 days, 32 to 37 hours), the estimate at 5% done was 18 to
28 hours late, and from 25% done on it was within 3 hours of the real end
(2026-12-13).

The page counts expiry as the worker does (part 3.1): the limit is `max_age_s`
from the worker's `status.json` (24 hours before the worker wrote it), and only
time gps3 was free counts, from the busy spans the worker records in `busy.json`.
While gps3 is busy, or the worker is halted (which also counts as busy), each
request shows "expiry paused" with the free time it has left.

A run started from the command line (`bernese-run-year --run`) has no queue
request. It shows from the ledger's `run_start` with its `user` field, as
"started outside the console".

### 2. Reservations

A reservation is a notice that someone will need the machine:

| field | |
|---|---|
| owner | the signed-in operator who made it; only they or the maintainer can change or withdraw it |
| from, until | dates, Philippine time; until at most 14 days after from |
| what | free text, one line: "PHSUP 2025 full year" |
| note | free text, optional: "please finish redos by Sunday" |

- Shown on the Run page under "Now running", and on the Plan page when a plan
  would overlap one.
- **Pressing Start, Redo or Queue preflight while someone else's reservation
  is in force shows a warning naming the owner, the dates and the note, and
  asks to confirm.** It does not refuse. The owner's own requests get no
  warning. A reservation records intent; the decision stays with the person
  pressing the button, as everywhere else in the console.
- A new reservation is emailed to the operators when it is made, through the
  existing notifier, so it doesn't depend on someone opening the console.
- Stored as one JSON file per reservation in the worker's state directory,
  `reservations/`, written by the console. The worker never reads them: they
  change nothing about what runs.
- A reservation past its `until` is hidden after 7 days, not deleted.

**As built (2026-12-17).** Details the decisions below left open:

- **How the warning works.** The server, not the page, checks: Start, Redo and
  Queue preflight answer 409 with the reservations in force that belong to
  someone else, and queue nothing. The page shows them with "Queue it anyway",
  which sends the same request with their ids in `despite_reservations`. A
  reservation that came into force in between is not in that list, so it
  warns again. The warning comes after the stage-3 gate and the plan's own
  checks, so it is the last question before a request is queued. The ids are
  not recorded in the request: the worker's request format is unchanged.
- **Who.** Any of `BSW_CONSOLE_OPERATORS` may reserve, whether or not the run
  buttons are on, since a reservation runs nothing. The maintainer who may
  change or withdraw anyone's is `BSW_CONSOLE_MAINTAINER`, a username; unset,
  only the owner may.
- **Changing and withdrawing.** The owner may change the dates, the text and
  the note until it ends; a first day already past may stay as it is. A
  withdrawn reservation keeps its file with `withdrawn` and `withdrawn_by`, and
  is neither shown nor warned about.
- **Email.** `bernese-notify` mails each new reservation once to every operator
  in its `[operators]` list and the maintainer. A change or a withdrawal is not
  mailed. One withdrawn or already over before any pass saw it is not mailed.
  The first pass after installing records existing reservations without
  mailing them, as it does runs.
- **The Plan page** shows every reservation of someone else's that is in force
  or still to come, not only those a plan would overlap: a plan has no
  duration until it runs.
- **Philippine time** is a fixed UTC+8 (no daylight saving). A reservation is
  in force from 00:00 on `from` to 24:00 on `until`.
- **How far ahead.** A reservation may begin at most 366 days ahead.

### 3. Queue expiry behind a long run

Two changes to the worker, smallest first:

1. **Expiry counts from when the request could have run, not from when it was
   queued.** While the BPE lock is held by another run, a waiting request's
   age does not grow. The 24-hour limit then means what it was for (a
   request nobody acted on for a day of free machine time), not "the machine
   was busy".
2. The Run page shows each waiting request's expiry under the new rule.

The first changes `run_worker._expired`, which is production code, so it gets
its own PR and the high review.

## Decisions (Alfie, 2026-12-10)

1. **A reservation warns; it does not block.** Pressing Start, Redo or Queue
   preflight during someone else's reservation shows it and asks to confirm.
   Blocking would let one person hold the machine idle, and the maintainer
   would need an override anyway.
2. **Any console operator may make one.**
3. **The longest reservation is 14 days.** A full year of PHSUP has taken a
   day or more; a week covers a year with its redos.
4. **Expiry pauses while another run holds the BPE lock** (part 3.1), rather
   than raising the limit. The 24-hour limit keeps its meaning: a request
   nobody acted on through a day of free machine time.
5. **A new reservation is emailed to all operators.** Reservations are rare and
   concern everyone who might want the machine, not only those with requests
   already waiting.

## Build order

1. Part 1, display only: an API endpoint reading the worker's state directory
   and the ledgers, and the Run page panel. No new records, no worker change.
2. Part 3.1, the expiry rule, in the worker; its own PR.
3. Part 2, reservations: the records, the panel, the warning on Start, the
   email.

Each is a separate PR through the usual review. reese-move can build the
panels against a mock API, as for the Convert page.

## Not in scope

- Free-form posts, comments or chat. The board is about the machine; staff
  talk elsewhere.
- Refusing runs during a reservation (decision 1).
- Scheduling: the console does not start a run at a set time.
- The analysis worker (`analysis_jobs_design.md`): it never takes the BPE
  lock, so its jobs don't wait behind a year run and don't need this.
