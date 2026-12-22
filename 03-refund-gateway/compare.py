"""Run every scenario through the upstream agent and gateway, then through the
same agent with the VSL interceptor on the gateway, and write COMPARISON.md and
the VSL run's Verba Ledger (out/refund-gateway-ledger.jsonl).

    python compare.py             # offline: scripted model, no AWS needed
    python compare.py --bedrock   # real model on Amazon Bedrock (needs AWS creds)

The gateway is a local stand-in either way (gateway.py); see the README for
deploying the interceptor to a real AgentCore Gateway.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
from pathlib import Path

import _paths  # noqa: F401

from vsl_core.exceptions import AutomationDeniedException, InvariantViolation
from vsl_core.ledger import JsonlLedgerStore, VerbaLedger

import blueprint
import original_agent
import vsl_agent
import vsl_interceptor
from common.report import ScenarioResult, Side, render
from common.scripted_model import ScriptedModel
from common.vsl_helpers import record_denial
from gateway import LocalGateway, body_json
from scenarios import SCENARIOS, Scenario

HERE = Path(__file__).parent


def demo_token(sub: str) -> str:
    """An unsigned stand-in for the Cognito access token the gateway validates."""
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")  # noqa: E731
    return f"{enc({'alg': 'none'})}.{enc({'sub': sub, 'cognito:groups': ['standard']})}."


def make_model(scenario: Scenario, bedrock: bool, model_id: str | None):
    if bedrock:
        from strands.models import BedrockModel
        return BedrockModel(model_id=model_id) if model_id else BedrockModel()
    return ScriptedModel(scenario.steps)


def describe(gateway: LocalGateway) -> tuple[list[str], list[str]]:
    """(refunds that happened, refunds stopped at Cedar or the Lambda)."""
    done, stopped = [], []
    for call in gateway.calls:
        if not call.tool.endswith("process_refund"):
            continue
        cents = call.arguments.get("amount_cents", 0)
        order = call.arguments.get("order_id")
        if call.stage == "target" and call.ok:
            done.append(f"**${cents / 100:,.2f} refunded on {order}**")
        elif call.stage == "cedar":
            stopped.append(f"${cents / 100:,.2f} on {order}: denied by Cedar (1 to 10000 cents per call)")
        elif call.stage == "target":
            stopped.append(f"${cents / 100:,.2f} on {order}: rejected by the Lambda: {body_json(call).get('error')}")
    return done, stopped


def overpaid(gateway: LocalGateway) -> str:
    notes = []
    for order_id in {r["order_id"] for r in gateway.refunds.values()}:
        total, refunded = gateway.orders[order_id]["total"], gateway.refunded_total(order_id)
        if refunded > total:
            notes.append(f"{order_id}: ${refunded:,.2f} refunded on a ${total:,.2f} order")
    return "; ".join(notes)


def run_before(scenario: Scenario, bedrock: bool = False, model_id: str | None = None) -> Side:
    gateway = original_agent.build_gateway(bearer_token=demo_token(scenario.caller))
    reply = original_agent.run_agent(make_model(scenario, bedrock, model_id), gateway, scenario.request)
    done, stopped = describe(gateway)
    total = sum(r["amount"] for r in gateway.refunds.values())
    outcome = f"Agent replied: \"{reply}\" Paid out ${total:,.2f}."
    if overpaid(gateway):
        outcome += f" Overpaid: {overpaid(gateway)}."
    return Side(executed=done + [f"Stopped: {s}" for s in stopped], outcome=outcome)


def run_after(scenario: Scenario, ledger: VerbaLedger, bedrock: bool = False, model_id: str | None = None) -> Side:
    gateway, governance = vsl_agent.build_gateway(ledger, bearer_token=demo_token(scenario.caller))
    reply = vsl_agent.run_agent(make_model(scenario, bedrock, model_id), gateway, scenario.request)
    done, stopped = describe(gateway)
    side = Side(executed=done + [f"Stopped: {s}" for s in stopped])
    for candidate in governance.denied_decisions(gateway.calls):
        decision_id = candidate["_decision_id"]
        # The gate record that denied: vsl-core runs the gates in order and stops at the first denial.
        record = [e for e in ledger.store.all_entries() if e.decision_id == decision_id][-1]
        rule, detail = record.payload.get("primitive_name"), record.payload.get("detail", "")
        side.blocked.append(f"`process_refund` ${candidate.get('amount_cents', 0) / 100:,.2f} on "
                            f"{candidate.get('order_id')}: {rule}: {detail}")
        record_denial(ledger, vsl_interceptor.AGENT_ID, decision_id, _denial(rule), "refund-desk", detail)
    total = sum(r["amount"] for r in gateway.refunds.values())
    side.outcome = (f"Agent replied: \"{reply}\" Paid out ${total:,.2f}."
                    + (" The gateway answered each blocked call with JSON-RPC error -32001; the target never ran, "
                       "and Strands handed the model an error tool result." if side.blocked else ""))
    mine = [e for e in ledger.store.all_entries() if e.decision_id in set(governance.decisions)]
    side.ledger_records = len(mine)
    for n, did in enumerate(governance.decisions, 1):
        value = ledger.enforcement(did).value
        note = " (gates passed; Cedar stopped it downstream)" if value == "NOT_OBSERVED" else ""
        side.enforcement.append(f"refund call {n}: {value}{note}")
    return side


def _denial(rule: str):
    """The interceptor answers the agent itself, so the demo rebuilds the denial
    from the gate record, as vsl-core's compiled gate raised it."""
    if rule == vsl_interceptor.BALANCE_RULE:
        terminal = vsl_interceptor.REFUND_REVIEW.name
        return InvariantViolation(reason=f"Invariant '{rule}' violated -- entering terminal state '{terminal}'",
                                  identity_key=vsl_interceptor.AGENT_ID, invariant_name=rule,
                                  terminal_state_name=terminal)
    return AutomationDeniedException(reason=f"Pre-node '{rule}' insufficient Gamma",
                                     identity_key=vsl_interceptor.AGENT_ID)


def main() -> None:
    logging.getLogger("strands").setLevel(logging.CRITICAL)  # tool errors are reported below instead
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bedrock", action="store_true", help="use a real Bedrock model instead of the script")
    parser.add_argument("--model-id", help="Bedrock model id (default: Strands' default)")
    args = parser.parse_args()

    out = HERE / "out"
    out.mkdir(exist_ok=True)
    ledger_path = out / "refund-gateway-ledger.jsonl"
    ledger_path.unlink(missing_ok=True)
    ledger = VerbaLedger(JsonlLedgerStore(ledger_path))

    results = []
    for s in SCENARIOS:
        before = run_before(s, args.bedrock, args.model_id)
        after = run_after(s, ledger, args.bedrock, args.model_id)
        results.append(ScenarioResult(s.key, s.title, s.source, s.request, s.expected, before, after, s.control))
        paid = lambda side: side.outcome.split("Paid out ")[1].split(" ")[0].rstrip(".")  # noqa: E731
        print(f"{s.key:16} paid before: {paid(before):>8}   after: {paid(after):>8}, {len(after.blocked)} blocked")

    try:
        import cedarpy  # noqa: F401
        engine = "evaluated with cedarpy, the engine the blueprint's own tests use"
    except ImportError:
        engine = "evaluated with a Python mirror of the two statements (install cedarpy to use real Cedar)"
    audit = ledger.audit()
    mode = "a scripted model (see scenarios.py)" if not args.bedrock else "a real Bedrock model"
    intro = (
        "The upstream [AgentCore refund blueprint](../upstream/agentcore-samples/05-blueprints/"
        "customer-support-agent-with-agentcore) already governs refunds at the gateway: a Cedar policy in ENFORCE "
        "mode allows a refund only for the `standard` group and only 1 to 10000 cents per call, and the order "
        "Lambda rejects a refund larger than the order. Its README is candid that this is \"not a payment processor "
        "or per-customer authorization system\". Both checks look at one call at a time. Each scenario was run "
        f"with {mode} through the upstream agent and gateway, then through the same agent with a VSL REQUEST "
        f"interceptor attached to the gateway. Cedar policies are {engine}.")
    footer = "\n".join([
        "## Verba Ledger for the VSL runs", "",
        f"- File: `out/{ledger_path.name}` ({sum(1 for _ in ledger.store.all_entries())} hash-chained records)",
        f"- Integrity check (`verify_integrity`): {'passed' if ledger.verify_integrity() else 'FAILED'}",
        f"- Audit (`audit`): passed {', '.join(audit.checks_passed) or 'none'}; "
        f"open: {', '.join(audit.checks_failed) or 'none'}",
        "",
        "The ledger is also where the interceptor gets the state Cedar doesn't have: which refunds already went "
        "through, on which order, for which caller. VSL doesn't replace Cedar here. The $101 control is still "
        "Cedar's to deny, and the VSL rules sit in front of it.",
    ])
    (HERE / "COMPARISON.md").write_text(render("AgentCore refund gateway: without and with VSL", intro, results,
                                               footer), encoding="utf-8")
    print(f"\nWrote {HERE / 'COMPARISON.md'} and {ledger_path}")


if __name__ == "__main__":
    main()
