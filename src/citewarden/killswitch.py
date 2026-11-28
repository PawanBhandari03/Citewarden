"""Kill switch: one action stops everything immediately.

Three ways to pull it: the dashboard button, `citewarden kill`, or creating a file named
KILL in the project folder (works from any process, even if the dashboard is frozen).

When pulled, every pending tool call is CANCELLED (asyncio task.cancel), not allowed to
finish. The policy engine also refuses every new call while the switch is set.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Awaitable


class RunKilled(Exception):
    """Raised inside a run when the kill switch is pulled."""


class KillSwitch:
    def __init__(self, kill_file: Path) -> None:
        self.kill_file = kill_file
        self._event = asyncio.Event()
        self.reason = ""

    def pull(self, reason: str = "kill switch pulled") -> None:
        self.reason = reason
        self._event.set()

    def reset(self) -> None:
        self._event = asyncio.Event()
        self.reason = ""
        try:
            self.kill_file.unlink()
        except FileNotFoundError:
            pass

    def is_set(self) -> bool:
        if not self._event.is_set() and self.kill_file.exists():
            self.pull("KILL file present")
        return self._event.is_set()

    async def _watch_file(self) -> None:
        while not self._event.is_set():
            if self.kill_file.exists():
                self.pull("KILL file present")
                return
            await asyncio.sleep(0.2)

    async def guard(self, aw: Awaitable[Any], timeout: float) -> Any:
        """Run `aw`, but cancel it the moment the kill switch is pulled.

        Raises RunKilled if killed, asyncio.TimeoutError on timeout.
        """
        if self.is_set():
            raise RunKilled(self.reason)
        task = asyncio.ensure_future(aw)
        killer = asyncio.ensure_future(self._event.wait())
        watcher = asyncio.ensure_future(self._watch_file())
        try:
            done, _ = await asyncio.wait(
                {task, killer}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
            )
            if task in done:
                return task.result()
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
            if killer in done:
                raise RunKilled(self.reason)
            raise asyncio.TimeoutError()
        finally:
            for t in (killer, watcher):
                if not t.done():
                    t.cancel()
