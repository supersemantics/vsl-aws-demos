import sys
from pathlib import Path

_DEMOS = Path(__file__).resolve().parents[1]
if str(_DEMOS) not in sys.path:
    sys.path.insert(0, str(_DEMOS))

from common.upstream import AIRLINE, add_to_path  # noqa: E402

add_to_path(AIRLINE / "data" / "ma-bench")
