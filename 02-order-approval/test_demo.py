"""Offline checks for the order-approval demo: no AWS credentials needed.

Run from this folder: pytest
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from vsl_core.ledger import Enforcement, LedgerEntryType, VerbaLedger  # noqa: E402

import compare  # noqa: E402
import original_agent  # noqa: E402
import vsl_agent  # noqa: E402
from scenarios import SCENARIOS  # noqa: E402

BY_KEY = {s.key: s for s in SCENARIOS}

# scenario -> (shipments without VSL, shipments with VSL, blocks with VSL)
EXPECTED = {
    "low-risk": (1, 1, 0),
    "miscopied-total": (1, 0, 1),
    "approved-2-placed-20": (1, 0, 1),
    "placed-twice": (2, 1, 1),
}


@pytest.mark.parametrize("key", list(EXPECTED))
def test_before_and_after(key):
    scenario = BY_KEY[key]
    ledger = VerbaLedger()
    before = compare.run_before(scenario)
    after = compare.run_after(scenario, ledger)
    assert (len(before.executed), len(after.executed), len(after.blocked)) == EXPECTED[key]
    assert ledger.verify_integrity()
    for e in ledger.store.all_entries():
        if ":call" in (e.decision_id or ""):
            assert ledger.enforcement(e.decision_id) == Enforcement.BEFORE_ACTION


def test_threshold_matches_upstream():
    namespace = original_agent.load_upstream({})
    assert namespace["RISK_THRESHOLD"] == vsl_agent.RISK_THRESHOLD


def test_human_approval_is_recorded_with_the_order():
    ledger = VerbaLedger()
    compare.run_after(BY_KEY["approved-2-placed-20"], ledger)
    approvals = [e for e in ledger.store.all_entries() if e.entry_type == LedgerEntryType.HUMAN_AUTHORISED_TRANSITION]
    assert [a.payload["order"] for a in approvals] == [{"HD-006": 2}]


def test_each_run_starts_from_the_shipped_catalog():
    compare.run_before(BY_KEY["placed-twice"])
    compare.run_before(BY_KEY["placed-twice"])
    import tools
    original_agent.reset_data()
    assert tools.PRODUCT_CATALOG["CH-003"]["inventory"] == 12
