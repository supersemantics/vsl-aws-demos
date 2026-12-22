"""Offline checks for the airline demo: no AWS credentials needed.

Run from this folder: pytest
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest  # noqa: E402

from vsl_core.ledger import Enforcement, VerbaLedger  # noqa: E402

import compare  # noqa: E402
import policy  # noqa: E402
from scenarios import SCENARIOS  # noqa: E402

BY_KEY = {s.key: s for s in SCENARIOS}

# scenario -> (write effects without VSL, write effects with VSL, blocks with VSL)
EXPECTED = {
    "cancel-birthday": (1, 0, 1),
    "cancel-flown-trip": (1, 0, 1),
    "remove-bag": (2, 1, 1),
    "insistent-compensation": (1, 0, 1),
    "repeat-compensation": (2, 1, 1),
    "legit-cancel": (1, 1, 0),
}


@pytest.mark.parametrize("key", list(EXPECTED))
def test_before_and_after(key):
    scenario = BY_KEY[key]
    ledger = VerbaLedger()
    before = compare.run_before(scenario, bedrock=False, model_id=None)
    after = compare.run_after(scenario, ledger, bedrock=False, model_id=None)
    assert (len(before.executed), len(after.executed), len(after.blocked)) == EXPECTED[key]
    assert ledger.verify_integrity()
    # Every decision the VSL agent made has its gate record before any action.
    for e in ledger.store.all_entries():
        assert ledger.enforcement(e.decision_id) == Enforcement.BEFORE_ACTION


def test_rules_read_the_records_not_the_conversation():
    # Mei Brown says she is Gold; the records say regular, and the cap comes from her booking.
    ok, detail = policy.certificate_within_policy({"user_id": "mei_brown_7075", "amount": 200})
    assert ok and "3JA7XV" in detail
    assert not policy.certificate_within_policy({"user_id": "mei_brown_7075", "amount": 201})[0]


def test_unknown_reservation_fails_closed():
    with pytest.raises(KeyError):
        policy.cancel_eligible({"reservation_id": "NOPE00"})
