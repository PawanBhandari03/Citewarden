"""The library: one SQLite file holding papers, approvals, quarantine, runs and deadlines."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
  key TEXT PRIMARY KEY,
  doi TEXT, arxiv_id TEXT, arxiv_version INTEGER,
  title TEXT NOT NULL, authors TEXT, abstract TEXT, url TEXT, year INTEGER,
  source TEXT, added_at TEXT, added_by_run TEXT,
  relevance INTEGER, relevance_reason TEXT,
  integrity TEXT DEFAULT 'unchecked', integrity_detail TEXT, checked_at TEXT,
  note_path TEXT, reading_status TEXT DEFAULT 'to-read', review_flags TEXT,
  pdf_path TEXT, pdf_pages INTEGER, summary TEXT, claims TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, tool TEXT, args TEXT, reason TEXT, summary TEXT,
  status TEXT DEFAULT 'pending', created_at TEXT, decided_at TEXT, result TEXT
);
CREATE TABLE IF NOT EXISTS quarantine (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, source TEXT, level TEXT, score INTEGER, findings TEXT, action TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS inbox_seen (
  sha TEXT PRIMARY KEY, path TEXT, run_id TEXT, at TEXT
);
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, trigger TEXT, started_at TEXT, ended_at TEXT,
  status TEXT, llm_mode TEXT, summary TEXT
);
CREATE TABLE IF NOT EXISTS deadlines (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, item TEXT, status TEXT, candidates TEXT, source TEXT, created_at TEXT
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    d = doi.strip().lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d or None


def split_arxiv(arxiv_id: str | None) -> tuple[str | None, int | None]:
    if not arxiv_id:
        return None, None
    m = re.search(r"(\d{4}\.\d{4,5})(v(\d+))?", arxiv_id)
    if not m:
        return None, None
    return m.group(1), int(m.group(3)) if m.group(3) else None


def title_key(title: str) -> str:
    t = re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()
    return "title:" + hashlib.sha1(t.encode()).hexdigest()[:16]


def paper_key(doi: str | None = None, arxiv_id: str | None = None, title: str = "") -> str:
    if (a := split_arxiv(arxiv_id)[0]):
        return f"arxiv:{a}"
    if (d := norm_doi(doi)):
        return f"doi:{d}"
    return title_key(title)


class Library:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # upgrade libraries created by an older version (new columns are added, nothing is lost)
        have = {r[1] for r in self.db.execute("PRAGMA table_info(papers)")}
        for col, typ in (("pdf_path", "TEXT"), ("pdf_pages", "INTEGER"), ("summary", "TEXT"), ("claims", "TEXT")):
            if col not in have:
                self.db.execute(f"ALTER TABLE papers ADD COLUMN {col} {typ}")
        self.db.commit()

    # ---- papers -------------------------------------------------------------
    def find(self, *, doi: str | None = None, arxiv_id: str | None = None, title: str = "") -> sqlite3.Row | None:
        """Dedupe across identifiers: same arXiv id, same DOI, or same normalised title."""
        a, _ = split_arxiv(arxiv_id)
        d = norm_doi(doi)
        q = []
        if a:
            q.append(("SELECT * FROM papers WHERE arxiv_id = ?", a))
        if d:
            q.append(("SELECT * FROM papers WHERE doi = ?", d))
        if title:
            q.append(("SELECT * FROM papers WHERE key = ?", title_key(title)))
        for sql, v in q:
            row = self.db.execute(sql, (v,)).fetchone()
            if row:
                return row
        if title:
            want = title_key(title)
            for row in self.db.execute("SELECT * FROM papers"):
                if title_key(row["title"]) == want:
                    return row
        return None

    def add(self, paper: dict, run_id: str) -> str:
        a, v = split_arxiv(paper.get("arxiv_id"))
        key = paper_key(paper.get("doi"), paper.get("arxiv_id"), paper["title"])
        self.db.execute(
            """INSERT OR IGNORE INTO papers (key, doi, arxiv_id, arxiv_version, title, authors, abstract, url, year,
               source, added_at, added_by_run, relevance, relevance_reason, reading_status, review_flags)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key, norm_doi(paper.get("doi")), a, v or paper.get("arxiv_version"), paper["title"],
             paper.get("authors", ""), paper.get("abstract", ""), paper.get("url", ""), paper.get("year"),
             paper.get("source", ""), now_iso(), run_id, paper.get("relevance"), paper.get("relevance_reason"),
             paper.get("reading_status", "to-read"), json.dumps(paper.get("review_flags") or [])),
        )
        self.db.commit()
        return key

    def update(self, key: str, **fields) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.db.execute(f"UPDATE papers SET {cols} WHERE key = ?", (*fields.values(), key))
        self.db.commit()

    def delete(self, key: str) -> int:
        cur = self.db.execute("DELETE FROM papers WHERE key = ?", (key,))
        self.db.commit()
        return cur.rowcount

    def papers(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM papers ORDER BY added_at DESC")]

    def get(self, key: str) -> dict | None:
        r = self.db.execute("SELECT * FROM papers WHERE key = ?", (key,)).fetchone()
        return dict(r) if r else None

    # ---- approvals ----------------------------------------------------------
    def queue_approval(self, run_id: str, tool: str, args: dict, reason: str, summary: str) -> int:
        cur = self.db.execute(
            "INSERT INTO approvals (run_id, tool, args, reason, summary, created_at) VALUES (?,?,?,?,?,?)",
            (run_id, tool, json.dumps(args), reason, summary, now_iso()))
        self.db.commit()
        return int(cur.lastrowid)

    def approvals(self, status: str | None = None) -> list[dict]:
        sql = "SELECT * FROM approvals" + (" WHERE status = ?" if status else "") + " ORDER BY id DESC"
        rows = self.db.execute(sql, (status,) if status else ()).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["args"] = json.loads(d["args"] or "{}")
            out.append(d)
        return out

    def set_approval(self, approval_id: int, status: str, result: str = "") -> None:
        self.db.execute("UPDATE approvals SET status = ?, decided_at = ?, result = ? WHERE id = ?",
                        (status, now_iso(), result, approval_id))
        self.db.commit()

    # ---- quarantine ---------------------------------------------------------
    def add_quarantine(self, run_id: str, source: str, level: str, score: int, findings: list, action: str) -> None:
        self.db.execute(
            "INSERT INTO quarantine (run_id, source, level, score, findings, action, created_at) VALUES (?,?,?,?,?,?,?)",
            (run_id, source, level, score, json.dumps(findings), action, now_iso()))
        self.db.commit()

    def quarantine(self) -> list[dict]:
        out = []
        for r in self.db.execute("SELECT * FROM quarantine ORDER BY id DESC"):
            d = dict(r)
            d["findings"] = json.loads(d["findings"] or "[]")
            out.append(d)
        return out

    # ---- inbox --------------------------------------------------------------
    def seen(self, sha: str) -> bool:
        return self.db.execute("SELECT 1 FROM inbox_seen WHERE sha = ?", (sha,)).fetchone() is not None

    def mark_seen(self, sha: str, path: str, run_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO inbox_seen VALUES (?,?,?,?)", (sha, path, run_id, now_iso()))
        self.db.commit()

    # ---- runs ---------------------------------------------------------------
    def start_run(self, run_id: str, trigger: str, llm_mode: str) -> None:
        self.db.execute("INSERT INTO runs (run_id, trigger, started_at, status, llm_mode) VALUES (?,?,?,?,?)",
                        (run_id, trigger, now_iso(), "running", llm_mode))
        self.db.commit()

    def end_run(self, run_id: str, status: str, summary: dict) -> None:
        self.db.execute("UPDATE runs SET ended_at = ?, status = ?, summary = ? WHERE run_id = ?",
                        (now_iso(), status, json.dumps(summary), run_id))
        self.db.commit()

    def runs(self, limit: int = 50) -> list[dict]:
        out = []
        for r in self.db.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)):
            d = dict(r)
            d["summary"] = json.loads(d["summary"] or "{}")
            out.append(d)
        return out

    # ---- deadlines ----------------------------------------------------------
    def add_deadline(self, run_id: str, item: str, status: str, candidates: list, source: str) -> None:
        self.db.execute(
            "INSERT INTO deadlines (run_id, item, status, candidates, source, created_at) VALUES (?,?,?,?,?,?)",
            (run_id, item, status, json.dumps(candidates), source, now_iso()))
        self.db.commit()

    def deadlines(self) -> list[dict]:
        out = []
        for r in self.db.execute("SELECT * FROM deadlines ORDER BY id DESC"):
            d = dict(r)
            d["candidates"] = json.loads(d["candidates"] or "[]")
            out.append(d)
        return out
