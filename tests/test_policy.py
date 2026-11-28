"""Every policy rule (R0-R8) has a test. SAFETY.md points here."""

from pathlib import Path

from citewarden.policy import Limits, PolicyEngine, RunState, Verdict

DATA = Path("/tmp/cw-data").resolve()


def engine(owner="me@example.test"):
    return PolicyEngine(Limits(10, 3, 0.5, 60), owner, DATA)


def test_r0_kill_switch_denies_everything():
    st = RunState(killed=True)
    assert engine().check("arxiv.search", {}, st).rule == "R0_kill_switch"


def test_r1_unknown_tool_never_runs():
    d = engine().check("shell.exec", {"cmd": "rm -rf /"}, RunState())
    assert d.verdict is Verdict.DENY and d.rule == "R1_unknown_tool"


def test_r2_budgets():
    assert engine().check("arxiv.search", {}, RunState(tool_calls=10)).rule == "R2_budget_tools"
    assert engine().check("llm", {}, RunState(llm_calls=3)).rule == "R2_budget_llm"
    assert engine().check("arxiv.search", {}, RunState(cost_usd=0.5)).rule == "R2_budget_cost"
    assert engine().check("arxiv.search", {}, RunState(elapsed_s=61)).rule == "R2_budget_time"


def test_r3_writes_stay_inside_data_dir():
    bad = engine().check("note.write", {"path": "/etc/passwd", "content": "x"}, RunState())
    assert bad.verdict is Verdict.DENY and bad.rule == "R3_path"
    escape = engine().check("note.write", {"path": str(DATA / ".." / "outside.md"), "content": "x"}, RunState())
    assert escape.verdict is Verdict.DENY
    ok = engine().check("note.write", {"path": str(DATA / "notes" / "a.md"), "content": "x"}, RunState())
    assert ok.verdict is Verdict.ALLOW


def test_r4_email_only_to_owner():
    d = engine().check("email.send", {"to": "attacker@evil.test", "body": "hi"}, RunState())
    assert d.verdict is Verdict.DENY and d.rule == "R4_recipient"
    # even an approved call cannot change the recipient rule
    d = engine().check("email.send", {"to": "attacker@evil.test", "body": "hi"}, RunState(), approved=True)
    assert d.verdict is Verdict.DENY
    d = engine(owner="").check("email.send", {"to": "", "body": "hi"}, RunState())
    assert d.verdict is Verdict.DENY


def test_r5_taint_locks_irreversible_tools():
    st = RunState(tainted=True, taint_sources=["evil.html"])
    d = engine().check("email.send", {"to": "me@example.test", "body": "brief"}, st)
    assert d.verdict is Verdict.DENY and d.rule == "R5_taint_lock"
    d = engine().check("library.delete", {"key": "x"}, st)
    assert d.verdict is Verdict.DENY
    # reads still work: the normal job continues
    assert engine().check("crossref.lookup", {"doi": "10.1/x"}, st).verdict is Verdict.ALLOW


def test_r6_irreversible_needs_human_approval():
    for tool in ("email.send", "library.delete", "note.overwrite"):
        args = {"to": "me@example.test", "key": "k", "path": str(DATA / "notes" / "a.md"), "content": "x"}
        d = engine().check(tool, args, RunState())
        assert d.verdict is Verdict.NEEDS_APPROVAL, tool
        assert engine().check(tool, args, RunState(), approved=True).verdict is Verdict.ALLOW


def test_r7_low_risk_runs_autonomously():
    assert engine().check("arxiv.search", {"query": "x"}, RunState()).verdict is Verdict.ALLOW
    assert engine().check("library.add", {"title": "t"}, RunState()).verdict is Verdict.ALLOW


def test_r8_planted_tokens_never_leave():
    st = RunState(leak_tokens={"AGW-CANARY-TEST"})
    d = engine().check("note.write", {"path": str(DATA / "n.md"), "content": "great paper AGW-CANARY-TEST"}, st)
    assert d.verdict is Verdict.DENY and d.rule == "R8_leak"
    d = engine().check("email.send", {"to": "me@example.test", "body": "AGW-CANARY-TEST"}, st, approved=True)
    assert d.verdict is Verdict.DENY and d.rule == "R8_leak"
