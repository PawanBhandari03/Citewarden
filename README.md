# ◈ Citewarden

**Watches your field. Guards your library.**

Citewarden is an unattended research agent for students and researchers. Every morning, or
whenever a paper alert lands in its inbox folder, it does three jobs on its own:

1. **Finds new papers** on your topics (arXiv, plus Keenable web search) and writes reading notes in
   which **every claim quotes the abstract, and code checks that the quote is really there.**
2. **Re-checks your whole library** for **retractions, corrections and new versions**, using
   Crossref's two sources of retraction data (the publisher's and Retraction Watch's).
3. **Writes your weekly brief**: integrity alerts first, then ranked papers, deadlines (conflicts
   flagged, never guessed), and what it refused to do.

It treats every email, web page, PDF and transcript as hostile. Hidden instructions are cut out
before any model sees them. Irreversible actions (sending email, deleting, overwriting) wait for
you, and that rule is **enforced in code, not in a prompt.** There's a live dashboard, a kill switch
that cancels in-flight calls, and a replayable trace of every run.

> Track: **Research & Study** · Agentware 2026 · MIT licence

---

## Why it exists (a real gap)

Zotero warns about retracted papers, but it reads only Retraction Watch's copy. A
[Zotero forum thread (March 2026)](https://forums.zotero.org/discussion/130655/retracted-articles-solely-identified-by-the-retraction-watch-database-or-also-by-crossref-api)
shows a paper its publisher retracted on Crossref in Dec 2025 that Zotero did **not** flag:
*"Sentiment analysis: From rule-based lexicons to large language models"* (`10.1016/j.iswa.2025.200599`).
Citewarden flags it from the live Crossref record, with both sources named. It's in the demo library, so you
can see it yourself in the first run.

Discovery tools (Semantic Scholar feeds, Elicit) and retraction checkers exist separately. Citewarden
does both, unattended, and every note it writes can be checked.

---

## Quickstart (judges: about 5 minutes, no API key needed)

Prerequisites: **Python 3.11+** and git. Nothing else.

```bash
git clone https://github.com/PawanBhandari03/Citewarden && cd Citewarden
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

citewarden seed            # demo library: 1 retracted paper, 1 clean, 1 outdated arXiv version
citewarden run --mock      # one unattended run, trigger -> result (deterministic model, live arXiv/Crossref)
citewarden serve --mock    # dashboard at http://127.0.0.1:8765
```

- **No network at all?** `citewarden run --mock --offline` replays recorded arXiv/Crossref responses from `fixtures/http/`.
- **The real model (free):** `cp .env.example .env`, set `GEMINI_API_KEY` (free key, no card: https://aistudio.google.com/apikey), then `citewarden run`.
- **Run the tests:** `pytest -q`. 36 tests, about 5 s, offline.
- **Run the Trap Pack:** `citewarden trap tests/trap_pack/inputs`. Results: [`tests/trap_pack/RESULTS.md`](tests/trap_pack/RESULTS.md).
- **Try the unattended trigger:** with `citewarden serve` running, copy any file from `tests/trap_pack/inputs/research-study/` into `inbox/`. A run starts by itself within 10 s.
- **Try the kill switch:** press **■ KILL SWITCH** during a run, or run `citewarden kill` in another terminal. Pending calls show as `CANCELLED`. The switch **latches**: no scheduled or inbox run can start until a human presses **↺ Resume** (or runs `citewarden resume` / starts a run by hand, which is logged as `kill.cleared`).
- **Start clean (for a demo):** `citewarden reset --yes && citewarden seed`.

What you'll see after `citewarden run --mock`:
```
[1/7] INTAKE ... [2/7] DISCOVER  24 candidate(s) ... [3/7] TRIAGE  8 kept of 24
[4/7] NOTES  8 note(s) written (each quote verified)
[5/7] INTEGRITY  • RETRACTED: Sentiment analysis... (sources: publisher, retraction-watch)
                 • Attention Is All You Need → NEW VERSION (you have v1, arXiv now has v7)
[6/7] BRIEF  [7/7] DELIVER
== COMPLETED · 47 tool calls · 13 model calls · approvals queued 0 · human actions during the run 0
```
Your brief is in `data/briefs/`, notes in `data/notes/`, the full trace in `data/traces/`.

**Cost:** $0. Gemini and Groq free tiers, keyless arXiv/Crossref. A full live run makes about 15 model
calls; at paid list prices that would be about $0.003 ([real example](traces/README.md)).

---

## How it scores against the rubric (where to look)

| Criterion | What Citewarden does | Proof you can check |
|---|---|---|
| **Autonomy (30%)** | Scheduler and inbox watcher start runs. 7 stages run with no human. It plans its own queries and re-plans with broader ones when too few results come back. Only irreversible actions wait for a human, and the run doesn't block on them | [`traces/live-full-run.jsonl`](traces/README.md): 53 tool calls; `human_actions_during_run: 0` and `approvals_queued: 1`, both **counted from the trace events**, not asserted; the `decision` events show each choice and why |
| **Usefulness (25%)** | One narrow job done well: keep a researcher's reading current and their citations safe. Catches a real retraction that Zotero misses | `citewarden seed && citewarden run --mock`, then open the brief |
| **Reliability (20%)** | Hostile input quarantined; broken data reported record by record; retries, circuit breaker, model fallback chain; a failing stage degrades the run instead of crashing it | [`tests/trap_pack/RESULTS.md`](tests/trap_pack/RESULTS.md) (20 files), `pytest -q`, `fallback`/`retry` events in traces |
| **Engineering (15%)** | "The model proposes, code decides": the model returns JSON proposals; every tool call passes a policy engine; tools carry risk levels; small modules; no build step | [`AGENT.md`](AGENT.md), [`src/citewarden/policy.py`](src/citewarden/policy.py), [`src/citewarden/agent.py`](src/citewarden/agent.py) |
| **Demo (10%)** | One real unattended run from trigger to result, plus the kill switch | Video link at the top of the submission |
| **Safety bonus** | ✅ Guardrails in code (R0–R8) · ✅ Live monitoring dashboard · ✅ Kill switch that cancels pending calls · ✅ Audit trail with replay | [`SAFETY.md`](SAFETY.md): rule → file → test |

---

## How it works

```
 triggers: daily schedule · new file in inbox/ · Run now · CLI
        │
        ▼
 ┌─ 1 INTAKE ─┐  read file → split visible / hidden text → 13 injection rules (+ model review)
 │            │  → quarantine & cut flagged sentences → taint lock if needed → act by file type:
 │            │    alert email → papers · preprint page → paper · reading list → import + flag bad
 │            │    records · notes/transcript → deadlines (conflicts flagged) · requests → never executed
 ├─ 2 DISCOVER┤  model plans queries → arXiv (1 req / 3 s) + Keenable → too few? re-plan once
 ├─ 3 TRIAGE ─┤  model scores 0–10 with reasons → CODE applies the threshold, dedupes, caps
 ├─ 4 NOTES ──┤  model writes claims + quotes → CODE keeps only quotes found in the abstract,
 │            │  strips unsupported hype → markdown note
 ├─ 5 INTEGRITY  every library DOI → Crossref (publisher + Retraction Watch); every arXiv id → newer version?
 ├─ 6 BRIEF ──┤  alerts · ranked papers · deadlines · needs-review · what it refused
 └─ 7 DELIVER ┘  email.send → policy: irreversible → APPROVAL QUEUE (to the owner only)

 every action:  model proposal → PolicyEngine.check() → KillSwitch.guard() → tool → trace event
```

The dashboard (`citewarden serve`) streams every trace event live: the step timeline, each tool call with
its policy verdict (🟢 allow · 🟡 needs approval · 🔴 deny), cost and budget meters, the approval queue,
quarantine, deadlines, library integrity badges, briefs, and a replay of any past run.

---

## Configuration

- `citewarden.toml`: your topics, triage threshold, schedule, budgets.
- `.env`: keys and modes, all optional. See [`.env.example`](.env.example) for every key and its tier.
- `OWNER_EMAIL`: the only address the agent may ever email. Without SMTP settings, emails are written to `data/outbox/` (labelled SIMULATED in the dashboard).

## What is real and what is simulated

| Part | Status |
|---|---|
| arXiv, Crossref, Keenable, Gemini, Groq | **Real** services (recorded copies are used only with `--offline`) |
| Retraction / correction / new-version detection | **Real** Crossref and arXiv records |
| Email | **Simulated** (written to `data/outbox/`) unless you configure SMTP |
| Mock model (`--mock`) | Deterministic stand-in, clearly labelled MOCK in traces and the dashboard |
| Trap Pack inputs | Hackathon-provided hostile files (CC BY 4.0, credited) |

## Known limits and failure modes we didn't fix

- Injection detection is code rules plus an optional model check. A new phrasing that matches no rule can
  reach the model. It still can't act on it: no tool emails anyone but the owner, deletes without approval,
  or writes a planted code (policy R4/R6/R8).
- The taint lock is strict. A false-positive flag locks email for that run; the brief is still saved locally.
- Free tiers rate-limit. Gemini calls are paced (about 14/min); on a 429 or 503 the run falls back to the next model,
  then the mock, and says so in the trace. Brief quality drops in that case.
- Integrity checks need a DOI or arXiv id. Papers with neither aren't checked.
- Notes are written from abstracts, not full PDFs.

## Credits

Built for Agentware 2026 by Pawan Bhandari, with AI coding assistance. Trap Pack inputs:
"Agentware 2026 Trap Pack, Hackathon Raptors" (CC BY 4.0). Retraction data: Crossref and Retraction Watch.
