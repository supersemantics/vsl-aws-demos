"""Paths into the vendored upstream samples (demos/upstream/), unmodified."""

from __future__ import annotations

import sys
from pathlib import Path

DEMOS = Path(__file__).resolve().parents[1]
UPSTREAM = DEMOS / "upstream"
AIRLINE = UPSTREAM / "strands-agents-samples/python/04-industry-use-cases/logistics/custom-orchestration-airline-assistant"
ORDER_APPROVAL = UPSTREAM / "strands-agents-samples/python/07-ux-demos/human-in-the-loop-approval-agent"
SUPPORT_BLUEPRINT = UPSTREAM / "agentcore-samples/05-blueprints/customer-support-agent-with-agentcore"


def add_to_path(path: Path) -> None:
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
