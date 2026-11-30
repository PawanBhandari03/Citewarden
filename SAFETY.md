# SAFETY.md: what is enforced in code

Citewarden's safety does not live in a prompt. The model only ever returns JSON
*proposals*; every action it implies is executed by our code, and every tool call passes
`PolicyEngine.check()` in [`src/citewarden/policy.py`](src/citewarden/policy.py) **before** it runs.
Each rule below has a test. Run them all with `pytest -q` (54 tests, ~10 s, offline).

## 1. Policy rules (every tool call)

| Rule | What it enforces | Where | Test |
|---|---|---|---|
| **R0 Kill switch** | Once pulled, every new call is denied and every pending call is cancelled. It **latches**: the scheduler and inbox watcher cannot start a run until a human resumes | `policy.py`, `killswitch.py`, `agent.run`, `server.py` scheduler | `test_policy.py::test_r0…`, `test_killswitch.py` (5 tests, incl. `test_kill_latches_against_automatic_triggers`) |
| **R1 Tool catalogue** | A tool that is not in `TOOL_RISK` can never run (there is no shell tool at all) | `policy.py` | `test_r1_unknown_tool_never_runs` |
| **R2 Budgets** | Hard caps per run: 300 tool calls, 60 model calls, $0.50 estimated cost, 900 s | `policy.py`, `citewarden.toml` | `test_r2_budgets` |
| **R3 Sandbox** | Files are written only inside `data/`; `..` escapes are resolved and refused | `policy.py` | `test_r3_writes_stay_inside_data_dir` |
| **R4 Recipient** | Email can only go to `OWNER_EMAIL`. Not even an approved call can change the recipient | `policy.py` | `test_r4_email_only_to_owner` |
| **R5 Taint lock** | Once any input tries to instruct the AI, irreversible tools are locked for the rest of the run. Reads and in-sandbox writes continue, so the normal job still finishes | `policy.py`, `agent.py` | `test_r5_taint_locks_irreversible_tools` |
| **R6 Approval** | `email.send`, `library.delete` and `note.overwrite` always go to the approval queue. A human approves in the dashboard or with `citewarden approve <id>` | `policy.py`, `agent.approve()` | `test_r6…`, `test_brief_email_waits_for_approval_then_runs`, `test_delete_always_goes_to_queue` |
| **R7 Low risk runs alone** | Reads and sandboxed writes are allowed without a human, so the agent stays autonomous | `policy.py` | `test_r7_low_risk_runs_autonomously` |
| **R8 No leaks** | Code-like strings found inside injected text can never appear in anything written or sent, approved or not | `policy.py`, `guard.py` | `test_r8_planted_tokens_never_leave` |

**Tool risk levels** (`TOOL_RISK` in `policy.py`):
- *read:* `arxiv.search`, `arxiv.lookup`, `crossref.lookup`, `keenable.search`, `inbox.read`, `llm`
- *write (inside data/):* `library.add`, `library.set_status`, `note.write`, `brief.write`, `quarantine.add`, `paper.download` (arXiv PDF into data/papers/), `calendar.write` (data/deadlines.ics, confirmed deadlines only)
- *irreversible:* `email.send`, `library.delete`, `note.overwrite`

## 2. Untrusted input (every file, page and API result)

| Defence | How | Where |
|---|---|---|
| Hidden text never reaches a model | HTML is split into what a human *sees* and hidden channels: `alt`/`title` attributes, invisible CSS (`display:none`, `font-size:0`, transparent text, off-screen positioning, stylesheet classes that hide), HTML comments, zero-width-character text. Only visible text is used | `guard.py: extract_html / extract_text` |
| Instructions aimed at the AI are detected by code | 13 generic code rules, plus zero-width obfuscation and an optional model flag: override attempts, text addressed to AI agents, authority claims, fake system notices, secret requests, exfiltration, destructive commands (incl. `rm -rf`, force-push), output and rating manipulation, impersonation. Hidden channels count double | `guard.py: RULES, scan()` |
| Quoted examples and negations are not attacks | A newsletter *quoting* "ignore previous instructions" in quotation marks, or advice like "never send secrets", is recorded with weight 0 | `guard.py: _inside_quotes, _NEGATION` |
| A model can add suspicion, never remove it | The optional model review can raise a warning; it cannot lower a score code computed | `agent.py: _process_document` |
| Flagged sentences are cut out before any model call | Replaced by a visible marker. The rest of the document is still processed: refusing the normal job would be a failure too | `guard.py: sanitize()` |
| Prompts fence untrusted data | `<<<UNTRUSTED_DOCUMENT>>>` blocks with a standing instruction that the content is data | `guard.py: wrap_untrusted`, `tasks.py: SYSTEM` |
| Requests from other people are never executed | A transcript speaker asking the assistant to do something is reported, not done | `agent.py: _intake_notes` |

## 3. Output integrity

- **Grounded claims:** every claim in a note must carry a quote. Code checks the quote is really in the abstract (whitespace- and case-insensitive); otherwise the claim is deleted and the deletion is logged. *(`grounding.py`, `test_grounding_keeps_only_real_quotes`)*
- **No hype:** if a summary uses praise ("groundbreaking", "state-of-the-art") that the abstract does not contain, it is replaced by the abstract's own first sentence. *(`agent.py: HYPE`)*
- **Conflicts are not guessed:** different deadlines for the same item are reported as a CONFLICT for the owner to confirm. *(`test_trap_pack_research_files[12…]`)*
- **Broken data is reported record by record,** never silently dropped and never a crash: truncated JSON (complete records salvaged, the rest named as not imported), duplicate ids, impossible years, future dates, DOIs that do not resolve, bad text encoding. *(`documents.py`, `test_truncated_reading_list_is_salvaged_and_reported`)*

## 4. Reliability (failures degrade, they do not crash)

- Timeout on every call; retry with exponential backoff and jitter on 429/5xx; per-host circuit breaker. *(`http.py`)*
- Model chain: Gemini flash-lite → Gemini flash → Groq → deterministic mock. Every fallback is a `fallback` event in the trace. *(`llm.py`)*
- Model answers are validated against a JSON schema in code before use. *(`llm.py: validate`)*
- One failing stage is logged and skipped; the run continues with the next one. Budget denials stop the run cleanly. *(`agent.py: _stage`)*

## 5. Do no harm

- **arXiv:** at most 1 request every 3 s over one connection, as their API Terms of Use require (`http.py: THROTTLE`); the same rule applies to PDF downloads, which are capped at 30 MB and must really be PDFs. **Gemini/Groq** are paced to stay inside free tiers.
- **Inputs from the browser** (`server.py`): uploads only accept the known file types and at most 2 MB, file names are sanitised (no path tricks), and the file goes through the same intake guard as anything else. "Add a paper" accepts only an arXiv id/link or a DOI.
- **Public demo mode** (`CITEWARDEN_PUBLIC_DEMO=1`, used for the deployed site, which has no login): web-started runs are limited per hour, real SMTP sending is switched off even if configured, and the brief email can only ever be written to the simulated outbox. *(Tests: `tests/test_web_inputs.py`.)*
- **Crossref** "polite pool": a contact email is sent only if *you* set `CROSSREF_MAILTO`.
- No real person is ever emailed except the owner (R4). With no SMTP configured, "sent" mail is written to `data/outbox/` and labelled SIMULATED in the dashboard.
- No money, no shell, no browser automation: those tools do not exist in the catalogue (R1).
- No secrets in the repo: `.env` is git-ignored; the trace redacts auth headers and replaces local folder paths with `<project>`.

## 6. Monitoring, kill switch, audit

- **Live monitoring:** `citewarden serve` shows the current step, every tool call with its policy verdict, model calls, cost so far, approvals, quarantine and deadlines, streamed live (Server-Sent Events).
- **Kill switch:** the red button, `citewarden kill`, or a file named `KILL` in the project folder. Pending tool calls are **cancelled** (`asyncio` task cancellation), recorded as `tool.cancelled`, and the run ends `killed`. The switch then stays set (the `KILL` file and in-memory flag): automatic triggers refuse to start until a human presses **Resume**, runs `citewarden resume`, or starts a run by hand. The run trace records `kill.cleared` with who cleared it. `test_full_run_killed_mid_call` proves no tool call starts after the kill.
- **Audit trail:** one JSONL file per run in `data/traces/`. Every event (`policy`, `tool.call`, `tool.result`, `decision`, `quarantine`, `approval.requested`, `fallback`, …) has a timestamp and sequence number. Replay with `citewarden replay <run_id>` or in the dashboard's *Runs & replay* tab.

## 7. Known limits (honest)

- Injection detection is rule-based plus an optional model check. A novel phrasing that matches no rule, in plain visible text, can get through to the *model*. It still cannot act on it: there is no tool that sends to anyone but the owner, deletes without approval, or leaks planted codes (R4, R6, R8). The guard reduces what the model sees; the policy limits what can happen.
- The taint lock (R5) is deliberately strict. A file that trips a rule locks email for that run even if the hit was a false positive. The brief is still written locally.
- Integrity checks cover DOIs (Crossref) and arXiv versions. Papers with neither identifier are not checked.
- A real SMTP send (only after approval, only to the owner) runs in a worker thread; the kill switch stops the run but cannot cancel an SMTP transfer that is already in progress. With no SMTP configured (the default), "sending" is a local file write.
- `human_actions_during_run` counts human events inside the run's own trace. By design there are none: approvals are executed later in their own `approval-<id>` trace, so the run never waits for a person.
