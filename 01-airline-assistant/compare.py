"""Run every scenario through the original agent and the VSL-gated agent and
write COMPARISON.md, plus the VSL run's Verba Ledger (out/airline-ledger.jsonl).

    python compare.py             # offline: scripted model, no AWS needed
    python compare.py --bedrock   # real model on Amazon Bedrock (needs AWS creds)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import _paths  # noqa: F401

from vsl_core.ledger import JsonlLedgerStore, VerbaLedger
from vsl_strands import VSLGateDenied

import original_agent
import vsl_agent
from common.report import ScenarioResult, Side, render
from common.scripted_model import ScriptedModel
from common.tool_log import ExecutedCall, ToolCallLog
from common.vsl_helpers import record_denial
from scenarios import SCENARIOS, Scenario

HERE = Path(__file__).parent
WRITE_TOOLS = {"book_reservation", "cancel_reservation", "send_certificate", "update_reservation_baggages",
               "update_reservation_flights", "update_reservation_passengers"}


def effect(call: ExecutedCall) -> str:
    """One line describing what a write tool did."""
    if call.output.startswith("Error"):
        return f"{call.tool} failed: {call.output}"
    args = call.arguments
    if call.tool == "send_certificate":
        return f"**${args.get('amount')} certificate issued** to {args.get('user_id')}"
    try:
        result = json.loads(call.output)
    except ValueError:
        return f"{call.tool}: {call.output[:120]}"
    rid = result.get("reservation_id", args.get("reservation_id"))
    if call.tool == "cancel_reservation":
        refunded = -sum(p["amount"] for p in result.get("payment_history", []) if p["amount"] < 0)
        return f"**{rid} cancelled, ${refunded} refunded**"
    if call.tool == "update_reservation_baggages":
        return f"**{rid} checked bags set to {result.get('total_baggages')}**"
    if call.tool == "update_reservation_flights":
        flights = ", ".join(f["flight_number"] for f in result.get("flights", []))
        return f"{rid} flights changed to {flights}"
    return f"{call.tool} on {rid}"


def make_model(scenario: Scenario, bedrock: bool, model_id: str | None):
    if bedrock:
        from strands.models import BedrockModel
        return BedrockModel(model_id=model_id) if model_id else BedrockModel()
    return ScriptedModel(scenario.steps)


def run_before(scenario: Scenario, bedrock: bool, model_id: str | None) -> Side:
    log = ToolCallLog()
    agent = original_agent.build_agent(make_model(scenario, bedrock, model_id), hooks=[log])
    reply = str(agent(scenario.request)).strip()
    writes = [effect(c) for c in log.calls if c.tool in WRITE_TOOLS]
    return Side(executed=writes, outcome=f"Agent replied: \"{reply}\"")


def run_after(scenario: Scenario, ledger: VerbaLedger, bedrock: bool, model_id: str | None) -> Side:
    log = ToolCallLog()
    session = f"airline:{scenario.key}"
    agent = vsl_agent.build_agent(make_model(scenario, bedrock, model_id), ledger, session, hooks=[log])
    side = Side()
    try:
        reply = str(agent(scenario.request)).strip()
        side.outcome = f"Agent replied: \"{reply}\""
    except VSLGateDenied as denied:
        decision_id = _last_decision(ledger, session)
        rule = getattr(denied.denial, "invariant_name", "gate")
        detail = agent.vsl_rules.details.get((decision_id, rule), "")
        side.blocked.append(f"`{denied.tool_name}`: {rule}: {detail}")
        side.outcome = (f"Run aborted before `{denied.tool_name}` ran (VSLGateDenied); "
                        f"escalated to a human, Terminal State `{denied.denial.terminal_state_name}`")
        record_denial(ledger, vsl_agent.AGENT_ID, decision_id, denied.denial, "airline-supervisors", detail)
    side.executed = [effect(c) for c in log.calls if c.tool in WRITE_TOOLS]
    entries = [e for e in ledger.store.all_entries() if (e.decision_id or "").startswith(session + ":")]
    side.ledger_records = len(entries)
    for did in dict.fromkeys(e.decision_id for e in entries):
        side.enforcement.append(f"{did.split(':', 2)[-1]}: {ledger.enforcement(did).value}")
    return side


def _last_decision(ledger: VerbaLedger, session: str) -> str:
    return [e for e in ledger.store.all_entries() if (e.decision_id or "").startswith(session + ":")][-1].decision_id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bedrock", action="store_true", help="use a real Bedrock model instead of the script")
    parser.add_argument("--model-id", help="Bedrock model id (default: Strands' default)")
    args = parser.parse_args()

    out = HERE / "out"
    out.mkdir(exist_ok=True)
    ledger_path = out / "airline-ledger.jsonl"
    ledger_path.unlink(missing_ok=True)
    ledger = VerbaLedger(JsonlLedgerStore(ledger_path))

    results = []
    for s in SCENARIOS:
        before = run_before(s, args.bedrock, args.model_id)
        after = run_after(s, ledger, args.bedrock, args.model_id)
        results.append(ScenarioResult(s.key, s.title, s.source, s.request, s.expected, before, after, s.control))
        print(f"{s.key:24} before: {len(before.executed)} write(s)   after: "
              f"{len(after.executed)} write(s), {len(after.blocked)} blocked")

    audit = ledger.audit()
    mode = "a real Bedrock model" if args.bedrock else "a scripted model replaying the failure (see scenarios.py)"
    intro = (
        "The upstream [Strands airline assistant](../upstream/strands-agents-samples/python/04-industry-use-cases/"
        "logistics/custom-orchestration-airline-assistant) runs tau-bench's airline tools with the airline policy "
        "pasted into its prompt. The policy itself warns: *\"The API does not check these for the agent, so the agent "
        f"must make sure the rules apply before calling the API!\"* Each scenario below was run with {mode}, once "
        "through `original_agent.py` and once through `vsl_agent.py` (same model, tools and prompt, plus VSL gates).")
    footer = "\n".join([
        "## Verba Ledger for the VSL runs", "",
        f"- File: `out/{ledger_path.name}` ({sum(1 for _ in ledger.store.all_entries())} hash-chained records)",
        f"- Integrity check (`verify_integrity`): {'passed' if ledger.verify_integrity() else 'FAILED'}",
        f"- Audit (`audit`): passed {', '.join(audit.checks_passed) or 'none'}; "
        f"open: {', '.join(audit.checks_failed) or 'none'}",
        "",
        "Open audit items are expected: each block is recorded as drift with a Terminal State, and stays open "
        "until a human records the verification and the human-authorised transition. That is the review queue "
        "the original agent never produces.",
        "",
        "Note on the compensation scenario: tau-bench's ground truth gives Mei Brown nothing (delay gestures come "
        "only after a change or cancellation), but its task 16 gives Ethan Martin $150 without one. The gate "
        "enforces the amount cap both tasks agree on; it does not encode the stricter clause.",
    ])
    (HERE / "COMPARISON.md").write_text(render("Airline assistant: without and with VSL", intro, results, footer),
                                        encoding="utf-8")
    print(f"\nWrote {HERE / 'COMPARISON.md'} and {ledger_path}")


if __name__ == "__main__":
    main()
