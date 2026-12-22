"""Run all three demos (offline) and their tests.

    python run_all.py            # regenerate each COMPARISON.md and ledger, then test
    python run_all.py --bedrock  # use a real Bedrock model for the agents

Each demo runs in its own process: they share module names (compare.py,
scenarios.py, ...) on purpose, so each folder reads the same way.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
DEMOS = ["01-airline-assistant", "02-order-approval", "03-refund-gateway"]


def main() -> int:
    extra = sys.argv[1:]
    failed = []
    for demo in DEMOS:
        print(f"\n=== {demo} ===")
        cwd = HERE / demo
        if subprocess.call([sys.executable, "compare.py", *extra], cwd=cwd) != 0:
            failed.append(f"{demo} compare")
        if subprocess.call([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=cwd) != 0:
            failed.append(f"{demo} tests")
    print("\nAll demos ran and passed." if not failed else f"\nFailed: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
