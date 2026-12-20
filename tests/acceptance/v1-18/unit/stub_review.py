#!/usr/bin/env python3 -I
"""A stand-in for aibox-review used only by the unit tests of the harness: it implements `classify` with the reference model of the
specification tooling (not product code) so that a passing journey can be shown; every other command exits 70. With STUB_BROKEN=1 it
answers one class wrongly so that the same journey must fail."""
import json, os, sys
from pathlib import Path

repo = Path(os.environ["STUB_REPO"])
sys.path.insert(0, str(repo / "scripts" / "spec"))
import workspace_review_reference as ref  # noqa: E402

a = sys.argv[1:]
if a[:1] == ["--version"]:
    print("1.0.0")
    sys.exit(0)
if a[:1] == ["classify"]:
    fmt = "text"
    if "--format" in a:
        fmt = a[a.index("--format") + 1]
    if "--tool" not in a or "--" not in a:
        if fmt == "json":
            print(json.dumps({"schemaVersion": "aibox.review-error/v1", "error": "usage_error", "message": "usage: classify --tool T -- ARGV", "nextAction": "edit_input"}))
        else:
            print("usage: classify --tool T -- ARGV", file=sys.stderr)
        sys.exit(2)
    tool = a[a.index("--tool") + 1]
    argv = a[a.index("--") + 1:]
    r = ref.classify(tool, argv)
    if os.environ.get("STUB_BROKEN") == "1" and argv[:1] == ["push"]:
        r = {"class": "local", "reason": "git_local"}
    if fmt == "json":
        print(json.dumps({"schemaVersion": "aibox.review-class/v1", "tool": tool, "class": r["class"], "reason": r["reason"]}))
    else:
        print(f"{r['class']} {r['reason']}")
    sys.exit(0)
print("not implemented", file=sys.stderr)
sys.exit(70)
