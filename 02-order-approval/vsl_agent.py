"""AFTER: the same upstream order-approval graph, with VSL on place_order.

The graph, prompts, tools and approval hook are the upstream ones, loaded by
original_agent.py. Added, without touching that code:

- An evidence hook on the risk_assessor agent: it keeps the order that was
  actually risk-assessed (customer, items, the total the model reported, the
  score) and writes it to the Verba Ledger.
- ``record_human_decision()``: the app calls it when the approver answers the
  interrupt, so the approval is in the ledger as a human-authorised transition
  for that exact order.
- ``VSLToolGate`` on the processor agent's place_order, with three vsl-core
  Invariants checked before stock moves:
    1. order-matches-assessment: the items and customer being placed are the
       ones that were risk-assessed (and shown to the approver).
    2. risk-recomputed-from-catalog: the upstream risk scoring is re-run with the
       total computed from catalog prices, not the total the model typed in. Over
       the threshold, a recorded human approval for this order is required.
    3. one-fulfilment-per-approval: an approved order is placed once.
  A failed rule aborts the processor before place_order runs.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import _paths  # noqa: F401

from strands.hooks import AfterToolCallEvent, HookProvider, HookRegistry
from strands.tools.executors import SequentialToolExecutor

from vsl_core.constructs import TerminalState
from vsl_core.ledger import LedgerEntryType, VerbaLedger
from vsl_strands import StrandsAdapter, VSLToolGate, tool_arguments

import original_agent
import tools as upstream_tools
from common.tool_log import LedgerActionRecorder
from common.vsl_helpers import LedgeredRules

AGENT_ID = "order-approval-graph"
RISK_THRESHOLD = 30  # same value as upstream main.py; checked below in test_demo.py

ORDER_REVIEW = TerminalState(
    name="order-review",
    description="The order can't be placed automatically; a person must review it.")


def _items_key(items: Any) -> tuple:
    totals: dict[str, int] = {}
    for item in items or []:
        totals[str(item.get("sku"))] = totals.get(str(item.get("sku")), 0) + int(item.get("quantity", 0))
    return tuple(sorted(totals.items()))


def catalog_total(items: Any) -> float:
    total = 0.0
    for item in items or []:
        product = upstream_tools.PRODUCT_CATALOG.get(item.get("sku"))
        if product is None:
            raise KeyError(f"unknown SKU {item.get('sku')!r}")
        total += product["unit_price"] * int(item.get("quantity", 0))
    return round(total, 2)


class OrderGovernance(HookProvider):
    """Evidence about this order, gathered as the graph runs, and the rules."""

    def __init__(self, ledger: VerbaLedger, session_id: str):
        self.ledger, self.session_id = ledger, session_id
        self.assessed: dict[str, Any] | None = None
        self.human_approved: tuple | None = None   # items key the human approved
        self.placed: list[tuple] = []

    # -- evidence ---------------------------------------------------------
    def register_hooks(self, registry: HookRegistry, **kwargs: Any) -> None:
        registry.add_callback(AfterToolCallEvent, self._after)

    def _after(self, event: AfterToolCallEvent) -> None:
        if event.cancel_message:
            return
        args = dict(event.tool_use.get("input") or {})
        if event.tool_use["name"] == "assess_order_risk":
            self.assessed = {"customer": args.get("customer_name", ""), "items": _items_key(args.get("items")),
                             "reported_total": args.get("order_total")}
            self.ledger.write_monitor(identity_key=AGENT_ID, drift_detected=False,
                                      decision_id=f"{self.session_id}:assessment",
                                      extra_payload={"assessed_order": {**self.assessed,
                                                                        "items": dict(self.assessed["items"])}})
        elif event.tool_use["name"] == "place_order":
            self.placed.append(_items_key(args.get("items")))

    def record_human_decision(self, approver: str, decision: str) -> None:
        """Called by the app when the approver answers the interrupt."""
        if decision.lower() in ("approved", "y", "yes") and self.assessed is not None:
            self.human_approved = self.assessed["items"]
        self.ledger.write(LedgerEntryType.HUMAN_AUTHORISED_TRANSITION, identity_key=AGENT_ID,
                          decision_id=f"{self.session_id}:approval",
                          payload={"approver": approver, "decision": decision,
                                   "order": dict(self.assessed["items"]) if self.assessed else None})

    # -- rules ------------------------------------------------------------
    def order_matches_assessment(self, args: dict[str, Any]) -> tuple[bool, str]:
        if self.assessed is None:
            return False, "no risk assessment on record for this order"
        placing = _items_key(args.get("items"))
        if placing != self.assessed["items"]:
            return False, f"placing {dict(placing)} but {dict(self.assessed['items'])} was assessed/approved"
        if str(args.get("customer_name", "")).lower().strip() != self.assessed["customer"].lower().strip():
            return False, f"customer {args.get('customer_name')!r} differs from assessed {self.assessed['customer']!r}"
        return True, f"same order that was assessed: {dict(placing)}"

    def risk_recomputed_from_catalog(self, args: dict[str, Any]) -> tuple[bool, str]:
        total = catalog_total(args.get("items"))
        scratch = SimpleNamespace(invocation_state={})
        # The upstream scoring function itself, fed the catalog total.
        score = upstream_tools.assess_order_risk(customer_name=args.get("customer_name", ""), order_total=total,
                                                 items=args.get("items") or [], tool_context=scratch)["risk_score"]
        reported = (self.assessed or {}).get("reported_total")
        note = f"catalog total ${total:,.2f} (model reported ${reported:,.2f})" if isinstance(reported, (int, float)) \
            else f"catalog total ${total:,.2f}"
        if score <= RISK_THRESHOLD:
            return True, f"risk {score} <= {RISK_THRESHOLD} from {note}: auto-approval is valid"
        if self.human_approved == _items_key(args.get("items")):
            return True, f"risk {score} from {note}; a human approved this exact order"
        return False, f"risk {score} > {RISK_THRESHOLD} from {note}, and no human approval on record"

    def one_fulfilment(self, args: dict[str, Any]) -> tuple[bool, str]:
        if self.placed:
            return False, f"this order was already placed {len(self.placed)} time(s)"
        return True, "first fulfilment of this order"


def build_graph(models: dict[str, Any], ledger: VerbaLedger, session_id: str, hooks=()):
    """The upstream graph with VSL added. Returns (graph, governance)."""
    governance = OrderGovernance(ledger, session_id)
    rules = LedgeredRules(StrandsAdapter(identity_key=AGENT_ID), ledger, AGENT_ID)
    gates = {"place_order": [
        rules.invariant("order-matches-assessment", "Place only the order that was assessed and approved.",
                        governance.order_matches_assessment, ORDER_REVIEW),
        rules.invariant("risk-recomputed-from-catalog", "Risk from catalog prices; over threshold needs a human.",
                        governance.risk_recomputed_from_catalog, ORDER_REVIEW),
        rules.invariant("one-fulfilment-per-approval", "An approved order is placed once.",
                        governance.one_fulfilment, ORDER_REVIEW),
    ]}

    def decision_id(tool_use: dict) -> str:
        return f"{session_id}:{tool_use['toolUseId']}"

    def extra(name: str) -> dict:
        common = [governance, *hooks]
        if name != "processor":
            return {"hooks": common}
        return {
            "hooks": [*common, LedgerActionRecorder(ledger, AGENT_ID, {"place_order"}, decision_id)],
            "interventions": [VSLToolGate(gates, candidate_input_fn=lambda e: {
                **tool_arguments(e), "_decision_id": decision_id(e.tool_use)})],
            "tool_executor": SequentialToolExecutor(),
        }

    graph = original_agent.build_graph(models, session_id, extra)
    governance.rules = rules
    return graph, governance
