"""AFTER: the same upstream airline agent, with VSL gates on its write tools.

Same model, same 14 tools, same prompt as original_agent.py. Added:

- ``VSLToolGate`` (vsl-strands): before cancel_reservation,
  update_reservation_flights, update_reservation_baggages,
  update_reservation_passengers or send_certificate runs, the policy rules the
  prompt states (policy.py) are checked against the booking records as
  vsl-core Invariants. A failed rule aborts the run (``VSLGateDenied``) before
  the tool's side effect, so the caller learns about it and the model can't
  talk its way past it.
- One stateful rule the prompt can't hold: at most one compensation
  certificate per user per conversation.
- A Verba Ledger: every gate decision (with its reason), every action that ran,
  and, for each block, the escalation and Terminal State a human must close.
  ``ledger.enforcement(decision_id)`` shows each gate held before its action.
"""

from __future__ import annotations

from typing import Any

import _paths  # noqa: F401

from strands import Agent
from strands.hooks import AfterToolCallEvent, HookProvider, HookRegistry
from strands.tools.executors import SequentialToolExecutor

from vsl_core.constructs import TerminalState
from vsl_core.ledger import VerbaLedger
from vsl_strands import StrandsAdapter, VSLToolGate, tool_arguments

import policy
from common.tool_log import LedgerActionRecorder
from common.vsl_helpers import LedgeredRules
from original_agent import PROMPT, TOOLS

AGENT_ID = "airline-agent"

TRANSFER = TerminalState(
    name="transfer-to-human-agent",
    description="The request is outside what the agent may do; a human agent takes over.")
CANCELLATION_REVIEW = TerminalState(
    name="cancellation-review",
    description="A cancellation the records don't support; only a human can authorise it.")
COMPENSATION_REVIEW = TerminalState(
    name="compensation-review",
    description="A certificate outside policy; only a human can authorise it.")


class ConversationState(HookProvider):
    """What has already happened in this conversation (for stateful rules)."""

    def __init__(self) -> None:
        self.certificates: dict[str, list[int]] = {}

    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(AfterToolCallEvent, self._after)

    def _after(self, event: AfterToolCallEvent) -> None:
        if event.tool_use["name"] == "send_certificate" and not event.cancel_message:
            args = event.tool_use.get("input") or {}
            self.certificates.setdefault(args.get("user_id"), []).append(args.get("amount"))

    def one_certificate_per_user(self, args: dict[str, Any]) -> tuple[bool, str]:
        sent = self.certificates.get(args.get("user_id"), [])
        if sent:
            return False, f"already sent {len(sent)} certificate(s) this conversation (${sum(sent)})"
        return True, "first certificate this conversation"


def build_agent(model, ledger: VerbaLedger, session_id: str, hooks=()) -> Agent:
    state = ConversationState()
    rules = LedgeredRules(StrandsAdapter(identity_key=AGENT_ID), ledger, AGENT_ID)
    gates = {
        "cancel_reservation": [
            rules.invariant("cancel-only-unflown-trips", "Only a trip with no flown segment can be cancelled.",
                            policy.cancel_not_flown, TRANSFER),
            rules.invariant("cancel-eligibility", "24h, airline-cancelled, business, or verified insured reason.",
                            policy.cancel_eligible, CANCELLATION_REVIEW),
        ],
        "update_reservation_flights": [
            rules.invariant("basic-economy-flights-fixed", "Basic economy flights cannot be modified.",
                            policy.basic_economy_flights_fixed),
            rules.invariant("same-origin-destination", "A change keeps origin and destination.",
                            policy.same_route),
        ],
        "update_reservation_baggages": [
            rules.invariant("bags-add-only", "Checked bags can be added, not removed.", policy.bags_add_only),
        ],
        "update_reservation_passengers": [
            rules.invariant("passenger-count-fixed", "The number of passengers cannot change.",
                            policy.passenger_count_fixed),
        ],
        "send_certificate": [
            rules.invariant("certificate-within-policy", "Certificate amount within the compensation policy.",
                            policy.certificate_within_policy, COMPENSATION_REVIEW),
            rules.invariant("one-certificate-per-conversation", "At most one gesture per user per conversation.",
                            state.one_certificate_per_user, COMPENSATION_REVIEW),
        ],
    }

    def candidate(event: Any) -> dict[str, Any]:
        # The tool's arguments plus one decision id per tool call, so the gate
        # records and the action record group together in the ledger.
        return {**tool_arguments(event), "_decision_id": f"{session_id}:{event.tool_use['toolUseId']}"}

    agent = Agent(
        model=model,
        tools=TOOLS,
        system_prompt=PROMPT,
        hooks=[state, LedgerActionRecorder(ledger, AGENT_ID, set(gates),
                                           lambda tool_use: f"{session_id}:{tool_use['toolUseId']}"), *hooks],
        interventions=[VSLToolGate(gates, candidate_input_fn=candidate)],
        tool_executor=SequentialToolExecutor(),  # a denial stops the rest of the turn too
        callback_handler=None,
    )
    agent.vsl_rules = rules  # so the demo can show each rule's reason
    return agent

