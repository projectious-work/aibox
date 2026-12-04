#!/usr/bin/env python3
"""V1-07 host gate: the linux/amd64 Docker journeys of credential-transfer@v1.

Human-controlled host phase. Read tests/acceptance/v1-07/README.md first. Run it only on
a disposable linux/amd64 Docker host, as an ordinary user:

  scripts/verify-v1-07-host.py --confirm-disposable --devcontainer PATH [--journey ID ...]

The harness code is tests/acceptance/v1-07/v107 (host_*.py); this file only finds it.
"""

import sys
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent / "tests" / "acceptance" / "v1-07"
sys.path.insert(0, str(SUITE))

from v107.host_cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
