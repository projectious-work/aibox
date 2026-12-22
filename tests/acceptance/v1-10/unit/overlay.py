"""A repository overlay for the unit tests.

The frozen merge fixtures `.mcp.json` of the claude cases are not in the
repository (the ignore rule `.mcp.json` hides them, a defect of the freeze that
READINGS.md records). The overlay symlinks the repository and adds a copy of
docs/specs/harness-state/v2 in which those files are regenerated from the reference
model, so that the fake product can be exercised end to end.
"""
import json
import shutil
import sys
from pathlib import Path

from .support import REPO

sys.path.insert(0, str(REPO / "scripts" / "spec"))
import harness_state_reference as ref  # noqa: E402


def _w(p: Path, text: str):
    if p.exists():  # v2 ships these fixtures; only fill what is missing
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def build(dst: Path) -> Path:
    dst.mkdir(parents=True)
    # real directories down to docs/specs, so that the copy of harness-state never lands in the repository through a link
    for rel, own in ((".", (".git", "docs")), ("docs", ("specs",)), ("docs/specs", ("harness-state",))):
        (dst / rel).mkdir(exist_ok=True)
        for e in (REPO / rel).iterdir():
            if e.name not in own:
                (dst / rel / e.name).symlink_to(e)
    shutil.copytree(REPO / "docs/specs/harness-state", dst / "docs/specs/harness-state", symlinks=True)
    fx = dst / "docs/specs/harness-state/v2/fixtures/merge"

    def src(n):
        return json.loads((fx / n).read_text())

    def marked(owner, name, spec, h="claude"):
        e, _ = ref.mcp_entry(h, spec)
        return dict(e, _aibox_managed=ref.marker(owner, name, e))

    def spec_of(source, name):
        return next(s for s in source["mcpServers"] if s["name"] == name)

    aib, small, notes, pk = src("source-aibox.json"), src("source-aibox-small.json"), src("source-aibox-notes.json"), src("source-processkit.json")
    docs, ln = spec_of(aib, "docs-search"), spec_of(aib, "local-notes")

    def after(before_doc, source):
        text, _ = ref.merge_mcp("claude", ref.dumps(before_doc) if before_doc is not None else None, source)
        return text

    def case(name, before, source, kind="after"):
        if before is not None:
            _w(fx / name / "before/.mcp.json", before if isinstance(before, str) else ref.dumps(before))
        if source is not None:
            b = before if isinstance(before, dict) or before is None else None
            _w(fx / name / "after/.mcp.json", after(b, source))

    case("mcp-claude-collision", {"theme": "dark", "mcpServers": {"docs-search": {"command": "mine", "args": []}}}, aib)
    case("mcp-claude-create", None, aib)
    case("mcp-claude-idempotent", json.loads(after(None, aib)), None)
    _w(fx / "mcp-claude-idempotent/after/.mcp.json", (fx / "mcp-claude-idempotent/before/.mcp.json").read_text())
    pkd = spec_of(pk, "docs-search") if any(s["name"] == "docs-search" for s in pk["mcpServers"]) else pk["mcpServers"][0]
    fo = {"mcpServers": {pkd["name"]: marked("processkit", pkd["name"], pkd)}}
    case("mcp-claude-foreign-owner", fo, aib)
    both = json.loads(after(None, aib))
    edited = json.loads(json.dumps(both))
    edited["mcpServers"]["local-notes"]["args"] = ["--edited"]
    case("mcp-claude-user-edited", edited, aib)
    case("mcp-claude-removed", both, small)
    mm = json.loads(after(None, notes))
    mm["mcpServers"]["docs-copy"] = marked("aibox", "docs-search", docs)
    mm["mcpServers"]["docs-search"] = marked("aibox", "docs-search", docs)
    case("mcp-claude-marker-name-mismatch", mm, notes)
    op = src("source-operator-endpoint.json")
    case("mcp-claude-operator-endpoint", None, op)
    _w(fx / "refuse-unparseable/before/.mcp.json", "{ not json,\n")
    _w(fx / "refuse-shape/before/.mcp.json", '{"mcpServers": []}\n')
    _w(fx / "refuse-duplicate-key/before/.mcp.json", '{"mcpServers": {}, "mcpServers": {}}\n')
    return dst
