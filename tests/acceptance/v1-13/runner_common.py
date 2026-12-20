"""The helpers of the V1-11 runner (as in V1-12) (evidence writing, redaction, versions), reused and not copied."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_p = Path(__file__).resolve().parent.parent / "v1-11" / "runner.py"
_spec = importlib.util.spec_from_file_location("runner_v111", _p)
_m = importlib.util.module_from_spec(_spec)
sys.modules["runner_v111"] = _m
_spec.loader.exec_module(_m)

now, executable, git_head, tool_version, redact, dump = _m.now, _m.executable, _m.git_head, _m.tool_version, _m.redact, _m.dump


def write_summary(evidence, summary, canaries, title):
    """summary.json and summary.txt as V1-11 writes them, with the title of this suite."""
    orig = _m.SPEC_ID
    _m.write_summary(evidence, summary, canaries)
    txt = (evidence / "summary.txt").read_text().splitlines()
    txt[0] = title
    (evidence / "summary.txt").write_text("\n".join(txt) + "\n")
