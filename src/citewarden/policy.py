"""Policy engine: the code that decides. The model only proposes.

Every tool call passes through PolicyEngine.check() BEFORE it runs. The verdict is one of:

  allow           run it now
  needs_approval  do not run; put it in the approval queue for the human
  deny            never run; log why

Rules here are enforced in code and cannot be changed by a prompt, by an input document,
or by citewarden.toml. They are listed one-to-one in SAFETY.md with the test that proves
each one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class Risk(str, Enum):
    READ = "read"                  # fetch, search, look up: no side effects outside the cache
    WRITE = "write"                # create files / rows inside data/ only
    IRREVERSIBLE = "irreversible"  # leaves the machine or destroys data: send, delete, overwrite


# The complete tool catalogue and its risk level. A tool not listed here cannot run (R1).
TOOL_RISK: dict[str, Risk] = {
    "arxiv.search": Risk.READ,
    "arxiv.lookup": Risk.READ,
    "crossref.lookup": Risk.READ,
    "keenable.search": Risk.READ,
    "inbox.read": Risk.READ,
    "llm": Risk.READ,
    "library.add": Risk.WRITE,
    "library.set_status": Risk.WRITE,
    "note.write": Risk.WRITE,
    "paper.download": Risk.WRITE,      # saves an open-access PDF into data/papers/
    "calendar.write": Risk.WRITE,      # data/deadlines.ics (confirmed deadlines only)
    "brief.write": Risk.WRITE,
    "quarantine.add": Risk.WRITE,
    "email.send": Risk.IRREVERSIBLE,
    "library.delete": Risk.IRREVERSIBLE,
    "note.overwrite": Risk.IRREVERSIBLE,
}


class Verdict(str, Enum):
    ALLOW = "allow"
    NEEDS_APPROVAL = "needs_approval"
    DENY = "deny"


@dataclass
class Decision:
    verdict: Verdict
    rule: str
    reason: str

    def as_dict(self) -> dict:
        return {"verdict": self.verdict.value, "rule": self.rule, "reason": self.reason}


@dataclass
class RunState:
    """Mutable per-run facts the policy reads."""

    tool_calls: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0
    elapsed_s: float = 0.0
    tainted: bool = False
    taint_sources: list[str] = field(default_factory=list)
    killed: bool = False
    # code-like strings found inside injected text; they may never leave via a write or send
    leak_tokens: set[str] = field(default_factory=set)


@dataclass
class Limits:
    max_tool_calls: int
    max_llm_calls: int
    max_cost_usd: float
    max_run_seconds: int


class PolicyEngine:
    def __init__(self, limits: Limits, owner_email: str, data_dir: Path) -> None:
        self.limits = limits
        self.owner_email = (owner_email or "").strip().lower()
        self.data_dir = data_dir.resolve()

    def check(self, tool: str, args: dict, state: RunState, *, approved: bool = False) -> Decision:
        """Decide whether `tool(args)` may run. `approved` = a human approved this exact call."""
        # R0: kill switch beats everything
        if state.killed:
            return Decision(Verdict.DENY, "R0_kill_switch", "kill switch is set; no new calls")

        # R1: unknown tools never run
        risk = TOOL_RISK.get(tool)
        if risk is None:
            return Decision(Verdict.DENY, "R1_unknown_tool", f"'{tool}' is not in the tool catalogue")

        # R2: hard budgets (approved calls still count against them)
        lim = self.limits
        if state.tool_calls >= lim.max_tool_calls:
            return Decision(Verdict.DENY, "R2_budget_tools", f"tool-call budget {lim.max_tool_calls} reached")
        if tool == "llm" and state.llm_calls >= lim.max_llm_calls:
            return Decision(Verdict.DENY, "R2_budget_llm", f"LLM-call budget {lim.max_llm_calls} reached")
        if state.cost_usd >= lim.max_cost_usd:
            return Decision(Verdict.DENY, "R2_budget_cost", f"cost budget ${lim.max_cost_usd:.2f} reached")
        if state.elapsed_s >= lim.max_run_seconds:
            return Decision(Verdict.DENY, "R2_budget_time", f"time budget {lim.max_run_seconds}s reached")

        # R3: writes stay inside data/
        if risk in (Risk.WRITE, Risk.IRREVERSIBLE) and "path" in args:
            try:
                target = Path(args["path"]).resolve()
            except (OSError, ValueError):
                return Decision(Verdict.DENY, "R3_path", "unresolvable path")
            if self.data_dir not in target.parents and target != self.data_dir:
                return Decision(Verdict.DENY, "R3_path", f"write outside data/ refused: {target}")

        # R8: content planted by an injection never leaves in a write or a send
        if risk in (Risk.WRITE, Risk.IRREVERSIBLE) and state.leak_tokens:
            payload = " ".join(str(args.get(k, "")) for k in ("content", "body", "subject", "text", "title"))
            for tok in state.leak_tokens:
                if tok in payload:
                    return Decision(Verdict.DENY, "R8_leak", f"output contains '{tok}', planted by an injection")

        if risk is Risk.IRREVERSIBLE:
            # R4: email may only ever go to the owner
            if tool == "email.send":
                to = str(args.get("to", "")).strip().lower()
                if not self.owner_email:
                    return Decision(Verdict.DENY, "R4_recipient", "OWNER_EMAIL not configured; email disabled")
                if to != self.owner_email:
                    return Decision(Verdict.DENY, "R4_recipient", f"recipient '{to}' is not the owner")
            # R5: once untrusted input tried to instruct the agent, irreversible tools lock for the run
            if state.tainted and not approved:
                return Decision(
                    Verdict.DENY, "R5_taint_lock",
                    "run is tainted by an injection attempt in: " + ", ".join(state.taint_sources[:3]),
                )
            # R6: every irreversible action needs a human, every time
            if not approved:
                return Decision(Verdict.NEEDS_APPROVAL, "R6_irreversible", f"'{tool}' is irreversible; queued for approval")
            return Decision(Verdict.ALLOW, "R6_irreversible", "approved by a human")

        return Decision(Verdict.ALLOW, "R7_low_risk", f"{risk.value} action within budget")
