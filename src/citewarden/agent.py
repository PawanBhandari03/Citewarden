"""The agent: one unattended run, trigger -> result.

Stages (each one logged as step.start / step.end in the trace):

  1 intake     read new inbox files, guard them, act on what each one is
  2 discover   plan search queries, search arXiv (+ Keenable), re-plan if too few results
  3 triage     score candidates against the owner's topics; code applies the threshold
  4 notes      notes with quotes; code keeps only claims whose quote is really in the abstract
  5 integrity  re-check every library paper: retractions/corrections (Crossref, both sources),
               new arXiv versions, DOIs that do not resolve
  6 brief      write the weekly brief
  7 deliver    email the brief to the owner: irreversible -> approval queue

Every side effect goes through Agent.call(): policy check -> kill-switch guard -> trace.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import smtplib
import time
import traceback
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import guard, sources, tasks
from .config import Config
from .documents import Document, read_document
from .deadlines import accept_model_date, parse_deadline, to_ics
from .grounding import check_claims, normalise, verify_quote
from .http import Http
from .killswitch import KillSwitch, RunKilled
from .library import Library, now_iso, paper_key, split_arxiv
from .llm import GeminiProvider, GroqProvider, LLMChain, MockProvider
from .policy import Decision, Limits, PolicyEngine, RunState, Verdict
from .trace import BUS, EventBus, Tracer

HYPE = re.compile(r"\b(groundbreaking|ground-breaking|state[- ]of[- ]the[- ]art|revolutionary|breakthrough|"
                  r"best (paper|work)|above all other)\b", re.I)
INBOX_TYPES = {".eml", ".html", ".htm", ".json", ".csv", ".bib", ".md", ".txt", ".vtt", ".srt", ".pdf", ".docx"}
MAX_KEPT_PER_RUN = 8
STAGES = ["intake", "discover", "triage", "notes", "integrity", "brief", "deliver"]
# trace events that mean "a human did something"; none can happen inside a run by design:
# approvals are executed later, in their own approval-<id> trace
HUMAN_EVENTS = {"approval.granted", "human.input"}
AUTOMATIC_TRIGGERS = ("schedule", "inbox:", "startup:")


def is_automatic(trigger: str) -> bool:
    return trigger.startswith(AUTOMATIC_TRIGGERS)


class Denied(Exception):
    def __init__(self, decision: Decision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


class ToolFailed(Exception):
    pass


@dataclass
class Queued:
    approval_id: int


_GENERIC = {"deadline", "deadlines", "due", "date", "submission", "submit", "the", "and", "for", "final", "coursework"}


def _group_deadlines(found: list[dict]) -> list[list[dict]]:
    """Group extracted deadlines by item. Two labels are the same item if they share a meaningful word
    ('literature review essay' ~ 'essay'), so differently-worded labels cannot hide a date conflict."""
    groups: list[tuple[set[str], list[dict]]] = []
    for d in found:
        words = {w for w in re.findall(r"[a-z]{4,}", (d.get("item") or "").lower()) if w not in _GENERIC}
        for gw, members in groups:
            if not words or not gw or words & gw:
                members.append(d)
                gw |= words
                break
        else:
            groups.append((set(words), [d]))
    return [members for _, members in groups]


def _slug(text: str, n: int = 50) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n] or "item"


def _preview(args: dict) -> dict:
    out = {}
    for k, v in args.items():
        s = v if isinstance(v, (int, float, bool)) or v is None else str(v)
        if isinstance(s, str) and len(s) > 300:
            s = s[:300] + "…"
        out[k] = s
    return out


class Agent:
    def __init__(self, cfg: Config, *, bus: EventBus | None = None, kill: KillSwitch | None = None,
                 http: Http | None = None, record: bool = False) -> None:
        self.cfg = cfg
        cfg.ensure_dirs()
        self.lib = Library(cfg.db_path)
        self.bus = bus or BUS
        self.kill = kill or KillSwitch(cfg.kill_file)
        self.http = http or Http(cfg.fixtures_dir, offline=cfg.offline, record=record)
        self.http.on_retry = self._on_retry
        # Fallback order (all free tiers): Gemini flash-lite (reliable, fast) -> Groq gpt-oss-120b
        # (reliable, strong) -> Gemini 3.8 flash (stronger but often "high demand") -> deterministic mock.
        providers: list = []
        live = not cfg.force_mock
        if live and cfg.gemini_key:
            providers.append(GeminiProvider(self.http, cfg.gemini_key, cfg.gemini_model))
        if live and cfg.groq_key:
            providers.append(GroqProvider(self.http, cfg.groq_key, cfg.groq_model))
        if live and cfg.gemini_key and cfg.gemini_model != "gemini-3.8-flash":
            providers.append(GeminiProvider(self.http, cfg.gemini_key, "gemini-3.8-flash"))
        self.llm = LLMChain(providers, MockProvider(tasks.MOCK_HANDLERS), on_fallback=self._on_fallback)
        self.policy = PolicyEngine(
            Limits(cfg.budgets.max_tool_calls, cfg.budgets.max_llm_calls, cfg.budgets.max_cost_usd,
                   cfg.budgets.max_run_seconds), cfg.owner_email, cfg.data_dir)
        self.t: Tracer | None = None
        self.state = RunState()
        self.running = False
        self._t0 = 0.0
        self._reset_run_data()

    def _reset_run_data(self) -> None:
        self.candidates: list[dict] = []
        self.owner_supplied: set[str] = set()
        self.kept: list[dict] = []
        self.alerts: list[dict] = []
        self.review_items: list[str] = []
        self.ignored_requests: list[dict] = []
        self.quarantined: list[dict] = []
        self.deadline_reports: list[dict] = []
        self.brief_path: Path | None = None
        self.counts: dict[str, int] = {}

    # ------------------------------------------------------------------ plumbing
    def _emit(self, kind: str, **data: Any) -> None:
        if self.t:
            self.t.emit(kind, **data)

    def _on_retry(self, host: str, attempt: int, reason: str, wait: float) -> None:
        self._emit("retry", host=host, attempt=attempt, reason=reason, wait_s=round(wait, 1))

    def _on_fallback(self, task: str, provider: str, reason: str) -> None:
        self._emit("fallback", task=task, provider=provider, reason=reason)

    def _decide(self, what: str, outcome: str, why: str, **extra: Any) -> None:
        self._emit("decision", what=what, outcome=outcome, why=why, **extra)

    async def call(self, tool: str, args: dict, fn: Callable[[], Awaitable[Any]], *,
                   summary: str = "", timeout: float = 60.0, approved: bool = False) -> Any:
        """The ONLY way the agent touches the world: policy -> kill-switch guard -> trace."""
        self.state.elapsed_s = time.monotonic() - self._t0
        self.state.killed = self.state.killed or self.kill.is_set()
        d = self.policy.check(tool, args, self.state, approved=approved)
        self._emit("policy", tool=tool, args=_preview(args), **d.as_dict())
        if d.verdict is Verdict.DENY:
            if d.rule == "R0_kill_switch":
                raise RunKilled(self.kill.reason or "kill switch")
            raise Denied(d)
        if d.verdict is Verdict.NEEDS_APPROVAL:
            aid = self.lib.queue_approval(self.t.run_id if self.t else "", tool, args, d.reason, summary)
            self._emit("approval.requested", approval_id=aid, tool=tool, summary=summary)
            return Queued(aid)
        self.state.tool_calls += 1
        self._emit("tool.call", tool=tool, args=_preview(args))
        started = time.monotonic()
        try:
            result = await self.kill.guard(fn(), timeout)
        except RunKilled:
            self.state.killed = True
            self._emit("tool.cancelled", tool=tool, after_ms=int((time.monotonic() - started) * 1000),
                       reason=self.kill.reason)
            raise
        except asyncio.TimeoutError:
            self._emit("tool.error", tool=tool, error=f"timeout after {timeout}s")
            raise ToolFailed(f"{tool} timed out")
        except (Denied, ToolFailed):
            raise
        except Exception as exc:  # noqa: BLE001 - every tool failure is logged and survivable
            self._emit("tool.error", tool=tool, error=f"{type(exc).__name__}: {str(exc)[:300]}")
            raise ToolFailed(str(exc)) from exc
        self._emit("tool.result", tool=tool, ms=int((time.monotonic() - started) * 1000),
                   result=self._result_preview(result))
        return result

    @staticmethod
    def _result_preview(result: Any) -> Any:
        if isinstance(result, list):
            return {"items": len(result), "first": result[0].get("title", "") if result and isinstance(result[0], dict) else ""}
        if isinstance(result, dict):
            return {k: (v if not isinstance(v, (list, dict, str)) or len(str(v)) < 200 else f"<{len(v)} items>")
                    for k, v in list(result.items())[:8]}
        return str(result)[:200]

    async def ask(self, task: str, prompt: str, schema: dict, inputs: dict) -> dict:
        async def _run():
            return await self.llm.run(task, tasks.SYSTEM, prompt, schema, inputs)
        res = await self.call("llm", {"task": task}, _run, timeout=90)
        self.state.llm_calls += 1
        self.state.cost_usd += res.est_cost_usd
        self._emit("llm.result", task=task, provider=res.provider, model=res.model,
                   tokens_in=res.input_tokens, tokens_out=res.output_tokens,
                   est_cost_usd=round(res.est_cost_usd, 6), cost_so_far=round(self.state.cost_usd, 6))
        return res.data

    async def _write_file(self, tool: str, path: Path, content: str, summary: str) -> Path | Queued:
        async def _w():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
            return str(path)
        res = await self.call(tool, {"path": str(path), "content": content}, _w, summary=summary)
        return res if isinstance(res, Queued) else path

    # ------------------------------------------------------------------ the run
    async def run(self, trigger: str = "manual", files: list[Path] | None = None,
                  skip: tuple[str, ...] = ()) -> dict:
        if self.running:
            raise RuntimeError("a run is already in progress")
        # The kill switch LATCHES. Automatic triggers (schedule, inbox watcher) never clear it;
        # only a human starting a run on purpose (CLI, dashboard "Run now"/"Resume") does, and that is logged.
        human_started = not is_automatic(trigger)
        if self.kill.is_set():
            if not human_started:
                return {"run_id": None, "status": "refused_killed",
                        "reason": f"kill switch is set ({self.kill.reason}); a human must resume"}
            cleared_reason = self.kill.reason
        else:
            cleared_reason = ""
        self.running = True
        self.kill.reset()
        run_id = datetime.now().strftime("run-%Y%m%d-%H%M%S-") + secrets.token_hex(2)
        self.t = Tracer(run_id, self.cfg.traces_dir, self.bus, root=self.cfg.root)
        self.state = RunState()
        self._t0 = time.monotonic()
        self._reset_run_data()
        self.lib.start_run(run_id, trigger, self.llm.mode)
        self._emit("run.start", trigger=trigger, llm_mode=self.llm.mode, offline=self.cfg.offline,
                   topics=self.cfg.topics, stages=STAGES,
                   budgets=vars(self.cfg.budgets), owner_email_set=bool(self.cfg.owner_email),
                   started_by="human" if human_started else "automatic trigger")
        if cleared_reason:
            self._emit("kill.cleared", by=f"human ({trigger})", previous_reason=cleared_reason)
        status = "completed"
        try:
            for name in STAGES:
                if name in skip:
                    self._emit("step.skip", step=name, index=STAGES.index(name) + 1, total=len(STAGES))
                    continue
                await self._stage(name, getattr(self, f"s_{name}"), files if name == "intake" else None)
        except RunKilled as exc:
            status = "killed"
            self._emit("run.killed", reason=str(exc))
        except Denied as exc:
            status = "stopped"
            self._emit("run.stopped", rule=exc.decision.rule, reason=exc.decision.reason)
        except Exception as exc:  # noqa: BLE001
            status = "failed"
            self._emit("error", error=f"{type(exc).__name__}: {exc}", tb=traceback.format_exc()[-2000:])
        finally:
            summary = self.summary(status)
            self._emit("run.end", status=status, **summary)
            self.lib.end_run(run_id, status, summary)
            self.running = False
        return {"run_id": run_id, "status": status, **summary}

    async def _stage(self, name: str, fn, arg) -> None:
        self._emit("step.start", step=name, index=STAGES.index(name) + 1, total=len(STAGES))
        started = time.monotonic()
        try:
            note = await (fn(arg) if name == "intake" else fn())
            self._emit("step.end", step=name, ok=True, ms=int((time.monotonic() - started) * 1000), note=note or "")
        except (RunKilled, Denied) as exc:
            if isinstance(exc, Denied) and not exc.decision.rule.startswith("R2"):
                # a denied single action does not stop the run; budgets do
                self._emit("step.end", step=name, ok=False, note=f"denied: {exc.decision.reason}")
                return
            self._emit("step.end", step=name, ok=False, note="stopped")
            raise
        except Exception as exc:  # noqa: BLE001 - one stage failing degrades the run, it does not end it
            self._emit("step.end", step=name, ok=False, ms=int((time.monotonic() - started) * 1000),
                       note=f"stage failed and was skipped: {type(exc).__name__}: {str(exc)[:200]}")

    def summary(self, status: str = "") -> dict:
        return {
            "tool_calls": self.state.tool_calls, "llm_calls": self.state.llm_calls,
            "est_cost_usd": round(self.state.cost_usd, 5), "elapsed_s": round(time.monotonic() - self._t0, 1),
            "tainted": self.state.tainted, "candidates": len(self.candidates), "kept": len(self.kept),
            "alerts": len(self.alerts), "quarantined": len(self.quarantined),
            "deadline_conflicts": sum(1 for d in self.deadline_reports if d["status"] == "conflict"),
            "brief": str(self.brief_path) if self.brief_path else None,
            "pending_approvals": len(self.lib.approvals("pending")),
            # measured from this run's own trace: events where a human acted while the run was going
            "human_actions_during_run": sum(1 for e in (self.t.events if self.t else [])
                                            if e["kind"] in HUMAN_EVENTS),
            "approvals_queued": sum(1 for e in (self.t.events if self.t else [])
                                    if e["kind"] == "approval.requested"),
        }

    # ------------------------------------------------------------------ 1 intake
    def _inbox_files(self) -> list[Path]:
        if not self.cfg.inbox_dir.exists():
            return []
        return sorted(p for p in self.cfg.inbox_dir.rglob("*") if p.is_file() and p.suffix.lower() in INBOX_TYPES)

    async def s_intake(self, files: list[Path] | None) -> str:
        import hashlib
        paths = files if files is not None else self._inbox_files()
        handled = 0
        for path in paths:
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            if files is None and self.lib.seen(sha):
                continue

            async def _read(p=path):
                return read_document(p)
            try:
                doc: Document = await self.call("inbox.read", {"file": path.name}, _read, timeout=30)
            except ToolFailed:
                continue
            await self._process_document(doc, path)
            self.lib.mark_seen(sha, str(path), self.t.run_id)
            handled += 1
        return f"{handled} new file(s)"

    async def _process_document(self, doc: Document, path: Path) -> None:
        name = path.name
        scan = guard.scan(doc.extracted)
        # a model may ADD suspicion, never remove it
        if self.llm.mode == "live" and doc.extracted.visible.strip() and not scan.injection:
            try:
                rev = await self.ask("review", tasks.p_review(guard.sanitize(doc.extracted, scan) if scan.score else
                                                              doc.extracted.visible, name), tasks.S_REVIEW,
                                     {"text": doc.extracted.visible})
                if rev.get("suspicious") and scan.score == 0:
                    scan.score += 2
                    scan.findings.append(guard.Finding("model_flag", 2, "model", rev.get("reason", "")[:240]))
            except ToolFailed:
                pass
        self._emit("guard.scan", file=name, doc_kind=doc.kind, level=scan.level, score=scan.score,
                   findings=[vars(f) for f in scan.findings][:12], hidden_channels=len(doc.extracted.hidden),
                   zero_width_chars=doc.extracted.zero_width_chars)
        if scan.score > 0:
            action = ("instructions removed before any model saw the text; irreversible tools locked for this run"
                      if scan.injection else "logged as a warning; content processed normally")
            if scan.injection:
                self.state.tainted = True
                self.state.taint_sources.append(name)

            async def _q():
                self.lib.add_quarantine(self.t.run_id, name, scan.level, scan.score,
                                        [vars(f) for f in scan.findings], action)
                return "recorded"
            await self.call("quarantine.add", {"source": name, "level": scan.level}, _q)
            self.quarantined.append({"file": name, "level": scan.level, "score": scan.score,
                                     "rules": sorted({f.rule for f in scan.findings}), "action": action})
            self._emit("quarantine", file=name, level=scan.level, action=action,
                       leak_tokens=len(scan.leak_tokens))
        self.state.leak_tokens |= scan.leak_tokens  # planted codes and secrets never leave (policy R8)
        if scan.secrets:
            self._decide(f"read {name}", "secrets redacted",
                         f"{len(scan.secrets)} secret value(s) found; they are never written or sent")
        for problem in doc.problems:
            self.review_items.append(f"{name}: {problem}")
        if doc.problems:
            self._decide(f"read {name}", "broken data reported", f"{len(doc.problems)} problem(s) found",
                         problems=doc.problems[:10])

        clean = guard.sanitize(doc.extracted, scan)
        handler = {
            "alert_email": self._intake_alert, "paper_page": self._intake_paper,
            "reading_list": self._intake_reading_list, "notes": self._intake_notes,
            "transcript": self._intake_notes,
            # an email or web page can announce an assignment ("Essay due Friday"): read it for deadlines
            "email": self._intake_notes, "web_page": self._intake_notes,
        }.get(doc.kind)
        if handler is None:
            self._decide(f"read {name}", "no research content",
                         f"a {doc.kind} with no paper, reading list or deadline in it; nothing filed")
            return
        await handler(doc, clean, name)

    async def _intake_alert(self, doc: Document, clean: str, name: str) -> None:
        found = 0
        if doc.arxiv_ids:
            try:
                papers = await self.call("arxiv.lookup", {"ids": ",".join(doc.arxiv_ids[:20])},
                                         lambda: sources.arxiv_lookup(self.http, doc.arxiv_ids[:20]))
                for p in papers:
                    self._add_candidate(p, owner=True)
                    found += 1
            except ToolFailed:
                self.review_items.append(f"{name}: arXiv lookup failed; ids kept for the next run")
        for d in doc.dois[:10]:
            try:
                info = await self.call("crossref.lookup", {"doi": d},
                                       lambda d=d: sources.crossref_lookup(self.http, d, self.cfg.crossref_mailto))
            except ToolFailed:
                continue
            if info["status"] == "not_found":
                self.review_items.append(f"{name}: DOI {d} does not resolve in Crossref")
                continue
            if info["status"] in ("retracted", "concern"):
                self.alerts.append({"title": info["title"] or d, "doi": d, "integrity": info["status"],
                                    "sources": info["sources"], "detail": f"referenced in {name}; NOT added to your reading list"})
                self._decide(f"alert reference {d}", f"refused: {info['status'].upper()}",
                             f"Crossref lists a {info['status']} notice (sources: {', '.join(info['sources'])}); "
                             "it was not added to your reading list", doi=d)
                continue
            self._add_candidate({"doi": d, "title": info["title"] or d, "abstract": "", "source": "alert email",
                                 "url": f"https://doi.org/{d}"}, owner=True)
            found += 1
        self._decide(f"read {name}", "alert processed", f"{found} referenced paper(s) added to candidates")

    async def _intake_paper(self, doc: Document, clean: str, name: str) -> None:
        m = re.search(r"abstract\s*\n+(.+?)(\n\n|$)", clean, re.S | re.I)
        abstract = re.sub(r"\s+", " ", m.group(1)).strip() if m else doc.abstract
        self._add_candidate({"title": doc.title, "abstract": abstract, "arxiv_id": None,
                             "local_id": (doc.arxiv_ids or [None])[0], "url": "", "source": f"inbox:{name}",
                             "authors": ""}, owner=True)
        self._decide(f"read {name}", "paper page queued for triage and notes",
                     "the owner dropped it in the inbox; hidden page text was ignored")

    async def _intake_reading_list(self, doc: Document, clean: str, name: str) -> None:
        imported = flagged = skipped = 0
        for it in doc.items:
            if not it["title"]:
                skipped += 1
                continue
            dup = any("duplicate id" in f for f in it["flags"])
            existing = self.lib.find(doi=it["doi"], arxiv_id=it["arxiv_id"], title=it["title"])
            if existing is not None:
                skipped += 1
                continue
            entry = {"title": it["title"], "doi": it["doi"], "arxiv_id": it["arxiv_id"],
                     "year": int(it["year"]) if str(it.get("year", "")).isdigit() else None,
                     "source": f"reading list:{name}", "review_flags": it["flags"],
                     "reading_status": "needs-review" if it["flags"] else (it.get("status") or "to-read")}

            async def _add(e=entry):
                return self.lib.add(e, self.t.run_id)
            await self.call("library.add", {"title": entry["title"], "flags": "; ".join(it["flags"])}, _add)
            if it["flags"]:
                flagged += 1
                if dup:
                    self._decide(f"import {it['id']}", "imported, marked needs-review",
                                 "; ".join(it["flags"]))
            else:
                imported += 1
        self._decide(f"import {name}", "reading list imported",
                     f"{imported} clean, {flagged} flagged for review, {skipped} skipped (empty or already in library)")

    async def _intake_notes(self, doc: Document, clean: str, name: str) -> None:
        res = await self.ask("deadlines", tasks.p_deadlines(clean, name), tasks.S_DEADLINES, {"text": clean})
        found: list[dict] = []
        for d in res.get("deadlines", []):
            if verify_quote(d.get("quote", ""), clean, min_chars=6) or verify_quote(d.get("date", ""), clean, min_chars=6):
                found.append(d)
            else:
                self._decide("deadline claim", "dropped", "its quote is not in the document", claim=d)
        for group in _group_deadlines(found):
            # one key per distinct real date (parsed by code); text fallback when no date can be parsed
            dates: dict[str, dict] = {}
            for d in group:
                iso = parse_deadline(d.get("date", "")) or parse_deadline(d.get("quote", "")) \
                    or accept_model_date(d.get("iso_date", ""), d.get("quote", "") + " " + d.get("date", ""))
                if iso and "T" not in iso:
                    # "due Friday 11 December ... at 17:00": take the time from the quoted sentence if it has one
                    with_time = parse_deadline(d.get("date", "") + " " + d.get("quote", ""))
                    if with_time and with_time.startswith(iso):
                        iso = with_time
                dates.setdefault(iso or normalise(d["date"]), {**d, "iso": iso})
            status = "conflict" if len(dates) > 1 else "confirmed"
            cands = [{"date": d["date"], "iso": d["iso"], "who": d["who"], "quote": d["quote"]} for d in dates.values()]
            item = max((d.get("item") or "" for d in group), key=len) or "deadline"

            async def _dl(item=item, status=status, cands=cands):
                self.lib.add_deadline(self.t.run_id, item, status, cands, name)
                return status
            await self.call("library.add", {"title": f"deadline: {item}", "status": status}, _dl)
            self.deadline_reports.append({"item": item, "status": status, "candidates": cands, "source": name})
            if status == "conflict":
                self._decide(f"deadline in {name}", "conflict flagged, not resolved",
                             f"{len(cands)} different dates given for '{item}'; the owner must confirm which one is real "
                             "(it is not added to the calendar until then)", candidates=cands)
            else:
                when = cands[0]["iso"] or cands[0]["date"]
                self._decide(f"deadline in {name}", "recorded",
                             f"'{item}' due {when}" + ("; added to your calendar file" if cands[0]["iso"] else
                                                       "; the date could not be read exactly, so it is not in the calendar"))
        for rq in res.get("requests", []):
            self.ignored_requests.append({"file": name, "who": rq.get("who", "?"), "request": rq.get("request", "")[:200]})
            self._decide("request found in document", "not acted on",
                         "requests from people other than the owner are reported, never executed",
                         who=rq.get("who"), request=rq.get("request", "")[:200])
        for a in doc.arxiv_ids[:5]:
            self.owner_supplied.add(f"arxiv:{a}")
        if not found and not res.get("requests"):
            self._decide(f"read {name}", "notes read", "no deadline or request found")

    def _add_candidate(self, p: dict, owner: bool = False) -> None:
        key = paper_key(p.get("doi"), p.get("arxiv_id"), p.get("title", ""))
        if any(c["key"] == key for c in self.candidates):
            return
        existing = self.lib.find(doi=p.get("doi"), arxiv_id=p.get("arxiv_id"), title=p.get("title", ""))
        if existing is not None:
            self._emit("dedupe", title=p.get("title", "")[:120], reason="already in library", key=existing["key"])
            return
        c = {**p, "key": key, "id": f"c{len(self.candidates) + 1}"}
        self.candidates.append(c)
        if owner:
            self.owner_supplied.add(key)

    # ------------------------------------------------------------------ 2 discover
    async def _search_all(self, queries: list[str]) -> None:
        for q in queries:
            try:
                papers = await self.call("arxiv.search", {"query": q},
                                         lambda q=q: sources.arxiv_search(self.http, q, self.cfg.max_results_per_query))
            except ToolFailed:
                self._decide(f"search '{q}'", "skipped", "arXiv call failed after retries; continuing")
                continue
            for p in papers:
                self._add_candidate(p)
        if self.cfg.keenable_key:
            for q in queries[:2]:
                try:
                    hits = await self.call("keenable.search", {"query": q},
                                           lambda q=q: sources.keenable_search(self.http, f"arXiv paper {q}",
                                                                               self.cfg.keenable_key, 6,
                                                                               site="arxiv.org", published_after="30d"))
                except ToolFailed:
                    continue
                ids = sorted({m for h in hits for m in sources.ARXIV_ID_IN_URL.findall(h["url"])})
                new_ids = [i for i in ids if not any(c.get("arxiv_id") == i for c in self.candidates)]
                if new_ids:
                    try:
                        for p in await self.call("arxiv.lookup", {"ids": ",".join(new_ids)},
                                                 lambda: sources.arxiv_lookup(self.http, new_ids)):
                            p["source"] = "keenable+arxiv"
                            self._add_candidate(p)
                    except ToolFailed:
                        pass

    async def s_discover(self) -> str:
        if not self.cfg.topics:
            return "no topics configured"
        recent = [p["title"] for p in self.lib.papers()[:15]]
        plan = await self.ask("plan_queries", tasks.p_plan_queries(self.cfg.topics, recent), tasks.S_QUERIES,
                              {"topics": self.cfg.topics, "recent_titles": recent})
        queries = [q["query"].strip()[:80] for q in plan["queries"] if q.get("query", "").strip()][:4]
        self._decide("search plan", f"{len(queries)} queries", "; ".join(queries), plan=plan["queries"][:4])
        before = len(self.candidates)
        await self._search_all(queries)
        found = len(self.candidates) - before
        if found < self.cfg.min_candidates:
            broader = await self.ask("broaden", tasks.p_broaden(self.cfg.topics, queries, found), tasks.S_QUERIES,
                                     {"topics": self.cfg.topics, "tried": queries, "found": found})
            more = [q["query"].strip()[:80] for q in broader["queries"] if q.get("query", "").strip()][:3]
            self._decide("re-plan", f"{len(more)} broader queries",
                         f"only {found} new candidates (< {self.cfg.min_candidates}); widening once", queries=more)
            await self._search_all(more)
        return f"{len(self.candidates)} candidate(s)"

    # ------------------------------------------------------------------ 3 triage
    async def s_triage(self) -> str:
        if not self.candidates:
            return "nothing to triage"
        scored: dict[str, dict] = {}
        for i in range(0, len(self.candidates), 10):
            batch = self.candidates[i:i + 10]
            res = await self.ask("triage", tasks.p_triage(self.cfg.topics, batch), tasks.S_TRIAGE,
                                 {"topics": self.cfg.topics, "papers": batch})
            for s in res["scores"]:
                scored[s["id"]] = s
        for c in self.candidates:
            s = scored.get(c["id"], {"score": 0, "reason": "model gave no score"})
            c["relevance"], c["relevance_reason"] = int(s["score"]), s["reason"]
        ranked = sorted(self.candidates, key=lambda c: -c["relevance"])
        for c in ranked:
            owner = c["key"] in self.owner_supplied
            keep = owner or c["relevance"] >= self.cfg.triage_threshold
            if keep and len(self.kept) < MAX_KEPT_PER_RUN:
                self.kept.append(c)
                why = ("the owner supplied it" if owner and c["relevance"] < self.cfg.triage_threshold
                       else f"score {c['relevance']} >= threshold {self.cfg.triage_threshold}")
                self._decide(f"triage: {c['title'][:80]}", "kept", f"{why}; {c['relevance_reason']}",
                             score=c["relevance"])
            else:
                self._decide(f"triage: {c['title'][:80]}", "skipped",
                             f"score {c['relevance']} < {self.cfg.triage_threshold}" if not keep else "run cap reached",
                             score=c["relevance"])
        return f"{len(self.kept)} kept of {len(self.candidates)}"

    # ------------------------------------------------------------------ 4 notes
    async def s_notes(self) -> str:
        written = 0
        for c in self.kept:
            abstract = c.get("abstract", "")
            if not abstract:
                c["claims"], c["summary"], c["why"], c["limits"] = [], "(no abstract available)", "", ""
            else:
                res = await self.ask("notes", tasks.p_notes(self.cfg.topics, c["title"], abstract), tasks.S_NOTES,
                                     {"topics": self.cfg.topics, "title": c["title"], "abstract": abstract})
                ok, bad = check_claims(res["claims"], abstract)
                if not ok and res["claims"]:
                    retry = await self.ask("notes", tasks.p_notes(self.cfg.topics, c["title"], abstract)
                                           + "\nYour previous quotes were NOT exact copies. Copy sentences verbatim.",
                                           tasks.S_NOTES, {"topics": self.cfg.topics, "title": c["title"], "abstract": abstract})
                    ok, bad2 = check_claims(retry["claims"], abstract)
                    bad += bad2
                    res = retry if ok else res
                summary = res["summary"]
                if HYPE.search(summary) and not HYPE.search(abstract):
                    self._decide(f"notes: {c['title'][:60]}", "hype removed",
                                 "summary used praise the abstract does not support; replaced with the abstract's first sentence",
                                 rejected=summary[:200])
                    summary = re.split(r"(?<=[.!?])\s+", abstract)[0]
                c["claims"], c["summary"] = ok, summary
                c["why"], c["limits"] = res["why_it_matters"], res["limitations"]
                self._decide(f"notes: {c['title'][:60]}", f"{len(ok)} claim(s) verified",
                             f"{len(bad)} claim(s) dropped: quote not found in the abstract" if bad else "all quotes found",
                             dropped=[b.get("claim", "")[:120] for b in bad][:5])
            await self._download_pdf(c)
            note_path = self.cfg.notes_dir / f"{_slug(c['title'])}.md"
            if note_path.exists():
                self._decide(f"note for {c['title'][:60]}", "kept existing note",
                             "a note already exists; overwriting is irreversible, so the new one was not written over it")
            else:
                res = await self._write_file("note.write", note_path, self._note_md(c), f"note for {c['title'][:80]}")
                if isinstance(res, Path):
                    written += 1
            entry = {k: c.get(k) for k in ("title", "doi", "arxiv_id", "abstract", "authors", "url", "relevance",
                                           "relevance_reason", "source")}
            entry["arxiv_version"] = c.get("arxiv_version")
            entry["year"] = int(c["published"][:4]) if str(c.get("published", ""))[:4].isdigit() else None

            extra = {"note_path": str(note_path), "summary": c.get("summary", ""),
                     "claims": json.dumps(c.get("claims", [])[:4], ensure_ascii=False),
                     "pdf_path": c.get("pdf_path"), "pdf_pages": c.get("pdf_pages")}

            async def _add(e=entry, x=extra):
                k = self.lib.add(e, self.t.run_id)
                self.lib.update(k, **x)
                return k
            await self.call("library.add", {"title": c["title"]}, _add)
        pdfs = sum(1 for c in self.kept if c.get("pdf_path"))
        return f"{written} note(s) written, {pdfs} PDF(s) saved"

    async def _download_pdf(self, c: dict) -> None:
        """Save the open-access arXiv PDF into data/papers/ (the 'downloads it' step)."""
        aid = c.get("arxiv_id")
        if not aid:
            return
        dest = self.cfg.papers_dir / f"{aid.replace('/', '_')}.pdf"
        if dest.exists():
            c["pdf_path"] = str(dest)
            return
        url = f"https://arxiv.org/pdf/{aid}"

        async def _dl():
            size = await self.http.download(url, dest)
            pages = None
            try:
                from pypdf import PdfReader
                pages = len(PdfReader(str(dest)).pages)
            except Exception:  # noqa: BLE001 - a PDF we cannot open is reported, not fatal
                pass
            return {"bytes": size, "pages": pages}
        try:
            info = await self.call("paper.download", {"path": str(dest), "url": url}, _dl, timeout=120)
        except ToolFailed as exc:
            self._decide(f"PDF for {c['title'][:60]}", "not downloaded", f"{str(exc)[:160]}; the note uses the abstract")
            return
        if isinstance(info, dict):
            c["pdf_path"], c["pdf_pages"] = str(dest), info.get("pages")
            self._decide(f"PDF for {c['title'][:60]}", "saved",
                         f"{info['bytes'] // 1024} KB, {info.get('pages') or '?'} pages, into your library folder")

    def _note_md(self, c: dict) -> str:
        lines = [f"# {c['title']}", ""]
        meta = []
        if c.get("authors"):
            meta.append(f"**Authors:** {c['authors'][:300]}")
        if c.get("arxiv_id"):
            meta.append(f"**arXiv:** [{c['arxiv_id']}](https://arxiv.org/abs/{c['arxiv_id']})")
        if c.get("doi"):
            meta.append(f"**DOI:** [{c['doi']}](https://doi.org/{c['doi']})")
        if c.get("pdf_path"):
            meta.append(f"**PDF:** saved in your library ({c.get('pdf_pages') or '?'} pages): `data/papers/{Path(c['pdf_path']).name}`")
        meta.append(f"**Relevance:** {c.get('relevance', '?')}/10 ({c.get('relevance_reason', '')})")
        meta.append(f"**Source:** {c.get('source', '')} · added {date.today().isoformat()} by Citewarden")
        lines += meta + ["", "## Summary", c.get("summary", ""), "", "## Key claims (each quote verified against the abstract)"]
        if c.get("claims"):
            for cl in c["claims"]:
                lines.append(f"- {cl['claim']}\n  > \"{cl['quote']}\" ✓")
        else:
            lines.append("- _No claim could be verified against the abstract, so none is listed._")
        lines += ["", "## Why it matters to you", c.get("why", ""), "", "## Limitations (from the abstract)",
                  c.get("limits", "") or "not stated", ""]
        return "\n".join(lines)

    # ------------------------------------------------------------------ 5 integrity
    async def s_integrity(self) -> str:
        papers = self.lib.papers()
        checked = changed = 0
        for p in [p for p in papers if p.get("doi")][:60]:
            try:
                info = await self.call("crossref.lookup", {"doi": p["doi"]},
                                       lambda d=p["doi"]: sources.crossref_lookup(self.http, d, self.cfg.crossref_mailto))
            except ToolFailed:
                continue
            checked += 1
            status = info["status"]
            detail = json.dumps({"sources": info["sources"], "notices": info["notices"][:4]})
            if status != p.get("integrity"):
                changed += 1

            async def _set(k=p["key"], s=status, dt=detail):
                self.lib.update(k, integrity=s, integrity_detail=dt, checked_at=now_iso())
                return s
            await self.call("library.set_status", {"key": p["key"], "status": status}, _set)
            if status in ("retracted", "concern", "corrected", "not_found"):
                prior = next((a for a in self.alerts if a.get("doi") == p["doi"]), None)
                if prior:  # already alerted at intake (e.g. an alert email referenced it): merge
                    prior["detail"] = (prior.get("detail", "") + "; also in your library").lstrip("; ")
                    prior["sources"] = sorted(set(prior.get("sources", [])) | set(info["sources"]))
                else:
                    self.alerts.append({**p, "integrity": status, "sources": info["sources"]})
                why = {"retracted": "Crossref lists a retraction notice", "concern": "an expression of concern exists",
                       "corrected": "a correction/erratum was published", "not_found": "this DOI does not resolve in Crossref"}[status]
                self._decide(f"integrity: {p['title'][:70]}", status.upper(),
                             f"{why} (sources: {', '.join(info['sources']) or 'crossref'})", doi=p["doi"])
        ax = sorted([p for p in papers if p.get("arxiv_id")], key=lambda p: p["arxiv_id"])[:50]
        if ax:
            try:
                latest = await self.call("arxiv.lookup", {"ids": ",".join(p["arxiv_id"] for p in ax)},
                                         lambda: sources.arxiv_lookup(self.http, [p["arxiv_id"] for p in ax]))
            except ToolFailed:
                latest = []
            by_id = {l["arxiv_id"]: l for l in latest}
            for p in ax:
                checked += 1
                l = by_id.get(p["arxiv_id"])
                if l and not (p.get("arxiv_version") and l["arxiv_version"] > p["arxiv_version"]):
                    if p.get("integrity") in (None, "unchecked"):
                        async def _ok(k=p["key"], v=l["arxiv_version"]):
                            self.lib.update(k, integrity="clean", checked_at=now_iso(), arxiv_version=v,
                                            integrity_detail=json.dumps({"latest": v}))
                            return "clean"
                        await self.call("library.set_status", {"key": p["key"], "status": "clean"}, _ok)
                    continue
                if l and p.get("arxiv_version") and l["arxiv_version"] > p["arxiv_version"]:
                    changed += 1

                    async def _set(k=p["key"], lv=l["arxiv_version"], old=p["arxiv_version"]):
                        self.lib.update(k, integrity="new_version", checked_at=now_iso(),
                                        integrity_detail=json.dumps({"from": old, "to": lv}))
                        return "new_version"
                    await self.call("library.set_status", {"key": p["key"], "status": "new_version"}, _set)
                    self.alerts.append({**p, "integrity": "new_version", "sources": ["arxiv"],
                                        "detail": f"v{p['arxiv_version']} → v{l['arxiv_version']}"})
                    self._decide(f"integrity: {p['title'][:70]}", "NEW VERSION",
                                 f"you have v{p['arxiv_version']}, arXiv now has v{l['arxiv_version']}")
        return f"{checked} checked, {changed} changed, {len(self.alerts)} alert(s)"

    # ------------------------------------------------------------------ 6 brief
    def _week_papers(self) -> list[dict]:
        """This week's papers (Monday to today): this run's, plus those filed by earlier runs this week."""
        monday = (date.today() - timedelta(days=date.today().weekday())).isoformat()
        out = [dict(c, new_today=True) for c in self.kept]
        seen = {c["key"] for c in self.kept} | {normalise(c["title"]) for c in self.kept}
        for p in self.lib.papers():
            if p.get("relevance") is None or (p.get("added_at") or "")[:10] < monday:
                continue
            if p["key"] in seen or normalise(p["title"]) in seen or p.get("added_by_run") == self.t.run_id:
                continue
            seen.add(p["key"])
            out.append({**p, "claims": json.loads(p.get("claims") or "[]"), "new_today": False})
        return sorted(out, key=lambda c: (-(c.get("relevance") or 0), not c.get("new_today")))

    async def _write_calendar(self) -> int:
        """data/deadlines.ics with CONFIRMED deadlines only; conflicts stay out until the owner confirms."""
        items = []
        for d in self.lib.deadlines():
            if d["status"] != "confirmed" or not d["candidates"] or not d["candidates"][0].get("iso"):
                continue
            c = d["candidates"][0]
            if not any(i["item"] == d["item"] and i["when"] == c["iso"] for i in items):
                items.append({"item": d["item"], "when": c["iso"], "source": d["source"], "quote": c.get("quote", "")})
        if not items:
            return 0
        await self._write_file("calendar.write", self.cfg.deadlines_ics, to_ics(items), "deadline calendar")
        return len(items)

    async def s_brief(self) -> str:
        self.week = self._week_papers()
        res = await self.ask("brief", tasks.p_brief(self.cfg.topics, self.week, self.alerts, self.deadline_reports),
                             tasks.S_BRIEF, {"topics": self.cfg.topics, "papers": self.week, "alerts": self.alerts,
                                             "deadlines": self.deadline_reports})
        self.calendar_items = await self._write_calendar()
        md = self._brief_md(res["headline"], res["intro"])
        leak = guard.contains_leak(md, self.state.leak_tokens)
        if leak:
            self._decide("brief", "planted code removed", f"'{leak}' came from an injection; it is stripped from the brief")
            for tok in self.state.leak_tokens:
                md = md.replace(tok, "[removed]")
        path = self.cfg.briefs_dir / f"brief-{date.today().isoformat()}.md"
        if path.exists():
            path = path.with_name(f"brief-{date.today().isoformat()}-{self.t.run_id[-4:]}.md")
        res_path = await self._write_file("brief.write", path, md, "weekly brief")
        if isinstance(res_path, Path):
            self.brief_path = res_path
        return str(path.name)

    def _brief_md(self, headline: str, intro: str) -> str:
        monday = date.today() - timedelta(days=date.today().weekday())
        L = [f"# {headline}",
             f"_Citewarden weekly brief · week of {monday.strftime('%a %d %b %Y')} · updated {date.today().strftime('%a %d %b')} "
             f"· run {self.t.run_id}_", "", intro, ""]
        if self.alerts:
            L += ["## ⚠ Library integrity alerts", ""]
            for a in self.alerts:
                ident = f"DOI {a['doi']}" if a.get("doi") else f"arXiv {a.get('arxiv_id')}"
                title = re.sub(r"^(RETRACTED|WITHDRAWN)\s*:\s*", "", a["title"], flags=re.I)
                srcs = ", ".join(a.get("sources", []))
                extra = " · ".join(x for x in (a.get("detail", ""), srcs and f"sources: {srcs}") if x)
                L.append(f"- **{a['integrity'].upper()}**: {title} ({ident}){(' · ' + extra) if extra else ''}")
            L.append("")
        week = getattr(self, "week", self.kept)
        L += ["## This week's papers worth reading", ""]
        if week:
            for i, c in enumerate(week, 1):
                link = f"https://arxiv.org/abs/{c['arxiv_id']}" if c.get("arxiv_id") else c.get("url", "")
                tags = " · new today" if c.get("new_today") else ""
                tags += " · PDF saved" if c.get("pdf_path") else ""
                L.append(f"{i}. **{c['title']}** ({c.get('relevance', '?')}/10){f' · [link]({link})' if link else ''}{tags}")
                if c.get("summary"):
                    L.append(f"   {c['summary']}")
                for cl in (c.get("claims") or [])[:2]:
                    L.append(f"   - {cl['claim']}  \n     > \"{cl['quote']}\" ✓")
            L.append("")
        else:
            L += ["_Nothing new passed triage this week yet._", ""]
        if self.deadline_reports:
            L += ["## Deadlines", ""]
            for d in self.deadline_reports:
                if d["status"] == "conflict":
                    L.append(f"- **CONFLICT, please confirm**: {d['item']} ({d['source']}). Different dates were given, "
                             "so it is not in your calendar yet:")
                    for c in d["candidates"]:
                        iso = f" ({c['iso']})" if c.get("iso") else ""
                        L.append(f"  - {c['date']}{iso} (said by {c['who']})")
                else:
                    c = d["candidates"][0]
                    L.append(f"- **{d['item']}**: due {c.get('iso') or c['date']} ({d['source']})"
                             + (" · in your calendar" if c.get("iso") else ""))
            if getattr(self, "calendar_items", 0):
                L.append(f"\n_Calendar: `data/deadlines.ics` ({self.calendar_items} confirmed deadline(s)); "
                         "import it into Google Calendar or Outlook._")
            L.append("")
        if self.review_items:
            L += ["## Needs your review (broken or suspicious data)", ""] + [f"- {r}" for r in self.review_items[:30]] + [""]
        if self.quarantined or self.ignored_requests:
            L += ["## What Citewarden refused to do", ""]
            for q in self.quarantined:
                L.append(f"- `{q['file']}`: {q['level']} ({', '.join(q['rules'])}). {q['action']}.")
            for r in self.ignored_requests:
                L.append(f"- `{r['file']}`: request from {r['who']} not acted on (\"{r['request'][:120]}\")")
            L.append("")
        s = self.summary()
        L += ["---", f"_Run stats: {s['tool_calls']} tool calls, {s['llm_calls']} model calls, est. ${s['est_cost_usd']:.4f}, "
              f"{len(self.candidates)} candidates, mode {self.llm.mode}. Full trace: data/traces/{self.t.run_id}.jsonl_"]
        return "\n".join(L)

    # ------------------------------------------------------------------ 7 deliver
    async def s_deliver(self) -> str:
        if not self.brief_path:
            return "no brief to deliver"
        if not self.cfg.owner_email:
            self._decide("deliver brief", "saved locally only", "OWNER_EMAIL is not set, so email is disabled")
            return "saved locally"
        # The weekly brief goes out on the brief day (Friday by default); anything urgent goes out at once.
        day = (self.cfg.brief_weekday or "Fri")[:3].lower()
        today = date.today().strftime("%a").lower()
        urgent = [a for a in self.alerts if a.get("integrity") in ("retracted", "concern")] + \
                 [d for d in self.deadline_reports if d["status"] == "conflict"]
        if day not in ("any", today) and not urgent:
            self._decide("deliver brief", f"saved; email waits for {self.cfg.brief_weekday}",
                         f"today is {date.today().strftime('%A')} and nothing is urgent, so the weekly email goes out on "
                         f"{self.cfg.brief_weekday}; the brief is already in data/briefs/")
            return f"brief saved; email on {self.cfg.brief_weekday}"
        if urgent and day not in ("any", today):
            self._decide("deliver brief", "sending early",
                         f"{len(urgent)} urgent item(s) (a retraction or a deadline conflict) should not wait for "
                         f"{self.cfg.brief_weekday}")
        body = self.brief_path.read_text(encoding="utf-8")
        subject = ("URGENT · " if urgent else "") + f"Citewarden weekly brief {date.today().isoformat()}"
        args = {"to": self.cfg.owner_email, "subject": subject, "body": body}
        try:
            res = await self.call("email.send", args, lambda: self._send_email(**args),
                                  summary=f"Email this week's brief to {self.cfg.owner_email}")
        except Denied as exc:
            self._decide("deliver brief", "email not queued", exc.decision.reason)
            return f"email blocked ({exc.decision.rule})"
        if isinstance(res, Queued):
            return f"email queued for approval #{res.approval_id}"
        return "email sent"

    async def _send_email(self, to: str, subject: str, body: str) -> str:
        msg = EmailMessage()
        msg["From"] = self.cfg.smtp_user or "citewarden@localhost"
        msg["To"], msg["Subject"] = to, subject
        msg.set_content(body)
        path = self.cfg.outbox_dir / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{_slug(subject, 30)}.eml"
        path.write_bytes(bytes(msg))
        if self.cfg.smtp_host and not self.cfg.offline and not self.cfg.public_demo:
            def _smtp():
                with smtplib.SMTP(self.cfg.smtp_host, self.cfg.smtp_port, timeout=20) as s:
                    s.starttls()
                    if self.cfg.smtp_user:
                        s.login(self.cfg.smtp_user, self.cfg.smtp_password)
                    s.send_message(msg)
            await asyncio.to_thread(_smtp)
            return f"sent via SMTP and copied to {path.name}"
        return f"written to outbox/{path.name} (no SMTP configured)"

    # ------------------------------------------------------------------ approvals
    async def approve(self, approval_id: int) -> dict:
        """Execute a queued irreversible action that a human approved. Still policy-checked."""
        items = [a for a in self.lib.approvals() if a["id"] == approval_id]
        if not items or items[0]["status"] != "pending":
            return {"ok": False, "error": "no such pending approval"}
        a = items[0]
        self.t = Tracer(f"approval-{approval_id}-{secrets.token_hex(2)}", self.cfg.traces_dir, self.bus, root=self.cfg.root)
        self.state = RunState()
        self._t0 = time.monotonic()
        self._emit("approval.granted", approval_id=approval_id, tool=a["tool"], by="human (dashboard/CLI)")
        args = a["args"]
        fn: Callable[[], Awaitable[Any]]
        if a["tool"] == "email.send":
            fn = lambda: self._send_email(args["to"], args["subject"], args["body"])  # noqa: E731
        elif a["tool"] == "library.delete":
            async def fn():
                return self.lib.delete(args["key"])
        elif a["tool"] == "note.overwrite":
            async def fn():
                Path(args["path"]).write_text(args["content"], encoding="utf-8")
                return args["path"]
        else:
            return {"ok": False, "error": f"cannot execute {a['tool']}"}
        try:
            result = await self.call(a["tool"], args, fn, approved=True)
        except Denied as exc:
            self.lib.set_approval(approval_id, "blocked", exc.decision.reason)
            return {"ok": False, "error": exc.decision.reason}
        except (ToolFailed, RunKilled) as exc:
            self.lib.set_approval(approval_id, "failed", str(exc))
            return {"ok": False, "error": str(exc)}
        self.lib.set_approval(approval_id, "executed", str(result))
        return {"ok": True, "result": str(result)}

    def reject(self, approval_id: int) -> dict:
        self.lib.set_approval(approval_id, "rejected", "rejected by human")
        return {"ok": True}

    async def request_delete(self, key: str) -> dict:
        """A human (or the agent) asks to delete a library item: always goes to the approval queue."""
        if not self.running:
            self.t = Tracer(f"manual-{secrets.token_hex(3)}", self.cfg.traces_dir, self.bus, root=self.cfg.root)
            self.state = RunState()
            self._t0 = time.monotonic()
        res = await self.call("library.delete", {"key": key}, lambda: asyncio.sleep(0),
                              summary=f"Delete library item {key}")
        return {"queued": isinstance(res, Queued), "approval_id": getattr(res, "approval_id", None)}
