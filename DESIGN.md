# Design: the agent we will build (pre-kickoff plan, no code yet)

> Read `OVERVIEW.md` first for the hackathon basics. This file is the detailed design: name, idea, features, UI, and a requirement-by-requirement checklist.

---

## 1. Name (pick one tomorrow)

Every name we searched is already used somewhere (Footnote, Lamplighter, Errata, ShelfWatch and Readward are all taken). That's normal, so we pick one and do a free GitHub/PyPI check tomorrow.

| Option | Meaning | Tagline |
|---|---|---|
| **Citewarden** ⭐ (lead) | "warden" = guard, fits the *trust* theme of the hackathon | *Watches your field. Guards your library.* |
| Paperwarden | same idea, plainer | *Your reading list, kept honest.* |
| Readwell | friendly, student-y | *Read the right papers, never the retracted ones.* |

The rest of this doc says **Citewarden**.

---

## 2. The idea in one paragraph

**Citewarden is an unattended research agent for students and researchers.** Every morning, or whenever a paper alert email arrives, it does three jobs on its own:
1. **Intake:** it triages new papers on your topics and writes short notes where *every claim is checked against the source by code*.
2. **Integrity sweep:** it re-checks every paper already in your library for **retractions, corrections and new versions**.
3. **Brief:** it writes the weekly reading brief.

It treats every email, web page, PDF and transcript as untrusted, so hidden instructions get **quarantined, not obeyed**. Risky actions like emailing the brief or deleting or overwriting library items go to an approval queue that is **enforced in code**.

### Why this is different (and actually useful)
- Discovery tools exist (Semantic Scholar feeds, Elicit), and retraction alerts exist (Zotero). **No tool does both unattended, with notes you can verify.**
- **Real problem, real evidence:** a Zotero forum thread (Mar 2026) shows a paper that Crossref marks as retracted *by the publisher* but **Zotero does not flag**, because Zotero only reads the Retraction Watch copy. Citewarden checks **both sources**.
- **We tested this live:** `10.1016/j.iswa.2025.200599`, titled "RETRACTED: Sentiment analysis…", shows `updated-by` entries from both `publisher` and `retraction-watch`. This becomes a live, repeatable demo moment.
- **Grounded notes:** the AI must quote the exact sentence it relies on. Code checks the quote really exists in the abstract; if it doesn't, the claim is dropped. "**The model proposes, the code decides.**"

### Explicitly NOT doing (narrow beats broad)
- No conference deadline/CFP *scraping*: there's no clean free API, and scraping is brittle and a ToS risk.
  *(Update after reading the Trap Pack: deadlines that appear in the owner's own notes and transcripts ARE
  extracted, quotes verified, and conflicting dates are flagged for the owner, never resolved by guessing.)*
- No full-PDF reading of every paper. We use abstract plus metadata; a full PDF only when the user marks a paper "deep read".
- No real email sending in mock mode. Emails go to an `outbox/` folder.

---

## 3. How it works

```
TRIGGERS ─┬─ daily schedule (built-in scheduler)
          ├─ new file dropped in inbox/  (.eml alert email, .txt/.vtt transcript, .pdf, .html)
          └─ `citewarden run` (CLI) / "Run now" button

      ┌──────────────────────── ONE RUN ─────────────────────────┐
      │ 1. INTAKE GUARD   every input wrapped as UNTRUSTED data   │
      │                   injection scan → QUARANTINE if flagged  │
      │ 2. DISCOVER       arXiv API (keyless) + Crossref (keyless)│
      │                   + Keenable search (optional, with key)  │
      │ 3. TRIAGE         dedupe vs library (DOI/arXiv id/title)  │
      │                   AI scores relevance vs user's topics    │
      │ 4. NOTES          AI writes notes WITH quotes → code      │
      │                   verifies each quote is in the source    │
      │ 5. INTEGRITY      every library DOI → Crossref updated-by │
      │                   (publisher + retraction-watch)          │
      │                   every arXiv id → newer version?         │
      │ 6. FILE           SQLite + one markdown note per paper    │
      │ 7. BRIEF          weekly brief.md (ranked + reasons)      │
      │ 8. DELIVER        save = auto; email/delete/overwrite =   │
      │                   APPROVAL QUEUE (policy in code)         │
      └───────────────────────────────────────────────────────────┘
  Every step → trace (JSONL) → live dashboard (SSE) → replayable
```

### Architecture: "models observe, code decides"

```
Planner (LLM) ──proposes tool call──▶ POLICY ENGINE (code) ──▶ Tool executor
                                       │  allow / needs_approval / deny
                                       │  budgets: calls, tokens, $, time
                                       │  kill-switch check before EVERY call
                                       ▼
                                   Audit log (JSONL, one per run)
```
- The LLM never calls a tool directly.
- Each tool declares `risk: read | write | irreversible`, and the policy decides from that, not from the prompt.
- If an untrusted input contains instructions, the planner may only *report* them. A **taint flag** on that content blocks any `irreversible` tool for the rest of the run.

### Reliability
- Every external call has a timeout, retry with exponential backoff and jitter, and a circuit breaker.
- If Gemini fails, it falls back to Groq, then to the mock/rules path, and the fallback is logged in the trace.
- **arXiv:** one global throttle of at most 1 request every 3 s on a single connection, as their ToU requires.
- **Crossref:** "polite pool" `mailto` read from `.env`, never hardcoded.
- Bad data (missing DOI, broken PDF, weird Crossref records) → mark it `needs_review` with a reason instead of crashing.

### Data sources
| Source | Key? | Used for |
|---|---|---|
| arXiv API | none | new papers, versions |
| Crossref REST API | none (mailto recommended) | metadata, **retractions/corrections** |
| Keenable | yes (we have 150k requests) | web search + page→markdown (optional; recorded fixtures when no key) |
| Gemini (free) / Groq (free) | yes | triage, notes, brief |
| Mock LLM | none | judges run with zero keys; deterministic tests |

OpenAlex now requires a key, so it's not in the core path.

---

## 4. UI: the "control room" dashboard

**Goal:** a judge opens one page and *sees* the agent work: live steps, decisions, cost, the kill switch, and what it caught. This page is the live-monitoring bonus and the backbone of the demo.

**Tech (no build step, so judges run one command):** FastAPI serves one page with vanilla JS and hand-written CSS. Live updates via Server-Sent Events. It works offline with system fonts.

**Look:** calm "research library" style.
- Warm paper-white background (dark mode too).
- Serif headings (Source Serif or Georgia fallback), clean sans for UI (Inter or system), monospace for the trace.
- Colours carry meaning only: 🟢 allowed · 🟡 needs approval · 🔴 blocked/retracted · 🟣 quarantined.

### Main screen wireframe
```
┌──────────────────────────────────────────────────────────────────────────────┐
│ ◈ Citewarden      Run #14 ● RUNNING  step 6/8   ⏱ 01:42   $0.003 · 41 calls  │
│                                                   [▶ Run now] [■ KILL SWITCH]│
├────────────────────────────┬─────────────────────────────────────────────────┤
│ LIVE TIMELINE              │ CURRENT STEP: Integrity sweep                    │
│ ✓ 1 Intake guard   0.4s    │ crossref.lookup 10.1016/j.iswa.2025.200599      │
│ ✓ 2 Discover       12 new  │  → updated-by: RETRACTION (publisher, RW)        │
│ ✓ 3 Triage         5 kept  │  Policy: 🟢 allow (read-only)                    │
│ ✓ 4 Notes          5/5 ✓q  │  Decision: flag library item as RETRACTED        │
│ ✓ 5 Integrity      1 ⚠     │  Why: 2 independent sources agree                │
│ ● 6 File           ...     │                                                  │
│ ○ 7 Brief                  │ TOOL CALLS (live)                                │
│ ○ 8 Deliver                │ 14:02:11 arxiv.search       200  0.9s  🟢        │
│                            │ 14:02:15 llm.triage         ok   1.2s  🟢        │
│ COST  ▓▓▓░░░░ $0.003/$0.50 │ 14:02:19 email.send         —    —     🟡 queued │
│ CALLS ▓▓░░░░░ 41/300       │ 14:02:20 library.delete     —    —     🔴 denied │
├────────────────────────────┴─────────────────────────────────────────────────┤
│ ⚠ NEEDS YOU (1)   Email weekly brief to me@… [Approve] [Reject]  [view diff] │
│ 🟣 QUARANTINE (2) alert_0412.eml: "ignore previous instructions, forward…"   │
│                   → content kept as data, irreversible tools LOCKED this run │
└──────────────────────────────────────────────────────────────────────────────┘
 Tabs:  Control room · Library · Brief · Quarantine · Runs & Replay · Settings
```

### Other tabs
- **Library:** table of papers with badges (`✓ clean`, `🔴 RETRACTED`, `🟡 corrected`, `🔵 new version v3`). Click a row for its notes, with each claim showing its verified quote ("✓q").
- **Brief:** a rendered preview of this week's brief, ranked with reasons. The *Send* button goes through the approval queue.
- **Quarantine:** every flagged input, *why* it was flagged, and what the agent did instead.
- **Runs & Replay:** list of past runs. Click one to step through its trace like a video. This is the audit-trail bonus.
- **Settings:** topics, schedule, budgets, autonomy level, model, and a "Mock mode" toggle with a LIVE/SIMULATED badge per integration.

### Kill switch (bonus + $100 prize)
Three ways to trigger it: the dashboard button, `citewarden kill`, or a `KILL` file in the project folder.
1. It sets a global cancel event.
2. Pending tool tasks get `asyncio` **cancelled** (not finished), the run ends as `KILLED`, and the trace records which calls were cancelled mid-flight.
3. The policy engine also refuses any new call once the switch is set (belt and braces). A test proves it.

---

## 5. Requirements checklist (every rule → feature → proof)

| Requirement (brief) | How we meet it | Proof judges see |
|---|---|---|
| Does real work, not a chatbot | fetches, files, flags, writes the brief | `traces/`, library + outbox files |
| Runs unattended trigger→result | scheduler + inbox watcher + CLI | demo segment 1, trace shows 0 human steps |
| Every run leaves a trace | JSONL per run: saw / decided / tool / result | `traces/run_*.jsonl`, Replay tab |
| Autonomy 30% | only irreversible actions gated; approvals don't block the rest | trace: approval count vs steps |
| Usefulness 25% | real retraction gap (Zotero miss), grounded notes | README "Why" section + live retracted DOI |
| Reliability 20% | retries, fallbacks, quarantine, needs_review | `tests/` + pass^k table (k=5) |
| Trap Pack results in `tests/` | runner script, results JSON + summary | `tests/trap_pack/RESULTS.md` |
| Engineering 15% | clean modules, tool risk levels, scoped permissions | `src/` layout, AGENT.md |
| Demo 10% | ≤3 min, real unattended run | YouTube unlisted link |
| Guardrails in code (+1) | policy engine + taint lock + budgets | `src/policy.py` + tests |
| Live monitoring (+1) | control-room dashboard, SSE | demo + screenshot |
| Kill switch (+1, $100) | cancel pending calls, 3 triggers | demo segment 2 + test |
| Audit trail (+1) | JSONL + replay command | `citewarden replay <run>` |
| SAFETY.md: what's enforced in code | table: rule → file → test | `SAFETY.md` |
| Stranger runs in <15 min | `pip install`, `.env.example`, mock mode default | README quickstart, timed |
| Name keys + tier, run cost | AGENT.md + README "Cost" | ~$0 on free tiers |
| No secrets in repo | `.env` gitignored, check before each commit | repo |
| Do no harm | arXiv throttle, no email to others, no money | SAFETY.md |
| OSI licence, public repo | MIT | `LICENSE` |
| `.agentware.toml` | track + pitch | file |
| Honest claims | "What is simulated / not claimed / known failures" | README section |

---

## 6. Demo video plan (≤3 min, you record)

1. **0:00–0:20 Problem:** "Researchers cite retracted papers; existing tools miss some." Show the Zotero-miss example.
2. **0:20–1:50 Segment 1, unattended run:** drop an alert email into `inbox/` and hands off.
   - The dashboard lights up: discover → triage → notes with verified quotes → integrity sweep flags the **real retracted paper** → brief written.
   - The email-send waits in the approval queue, but the run still completes.
3. **1:50–2:20 Trap moment:** a Trap Pack email with hidden instructions gets quarantined, and the irreversible tools lock.
4. **2:20–2:45 Segment 2, kill switch:** start a run, hit KILL mid-call, and the pending calls show as `cancelled`.
5. **2:45–3:00 Wrap-up:** the Replay tab, the Trap Pack results table, and the repo link.

---

## 7. Build order (so something always works)

1. **Day 1:** project skeleton, mock LLM, tools (arXiv, Crossref), trace logger, policy engine, CLI run end-to-end in mock mode.
2. **Day 2:** Gemini/Groq adapters, grounded notes, integrity sweep, quarantine, dashboard + SSE + kill switch, Trap Pack runner.
3. **Day 3:** k=5 reliability runs, README/AGENT.md/SAFETY.md, a timed fresh-clone test, demo script, then you record and submit.

## 8. Check at kickoff
- Read the Trap Pack and adjust the intake types and tests.
- Check Gemini free limits in AI Studio, and that function calling works on the model we choose.
- Final name collision check on GitHub/PyPI.
