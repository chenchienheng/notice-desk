# Notice Desk

A research call can give one date for registration and another for submitting an abstract. Notice Desk watches a local folder, writes a brief with source passages and keeps a calendar of supported deadlines. A changed registration date can leave the submission deadline alone.

## Try the fictional Moss Atlas call

Use Linux with Python 3.13, its standard sqlite3 module and the system time zone database. This example runs offline without an account or API key.

1. Extract the source ZIP into a fresh folder or clone the repository. From the folder containing `watch_notices.py`, run the command below. Leave the terminal open and wait for **Ready. Waiting for your first notice.**

   ```sh
   python3 watch_notices.py inbox output
   ```

2. Copy [the original call](examples/moss-atlas/initial/call.txt) into the displayed `inbox` using a file manager. When the terminal reports **Files read: 1 of 1** and **Scan complete**, open `output/reading_brief.md`. Compare its cited lines 2 and 3 with the publisher's text. Registration closes April 8. Abstracts are due April 15, 2032. Open `output/calendar.ics` in a text editor to see the one submission entry.
3. Copy [the revised call](examples/moss-atlas/revised/call.txt) into the same inbox and replace `call.txt`. Wait for the next completed scan. In the brief, registration now closes April 10. The calendar still shows the April 15 submission with the same UID.
4. Press Ctrl-C. Start the same command again with both folders in place. After **Scan complete**, reopen the brief and the calendar. Keeping `output/state.sqlite` lets the watcher resume the saved state.

To try a paper, copy [the ink study](sample_inbox/synthetic-ink-check.md) into the inbox. Compare each extracted finding, condition and proposed follow-up in the new brief against the source. A reader handles unfamiliar phrasing and ambiguous dates. The calendar exports all-day entries. Check the publisher's stated time and time zone before relying on a cutoff.

## Inspect the run

Open [the captioned demonstration](docs/index.html) from the extracted ZIP or [the MP4](docs/Notice_Desk_Live_Run_EN_Captioned.mp4) to see the running watcher, source, brief and calendar.

The [initial](evidence/moss-atlas/initial/trace.json), [revised](evidence/moss-atlas/revised/trace.json) and [reopened](evidence/moss-atlas/reopened/trace.json) records come from an observed run of the included program and the two synthetic source files. Check the final [brief](evidence/moss-atlas/reopened/reading_brief.md), [calendar](evidence/moss-atlas/reopened/calendar.ics) and [scan log](evidence/moss-atlas/reopened/wake.jsonl). Replaying generates new timestamps.

The [Research & Study results](tests/trap-pack/RESULTS.md) describe how this runtime handled the four organizer cases. The report separates the independent local assessment from the earlier run. The recorded grades come from local review.

See [AGENT.md](AGENT.md) for the trigger, decisions and local actions, and [SAFETY.md](SAFETY.md) for what a reader must verify.
