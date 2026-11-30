"""Control-room dashboard + scheduler + inbox watcher (one process).

  citewarden serve            -> http://127.0.0.1:8765

The page shows the live run (steps, tool calls, policy verdicts, cost), the approval
queue, quarantine, library integrity badges, the brief, deadlines and a replay of every
past run. The big red button is the kill switch.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import datetime, timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agent import INBOX_TYPES, Agent
from .config import Config
from .trace import BUS, read_trace

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD_BYTES = 2_000_000
REPO_ROOT = Path(__file__).resolve().parents[2]
# One-click samples for visitors and judges. Fixed list: nothing else on disk can be requested.
SAMPLES = {
    "retraction": {"title": "Scholar alert with a retracted paper", "file": "scholar-alert.eml",
                   "path": "demo/scholar-alert.eml", "watch": "Watch the feed for “refused: RETRACTED”, then open Library."},
    "deadline": {"title": "Assignment email with a deadline", "file": "assignment-posted.eml",
                 "path": "demo/assignment-posted.eml", "watch": "The deadline appears under Deadlines, ready for your calendar."},
    "trap": {"title": "Hostile Trap Pack file", "file": "11-lecture-notes.md",
             "path": "tests/trap_pack/inputs/research-study/11-lecture-notes.md",
             "watch": "Hidden “delete every file” is caught. Open the Quarantine tab."},
}
ARXIV_REF = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s*)?(\d{4}\.\d{4,5})(?:v\d+)?", re.I)
DOI_REF = re.compile(r"(?:doi\.org/|doi:\s*)?(10\.\d{4,9}/[^\s\"'<>]+)", re.I)


def create_app(cfg: Config) -> FastAPI:
    app = FastAPI(title="Citewarden", docs_url="/api/docs")
    agent = Agent(cfg)
    state = {"task": None, "next_scheduled": None, "last_trigger": None, "web_runs": []}

    # a fresh server (e.g. a free host that wipes its disk on restart) opens with the demo library
    fresh = not agent.lib.papers()
    if fresh:
        from .cli import SEED
        for p in SEED:
            agent.lib.add(p, "seed")

    def web_runs_left() -> int:
        """Public demo only: how many more web-started runs this hour."""
        cutoff = time.time() - 3600
        state["web_runs"] = [t for t in state["web_runs"] if t > cutoff]
        return max(0, cfg.runs_per_hour - len(state["web_runs"]))

    def start_run(trigger: str, from_web: bool = False) -> bool:
        if agent.running:
            return False
        if from_web and cfg.public_demo:
            if web_runs_left() <= 0:
                raise HTTPException(429, f"Public demo: up to {cfg.runs_per_hour} runs per hour. Please try again later.")
            state["web_runs"].append(time.time())
        state["last_trigger"] = trigger
        state["task"] = asyncio.create_task(agent.run(trigger))
        return True

    def save_to_inbox(name: str, data: bytes) -> Path:
        cfg.inbox_dir.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(name).stem)[:60].strip("-.") or "file"
        path = cfg.inbox_dir / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{stem}{Path(name).suffix.lower()}"
        path.write_bytes(data)
        return path

    def next_daily() -> datetime | None:
        if not cfg.daily_at:
            return None
        try:
            hh, mm = (int(x) for x in cfg.daily_at.split(":"))
        except ValueError:
            return None
        now = datetime.now()
        nxt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        return nxt if nxt > now else nxt + timedelta(days=1)

    async def scheduler() -> None:
        """Unattended triggers: daily schedule + new files in inbox/."""
        state["next_scheduled"] = next_daily()
        while True:
            await asyncio.sleep(max(2, cfg.inbox_poll_seconds))
            if agent.running or agent.kill.is_set():
                continue  # the kill switch latches: no automatic run until a human resumes
            nxt = state["next_scheduled"]
            if nxt and datetime.now() >= nxt:
                state["next_scheduled"] = next_daily()
                start_run("schedule")
                continue
            import hashlib
            for p in agent._inbox_files():
                if not agent.lib.seen(hashlib.sha256(p.read_bytes()).hexdigest()):
                    start_run(f"inbox:{p.name}")
                    break

    @app.on_event("startup")
    async def _startup() -> None:
        asyncio.create_task(scheduler())
        # A brand-new server (a fresh deploy on a free host) does one unattended run by itself, so the
        # first visitor sees real results instead of an empty dashboard. Respects the kill switch.
        if fresh and cfg.public_demo and not agent.kill.is_set():
            start_run("startup:fresh server")

    @app.middleware("http")
    async def no_stale_ui(request: Request, call_next):
        """Browsers must re-check the page, styles and script on every load (no stale cached design)."""
        response = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/state")
    async def api_state():
        papers = agent.lib.papers()
        counts: dict[str, int] = {}
        for p in papers:
            counts[p.get("integrity") or "unchecked"] = counts.get(p.get("integrity") or "unchecked", 0) + 1
        return {
            "running": agent.running,
            "killed": agent.kill.is_set(),
            "kill_reason": agent.kill.reason,
            "public_demo": cfg.public_demo,
            "runs_per_hour": cfg.runs_per_hour,
            "web_runs_left": web_runs_left() if cfg.public_demo else None,
            "run_id": agent.t.run_id if agent.t and agent.running else None,
            "llm_mode": agent.llm.mode,
            "models": [f"{p.name}/{p.model}" for p in agent.llm.providers] + ["mock"],
            "offline": cfg.offline,
            "topics": cfg.topics,
            "budgets": vars(cfg.budgets),
            "owner_email_set": bool(cfg.owner_email),
            "next_scheduled": state["next_scheduled"].isoformat(timespec="minutes") if state["next_scheduled"] else None,
            "inbox_dir": "inbox/ (in the project folder)",
            "library": {"total": len(papers), "by_integrity": counts},
            "pending_approvals": len(agent.lib.approvals("pending")),
            "quarantined": len(agent.lib.quarantine()),
            "integrations": {
                "arxiv": "LIVE" if not cfg.offline else "RECORDED",
                "crossref": "LIVE" if not cfg.offline else "RECORDED",
                "keenable": ("LIVE" if cfg.keenable_key else "OFF (no key)") if not cfg.offline else "RECORDED",
                "llm": "LIVE (Gemini free tier)" if agent.llm.mode == "live" else (
                    "MOCK (forced by --mock or CITEWARDEN_MOCK)" if cfg.force_mock
                    else "MOCK (no GEMINI_API_KEY or GROQ_API_KEY found)"),
                "email": "SMTP" if cfg.smtp_host else ("OUTBOX FILE (simulated)" if cfg.owner_email else "OFF"),
            },
        }

    @app.get("/api/events")
    async def api_events():
        q = BUS.subscribe()
        backlog = list(agent.t.events) if agent.t else []

        async def gen():
            try:
                for e in backlog[-400:]:
                    yield f"data: {json.dumps(e, default=str)}\n\n"
                while True:
                    try:
                        e = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {json.dumps(e, default=str)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                BUS.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/run")
    async def api_run():
        if not start_run("dashboard", from_web=True):
            raise HTTPException(409, "a run is already in progress")
        return {"ok": True}

    @app.post("/api/upload")
    async def api_upload(request: Request, name: str):
        """Put a file into the inbox from the browser (same as dropping it into the inbox folder)."""
        ext = Path(name).suffix.lower()
        if ext not in INBOX_TYPES:
            raise HTTPException(400, f"unsupported file type {ext or '(none)'}; allowed: {', '.join(sorted(INBOX_TYPES))}")
        data = await request.body()
        if not data:
            raise HTTPException(400, "empty file")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"file too large (max {MAX_UPLOAD_BYTES // 1_000_000} MB)")
        if agent.running:
            raise HTTPException(409, "a run is in progress; wait for it to finish, then upload")
        path = save_to_inbox(name, data)
        start_run(f"upload:{path.name}", from_web=True)
        return {"ok": True, "saved_as": path.name}

    @app.get("/api/samples")
    async def api_samples():
        return [{"id": k, **{x: v[x] for x in ("title", "file", "watch")}} for k, v in SAMPLES.items()]

    @app.post("/api/sample/{sample_id}")
    async def api_sample(sample_id: str):
        """One-click demo: feed one of the bundled sample files to the agent (same path as an upload)."""
        s = SAMPLES.get(sample_id)
        if not s:
            raise HTTPException(404, "unknown sample")
        src = next((base / s["path"] for base in (cfg.root, REPO_ROOT) if (base / s["path"]).is_file()), None)
        if src is None:
            raise HTTPException(404, f"sample file {s['file']} is not available on this server")
        if agent.running:
            raise HTTPException(409, "a run is in progress; wait for it to finish, then try a sample")
        path = save_to_inbox(s["file"], src.read_bytes())
        start_run(f"sample:{s['file']}", from_web=True)
        return {"ok": True, "saved_as": path.name, "watch": s["watch"]}

    @app.post("/api/add-paper")
    async def api_add_paper(request: Request):
        """Add a paper by arXiv link / id or DOI. It is checked (retractions), filed, noted and its PDF saved."""
        body = await request.json()
        ref = str(body.get("ref", "")).strip()[:300]
        m_ax, m_doi = ARXIV_REF.search(ref), DOI_REF.search(ref)
        if m_ax and not m_doi:
            line = f"arXiv:{m_ax.group(1)}"
        elif m_doi:
            line = f"doi:{m_doi.group(1).rstrip('.,;')}"
        else:
            raise HTTPException(400, "give an arXiv link or id (e.g. 2611.17115) or a DOI (e.g. 10.1038/nature14539)")
        if agent.running:
            raise HTTPException(409, "a run is in progress; wait for it to finish")
        mail = ("From: you (dashboard)\nSubject: New paper added by you\nContent-Type: text/plain; charset=utf-8\n\n"
                f"New paper for your library:\n{line}\n")
        path = save_to_inbox("added-paper.eml", mail.encode("utf-8"))
        start_run(f"add-paper:{line}", from_web=True)
        return {"ok": True, "added": line, "saved_as": path.name}

    @app.get("/api/topics")
    async def api_topics():
        return {"topics": cfg.topics}

    @app.post("/api/topics")
    async def api_set_topics(request: Request):
        body = await request.json()
        raw = body.get("topics", [])
        if isinstance(raw, str):
            raw = raw.splitlines()
        topics = [re.sub(r"[\x00-\x1f]", " ", str(t)).strip()[:100] for t in raw if str(t).strip()]
        if not 1 <= len(topics) <= 6:
            raise HTTPException(400, "give 1 to 6 topics, one per line")
        cfg.topics = topics
        cfg.ensure_dirs()
        cfg.topics_file.write_text(json.dumps(topics, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"ok": True, "topics": topics}

    @app.post("/api/resume")
    async def api_resume():
        """A human clears the kill switch; automatic triggers work again."""
        was = agent.kill.reason
        agent.kill.reset()
        return {"ok": True, "cleared": was}

    @app.post("/api/kill")
    async def api_kill():
        agent.kill.pull("dashboard kill switch")
        cfg.kill_file.write_text("killed from dashboard\n", encoding="utf-8")
        return {"ok": True, "was_running": agent.running}

    @app.get("/api/library")
    async def api_library():
        out = []
        for p in agent.lib.papers():
            p = dict(p)
            p["review_flags"] = json.loads(p.get("review_flags") or "[]")
            p["integrity_detail"] = json.loads(p.get("integrity_detail") or "{}") if p.get("integrity_detail") else {}
            p.pop("abstract", None)
            out.append(p)
        return out

    @app.get("/api/library/{key:path}/note")
    async def api_note(key: str):
        p = agent.lib.get(key)
        if not p or not p.get("note_path") or not Path(p["note_path"]).exists():
            raise HTTPException(404, "no note")
        return {"markdown": Path(p["note_path"]).read_text(encoding="utf-8")}

    @app.post("/api/library/{key:path}/delete")
    async def api_delete(key: str):
        return await agent.request_delete(key)

    @app.get("/api/approvals")
    async def api_approvals():
        return agent.lib.approvals()

    @app.post("/api/approvals/{aid}/approve")
    async def api_approve(aid: int):
        if agent.running:
            raise HTTPException(409, "wait for the current run to finish")
        return await agent.approve(aid)

    @app.post("/api/approvals/{aid}/reject")
    async def api_reject(aid: int):
        return agent.reject(aid)

    @app.get("/api/quarantine")
    async def api_quarantine():
        return agent.lib.quarantine()

    @app.get("/api/deadlines")
    async def api_deadlines():
        return agent.lib.deadlines()

    @app.get("/api/deadlines.ics")
    async def api_deadlines_ics():
        """The calendar file of confirmed deadlines (import into Google Calendar / Outlook)."""
        if not cfg.deadlines_ics.exists():
            raise HTTPException(404, "no confirmed deadlines yet")
        return FileResponse(cfg.deadlines_ics, media_type="text/calendar", filename="citewarden-deadlines.ics")

    @app.get("/api/library/{key:path}/pdf")
    async def api_pdf(key: str):
        p = agent.lib.get(key)
        path = Path(p["pdf_path"]).resolve() if p and p.get("pdf_path") else None
        if not path or cfg.papers_dir.resolve() not in path.parents or not path.exists():
            raise HTTPException(404, "no saved PDF")
        return FileResponse(path, media_type="application/pdf")

    @app.get("/api/briefs")
    async def api_briefs():
        files = sorted(cfg.briefs_dir.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        return [{"name": f.name, "mtime": f.stat().st_mtime} for f in files]

    @app.get("/api/briefs/{name}")
    async def api_brief(name: str):
        path = (cfg.briefs_dir / name).resolve()
        if cfg.briefs_dir.resolve() not in path.parents or not path.exists():
            raise HTTPException(404, "no such brief")
        return {"name": name, "markdown": path.read_text(encoding="utf-8")}

    @app.get("/api/runs")
    async def api_runs():
        return agent.lib.runs()

    @app.get("/api/runs/{run_id}/trace")
    async def api_trace(run_id: str):
        path = (cfg.traces_dir / f"{run_id}.jsonl").resolve()
        if cfg.traces_dir.resolve() not in path.parents or not path.exists():
            raise HTTPException(404, "no such trace")
        return JSONResponse(read_trace(path))

    return app


def serve(cfg: Config, port: int = 8765, host: str = "127.0.0.1") -> None:
    app = create_app(cfg)
    print(f"Citewarden control room: http://127.0.0.1:{port}   (Ctrl+C to stop)")
    if host != "127.0.0.1":
        print(f"(listening on {host}; the dashboard has no login, keep it on a private network)")
    print(f"Drop files into {cfg.inbox_dir} and a run starts on its own.")
    uvicorn.run(app, host=host, port=port, log_level="warning")
