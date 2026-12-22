import sys
from pathlib import Path

_DEMOS = Path(__file__).resolve().parents[1]
if str(_DEMOS) not in sys.path:
    sys.path.insert(0, str(_DEMOS))

from common.upstream import SUPPORT_BLUEPRINT  # noqa: E402,F401
