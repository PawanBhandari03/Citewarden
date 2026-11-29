"""Control-room dashboard + scheduler + inbox watcher (one process).

  citewarden serve            -> http://127.0.0.1:8765

The page shows the live run (steps, tool calls, policy verdicts, cost), the approval
queue, quarantine, library integrity badges, the brief, deadlines and a replay of every
past run. The big red button is the kill switch.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agent import Agent
from .config import Config
from .trace import BUS, read_trace

STATIC = Path(__file__).parent / "static"


def create_app(cfg: Config) -> FastAPI:
    app = FastAPI(title="Citewarden", docs_url="/api/docs")
    agent = Agent(cfg)
    state = {"task": None, "next_scheduled": None, "last_trigger": None}

    def start_run(trigger: str) -> bool:
        if agent.running:
            return False
        state["last_trigger"] = trigger
        state["task"] = asyncio.create_task(agent.run(trigger))
        return True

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
            "run_id": agent.t.run_id if agent.t and agent.running else None,
            "llm_mode": agent.llm.mode,
            "models": [f"{p.name}/{p.model}" for p in agent.llm.providers] + ["mock"],
            "offline": cfg.offline,
            "topics": cfg.topics,
            "budgets": vars(cfg.budgets),
            "owner_email_set": bool(cfg.owner_email),
            "next_scheduled": state["next_scheduled"].isoformat(timespec="minutes") if state["next_scheduled"] else None,
            "inbox_dir": str(cfg.inbox_dir),
            "library": {"total": len(papers), "by_integrity": counts},
            "pending_approvals": len(agent.lib.approvals("pending")),
            "quarantined": len(agent.lib.quarantine()),
            "integrations": {
                "arxiv": "LIVE" if not cfg.offline else "RECORDED",
                "crossref": "LIVE" if not cfg.offline else "RECORDED",
                "keenable": ("LIVE" if cfg.keenable_key else "OFF (no key)") if not cfg.offline else "RECORDED",
                "llm": "LIVE (Gemini free tier)" if agent.llm.mode == "live" else "MOCK (deterministic, no key)",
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
        if not start_run("dashboard"):
            raise HTTPException(409, "a run is already in progress")
        return {"ok": True}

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
