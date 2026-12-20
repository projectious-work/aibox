"""The stand-in repository of the self-tests: a directory that links to the real repository and adds what the implementation delivers
(the Feature source, the documentation pages, the example, a fake `go`, a fake `build-docs.sh`).  `defect` names one thing to break."""
from __future__ import annotations

import json
import os
import shutil
import stat
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parent.parent.parent
sys.path.insert(0, str(SUITE))
from sb17 import lib  # noqa: E402

INSTALL = r'''#!/bin/sh
# stand-in install.sh of the Feature workspace/sidebar (the real one is the implementation's)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
ROOT=${AIBOX_FEATURE_ROOT:-}
fail() { echo "AIBOX_FEATURE_VERIFICATION_FAILED: $1" >&2; exit 1; }
arch=$(dpkg --print-architecture)
(cd "$here" && sha256sum -c SHA256SUMS >/dev/null 2>&1) || fail "SHA256SUMS"
python3 - "$here/pins.json" <<'PY' || fail "pins.json"
import json, sys
d = json.load(open(sys.argv[1]))
assert [s["name"] for s in d["sources"]] == ["claude-statusline"]
PY
v=1.0.0
install -D -m 0755 "$here/bin/aibox-sidebar-linux-$arch" "$ROOT/usr/local/bin/aibox-sidebar"
install -D -m 0644 "$here/pins.json" "$ROOT/usr/local/share/aibox/$v/sidebar/pins.json"
install -D -m 0644 "$here/snippet/sidebar.tmux.conf" "$ROOT/usr/local/share/aibox/$v/sidebar/sidebar.tmux.conf"
install -D -m 0644 "$here/snippet/sidebar.tmux.conf" "$ROOT/usr/local/share/aibox/sidebar/sidebar.tmux.conf"
sum=$(sha256sum "$ROOT/usr/local/bin/aibox-sidebar" | cut -d' ' -f1)
mkdir -p "$ROOT/usr/local/share/aibox/sidebar"
printf '{"featureVersion":"%s","assetRoot":"/usr/local/share/aibox/%s/sidebar/","items":[{"name":"aibox-sidebar","kind":"built","value":"%s","sha256":"%s"},{"name":"claude-statusline","kind":"provider-source","value":null}]}\n' "$v" "$v" "$v" "$sum" > "$ROOT/usr/local/share/aibox/sidebar/feature.json"
chmod 0644 "$ROOT/usr/local/share/aibox/sidebar/feature.json"
mkdir -p "$ROOT/var/lib/aibox-features/workspace/sidebar"
printf '%s\n' "$v" > "$ROOT/var/lib/aibox-features/workspace/sidebar/version"
'''

FAKE_GO = r'''#!/bin/sh
case "$1" in
  list) printf 'fmt\nos\nstrings\n' ;;
  build) tags=""; out=""; while [ $# -gt 0 ]; do case "$1" in -tags) tags=$2; shift;; -o) out=$2; shift;; esac; shift; done
         printf 'binary %s %s\n' "${GOARCH:-}" "$tags" > "$out" ;;
esac
'''


def link_tree(real: Path, over: Path, replace: set[str]):
    over.mkdir(parents=True, exist_ok=True)
    for c in real.iterdir():
        if c.name not in replace and not (over / c.name).exists():
            (over / c.name).symlink_to(c)


def build(root: Path, defect: str = "") -> Path:
    """Return the root of the stand-in repository below `root`."""
    top = root / "repo"
    top.mkdir()
    own = {"features", "docs-site", "examples", "scripts", "cmd", "internal", "docs"}
    link_tree(REPO, top, own)
    # spec: a copy of the sidebar specification where a golden is altered, links elsewhere
    link_tree(REPO / "docs", top / "docs", {"specs"})
    sp = top / "docs/specs"
    link_tree(REPO / "docs/specs", sp, {"harness-sidebar"})
    if defect == "altered-golden":
        shutil.copytree(REPO / "docs/specs/harness-sidebar", sp / "harness-sidebar")
        g = sp / "harness-sidebar/v2/fixtures/state/cases.golden.json"
        d = json.loads(g.read_text())
        d["working-fresh"]["state"] = "idle"
        g.write_text(json.dumps(d, indent=2) + "\n")
    else:
        (sp / "harness-sidebar").symlink_to(REPO / "docs/specs/harness-sidebar")
    # scripts
    link_tree(REPO / "scripts", top / "scripts", {"build-docs.sh"})
    (top / "scripts/build-docs.sh").write_text("#!/bin/sh\nexit 0\n")
    (top / "scripts/build-docs.sh").chmod(0o755)
    # features
    f = top / "features/src/workspace/sidebar"
    link_tree(REPO / "features", top / "features", {"src"})
    link_tree(REPO / "features/src", top / "features/src", {"workspace"})
    link_tree(REPO / "features/src/workspace", top / "features/src/workspace", {"sidebar"})
    (f / "lib").mkdir(parents=True)
    (f / "lib/common.sh").write_text("# helpers\n")
    (f / "install.sh").write_text(INSTALL)
    fj = {"id": "sidebar", "version": "1.0.0", "name": "aibox-sidebar", "options": {"version": {"type": "string", "enum": ["1.0.0"], "default": "1.0.0"}},
          "installsAfter": ["ghcr.io/projectious-work/aibox-features/workspace/runtime", "ghcr.io/projectious-work/aibox-features/workspace/terminal"]}
    if defect == "feature-metadata":
        fj["privileged"] = True
    (f / "devcontainer-feature.json").write_text(json.dumps(fj, indent=2))
    (f / "pins.json").write_text((REPO / "docs/specs/harness-sidebar/v2/fixtures/delivery/pins.draft.json").read_text())
    snippet = (REPO / "docs/specs/harness-sidebar/v2/fixtures/snippet/sidebar.tmux.conf").read_text()
    if defect == "snippet-collision":
        snippet += "bind-key -T prefix T run-shell -b \"aibox-sidebar toggle --window '#{window_id}'\"\n"
    (f / "lib/sidebar.tmux.conf").write_text(snippet)
    # docs
    d = top / "docs-site/content/docs/workspace/sidebar"
    link_tree(REPO / "docs-site", top / "docs-site", {"content"})
    link_tree(REPO / "docs-site/content", top / "docs-site/content", {"docs"})
    link_tree(REPO / "docs-site/content/docs", top / "docs-site/content/docs", {"workspace"})
    link_tree(REPO / "docs-site/content/docs/workspace", top / "docs-site/content/docs/workspace", {"sidebar"})
    d.mkdir(parents=True)
    req = json.loads((REPO / "docs/specs/harness-sidebar/v2/fixtures/docs/required.json").read_text())["pages"]
    harness_lines = "\n".join(f"- {h}: {v['integration']} integration; events that reach the sidebar; metric source {v['metricsSource'] or 'none'}" for h, v in lib.I["harnesses"].items() if v["kind"] == "container")
    extra = ("\nNot delivered: no guide `sidebar`, no session usage figure, the inert settings show-quota and admin-usage are not read.\nA changed setting applies at the next open.\n"
             "v0 had no harness sidebar; its quota polling is not carried over.\nThe key ? shows the keys: j, k, Enter, c, q, r.\nThe full window of the model; a wrapper keeps your command: command -v aibox-sidebar.\n"
             + " ".join(f"U{i} unverified." for i in range(1, 9)) + "\n" + harness_lines + "\n")
    for page, strings in req.items():
        body = f"# {page}\nharness-sidebar@v2 Feature version 1.0.0\n" + "\n".join(strings) + extra
        if defect == "docs-missing" and page == "metrics.md":
            body = body.replace("never estimated", "")
        (d / page).write_text(body)
    # example
    ex = top / "examples/customized/.devcontainer"
    link_tree(REPO / "examples", top / "examples", {"customized"})
    link_tree(REPO / "examples/customized", top / "examples/customized", {".devcontainer"})
    ex.mkdir(parents=True)
    (ex / "devcontainer.json").write_text('{\n  "features": {"ghcr.io/projectious-work/aibox-features/workspace/sidebar:1": {}},\n  "customizations": {"aibox": {\n    // see docs/workspace/sidebar/\n    "schemaVersion": "1",\n    "workspace": {"sidebar": {"enabled": true}}\n  }}\n}\n')
    # sources for J-SB-09
    c = top / "cmd/aibox-sidebar"
    c.mkdir(parents=True)
    (c / "main.go").write_text('package main\n\nfunc main() {}\n')
    (top / "internal/sidebar").mkdir(parents=True)
    (top / "internal/sidebar/tmux.go").write_text('package sidebar\n\nimport "os/exec"\n\nvar _ = exec.Command("tmux")\n')
    return top


def fake_go(root: Path) -> Path:
    p = root / "gobin" / "go"
    p.parent.mkdir(exist_ok=True)
    p.write_text(FAKE_GO)
    p.chmod(0o755)
    return p
