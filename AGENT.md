# Agent behavior

**Track.** Research & Study. Notice Desk takes a local publication as input and produces a cited reading brief, an all-day calendar and an action record. AI coding assistance was used during development. This snapshot runs deterministic Python rules and uses no inference model, API or account at runtime. Wording outside its supported rules can require manual review.

**Trigger.** A Linux watcher scans the top level of the selected inbox on startup, then watches for file changes and periodically checks for missed changes. Each scan invokes the local reader. For one manual scan, run `python3 notice_desk.py inbox output` with an existing inbox. To resume continuous watching, use the same two folders with `python3 watch_notices.py inbox output`.

**Decisions.** The reader extracts passages, identifies named date roles and checks updates against the retained state. When it can establish a supported submission change, it writes the resulting all-day event. When the source is ambiguous, the reader can retain the previous verified entry or hold a proposal for review. Registration and reported clocks remain available in the brief. Research notes can include findings, stated conditions and open questions with source locations.

**Actions and evidence.** The program reads local inputs, updates SQLite and writes the brief, calendar and per-scan decision trace. In the [Moss Atlas trace](evidence/moss-atlas/initial/trace.json), compare the decision, source filename, line and quote with the [three-line source](examples/moss-atlas/initial/call.txt). The [watch log](evidence/moss-atlas/reopened/wake.jsonl) records the trigger and exit code for each scan. Each source change was delivered as new input to a running watcher. The observer subsequently restarted it to check persistence. The included example records contain synthetic publisher material.

The executable source includes the date patterns, reading and review rules, size limits, calendar update logic and state handling needed to inspect or reproduce this behavior. Local CPU, memory and disk are required. There is no per-call inference charge.
