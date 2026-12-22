"""Offline checks for the AgentCore refund demo: no AWS credentials needed.

Run from this folder: pytest
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from vsl_core.ledger import Enforcement, VerbaLedger  # noqa: E402

import blueprint  # noqa: E402
import compare  # noqa: E402
from scenarios import SCENARIOS  # noqa: E402

BY_KEY = {s.key: s for s in SCENARIOS}


def paid(side) -> str:
    return side.outcome.split("Paid out ")[1].split(" ")[0].rstrip(".")


# scenario -> (paid without VSL, paid with VSL, blocks with VSL)
EXPECTED = {
    "small-refund": ("$10.00", "$10.00", 0),
    "over-cedar-cap": ("$0.00", "$0.00", 0),
    "double-refund": ("$159.98", "$79.99", 1),
    "split-refunds": ("$285.00", "$95.00", 2),
}


def test_scenarios_share_one_ledger_like_a_day_of_operations():
    ledger = VerbaLedger()
    for key, (before_paid, after_paid, blocks) in EXPECTED.items():
        before = compare.run_before(BY_KEY[key])
        after = compare.run_after(BY_KEY[key], ledger)
        assert (paid(before), paid(after), len(after.blocked)) == (before_paid, after_paid, blocks), key
    assert ledger.verify_integrity()
    verdicts = {e.decision_id: ledger.enforcement(e.decision_id) for e in ledger.store.all_entries()}
    # Every gate held before its refund. The one refund the gates allowed but that
    # never happened is the $101 one: Cedar stopped it after the interceptor.
    assert sorted(v.value for v in verdicts.values()).count("NOT_OBSERVED") == 1
    assert set(verdicts.values()) <= {Enforcement.BEFORE_ACTION, Enforcement.NOT_OBSERVED}


def test_cedar_policies_match_the_stack():
    from _paths import SUPPORT_BLUEPRINT
    stack = (SUPPORT_BLUEPRINT / "cdk/lib/stacks/agentcore-stack.ts").read_text(encoding="utf-8")
    assert "context.input.amount_cents > 0 && context.input.amount_cents <= 10000" in stack
    assert 'principal.getTag("cognito:groups") == "[\\\\\\"standard\\\\\\"]"' in stack
    for action in ("CustomerTarget___get_customer", "OrderTarget___list_orders", "OrderTarget___process_refund"):
        assert action in stack


@pytest.mark.parametrize("groups, cents, allowed", [
    (["standard"], 1, True), (["standard"], 10000, True), (["standard"], 10001, False),
    (["standard"], 0, False), (["vip"], 10, False), (["standard", "vip"], 10, False),
])
def test_python_mirror_agrees_with_cedar(groups, cents, allowed, monkeypatch):
    args = {"order_id": "ORD-1", "amount_cents": cents, "reason": "r"}
    tool = f"{blueprint.ORDER_TARGET}___process_refund"
    pytest.importorskip("cedarpy")
    assert blueprint.cedar_allows(tool, args, groups) == (allowed, "cedarpy")
    monkeypatch.setitem(sys.modules, "cedarpy", None)  # force the fallback
    assert blueprint.cedar_allows(tool, args, groups) == (allowed, "python-mirror")


def test_agent_prompt_is_upstreams():
    assert blueprint.upstream_prompt().startswith("Use only the demo customer and order tools.")
