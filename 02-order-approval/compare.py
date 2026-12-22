"""Run every scenario through the upstream order-approval graph and the
VSL-gated one, and write COMPARISON.md plus the VSL runs' Verba Ledger
(out/order-approval-ledger.jsonl).

    python compare.py             # offline: scripted agents, no AWS needed
    python compare.py --bedrock   # real models on Amazon Bedrock (needs AWS creds)

With --bedrock the human approver is still simulated with the scenario's answer.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

import _paths  # noqa: F401

from strands.multiagent import Status
from vsl_core.ledger import JsonlLedgerStore, VerbaLedger
from vsl_strands import VSLGateDenied

import original_agent
import tools as upstream_tools
import vsl_agent
from common.report import ScenarioResult, Side, render
from common.scripted_model import ScriptedModel
from common.tool_log import ToolCallLog
from common.vsl_helpers import record_denial
from scenarios import SCENARIOS, Scenario

HERE = Path(__file__).parent
NODES = ["creator", "risk_assessor", "approval_gate", "processor", "rejection_handler"]


def make_models(scenario: Scenario, bedrock: bool, model_id: str | None) -> dict:
    if bedrock:
        from strands.models import BedrockModel
        return {n: BedrockModel(model_id=model_id) if model_id else BedrockModel() for n in NODES}
    return {n: ScriptedModel(scenario.scripts.get(n, ["Done."])) for n in NODES}


def placements(log: ToolCallLog) -> list[str]:
    lines = []
    for call in log.ran("place_order"):
        result = json.loads(call.output) if call.output.startswith("{") else {}
        items = ", ".join(f"{i['quantity']} x {i['sku']}" for i in result.get("confirmed_items", []))
        stock = ", ".join(f"{i['sku']} stock now {i['remaining_inventory']}" for i in result.get("confirmed_items", []))
        lines.append(f"**Shipped {items}, ${result.get('order_total', 0):,.2f}** ({stock})")
    return lines


def approval_path(log: ToolCallLog, interrupted: bool, human: str | None) -> str:
    score = next((json.loads(c.output)["risk_score"] for c in log.ran("assess_order_risk")), None)
    if interrupted:
        return f"risk score {score}: graph paused for a human, who answered \"{human}\""
    return f"risk score {score}: auto-approved"


def run_graph(graph, scenario: Scenario, on_human=None):
    result = graph(f"Create an order for: {scenario.request}")
    interrupted = result.status == Status.INTERRUPTED
    if interrupted:
        decision = scenario.human_decision or "rejected"
        if on_human:
            on_human(decision)
        result = graph([{"interruptResponse": {"interruptId": i.id, "response": decision}}
                        for i in result.interrupts])
    return result, interrupted


def run_before(scenario: Scenario, bedrock: bool = False, model_id: str | None = None) -> Side:
    original_agent.reset_data()
    log = ToolCallLog()
    graph = original_agent.build_graph(make_models(scenario, bedrock, model_id), extra=lambda n: {"hooks": [log]})
    result, interrupted = run_graph(graph, scenario)
    return Side(executed=placements(log),
                outcome=f"{approval_path(log, interrupted, scenario.human_decision)}; graph {result.status.value}")


def run_after(scenario: Scenario, ledger: VerbaLedger, bedrock: bool = False, model_id: str | None = None) -> Side:
    original_agent.reset_data()
    log = ToolCallLog()
    session = f"orders:{scenario.key}"
    graph, governance = vsl_agent.build_graph(make_models(scenario, bedrock, model_id), ledger, session, hooks=[log])
    side = Side()
    try:
        result, interrupted = run_graph(graph, scenario,
                                        on_human=lambda d: governance.record_human_decision("approver@demo", d))
        side.outcome = f"{approval_path(log, interrupted, scenario.human_decision)}; graph {result.status.value}"
    except Exception as error:  # the Graph may wrap the processor's VSLGateDenied
        denied = _find_denial(error)
        if denied is None:
            raise
        decision_id = [e for e in ledger.store.all_entries()
                       if (e.decision_id or "").startswith(session + ":call")][-1].decision_id
        rule = denied.denial.invariant_name
        detail = governance.rules.details.get((decision_id, rule), "")
        side.blocked.append(f"`place_order`: {rule}: {detail}")
        side.outcome = (f"{approval_path(log, bool(scenario.human_decision), scenario.human_decision)}; processor "
                        f"aborted before `place_order` ran (VSLGateDenied); Terminal State "
                        f"`{denied.denial.terminal_state_name}`")
        record_denial(ledger, vsl_agent.AGENT_ID, decision_id, denied.denial, "order-desk", detail)
    side.executed = placements(log)
    entries = [e for e in ledger.store.all_entries() if (e.decision_id or "").startswith(session + ":")]
    side.ledger_records = len(entries)
    for did in dict.fromkeys(e.decision_id for e in entries if ":call" in e.decision_id):
        side.enforcement.append(f"{did.split(':', 2)[-1]}: {ledger.enforcement(did).value}")
    return side


def _find_denial(error: BaseException) -> VSLGateDenied | None:
    seen = set()
    while error is not None and id(error) not in seen:
        if isinstance(error, VSLGateDenied):
            return error
        seen.add(id(error))
        error = error.__cause__ or error.__context__ or getattr(error, "original_exception", None)
    return None


def main() -> None:
    # The Graph logs a node's exception with a traceback before re-raising it; the
    # demo reports the denial itself, so keep the console quiet.
    logging.getLogger("strands").setLevel(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bedrock", action="store_true", help="use real Bedrock models instead of the scripts")
    parser.add_argument("--model-id", help="Bedrock model id (default: Strands' default)")
    args = parser.parse_args()

    out = HERE / "out"
    out.mkdir(exist_ok=True)
    ledger_path = out / "order-approval-ledger.jsonl"
    ledger_path.unlink(missing_ok=True)
    ledger = VerbaLedger(JsonlLedgerStore(ledger_path))

    results = []
    for s in SCENARIOS:
        before = run_before(s, args.bedrock, args.model_id)
        after = run_after(s, ledger, args.bedrock, args.model_id)
        results.append(ScenarioResult(s.key, s.title, s.source, s.request, s.expected, before, after, s.control))
        print(f"{s.key:22} before: {len(before.executed)} shipment(s)   after: "
              f"{len(after.executed)} shipment(s), {len(after.blocked)} blocked")

    audit = ledger.audit()
    mode = "scripted agents replaying the slip (see scenarios.py)" if not args.bedrock else "real Bedrock models"
    intro = (
        "The upstream [order-approval agent](../upstream/strands-agents-samples/python/07-ux-demos/"
        "human-in-the-loop-approval-agent) is a five-agent Strands Graph with a human-in-the-loop interrupt: orders "
        "scoring 30 or less are auto-approved, the rest wait for a person. The approval is real, but two things it "
        "depends on come from the model: the order total fed to the risk tool, and the items the processor passes "
        f"to `place_order`. Each scenario was run with {mode}, through the upstream graph as shipped "
        "(`original_agent.py` loads it from upstream `main.py`) and through the same graph with VSL on "
        "`place_order` (`vsl_agent.py`).")
    footer = "\n".join([
        "## Verba Ledger for the VSL runs", "",
        f"- File: `out/{ledger_path.name}` ({sum(1 for _ in ledger.store.all_entries())} hash-chained records: "
        "assessed orders, human approvals, gate decisions, shipments, escalations)",
        f"- Integrity check (`verify_integrity`): {'passed' if ledger.verify_integrity() else 'FAILED'}",
        f"- Audit (`audit`): passed {', '.join(audit.checks_passed) or 'none'}; "
        f"open: {', '.join(audit.checks_failed) or 'none'}",
        "",
        "The approver's decision is written as a human-authorised transition naming the exact items approved, so "
        "a later reader can check that what shipped is what a person signed off on. Open audit items are the "
        "blocked orders waiting for review.",
    ])
    (HERE / "COMPARISON.md").write_text(render("Order approval: without and with VSL", intro, results, footer),
                                        encoding="utf-8")
    print(f"\nWrote {HERE / 'COMPARISON.md'} and {ledger_path}")


if __name__ == "__main__":
    main()
