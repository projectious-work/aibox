#!/usr/bin/env python3
"""The Starship of the gate image (tools/docs-build/Containerfile) is the pin of features/src/workspace/theme/pins.json: same version, same SHA-256 of both archives."""
import json
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
pin = next(i for i in json.loads((root / "features/src/workspace/theme/pins.json").read_text())["items"] if i["name"] == "starship")
text = (root / "tools/docs-build/Containerfile").read_text()
got = {k: m.group(1) for k in ("STARSHIP_VERSION", "STARSHIP_SHA256_AMD64", "STARSHIP_SHA256_ARM64") if (m := re.search(rf"^ARG {k}=(\S+)$", text, re.M))}
want = {"STARSHIP_VERSION": pin["version"], "STARSHIP_SHA256_AMD64": pin["sha256"]["amd64"], "STARSHIP_SHA256_ARM64": pin["sha256"]["arm64"]}
if got != want:
    sys.exit(f"the Containerfile and pins.json disagree about Starship: {got} != {want}")
print("starship pin: Containerfile and pins.json agree")
