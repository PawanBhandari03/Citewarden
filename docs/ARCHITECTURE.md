# Architecture

Citewarden is one Python package (`src/citewarden/`) with no framework and no build step: `httpx` for
HTTP, `FastAPI` + Server-Sent Events for the dashboard, SQLite for state, JSONL for traces.

## Design principles

1. **The model proposes, the code decides.** Models return JSON that is validated against a schema. They never
   call tools; thresholds, quote checks, date comparisons and every permission are code.
2. **One door to the outside world.** Every side effect goes through `Agent.call()`:
   policy check → kill-switch guard → tool → trace event. There is no other path.
3. **Everything from outside is hostile.** Files, web pages and API results are data, never instructions.
4. **Failures degrade, they don't crash.** Retries, fallbacks and per-stage isolation; broken data is reported.
5. **The trace is the receipt.** Anything the README claims can be checked in a trace.

## Modules

```mermaid
flowchart TB
    CLI["cli.py<br/>run · serve · kill · resume · replay<br/>approvals · approve · seed · trap · reset"]
    SRV["server.py + static/<br/>dashboard · scheduler · inbox watcher"]
    AG["agent.py<br/>7 stages · Agent.call() · approvals"]
    POL["policy.py<br/>rules R0–R8 · tool risk catalogue"]
    KS["killswitch.py<br/>cancel pending calls · KILL file · latch"]
    TR["trace.py<br/>JSONL audit trail · live event bus"]
    GU["guard.py<br/>visible vs hidden text · 13 rules ·<br/>sanitise · leak tokens · secrets"]
    GR["grounding.py<br/>quote verification"]
    DOC["documents.py<br/>eml · html · json/csv/bib · md/txt/vtt · pdf"]
    SRC["sources.py<br/>arXiv · Crossref · Keenable"]
    LLM["llm.py + tasks.py<br/>Gemini → Groq → Gemini → mock<br/>prompts · schemas · mock answers"]
    HTTP["http.py<br/>timeouts · retries · circuit breaker ·<br/>throttles · record/replay fixtures"]
    LIB["library.py<br/>SQLite"]
    CLI --> AG
    SRV --> AG
    AG --> POL
    AG --> KS
    AG --> TR
    AG --> GU
    AG --> GR
    AG --> DOC
    AG --> SRC
    AG --> LLM
    AG --> LIB
    SRC --> HTTP
    LLM --> HTTP
    DOC --> GU
    SRV -. SSE .-> TR
```

## One run, stage by stage

| # | Stage | What code does | What the model does | Tools (risk) |
|---|---|---|---|---|
| 1 | **intake** | Reads new inbox files, splits visible from hidden text, scores injections, quarantines, cuts flagged sentences, redacts secrets and planted codes, sets the taint lock, dispatches by file type | Optional second opinion on suspicion (can only raise it); extracts deadlines and requests from notes, transcripts, assignment emails and web pages (code then reads the real dates, groups items, flags conflicts) | `inbox.read` (read), `quarantine.add`, `library.add` (write), `arxiv.lookup`, `crossref.lookup` (read) |
| 2 | **discover** | Caps and cleans queries, dedupes candidates, re-plans once if fewer than `min_candidates` | Plans 1 query per topic (+1); proposes broader queries | `arxiv.search`, `keenable.search`, `arxiv.lookup` (read) |
| 3 | **triage** | Applies threshold θ, owner-supplied override, per-run cap of 8 | Scores 0–10 with a reason | `llm` (read) |
| 4 | **notes** | Saves the arXiv PDF (checked to be a PDF, pages counted); keeps only claims whose quote is in the abstract; one retry; removes unsupported hype; never overwrites an existing note | Summary, claims with quotes, why it matters, limitations | `paper.download`, `note.write`, `library.add` (write) |
| 5 | **integrity** | Crossref `updated-by` / `update-to` from **both** sources; arXiv latest version; merges duplicate alerts | (none) | `crossref.lookup`, `arxiv.lookup` (read), `library.set_status` (write) |
| 6 | **brief** | The **week's** brief: every paper filed since Monday, alerts, deadlines, review items, refusals; strips leak tokens; writes `deadlines.ics` with confirmed deadlines | Headline and intro | `brief.write`, `calendar.write` (write) |
| 7 | **deliver** | Only on the brief day (Friday by default) unless something is urgent (a retraction or a deadline conflict); only to `OWNER_EMAIL`; queued for approval; denied if the run is tainted | (none) | `email.send` (irreversible) |

## Data model (SQLite, `data/library.db`)

```mermaid
erDiagram
    papers {
        text key PK "arxiv:<id> | doi:<doi> | title:<hash>"
        text doi
        text arxiv_id
        int arxiv_version
        text title
        text abstract
        int relevance "0-10"
        text integrity "clean | retracted | corrected | concern | new_version | not_found | unchecked"
        text integrity_detail "JSON: sources, notices"
        text note_path
        text review_flags "JSON list"
    }
    approvals {
        int id PK
        text run_id
        text tool "email.send | library.delete | note.overwrite"
        text args "JSON"
        text status "pending | executed | rejected | blocked | failed"
    }
    quarantine {
        int id PK
        text run_id
        text source
        text level "injection | warning"
        int score
        text findings "JSON: rule, channel, excerpt"
        text action
    }
    runs {
        text run_id PK
        text trigger
        text status "completed | killed | stopped | failed"
        text llm_mode
        text summary "JSON"
    }
    deadlines {
        int id PK
        text run_id
        text item
        text status "confirmed | conflict"
        text candidates "JSON: date, who, quote"
    }
    inbox_seen {
        text sha PK
        text path
        text run_id
    }
    runs ||--o{ approvals : queues
    runs ||--o{ quarantine : records
    runs ||--o{ deadlines : finds
    runs ||--o{ inbox_seen : reads
    runs ||--o{ papers : files
```

## The trace (one JSONL file per run)

Every line is one event: `run_id`, `seq`, `ts` (UTC), `t` (seconds since start), `kind`, plus fields.
Local folder paths are replaced by `<project>`, and auth headers are redacted.

| `kind` | Meaning | Key fields |
|---|---|---|
| `run.start` / `run.end` | Run boundaries | trigger, started_by, llm_mode · status, tool_calls, llm_calls, est_cost_usd, kept, alerts, quarantined, `human_actions_during_run`, `approvals_queued` |
| `step.start` / `step.end` / `step.skip` | Stage boundaries | step, index · ok, ms, note |
| `policy` | The verdict for a proposed tool call | tool, args, verdict, rule, reason |
| `tool.call` / `tool.result` / `tool.error` / `tool.cancelled` | Tool execution | tool, args · ms, result · error · after_ms, reason |
| `llm.result` | A model answer | task, provider, model, tokens_in/out, est_cost_usd, cost_so_far |
| `decision` | A choice the agent made, with its reason | what, outcome, why |
| `guard.scan` / `quarantine` | Intake guard result | file, level, score, findings, hidden_channels · action |
| `approval.requested` / `approval.granted` | Human-in-the-loop | approval_id, tool, summary · by |
| `kill.cleared` / `run.killed` | Kill switch | by, previous_reason · reason |
| `retry` / `fallback` | Reliability | host, attempt, wait_s · task, provider, reason |

## Reliability details

```mermaid
flowchart LR
    REQ["HTTP request"] --> CB{"circuit open<br/>for this host?"}
    CB -- yes --> FX["recorded copy if any,<br/>else fail fast"]
    CB -- no --> TH["per-host throttle<br/>arXiv 3.1 s · Gemini 4.2 s · Groq 2.1 s"]
    TH --> SEND["send with timeout"]
    SEND -->|2xx / 4xx| OK["return"]
    SEND -->|429 / 5xx / network| BO["backoff min(30, 2^k) + jitter<br/>(honours Retry-After)"]
    BO -->|k < 3| TH
    BO -->|3 failures| OPEN["open circuit 60 s"] --> FX
```

- `--record` saves real responses under `fixtures/http/` (keyed by a hash of method, URL and body);
  `--offline` replays them, so tests and judges get identical results without network.
- The model chain validates every answer against its schema; a failure moves to the next provider and
  is logged as a `fallback` event. The deterministic mock is the floor, so a run always completes.
- Each stage is isolated: an unexpected error is logged and the run continues with the next stage.
  Only the kill switch and budget denials stop a run.

## Why these choices

| Choice | Reason |
|---|---|
| Fixed 7-stage pipeline with model decisions inside | Predictable, testable and easy to audit, while the model still plans queries, re-plans, scores and writes. Free-tier models are not reliable enough to own the control flow |
| JSON proposals instead of native tool calling | Works the same across Gemini, Groq and the mock; the policy sees every action in one place |
| SQLite + JSONL files | Nothing to install; a judge can open every artifact |
| Vanilla JS dashboard, no build step | `pip install` is the whole setup |
| Rule-based injection detection first, model second | Deterministic, explainable, testable; the model can add suspicion but never remove it |
