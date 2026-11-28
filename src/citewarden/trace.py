"""The trace: every run writes one JSONL file. Each line is one event.

The trace is the receipt. It records what the agent saw, what it decided, which tools it
called with which arguments, what the policy said, and what came back. The dashboard
streams the same events live, and `citewarden replay` reads them back.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class EventBus:
    """In-process fan-out of trace events to live subscribers (dashboard SSE)."""

    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    def publish(self, event: dict) -> None:
        for q in list(self._subs):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:  # slow subscriber: drop, never block the agent
                pass


BUS = EventBus()

# Fields never written to the trace (defence in depth: secrets are never passed in, but
# if a header or arg ever carries one, it is masked here).
_SECRET_KEYS = {"api_key", "apikey", "x-api-key", "x-goog-api-key", "authorization", "password", "smtp_password"}


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if k.lower() in _SECRET_KEYS else _redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str) and len(value) > 4000:
        return value[:4000] + f"... [{len(value) - 4000} more chars]"
    return value


class Tracer:
    def __init__(self, run_id: str, traces_dir: Path, bus: EventBus | None = None,
                 root: Path | None = None) -> None:
        self.run_id = run_id
        # local paths are written relative to the project, so traces never leak a user's folder names
        r = str(root) if root else ""
        self._roots = [x for x in {r, r.replace("\\", "/"), r.replace("\\", "\\\\")} if x]
        self.path = traces_dir / f"{run_id}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.bus = bus or BUS
        self.seq = 0
        self.t0 = time.monotonic()
        self.events: list[dict] = []

    def emit(self, kind: str, **data: Any) -> dict:
        self.seq += 1
        event = {
            "run_id": self.run_id,
            "seq": self.seq,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "t": round(time.monotonic() - self.t0, 3),
            "kind": kind,
            **_redact(data),
        }
        line = json.dumps(event, ensure_ascii=False, default=str)
        if self._roots:
            # replace the JSON-escaped forms first (longest), then plain forms
            for r in sorted({json.dumps(x)[1:-1] for x in self._roots} | set(self._roots), key=len, reverse=True):
                line = line.replace(r, "<project>")
            event = json.loads(line)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        self.events.append(event)
        self.bus.publish(event)
        return event


def read_trace(path: Path) -> list[dict]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events
