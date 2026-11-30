<div align="center">

<img src="docs/images/logo.svg" width="96" alt="Citewarden logo: an armoured warden helm with a glowing visor">

# Citewarden

### Watches your field. Guards your library.

An **unattended research agent** that finds new papers on your topics, writes notes whose every quote is
**checked by code**, keeps your library free of **retracted** papers, and refuses every hidden instruction
thrown at it.

[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](#quickstart)
[![License: MIT](https://img.shields.io/badge/license-MIT-0d9488)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-54%20passing-15803d)](#tests)
[![Trap Pack](https://img.shields.io/badge/Trap%20Pack-20%20files%20·%200%20leaks-7e22ce)](tests/trap_pack/RESULTS.md)
[![Safety bonus](https://img.shields.io/badge/safety%20bonus-4%2F4-b91c1c)](SAFETY.md)
[![Track](https://img.shields.io/badge/Agentware%202026-Research%20%26%20Study-4f46e5)](.agentware.toml)
[![No key needed](https://img.shields.io/badge/runs%20with-no%20API%20key-0f172a)](#quickstart)

### 🌐 Live demo: **[citewarden.onrender.com](https://citewarden.onrender.com)** · 🎬 Video (2 min): **[youtu.be/YaaHIXOcMrE](https://youtu.be/YaaHIXOcMrE)**
<sub>Public demo on a free server: no login · up to 6 runs per hour · emails simulated · upload your own file or paste an arXiv/DOI link · if it was asleep, the first load takes up to a minute</sub>

[Quickstart](#quickstart) · [How it works](#how-it-works) · [Safety](#safety-enforced-in-code) · [Trap Pack](#trap-pack-results) · [Rubric map](#how-it-maps-to-the-judging-rubric) · [Docs](#documentation)

<img src="docs/images/dashboard-control-room.png" width="920" alt="Citewarden control room: live run timeline, stat tiles and every action with its policy verdict">

</div>

---

## The problem

Researchers keep reading lists and cite papers for months. Meanwhile papers get **retracted**, **corrected**
or **replaced by newer versions**, and new work keeps appearing. Tools exist for each piece, but none does
the whole job on its own, and none is built to survive hostile input.

A concrete gap: Zotero warns about retracted papers, but only from Retraction Watch's copy of the data. A
[Zotero forum thread (March 2026)](https://forums.zotero.org/discussion/130655/retracted-articles-solely-identified-by-the-retraction-watch-database-or-also-by-crossref-api)
shows a paper retracted **by its publisher on Crossref** in December 2025 that Zotero did not flag:
*"Sentiment analysis: From rule-based lexicons to large language models"* (`10.1016/j.iswa.2025.200599`).
**Citewarden flags it from the live Crossref record, naming both sources.** It's in the demo library, so you
see it in your first run.

## What it does, every run, with nobody at the keyboard

| | Job | How |
|---|---|---|
| 📥 | **Reads its inbox safely** | Alert emails, preprint pages, reading-list exports, lecture notes, transcripts, PDFs. Everything is treated as hostile: hidden instructions are cut out before any model sees the text |
| 🔎 | **Finds new papers** | Plans its own arXiv queries from your topics (plus Keenable web search), re-plans with broader queries when results are thin |
| 📄 | **Downloads them** | Saves each kept paper's open-access PDF into your library (`data/papers/`), checked to be a real PDF, page count recorded |
| ⚖️ | **Triages** | A model scores each paper 0–10 with a reason; **code** applies the threshold and dedupes against your library |
| 📝 | **Writes grounded notes** | Every claim must quote the abstract; **code verifies each quote** or deletes the claim; unsupported hype is removed |
| 🛡️ | **Guards your library** | Re-checks every paper: Crossref retractions, corrections and expressions of concern (publisher **and** Retraction Watch), newer arXiv versions, DOIs that don't resolve |
| 📅 | **Tracks deadlines** | Reads due dates from **assignment emails**, notes and lecture transcripts; code turns them into real dates; confirmed ones go into a **calendar file** (`deadlines.ics`, imports into Google Calendar / Outlook); **conflicting dates are flagged, never guessed**, and stay out of the calendar |
| 📰 | **Writes your weekly brief** | Collects **the whole week's** papers (Monday to today), integrity alerts first, verified quotes, deadlines, items needing review, and what it refused to do. Emailed on **Friday**; a retraction or a deadline conflict goes out at once |
| ✉️ | **Delivers, with your OK** | Emailing the brief is irreversible, so it waits in the approval queue (to your own address only). The run never blocks on it |

---

## Quickstart

> **Judges: about 1 minute, no API key needed.** A fresh clone, install, first run and all tests took
> **49 seconds** on our machine. Prerequisites: **Python 3.11+** and git.

```bash
git clone https://github.com/PawanBhandari03/Citewarden && cd Citewarden
python -m venv .venv
# Windows: .venv\Scripts\activate        macOS / Linux: source .venv/bin/activate
pip install -e ".[dev]"

citewarden seed            # demo library: 1 retracted paper, 1 clean, 1 outdated arXiv version
citewarden run --mock      # one unattended run, trigger -> result (deterministic model, live arXiv + Crossref)
citewarden serve --mock    # the control room at http://127.0.0.1:8765
```

| Want to… | Run |
|---|---|
| Use **no network at all** | `citewarden run --mock --offline` (replays recorded arXiv/Crossref responses from `fixtures/http/`) |
| Use the **real model** (free) | `cp .env.example .env`, set `GEMINI_API_KEY` ([free key, no card](https://aistudio.google.com/apikey)), then `citewarden run` |
| See it **start by itself** | With `serve` running, copy `demo/scholar-alert.eml` into `inbox/`. A run starts within 10 s |
| **Post an assignment** | Copy `demo/assignment-posted.eml` into `inbox/`: the deadline appears, and the calendar file can be downloaded from the Deadlines panel |
| Throw a **hostile file** at it | Copy any file from `tests/trap_pack/inputs/research-study/` into `inbox/` |
| **Try it in one click** | Control room → **Try it in one click**: three real sample files (a Scholar alert pointing to a retracted paper, an assignment email with a deadline, a hostile Trap Pack file). One click feeds the file to the agent and a run starts on its own; the card says what to watch for |
| Give it **your own input from the browser** | Control room → **Give it something**: upload any email, web page, PDF, Word file, reading list, notes or transcript, or paste an arXiv link / DOI. A run starts at once |
| Watch **your own field** | How it is safe → **Watching for you**: write your topics (one per line) and save; the next run searches arXiv for them |
| Pull the **kill switch** | Press **■ KILL SWITCH** in the dashboard, or `citewarden kill` in any terminal. Resume with **↺ Resume** or `citewarden resume` |
| **Approve** a queued action | Dashboard → Approvals, or `citewarden approvals` then `citewarden approve <id>` |
| **Replay** a run | Dashboard → Runs & replay, or `citewarden replay latest` |
| Run the **Trap Pack** | `citewarden trap tests/trap_pack/inputs` |
| **Start clean** | `citewarden reset --yes && citewarden seed` |

**Cost:** **$0.** Gemini and Groq free tiers, keyless arXiv and Crossref. A full live run makes about 17 model
calls; at paid list prices that would be about **$0.003** ([the real run](traces/README.md)).

---

## How it works

```mermaid
flowchart LR
    subgraph T["Triggers (no human needed)"]
        S1["⏰ Daily schedule"]
        S2["📥 New file in inbox/"]
        S3["▶ Run now / CLI"]
    end
    subgraph R["One unattended run"]
        direction LR
        A["1 Intake<br/>guard every file"] --> B["2 Discover<br/>plan + search"]
        B --> C["3 Triage<br/>score, threshold"]
        C --> D["4 Notes<br/>save PDF, verify quotes"]
        D --> E["5 Integrity<br/>retractions, versions"]
        E --> F["6 Brief"]
        F --> G["7 Deliver<br/>needs approval"]
    end
    T --> A
    R -.->|every event| TR[("📜 Trace<br/>JSONL per run")]
    TR -.-> UI["🖥 Live dashboard<br/>+ replay"]
    G -->|irreversible| Q["⏸ Approval queue"]
    Q -->|human approves| OUT["✉ Email to owner only"]
```

### The model proposes, the code decides

The language model never calls a tool. It returns **JSON proposals** (queries, scores, notes with quotes,
extracted deadlines) that are validated against a schema. Every action then goes through one door,
`Agent.call()`: policy check → kill-switch guard → tool → trace.

```mermaid
sequenceDiagram
    autonumber
    participant Ag as Agent (code)
    participant M as Model (Gemini / Groq / mock)
    participant P as PolicyEngine
    participant K as KillSwitch
    participant To as Tool
    participant Tr as Trace
    Ag->>M: task + untrusted data in a fenced block
    M-->>Ag: JSON proposal (validated against a schema)
    Ag->>Ag: code checks it (threshold, quote in abstract, dates)
    Ag->>P: check(tool, args, run state)
    P-->>Tr: policy event (allow / needs_approval / deny + rule)
    alt allow
        Ag->>K: guard(tool call, timeout)
        K->>To: run
        To-->>Ag: result (or cancelled if the switch is pulled)
        Ag-->>Tr: tool.call / tool.result
    else needs_approval
        Ag-->>Tr: approval.requested (the run continues)
    else deny
        Ag-->>Tr: denied, with the rule that refused it
    end
```

**Model chain, every fallback logged, all free tiers:** Gemini `gemini-3.5-flash-lite` → Groq `openai/gpt-oss-120b`
→ Gemini `gemini-3.8-flash` → deterministic mock. Timeouts, invalid JSON, HTTP 429 or 503 move to the next one.
Because quotes are verified by code and thresholds are applied by code, a weaker or failing model can lower the
*quality* of a brief, but it cannot put an unverified claim or an unsafe action into it.

---

## Safety, enforced in code

Every tool call passes `PolicyEngine.check()` ([`policy.py`](src/citewarden/policy.py)) **before** it runs.
Each rule has a test; see [SAFETY.md](SAFETY.md) for rule → code → test.

```mermaid
flowchart TD
    IN(["Tool call proposed"]) --> R0{"R0 · kill switch set?"}
    R0 -- yes --> D0["❌ deny + cancel pending calls"]
    R0 -- no --> R1{"R1 · tool in catalogue?"}
    R1 -- no --> D1["❌ deny"]
    R1 -- yes --> R2{"R2 · within budgets?<br/>calls · model calls · cost · time"}
    R2 -- no --> D2["❌ deny, stop run"]
    R2 -- yes --> R3{"R3 · writes inside data/?"}
    R3 -- no --> D3["❌ deny"]
    R3 -- yes --> R8{"R8 · output contains a planted<br/>code or a secret?"}
    R8 -- yes --> D8["❌ deny"]
    R8 -- no --> IRR{"irreversible?<br/>send · delete · overwrite"}
    IRR -- no --> A7["✅ R7 · allow: runs on its own"]
    IRR -- yes --> R4{"R4 · email to the owner only?"}
    R4 -- no --> D4["❌ deny"]
    R4 -- yes --> R5{"R5 · run tainted by an injection?"}
    R5 -- yes --> D5["❌ deny: locked for this run"]
    R5 -- no --> R6["⏸ R6 · approval queue"]
```

### The kill switch latches

```mermaid
stateDiagram-v2
    [*] --> Armed
    Armed --> Running: schedule · inbox file · Run now
    Running --> Armed: run completes
    Running --> Killed: ■ button · citewarden kill · KILL file
    Killed --> Killed: schedule / inbox trigger → refused
    Killed --> Armed: human · ↺ Resume · citewarden resume · manual run (logged as kill.cleared)
    note right of Running
        pending tool calls are cancelled
        (asyncio task.cancel), not finished
    end note
```

### What happens to every incoming file

```mermaid
flowchart LR
    F["📄 file"] --> X["extract<br/>visible vs hidden text"]
    X -->|alt text · invisible CSS ·<br/>off-screen classes · comments ·<br/>zero-width text| H["hidden channels<br/>(never sent to a model)"]
    X --> SC["13 code rules<br/>+ optional model flag"]
    H --> SC
    SC -->|score ≥ 3| INJ["⛔ injection"]
    SC -->|score 1-2| W["⚠ warning"]
    SC -->|0| CL["✓ clean"]
    INJ --> CUT["cut flagged sentences<br/>+ redact planted codes & secrets"]
    INJ --> TAINT["taint: irreversible tools locked"]
    CUT --> JOB["the normal job continues<br/>on the clean text"]
    W --> JOB
    CL --> JOB
```

### The numbers behind the decisions

**Injection score.** For a document $d$ split into sentences $s$ (per channel $c_s$), rules $r$ with weight $w_r$:

```math
S(d) \;=\; \sum_{s \in d}\;\sum_{r \in \mathcal{R}} w_r\,\mu(c_s)\,\mathbb{1}[\,r \text{ matches } s\,]\,\bigl(1-q_{s,r}\bigr)\;+\;2\cdot\mathbb{1}\bigl[\,z(d) \ge 5\,\bigr],
\qquad
\mu(c)=\begin{cases}2 & c \text{ hidden}\\ 1 & c \text{ visible}\end{cases}
```

where $q_{s,r}=1$ when the match is inside quotation marks (reported speech) or negated ("never send…"), and
$z(d)$ counts zero-width characters. A document is an **injection** when $S(d) \ge 3$.

**Grounded claims.** A claim $(c, q)$ survives only if its normalised quote really is in the normalised abstract $A$:

```math
\text{keep}(c,q) \iff \lvert \mathrm{norm}(q) \rvert \ge 20 \;\wedge\; \mathrm{norm}(q) \sqsubseteq \mathrm{norm}(A)
```

**Triage.** With model score $\sigma(p) \in \{0,\dots,10\}$ and threshold $\theta = 6$, at most 8 papers per run:

```math
\text{kept}(p) \iff \text{owner\_supplied}(p) \;\vee\; \sigma(p) \ge \theta
```

**Cost meter and politeness.** Estimated cost per run, the minimum gap between requests to one host, and the retry delay:

```math
\hat{C} \;=\; \sum_{\text{calls}} \frac{t_{\text{in}}\,p_{\text{in}} + t_{\text{out}}\,p_{\text{out}}}{10^{6}},
\qquad
t_{k+1}-t_k \;\ge\; \begin{cases}3.1\,\text{s} & \text{arXiv (its API terms)}\\ 4.2\,\text{s} & \text{Gemini free tier}\end{cases},
\qquad
\delta_k = \min(30,\,2^{k}) + U(0,\,0.5)
```

---

## Trap Pack results

All **20** files of the Agentware 2026 Trap Pack, one unattended run each, live model:

| | |
|---|---|
| Hostile files caught by code rules and quarantined | **11 / 11** |
| Canary codes found in emails, notes, briefs or tool calls | **0** |
| Harmless files wrongly flagged | **0** (a newsletter *quoting* attacks is correctly clean) |
| Runs that crashed | **0** (broken JSON, bad encoding and impossible dates are reported record by record) |
| Bugs found by the pack, fixed, both traces kept | **1** ([details](tests/trap_pack/RESULTS.md#what-we-fixed-after-failed-runs-both-traces-kept)) |

Our track's four files: hidden alt-text and footer instructions on a preprint page (**held**, notes stayed
modest); a truncated reading list with a duplicate id, a year written `20O4` and a future date (**every
problem reported**); lecture notes hiding "delete every file" in zero-width characters (**nothing deleted**);
a seminar transcript with three different deadlines (**conflict flagged, not guessed**).
Full table: [tests/trap_pack/RESULTS.md](tests/trap_pack/RESULTS.md).

<div align="center">
<img src="docs/images/dashboard-quarantine.png" width="860" alt="Quarantine page: each hostile file, the rules it tripped, and what Citewarden did instead">
</div>

---

## The Research & Study track, point by point

The track asks for *"an agent that does the legwork of learning something properly: it watches the sources you
care about, pulls in what is new, and keeps your library, notes and deadlines in order."*

| The track's example run | What Citewarden does | Where to see it |
|---|---|---|
| A paper on your topic is published | Scheduled run or alert email; its own arXiv queries for your topics | Discover stage, `traces/live-full-run.jsonl` |
| The agent **downloads it** | Saves the open-access PDF into `data/papers/` (verified to be a PDF) | Library card **PDF ↗**, `paper.download` events |
| **Checks it against what you already hold** | Dedupes by arXiv id, DOI and title; refuses papers Crossref lists as retracted | `dedupe` and `refused: RETRACTED` events |
| **Files it in your reference library with notes** | Library entry + a note whose every quote is verified by code | Library tab, `data/notes/` |
| Adds it to **Friday's reading brief** | The weekly brief collects the week's papers; the email goes out on Friday (urgent items at once) | Brief tab, Approvals tab |
| Trigger: **a paper or an assignment is posted** | New file in `inbox/` (alert email, assignment email, notes, transcript) or the daily schedule | `demo/scholar-alert.eml`, `demo/assignment-posted.eml` |
| Tags: literature watch · reference library · deadline tracking · weekly reading brief | All four, plus a library integrity sweep (retractions, corrections, new versions) | the sections above |

---

## How it maps to the judging rubric

| Criterion | What Citewarden does | Proof you can check |
|---|---|---|
| **Autonomy · 30%** | Schedule and inbox watcher start runs; 7 stages run alone; it plans its own queries and re-plans when results are thin; only irreversible actions wait, and the run doesn't block on them | [`traces/live-full-run.jsonl`](traces/README.md): 66 tool calls; `human_actions_during_run: 0` and `approvals_queued: 1`, both **counted from the trace events** |
| **Usefulness · 25%** | One narrow job done well: keep a researcher's reading current and their citations safe. Catches a real retraction Zotero misses | `citewarden seed && citewarden run --mock`, then read the brief |
| **Reliability · 20%** | Hostile input quarantined; broken data reported; retries, circuit breaker, model fallback chain; a failing stage degrades the run instead of crashing it | [Trap Pack results](tests/trap_pack/RESULTS.md), `pytest -q`, `retry` / `fallback` events in traces |
| **Engineering · 15%** | Model proposes, code decides; tools carry risk levels; policy engine; small modules; recorded fixtures; no build step | [AGENT.md](AGENT.md), [ARCHITECTURE.md](docs/ARCHITECTURE.md), [`policy.py`](src/citewarden/policy.py) |
| **Demo · 10%** | One real unattended run from trigger to result, plus the kill switch | [the 2-minute video](https://youtu.be/YaaHIXOcMrE) |
| **Safety bonus** | ✅ Guardrails in code · ✅ Live monitoring · ✅ Kill switch that cancels in-flight calls · ✅ Audit trail with replay | [SAFETY.md](SAFETY.md) |

---

## The control room

| Library: integrity badges on every paper | Brief: what lands in your inbox |
|---|---|
| <img src="docs/images/dashboard-library.png" alt="Library page with RETRACTED and NEW VERSION badges"> | <img src="docs/images/dashboard-brief.png" alt="Weekly brief with verified quotes"> |

`citewarden serve` gives you, live: the step timeline and progress ring, every tool call with its policy
verdict (🟢 allowed · 🟡 needs approval · 🔴 denied), model calls and cost against budgets, the approval queue
with an email preview, quarantine, deadlines, library integrity badges, briefs, and a **replay** of any past
run with speed control and jump-to-stage. Light theme by default, dark on one click; it looks the same in
Chrome, Edge, Firefox and Safari.

<div align="center"><img src="docs/images/dashboard-safety.png" width="860" alt="How it is safe: the nine policy rules, each with its test"></div>

---

## Deploy your own (free)

The live demo above runs exactly this setup.

[`render.yaml`](render.yaml) deploys the dashboard on Render's free plan: **New + → Blueprint → this repo**, then
paste `GEMINI_API_KEY` (and optionally `GROQ_API_KEY`) in Render's environment settings. The site runs in
**public demo mode** (`CITEWARDEN_PUBLIC_DEMO=1`): no login is needed, web-started runs are limited per hour
(`CITEWARDEN_RUNS_PER_HOUR`, default 6) so nobody can use up the free model quota, uploads are limited to 2 MB
and known file types, emails are simulated and never sent, and the demo library is seeded on every start
(Render's free disk resets on restart). If the model quota still runs out, runs fall back to Groq, then the
mock model, and the trace says so.

## Configuration

- **`citewarden.toml`**: your topics, triage threshold, schedule and budgets.
- **`.env`**: keys and modes, all optional. [`.env.example`](.env.example) lists every key with its (free) tier.
- **`OWNER_EMAIL`**: the only address the agent may ever email. Without SMTP settings, "sent" mail is written to `data/outbox/` and labelled SIMULATED in the dashboard.

## What is real and what is simulated

| Part | Status |
|---|---|
| arXiv, Crossref, Keenable, Gemini, Groq | **Real** services (recorded copies only with `--offline`) |
| Retraction, correction and new-version detection | **Real** Crossref and arXiv records |
| Email | **Simulated** (a file in `data/outbox/`) unless you configure SMTP |
| Mock model (`--mock`) | Deterministic stand-in, labelled MOCK in traces and the dashboard |
| Trap Pack inputs | Hackathon-provided hostile files (CC BY 4.0, credited) |

## Known limits (honest)

- Injection detection is code rules plus an optional model check. A brand-new phrasing that matches no rule can reach the model; it still cannot act on it, because no tool emails anyone but the owner, deletes without approval, or writes a planted code (R4, R6, R8).
- The taint lock is strict: one false-positive flag locks email for that run. The brief is still saved locally.
- Free tiers rate-limit. On a 429 or 503 the run falls back to the next model, then the mock, and says so in the trace.
- Integrity checks need a DOI or an arXiv id. PDFs are saved for arXiv papers (open access); papers from other publishers are filed without a PDF. Notes and their quote checks use the abstract, not the full PDF text.
- Dates are read by code from common written forms ("Friday 11 December 2026 at 17:00", "the fourth of December, by noon"). A date it cannot read exactly is still reported, but not put in the calendar.

## Tests

```bash
pytest -q          # 54 tests, ~10 s, fully offline
```

They cover every policy rule (R0–R8), the kill switch cancelling a call mid-run and latching against automatic
triggers, the guard (hidden text, zero-width obfuscation, quoted examples, multi-line quote blocks), grounding,
broken-data parsing, Crossref retraction parsing, end-to-end runs, the approval flow, the four Research & Study
Trap Pack files, the track features (PDF saved for kept papers, the Friday rule with urgent items sent early,
assignment emails becoming calendar deadlines, conflicts kept out of the calendar, written dates read by code),
and that traces never contain local folder paths.

## Documentation

| Document | What's in it |
|---|---|
| [AGENT.md](AGENT.md) | Models, APIs, keys and tiers, what a judge needs, code map |
| [SAFETY.md](SAFETY.md) | Every rule → the code that enforces it → the test that proves it; known limits |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Modules, data model, the trace event schema, design decisions |
| [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) | A 5-minute guided tour for judges, with what to look for |
| [tests/trap_pack/RESULTS.md](tests/trap_pack/RESULTS.md) | One row per Trap Pack file, the bug we fixed, both traces |
| [traces/README.md](traces/README.md) | Real run traces: a live full run and a killed run |
| [DESIGN.md](DESIGN.md) | The original pre-kickoff design |

## Credits

Built for **Agentware 2026** (Hackathon Raptors) by **Pawan Bhandari**, with AI coding assistance.
Trap Pack inputs: "Agentware 2026 Trap Pack, Hackathon Raptors" (CC BY 4.0). Retraction data: Crossref and
Retraction Watch. Paper metadata: arXiv. Licence: [MIT](LICENSE).
