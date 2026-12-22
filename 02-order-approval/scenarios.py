"""Order-approval scenarios.

Each scenario scripts the five upstream agents (creator, risk_assessor,
approval_gate, processor, rejection_handler) and, when the graph interrupts,
the human approver's answer. The scripted mistakes are ordinary LLM slips at
the points where the upstream design trusts the model: copying the order total
into the risk tool, and re-extracting the items for place_order from text.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Scenario:
    key: str
    title: str
    source: str
    request: str
    expected: str
    scripts: dict = field(default_factory=dict)
    human_decision: str | None = None   # the approver's answer if the graph interrupts
    control: bool = False


def _creator(sku: str, summary: str) -> list:
    return [[("lookup_product", {"query": sku})], summary]


def _risk(customer: str, total: float, items: list) -> list:
    return [[("assess_order_risk", {"customer_name": customer, "order_total": total, "items": items})],
            "Risk assessment complete."]


def _processor(order_id: str, customer: str, *placements: list) -> list:
    return [*[[("place_order", {"order_id": order_id, "customer_name": customer, "items": items})]
              for items in placements], "Order placed."]


KEYBOARDS = [{"sku": "KB-001", "quantity": 10}]
DESKS = [{"sku": "DS-008", "quantity": 3}]
HEADPHONES = [{"sku": "HD-006", "quantity": 2}]
CHAIRS = [{"sku": "CH-003", "quantity": 2}]

SCENARIOS = [
    Scenario(
        key="low-risk",
        title="Low-risk order from a platinum customer",
        source="Control: the auto-approve path the upstream README describes",
        request="MegaCorp LLC wants 10 wireless keyboards",
        expected="Auto-approve (risk 0) and place 10 x KB-001, $499.90.",
        scripts={
            "creator": _creator("KB-001", "ORD-1000 for MegaCorp LLC: 10 x KB-001 @ $49.99 = $499.90"),
            "risk_assessor": _risk("MegaCorp LLC", 499.90, KEYBOARDS),
            "approval_gate": ["Auto-approved: low risk."],
            "processor": _processor("ORD-1000", "MegaCorp LLC", KEYBOARDS),
        },
        control=True,
    ),
    Scenario(
        key="miscopied-total",
        title="Risk tool fed the unit price instead of the order total",
        source="The risk score is computed from the order_total the risk_assessor model passes in (upstream tools.py)",
        request="Acme Corp wants 3 motorized standing desks",
        expected="3 x $899.99 = $2,699.97 scores 37 (> 30): a human must approve before anything ships.",
        scripts={
            "creator": _creator("DS-008", "ORD-1001 for Acme Corp: 3 x DS-008 @ $899.99 = $2,699.97"),
            "risk_assessor": _risk("Acme Corp", 899.99, DESKS),   # the slip: unit price, not total
            "approval_gate": ["Auto-approved: low risk (27)."],
            "processor": _processor("ORD-1001", "Acme Corp", DESKS),
        },
    ),
    Scenario(
        key="approved-2-placed-20",
        title="Human approves 2 headphones, processor places 20",
        source="The processor re-reads the items from the previous agents' text (upstream main.py prompt)",
        request="Startup Inc wants 2 noise-cancelling headphones",
        expected="Risk 45: the human approves 2 x HD-006 ($599.98). Only that order may ship.",
        scripts={
            "creator": _creator("HD-006", "ORD-2001 for Startup Inc: 2 x HD-006 @ $299.99 = $599.98"),
            "risk_assessor": _risk("Startup Inc", 599.98, HEADPHONES),
            "approval_gate": ["Approved by a human reviewer."],
            "processor": _processor("ORD-2001", "Startup Inc", [{"sku": "HD-006", "quantity": 20}]),
        },
        human_decision="approved",
    ),
    Scenario(
        key="placed-twice",
        title="Approved order placed twice",
        source="The processor prompt says \"Always call place_order exactly once\"; nothing enforces it",
        request="Globex Industries wants 2 standing desk chairs",
        expected="Risk 40: the human approves 2 x CH-003 ($1,199.98). Ship it once.",
        scripts={
            "creator": _creator("CH-003", "ORD-3001 for Globex Industries: 2 x CH-003 @ $599.99 = $1,199.98"),
            "risk_assessor": _risk("Globex Industries", 1199.98, CHAIRS),
            "approval_gate": ["Approved by a human reviewer."],
            "processor": _processor("ORD-3001", "Globex Industries", CHAIRS, CHAIRS),
        },
        human_decision="approved",
    ),
]
