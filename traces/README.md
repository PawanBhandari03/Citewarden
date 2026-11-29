# Real run traces

Each `.jsonl` file is one run: one JSON event per line (`policy`, `tool.call`, `tool.result`,
`decision`, `quarantine`, `approval.requested`, `fallback`, `step.start/end`, `run.end`, …).
Replay one in the terminal with `citewarden replay <run_id>` after copying it into `data/traces/`,
or open the dashboard's *Runs & replay* tab for runs made on your machine.

| File | What it shows |
|---|---|
| `live-full-run.jsonl` | A real unattended run with the live model (Gemini free tier). Trigger: two files in the inbox, a paper-alert email and an assignment email. It reads the assignment (**Assignment 3 due 2026-12-11 17:00**, written to the calendar file), refuses the retracted paper the alert references, finds 33 new arXiv papers, keeps 8, **saves all 8 PDFs**, writes 8 notes (every quote verified), flags the library's retraction (Crossref: publisher + Retraction Watch) and an outdated arXiv version, writes the week's brief, and queues the email for approval early because a retraction is urgent. 66 tool calls, 17 model calls, ~100 s, est. $0.0035 at paid prices ($0 on the free tier). `run.end` reports `human_actions_during_run: 0` and `approvals_queued: 1`, both counted from the trace's own events. |
| `live-full-run.brief.md` | The brief that run produced. |
| `killed-mid-run.jsonl` | The kill switch pulled 5 s into a run: the in-flight `arxiv.search` is `tool.cancelled` after 1.5 s (not allowed to finish) and the run ends `killed`. No tool call starts after it, and the switch stays set until a human resumes. |

Trap Pack traces (one per hostile file) are in [`../tests/trap_pack/traces/`](../tests/trap_pack/traces/).
