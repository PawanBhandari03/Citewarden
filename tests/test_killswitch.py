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


async def test_kill_latches_against_automatic_triggers(project):
    """After a kill, the scheduler / inbox watcher cannot start a run; only a human can resume."""
    agent = Agent(project)
    project.kill_file.write_text("killed from CLI\n", encoding="utf-8")
    for trigger in ("schedule", "inbox:alert.eml"):
        res = await agent.run(trigger)
        assert res["status"] == "refused_killed" and res["run_id"] is None
        assert project.kill_file.exists()          # the latch is NOT cleared by automation
    assert not list(project.traces_dir.glob("run-*.jsonl"))  # no run happened at all
    res = await agent.run("dashboard")             # a human pressing Run now clears it, logged
    assert res["status"] == "completed"
    assert not project.kill_file.exists()
    kinds = [e["kind"] for e in read_trace(project.traces_dir / f"{res['run_id']}.jsonl")]
    assert "kill.cleared" in kinds


async def test_human_actions_are_measured_from_the_trace(project):
    agent = Agent(project)
    res = await agent.run("test")
    events = read_trace(project.traces_dir / f"{res['run_id']}.jsonl")
    assert res["human_actions_during_run"] == sum(1 for e in events if e["kind"] in ("approval.granted", "human.input"))
    assert res["approvals_queued"] == sum(1 for e in events if e["kind"] == "approval.requested")
