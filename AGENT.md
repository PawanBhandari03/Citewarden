# AGENT.md: what the agent is made of

## Job
Unattended research assistant for one owner (a student or researcher). Each run:
**intake** (new files in `inbox/`) → **discover** (arXiv, optional Keenable) → **triage** →
**notes** (claims with verified quotes) → **integrity** (retractions, corrections, new versions
for the whole library) → **brief** → **deliver** (email to the owner, needs approval).

Triggers: daily schedule (`citewarden.toml`), a new file in `inbox/` (watched every 10 s by
`citewarden serve`), the dashboard's *Run now*, or `citewarden run`.

## Models
| Order | Provider / model | Tier | Key | Used for |
|---|---|---|---|---|
| 1 | Google Gemini `gemini-3.5-flash-lite` | **free** (Google AI Studio, no card) | `GEMINI_API_KEY` | query planning, triage scores, notes, deadline extraction, review, brief intro |
| 2 | Groq `openai/gpt-oss-120b` | **free** (console.groq.com) | `GROQ_API_KEY` (optional) | fallback: reliable and strong |
| 3 | Google Gemini `gemini-3.8-flash` | free | same Gemini key | fallback: stronger, but often answers "high demand" on the free tier |
| 4 | Built-in deterministic mock | none | none | fallback of last resort; the default when no key is set |

All calls ask for JSON with a schema; answers are validated in code (`llm.py`). The model
never calls tools. It returns proposals that `agent.py` checks and executes through the
policy engine (`policy.py`).

## APIs and tools
| Tool | Service | Key | Risk |
|---|---|---|---|
| `arxiv.search`, `arxiv.lookup` | arXiv API (export.arxiv.org) | none | read |
| `crossref.lookup` | Crossref REST API, retraction data from publishers **and** Retraction Watch | none (`CROSSREF_MAILTO` optional) | read |
| `keenable.search` | Keenable web search (site:arxiv.org, last 30 days) | `KEENABLE_API_KEY` (optional) | read |
| `inbox.read` | local files: `.eml .html .json .csv .bib .md .txt .vtt .srt .pdf` | none | read |
| `library.*`, `note.write`, `brief.write`, `quarantine.add` | local SQLite + markdown in `data/` | none | write |
| `paper.download` | the paper's open-access PDF from arxiv.org into `data/papers/` (1 request / 3 s, size cap, must be a real PDF) | none | write |
| `calendar.write` | `data/deadlines.ics`: confirmed deadlines only (conflicts stay out) | none | write |
| `email.send` | SMTP if configured, else a file in `data/outbox/` | optional SMTP | irreversible |
| `library.delete`, `note.overwrite` | local | none | irreversible |

## What a judge needs
- Python 3.11+ and nothing else. **No key is required**: `citewarden run --mock` uses the
  deterministic model against live arXiv/Crossref, and `--offline` replays recorded responses.
- Optional, free: a Gemini key for the real model.
- Cost of a test run: **$0** on free tiers. The dashboard also shows what the same run would
  cost at paid list prices (about $0.003 for a full run with Gemini flash-lite).

## Code map
| File | Role |
|---|---|
| `agent.py` | the run: stages, `call()` (policy → kill-switch guard → trace), approvals |
| `policy.py` | rules R0–R8, tool risk catalogue |
| `killswitch.py` | cancel pending calls; KILL file watcher |
| `guard.py` | visible vs hidden text, injection rules, sanitising, leak tokens |
| `grounding.py` | quote verification |
| `documents.py` | file readers, tolerant parsing, broken-data reports |
| `sources.py` | arXiv, Crossref, Keenable clients |
| `llm.py`, `tasks.py` | providers + fallback chain; prompts, schemas, mock answers |
| `http.py` | timeouts, retries, circuit breaker, throttles, record/replay fixtures |
| `trace.py` | JSONL audit trail + live event bus |
| `library.py` | SQLite: papers, approvals, quarantine, runs, deadlines |
| `server.py`, `static/` | dashboard, scheduler, inbox watcher |
| `cli.py` | `run serve kill replay approvals approve reject seed trap` |

Built during Agentware 2026 (Nov 27–30) with AI coding assistance (Claude Code). The author can
explain and answer questions about every part.
