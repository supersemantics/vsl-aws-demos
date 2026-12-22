"""AFTER, agent side: the upstream agent, unchanged, behind a gateway that has
the VSL interceptor (vsl_interceptor.py) attached.

Nothing in the agent changes. That is the point of gating at the gateway:
whatever calls it (this Strands agent, LangGraph, a plain MCP client) is held
to the same rules, and the decisions land in one Verba Ledger.

Caveat that matters for the demo: Strands' MCP client turns the gateway's
JSON-RPC error into an error tool result, so the refund never happens, but the
agent's run carries on and the model is told the tool failed. If the agent's
own code must learn about a denial, also run vsl-strands in the agent.
"""

from __future__ import annotations

import _paths  # noqa: F401

from vsl_core.ledger import VerbaLedger

import original_agent
import vsl_interceptor
from gateway import LocalGateway

PROMPT = original_agent.PROMPT
run_agent = original_agent.run_agent


def build_gateway(ledger: VerbaLedger, **kwargs) -> tuple[LocalGateway, vsl_interceptor.RefundGovernance]:
    gateway = LocalGateway(**kwargs)

    def order_total(order_id: str):
        order = gateway.orders.get(order_id)   # stand-in for the order service the interceptor would query
        return order["total"] if order else None

    interceptor, governance = vsl_interceptor.build_interceptor(ledger, order_total)
    gateway.interceptor = interceptor
    gateway.on_target_result = governance.on_target_result
    return gateway, governance
