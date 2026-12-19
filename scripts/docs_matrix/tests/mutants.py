"""Mutation check of the deployment's safety steps (V1-19 verification, M1): remove one step at a time from a copy of deploy.py and
run the test that guards it. Every mutant must be caught (the test fails); a surviving mutant exits 1.

Run in the gate image from the repository root, from a clean committed tree:  python3 -B scripts/docs_matrix/tests/mutants.py [NAME ...]
Each run clones the committed repository into a scratch directory, so nothing in the working tree changes."""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEPLOY = "scripts/docs_matrix/deploy.py"
MUTANTS = [
    ("archive-check-ignored", 'problems += [f"archive check {plan.version}', '_unused = [f"archive check {plan.version}', "staged_archive"),
    ("preview-root-check-ignored", 'problems += [f"preview root check', '_unused = [f"preview root check', "staged_preview_root"),
    ("no-confirmation", "    if not a.yes:\n", "    if False:\n", "without_yes"),
    ("no-pages-source-probe", "        pages_source_ok(remote, branch)\n", "        pass\n", "pages_source"),
    ("no-probe-after-publication", "    if not local:\n        bad = probe_published(", "    if False:\n        bad = probe_published(", "probed_at_its_canonical"),
    ("old-root-files-kept", "        clear_area(stage, prev_eff, line)\n", "        pass\n", "old_current_area"),
    ("no-single-parent-assertion", "    if parents != [commit, fetched]:", "    if False:", "second_parent"),
    ("no-staged-audit", "        aud = guard.audit(after_listing, manifest)", '        aud = {"verdict": "pass", "violations": []}', "already_fails_its_audit"),
    ("scp-address-is-local", "    return url.startswith(\"file://\") or os.path.exists(url)", "    return not url.startswith(\"https://\")", "scp_address"),
    ("repeat-by-rebuild-only", "            if not published.is_dir() or archive.tree_digest(published) != existing[\"docsTreeSha256\"]:",
     "            if not published.is_dir():", "lost_its_digest"),
]


def main(names) -> int:
    chosen = [m for m in MUTANTS if not names or m[0] in names]
    survived = []
    for name, old, new, selector in chosen:
        with tempfile.TemporaryDirectory(prefix="mutant-") as tmp:
            work = Path(tmp) / "repo"
            subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ROOT), str(work)], check=True)
            nm = ROOT / "docs-site/node_modules"
            if nm.is_dir():
                (work / "docs-site/node_modules").symlink_to(nm)
            p = work / DEPLOY
            text = p.read_text()
            if text.count(old) != 1:
                print(f"{name}: the mutation target occurs {text.count(old)} times in {DEPLOY}: the mutant list is stale")
                return 2
            p.write_text(text.replace(old, new))
            subprocess.run(["git", "-C", str(work), "-c", "user.name=m", "-c", "user.email=m@m", "commit", "-qam", f"mutant {name}"], check=True)
            try:
                proc = subprocess.run([sys.executable, "-B", "-m", "unittest", "scripts.docs_matrix.tests.test_deploy", "-k", selector],
                                      cwd=work, capture_output=True, text=True, timeout=900)
            except subprocess.TimeoutExpired:
                print(f"TIMEOUT  {name}  (no verdict after 900 s; counted as not caught)", flush=True)
                survived.append(name)
                continue
            caught = proc.returncode != 0 and "FAILED" in proc.stderr
            print(f"{'caught  ' if caught else 'SURVIVED'} {name}  (tests matching -k {selector})", flush=True)
            if not caught:
                survived.append(name)
    print(f"{len(chosen) - len(survived)} of {len(chosen)} mutants caught")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
