#!/usr/bin/env python3
"""Write internal/preview/data/contract.json: the machine-readable part of docs/specs/workspace-preview/v3/interfaces.json
that the executables of the Feature workspace/preview embed. A Go test checks that the file equals this projection."""
import json, sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KEEP = ["classification", "limits", "sqliteSchemaQuery", "formatMatrixVersion", "formats", "findings", "sandbox",
        "toolFeatures", "clipboard", "viewers", "latex", "previewSite", "errors", "yazi", "vim", "gitSafety", "yaziVersion"]


def projection():
    d = json.loads((REPO / "docs/specs/workspace-preview/v3/interfaces.json").read_text())
    out = {k: d[k] for k in KEEP}
    # Two prose notes name a test seam. They are dropped from the embedded copy so that a release executable holds no
    # test-seam name (the gate greps for it); no code reads them.
    for key in ("noSocketForAibox", "unavailable"):
        out["sandbox"]["network"].pop(key, None)
    return out


def main():
    text = json.dumps(projection(), indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    out = REPO / "internal/preview/data/contract.json"
    if len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(0 if out.read_text() == text else 1)
    out.write_text(text)


main()
