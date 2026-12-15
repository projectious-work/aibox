"""V1-09 acceptance suite (operator-interface@v2). Makes the V1-08 suite importable as `v108`."""
import sys
from pathlib import Path

_V108 = Path(__file__).resolve().parents[2] / "v1-08"
if str(_V108) not in sys.path:
    sys.path.insert(1, str(_V108))
