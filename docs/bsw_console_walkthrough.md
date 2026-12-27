# Walkthrough of the BSW 5.4 console

A check of the live console and of its work instruction
([`bsw_console_work_instruction.md`](bsw_console_work_instruction.md)) in one sitting.
Someone from the processing team who hasn't used the console follows the instruction,
step by step. The maintainer watches the logs and the files on gps3, and answers only
when the person is stuck. **Where they get stuck is the result:** write it down, then fix
the instruction or the console.

Record results outside this repository: they name real stations and people.

## Before starting (maintainer)

- [ ] The person has a login and is on the operator list.
- [ ] One raw file of a continuous station whose RINEX for that day the team already has,
      so the two can be compared.
- [ ] Two or three days in a row of one campaign that have never been solved and have RINEX for
      enough reference stations. One day is too few: the preflight solves it, and **Start** then
      has nothing to run. Don't use **Redo** for this: it moves existing results aside.
- [ ] A fault segment, and the point where the profile crosses it, with the map it was read
      from. For this test the point may be approximate.
- [ ] Nobody else has reserved gps3 or is running on it (top of **Runs**).

## The steps

| # | The person does | Instruction | It passes when | The maintainer checks |
|---|---|---|---|---|
| 1 | Signs in | 3 | Their initials show in the header | |
| 2 | Finds one campaign's failed and not-run days | 5.6.1, steps 2 and 3 | They name the days without help | |
| 3 | Sends the raw file on **Convert** | 4, steps 1 to 3 | The conversion is listed and finishes | The stored raw file has the same sha256 as the original |
| 4 | Reads the day and compares it with the team's file | 4, step 4 | They can say what was checked and how the two differ | The two RINEX files' epochs and header |
| 5 | Rejects the day, with the reason "walkthrough test". Accept it only if the team wants to use it: a decision can't be changed | 4, step 5 | The day shows the decision and their name | The raw file is still stored. An accepted day is in `DATAPOOL/RINEX2/<year>` |
| 6 | Plans the chosen days | 5.6.1, step 4 | They can explain each check | |
| 7 | Reserves gps3 for today, and withdraws it once the email has come (up to 5 minutes; withdrawn sooner, none is sent) | 5.6.1a | The board shows it, then doesn't | The operators' email arrived |
| 8 | Queues a preflight, waits for it, presses **Start** | 5.6.1, step 5 | The run shows on the board | The worker's log, and the emails |
| 9 | Follows the run, then checks a day | 5.6.1, steps 6 and 7 | They report the stations, any drops and the HELMCHK RMS | All seven results are in SAVEDISK |
| 10 | Opens **Why it failed** on an old failed day | 5.6.1, step 8 | They can say what the remedy is | |
| 11 | Reads one station's velocity, and draws the velocity field | 6 | They say what the velocity is relative to | |
| 12 | Checks the stations for the fault, and runs the fit with the note "walkthrough test" | 6.4 | They can say what the stations could resolve, and that the result is interim | The run's `settings.json` holds what was typed |

If a step can't be done, skip it and go on. A day that fails is still a useful step 10.

## After

- [ ] List every place the person stopped, guessed or asked.
- [ ] Fix the instruction where its words were the problem; open an issue where the console was.
