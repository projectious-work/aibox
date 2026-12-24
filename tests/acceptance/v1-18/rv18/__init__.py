"""Journeys and harness of the V1-18 acceptance suite (workspace-review@v3)."""
import sys
from pathlib import Path

_A = Path(__file__).resolve().parent.parent.parent
for _d in (_A / "v1-11", _A / "v1-07"):
    if str(_d) not in sys.path:
        sys.path.insert(0, str(_d))
