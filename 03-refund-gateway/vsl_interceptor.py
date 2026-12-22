"""AFTER: the blueprint's gateway with a VSL REQUEST interceptor in front.

This is the code you would package into the interceptor Lambda. The agent is
not changed at all: governance sits at the gateway, so any framework calling
it is gated the same way.

Two rules on ``process_refund``, checked before Cedar and before the order
Lambda runs:

- Invariant ``refund-within-unrefunded-balance``: this refund plus every refund
  already made on the order must not exceed the order total. Cedar checks each
  call on its own (1 to 10000 cents) and the Lambda checks the amount against
  the order total, also on its own, so neither can see a second refund.
- PreNode ``refund-daily-budget``: refunds a caller has made today must leave
  headroom in a daily budget. Its monitor returns remaining / amount (1.0 is
  break-even), and the gate needs more than the high-stakes threshold, 1.2.

The state both rules need (what was already refunded, by whom) is read from
the Verba Ledger, where each refund that went through is recorded. Lambda's
disk does not outlive the function, so in AWS that ledger is a hosted one
(``RemoteLedgerStore`` from vsl-core-ledger-client).
"""

from __future__ import annotations

import base64
import json
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

from vsl_core.constructs import PreNode, TerminalState
from vsl_core.ledger import VerbaLedger
from vsl_core.metrics import ROBUST_GAMMA_HIGH_STAKES_THRESHOLD, GammaEstimate

from vsl_agentcore import AgentCoreAdapter, GatewayToolCall, VSLGatewayInterceptor, tool_arguments

import _paths  # noqa: F401
from common.vsl_helpers import LedgeredRules

AGENT_ID = "support-refund-gateway"
DAILY_REFUND_BUDGET = 150.00
BALANCE_RULE = "refund-within-unrefunded-balance"
BUDGET_GATE = "refund-daily-budget"
REFUND_REVIEW = TerminalState(name="refund-review",
                              description="A refund the records don't support; a person must review it.")


def caller_from_headers(headers: dict | None) -> str:
    """The JWT subject. The gateway has already validated the token (inbound
    JWT authorizer), so the interceptor only reads the claim."""
    auth = (headers or {}).get("Authorization") or (headers or {}).get("authorization") or ""
    try:
        payload = auth.removeprefix("Bearer ").split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return str(claims.get("sub") or "unknown")
    except (IndexError, ValueError):
        return "unknown"


class RefundGovernance:
    def __init__(self, ledger: VerbaLedger, order_total: Callable[[str], float | None]):
        self.ledger, self.order_total = ledger, order_total
        self.pending: dict[Any, dict] = {}   # JSON-RPC request id -> what the gates saw
        self.decisions: list[str] = []       # every decision id this governance made
        self.rules = LedgeredRules(AgentCoreAdapter(identity_key=AGENT_ID), ledger, AGENT_ID)

    # -- what the ledger says already happened ----------------------------
    def _refunds(self) -> list[dict]:
        return [e.payload.get("refund", {}) for e in self.ledger.store.all_entries()
                if e.payload.get("action", {}).get("name") == "process_refund" and "refund" in e.payload]

    def refunded_on(self, order_id: str) -> int:
        return sum(r["amount_cents"] for r in self._refunds() if r.get("order_id") == order_id)

    def refunded_today_by(self, caller: str) -> int:
        today = date.today().isoformat()
        return sum(r["amount_cents"] for r in self._refunds() if r.get("caller") == caller and r.get("day") == today)

    # -- what the gates evaluate ------------------------------------------
    def candidate(self, call: GatewayToolCall) -> dict[str, Any]:
        candidate = {**tool_arguments(call), "_decision_id": f"refund:{uuid.uuid4()}",
                     "_caller": caller_from_headers(call.headers)}
        self.pending[call.request_id] = candidate
        self.decisions.append(candidate["_decision_id"])
        return candidate

    def within_balance(self, c: dict[str, Any]) -> tuple[bool, str]:
        cents, order_id = c.get("amount_cents"), c.get("order_id", "")
        total = self.order_total(order_id)
        if not isinstance(cents, int) or cents <= 0 or total is None:
            return False, f"unreadable refund for order {order_id!r}"
        total_cents, already = round(total * 100), self.refunded_on(order_id)
        if already + cents > total_cents:
            return False, (f"order {order_id} total ${total_cents / 100:,.2f}, already refunded "
                           f"${already / 100:,.2f}; ${cents / 100:,.2f} more would exceed it")
        return True, f"${(already + cents) / 100:,.2f} of ${total_cents / 100:,.2f} refunded after this"

    async def budget_headroom(self, c: dict[str, Any]) -> GammaEstimate:
        cents = c.get("amount_cents")
        remaining = DAILY_REFUND_BUDGET * 100 - self.refunded_today_by(c["_caller"])
        estimate = GammaEstimate(gamma_hat=remaining / cents if isinstance(cents, int) and cents > 0 else 0.0)
        ok = estimate.sufficient(ROBUST_GAMMA_HIGH_STAKES_THRESHOLD)
        detail = (f"{c['_caller']} has ${remaining / 100:,.2f} of ${DAILY_REFUND_BUDGET:,.2f} left today; "
                  f"${(cents or 0) / 100:,.2f} gives Gamma {estimate.gamma_hat:.2f} "
                  f"({'above' if ok else 'not above'} {ROBUST_GAMMA_HIGH_STAKES_THRESHOLD})")
        self.rules.details[(c["_decision_id"], BUDGET_GATE)] = detail
        self.ledger.write_gate_decision(identity_key=AGENT_ID, primitive_name=BUDGET_GATE, estimate=estimate,
                                        gamma_threshold=ROBUST_GAMMA_HIGH_STAKES_THRESHOLD,
                                        decision_id=c["_decision_id"], extra_payload={"detail": detail})
        return estimate

    # -- after the target ran (a RESPONSE interceptor's job in AWS) --------
    def denied_decisions(self, gateway_calls) -> list[dict]:
        """Candidates of the calls the interceptor stopped, in order."""
        reached = {e.decision_id for e in self.ledger.store.all_entries() if "action" in e.payload}
        return [c for c in self.pending.values() if c["_decision_id"] not in reached
                and self.ledger_denied(c["_decision_id"])]

    def ledger_denied(self, decision_id: str) -> bool:
        return any(e.decision_id == decision_id and e.payload.get("allowed") is False
                   for e in self.ledger.store.all_entries())

    def on_target_result(self, request_id: Any, tool: str, ok: bool) -> None:
        c = self.pending.get(request_id)
        if c is None or not ok or not tool.endswith("___process_refund"):
            return
        self.ledger.write_action(identity_key=AGENT_ID, action_name="process_refund", decision_id=c["_decision_id"],
                                 extra_payload={"refund": {"order_id": c.get("order_id"),
                                                           "amount_cents": c.get("amount_cents"),
                                                           "caller": c["_caller"],
                                                           "day": date.today().isoformat()}})


def build_interceptor(ledger: VerbaLedger, order_total: Callable[[str], float | None]):
    governance = RefundGovernance(ledger, order_total)
    adapter = AgentCoreAdapter(identity_key=AGENT_ID)
    gates = [
        governance.rules.invariant(BALANCE_RULE, "Refunds on an order never exceed its total.",
                                   governance.within_balance, REFUND_REVIEW),
        adapter.compile_pre_node(PreNode(
            name=BUDGET_GATE, description="Refunds must leave headroom in the caller's daily budget.",
            monitor=governance.budget_headroom, gamma_threshold=ROBUST_GAMMA_HIGH_STAKES_THRESHOLD)),
    ]
    interceptor = VSLGatewayInterceptor({"process_refund": gates}, candidate_input_fn=governance.candidate)
    return interceptor, governance
