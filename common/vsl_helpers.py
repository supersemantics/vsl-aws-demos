"""Small helpers the VSL-gated demo agents share.

``LedgeredRules`` turns plain policy checks into vsl-core Invariants whose rule
records its own decision in the Verba Ledger (with the reason in the payload)
before returning. vsl-core's adapters never write the ledger themselves, so the
demo does it here, explicitly.

``record_denial`` writes what vsl-core's audit expects after a block: a
PRE_NODE entry (the block and who it was escalated to) and, for an Invariant
with a Terminal State, the TERMINAL entry. ``ledger.audit()`` then lists the
human review the block is still owed.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from vsl_core.constructs import Invariant, TerminalState
from vsl_core.exceptions import InvariantViolation
from vsl_core.ledger import LedgerEntryType, VerbaLedger

# A check returns (holds, detail). detail is a one-line, human-readable reason.
Check = Callable[[dict[str, Any]], tuple[bool, str]]


class LedgeredRules:
    def __init__(self, adapter: Any, ledger: VerbaLedger, identity_key: str):
        self.adapter, self.ledger, self.identity_key = adapter, ledger, identity_key
        self.details: dict[tuple[str, str], str] = {}  # (decision_id, rule) -> detail

    def invariant(self, name: str, description: str, check: Check,
                  terminal: TerminalState | None = None):
        async def rule(candidate: dict[str, Any]) -> bool:
            decision_id = candidate["_decision_id"]
            try:
                holds, detail = check(candidate)
            except Exception as error:  # an unreadable input fails closed, with a reason
                holds, detail = False, f"could not evaluate: {error}"
            self.details[(decision_id, name)] = detail
            self.ledger.write_gate_decision(
                identity_key=self.identity_key, primitive_name=name, allowed=holds,
                decision_id=decision_id, extra_payload={"detail": detail},
            )
            return holds

        return self.adapter.compile_invariant(Invariant(
            name=name, description=description, rule=rule, on_violation=terminal))


def record_denial(ledger: VerbaLedger, identity_key: str, decision_id: str, denial: Any,
                  escalated_to: str, detail: str) -> None:
    ledger.write(LedgerEntryType.PRE_NODE, identity_key=identity_key, decision_id=decision_id,
                 payload={"escalated_to": escalated_to, "reason": denial.reason, "detail": detail})
    if isinstance(denial, InvariantViolation) and denial.terminal_state_name:
        ledger.write(LedgerEntryType.TERMINAL, identity_key=identity_key, decision_id=decision_id,
                     payload={"terminal_state": denial.terminal_state_name, "reason": denial.reason})
