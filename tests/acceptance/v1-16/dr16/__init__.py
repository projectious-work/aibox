"""V1-16 acceptance suite: doctor@v3, guidance@v3 and the changed journeys of operator-interface@v6.

Standard library only. The helpers of the V1-08 suite (JSON Schema validator, MCP stdio client, process runner) are reused
from tests/acceptance/v1-08, as the V1-09 suite does."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE.parent / "v1-08"))
sys.path.insert(0, str(HERE.parent.parent.parent / "scripts" / "spec"))
