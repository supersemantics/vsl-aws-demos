import sys
from pathlib import Path

_DEMOS = Path(__file__).resolve().parents[1]
if str(_DEMOS) not in sys.path:
    sys.path.insert(0, str(_DEMOS))

from common.upstream import ORDER_APPROVAL, add_to_path  # noqa: E402

UPSTREAM_SRC = ORDER_APPROVAL / "src"
add_to_path(UPSTREAM_SRC)
