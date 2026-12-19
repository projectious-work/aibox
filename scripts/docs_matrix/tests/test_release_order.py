"""M5 of the V1-19 verification: the release flow demands the candidate record and a passing dry run of the documentation deployment
BEFORE the tag and the GitHub release exist, in this tree and in the lts/v0 port. Nothing here runs a release.
Run: python3 -B scripts/docs_matrix/tests/test_release_order.py"""
from __future__ import annotations

import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MAINTAIN = ROOT / "scripts/maintain.sh"
PORT = ROOT / "dev-notes/V1-19-lts-v0-port.patch"


def function_text(source: str, name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", source, re.S | re.M)
    assert m, name
    return m.group(0)


class ReleaseOrder(unittest.TestCase):
    def test_the_preflight_comes_before_the_tag_and_the_github_release(self):
        text = MAINTAIN.read_text()
        call = text.index('release_docs_preflight "${version}" "${tag}"')
        self.assertLess(call, text.index('info "Tagging and pushing ${tag}..."'))
        self.assertLess(call, text.index('info "Creating GitHub release ${tag}..."'))
        self.assertLess(call, text.index('info "Deploying documentation..."'))

    def test_the_port_has_the_same_order_for_lts_v0(self):
        added = "\n".join(l[1:] for l in PORT.read_text().splitlines() if l.startswith("+") and not l.startswith("+++"))
        self.assertIn("release_docs_preflight() {", added)
        self.assertIn('release_docs_preflight "${version}" "${tag}"', added)
        # the patch inserts the call directly before the v0 tag step
        patch = PORT.read_text()
        i = patch.index('+    release_docs_preflight "${version}" "${tag}"')
        self.assertIn('if release_step_requested tag; then', patch[i:i + 400])

    def run_preflight(self, record, dry_exit=0):
        fn = function_text(MAINTAIN.read_text(), "release_docs_preflight")
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "t.sh"
            script.write_text(
                'die() { echo "die: $*" >&2; exit 1; }\ninfo() { echo "info: $*"; }\nok() { echo "ok: $*"; }\n'
                f'DIST_DIR={tmp}\ncmd_docs_deploy() {{ echo "docs-deploy $*" >> {tmp}/calls; return {dry_exit}; }}\n{fn}\n'
                'release_docs_preflight 1.1.0-alpha.1 v1.1.0-alpha.1\n')
            if record:
                (Path(tmp) / "candidate-v1.1.0-alpha.1.json").write_text("{}")
            cp = subprocess.run(["bash", str(script)], capture_output=True, text=True)
            calls = (Path(tmp) / "calls").read_text() if (Path(tmp) / "calls").exists() else ""
            return cp, calls

    def test_a_missing_record_stops_the_release_before_anything_is_created(self):
        cp, calls = self.run_preflight(record=False)
        self.assertEqual(cp.returncode, 1)
        self.assertIn("Missing candidate record", cp.stderr)
        self.assertEqual(calls, "")

    def test_a_record_is_dry_run_with_the_release_arguments(self):
        cp, calls = self.run_preflight(record=True)
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertRegex(calls, r"docs-deploy --line v1\.x --version v1\.1\.0-alpha\.1 --candidate \S+candidate-v1\.1\.0-alpha\.1\.json --dry-run")

    def test_a_failing_dry_run_stops_the_release(self):
        cp, _ = self.run_preflight(record=True, dry_exit=1)
        self.assertEqual(cp.returncode, 1)
        self.assertIn("nothing was tagged or released", cp.stderr)


if __name__ == "__main__":
    unittest.main()
