"""The kill switch cancels pending calls; it does not wait for them to finish."""

import asyncio
import time

import pytest

from citewarden import sources
from citewarden.agent import Agent
from citewarden.killswitch import KillSwitch, RunKilled
from citewarden.trace import read_trace


async def test_guard_cancels_a_pending_call(tmp_path):
    ks = KillSwitch(tmp_path / "KILL")
    finished = False

    async def slow():
        nonlocal finished
        await asyncio.sleep(10)
        finished = True

    asyncio.get_running_loop().call_later(0.2, ks.pull, "test")
    t0 = time.monotonic()
    with pytest.raises(RunKilled):
        await ks.guard(slow(), timeout=30)
    assert time.monotonic() - t0 < 1.0
    await asyncio.sleep(0.05)
    assert finished is False  # the call was cancelled, not completed


async def test_kill_file_from_another_process(tmp_path):
    ks = KillSwitch(tmp_path / "KILL")
    asyncio.get_running_loop().call_later(0.2, (tmp_path / "KILL").write_text, "x")
    with pytest.raises(RunKilled):
        await ks.guard(asyncio.sleep(10), timeout=30)


async def test_full_run_killed_mid_call(project, monkeypatch):
    async def slow_search(http, query, max_results=8):
        await asyncio.sleep(30)
        return []

    monkeypatch.setattr(sources, "arxiv_search", slow_search)
    agent = Agent(project)
    asyncio.get_running_loop().call_later(0.5, agent.kill.pull, "test: kill mid-run")
    t0 = time.monotonic()
    res = await agent.run("test")
    assert res["status"] == "killed"
    assert time.monotonic() - t0 < 5
    events = read_trace(project.traces_dir / f"{res['run_id']}.jsonl")
    kinds = [e["kind"] for e in events]
    assert "tool.cancelled" in kinds
    cancelled = next(e for e in events if e["kind"] == "tool.cancelled")
    assert cancelled["tool"] == "arxiv.search"
    # nothing ran after the kill
    after = kinds[kinds.index("tool.cancelled") + 1:]
    assert "tool.call" not in after
