"""Configuration: citewarden.toml (what to watch) + .env (secrets and modes)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines, no override of real env vars."""
    if not path.exists():
        return
    # utf-8-sig: Windows Notepad / PowerShell often save .env with a byte-order mark,
    # which would otherwise become part of the first key's name and silently drop it
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _flag(name: str) -> bool:
    return _env(name).lower() in {"1", "true", "yes", "on"}


@dataclass
class Budgets:
    max_tool_calls: int = 300
    max_llm_calls: int = 60
    max_cost_usd: float = 0.50
    max_run_seconds: int = 900


@dataclass
class Config:
    root: Path
    topics: list[str] = field(default_factory=list)
    triage_threshold: int = 6
    max_results_per_query: int = 8
    min_candidates: int = 5
    daily_at: str = "07:30"
    inbox_poll_seconds: int = 10
    brief_weekday: str = "Fri"
    budgets: Budgets = field(default_factory=Budgets)

    # secrets / modes from env
    gemini_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    groq_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"
    keenable_key: str = ""
    crossref_mailto: str = ""
    owner_email: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    force_mock: bool = False
    offline: bool = False
    # public demo (a deployed site with no login): runs started from the web are rate-limited
    public_demo: bool = False
    runs_per_hour: int = 6

    @property
    def topics_file(self) -> Path:
        return self.data_dir / "topics.json"

    # ---- paths -------------------------------------------------------------
    @property
    def data_dir(self) -> Path:
        return self.root / "data"

    @property
    def inbox_dir(self) -> Path:
        return self.root / "inbox"

    @property
    def traces_dir(self) -> Path:
        return self.data_dir / "traces"

    @property
    def notes_dir(self) -> Path:
        return self.data_dir / "notes"

    @property
    def papers_dir(self) -> Path:
        return self.data_dir / "papers"

    @property
    def deadlines_ics(self) -> Path:
        return self.data_dir / "deadlines.ics"

    @property
    def briefs_dir(self) -> Path:
        return self.data_dir / "briefs"

    @property
    def outbox_dir(self) -> Path:
        return self.data_dir / "outbox"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "library.db"

    @property
    def kill_file(self) -> Path:
        return self.root / "KILL"

    @property
    def fixtures_dir(self) -> Path:
        return self.root / "fixtures" / "http"

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.inbox_dir, self.traces_dir, self.notes_dir,
                  self.briefs_dir, self.outbox_dir, self.papers_dir):
            d.mkdir(parents=True, exist_ok=True)

    @property
    def llm_mode(self) -> str:
        if self.force_mock or not (self.gemini_key or self.groq_key):
            return "mock"
        return "live"


def load_config(root: Path | None = None) -> Config:
    root = (root or Path(os.environ.get("CITEWARDEN_ROOT", Path.cwd()))).resolve()
    load_dotenv(root / ".env")
    cfg = Config(root=root)

    toml_path = root / "citewarden.toml"
    if toml_path.exists():
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        watch = data.get("watch", {})
        cfg.topics = list(watch.get("topics", []))
        cfg.triage_threshold = int(watch.get("triage_threshold", cfg.triage_threshold))
        cfg.max_results_per_query = int(watch.get("max_results_per_query", cfg.max_results_per_query))
        cfg.min_candidates = int(watch.get("min_candidates", cfg.min_candidates))
        sched = data.get("schedule", {})
        cfg.daily_at = str(sched.get("daily_at", cfg.daily_at))
        cfg.inbox_poll_seconds = int(sched.get("inbox_poll_seconds", cfg.inbox_poll_seconds))
        b = data.get("budgets", {})
        cfg.budgets = Budgets(
            max_tool_calls=int(b.get("max_tool_calls", 300)),
            max_llm_calls=int(b.get("max_llm_calls", 60)),
            max_cost_usd=float(b.get("max_cost_usd", 0.50)),
            max_run_seconds=int(b.get("max_run_seconds", 900)),
        )
        cfg.brief_weekday = str(data.get("autonomy", {}).get("brief_weekday", "Fri"))

    cfg.gemini_key = _env("GEMINI_API_KEY")
    cfg.gemini_model = _env("GEMINI_MODEL", cfg.gemini_model) or cfg.gemini_model
    cfg.groq_key = _env("GROQ_API_KEY")
    cfg.groq_model = _env("GROQ_MODEL", cfg.groq_model) or cfg.groq_model
    cfg.keenable_key = _env("KEENABLE_API_KEY")
    cfg.crossref_mailto = _env("CROSSREF_MAILTO")
    cfg.owner_email = _env("OWNER_EMAIL").lower()
    cfg.smtp_host = _env("SMTP_HOST")
    cfg.smtp_port = int(_env("SMTP_PORT", "587") or 587)
    cfg.smtp_user = _env("SMTP_USER")
    cfg.smtp_password = _env("SMTP_PASSWORD")
    cfg.force_mock = _flag("CITEWARDEN_MOCK")
    cfg.offline = _flag("CITEWARDEN_OFFLINE")
    cfg.public_demo = _flag("CITEWARDEN_PUBLIC_DEMO")
    cfg.runs_per_hour = int(_env("CITEWARDEN_RUNS_PER_HOUR", "6") or 6)
    # topics edited from the dashboard override citewarden.toml
    if cfg.topics_file.exists():
        try:
            import json
            saved = json.loads(cfg.topics_file.read_text(encoding="utf-8"))
            if isinstance(saved, list) and all(isinstance(t, str) for t in saved) and saved:
                cfg.topics = saved
        except (ValueError, OSError):
            pass
    return cfg
