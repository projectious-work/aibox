"""M5 and round 2 O4 of the V1-19 verification: the release flow demands the candidate record, a passing dry run AND the confirmation of
the documentation deployment BEFORE the tag and the GitHub release exist, and the docs step after them deploys without stopping.

The whole order is run with stubs: a real `scripts/maintain.sh release` in a scratch repository with a local bare origin, a stub `gh` and a
stub `scripts/deploy-docs.sh` (which, like the real tool, refuses a push that is neither confirmed with --yes nor answered at a terminal).
No release is made, nothing leaves the scratch directory.
Run: python3 -B scripts/docs_matrix/tests/test_release_order.py"""
from __future__ import annotations

import os
import pty
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MAINTAIN = ROOT / "scripts/maintain.sh"
PORT = ROOT / "docs/dev-notes/V1-19-lts-v0-port.patch"
VERSION, TAG = "1.1.0-alpha.1", "v1.1.0-alpha.1"
STEPS = "e2e,docs-check,tag,github-release,docs"
TOOLS = ("aarch64-unknown-linux-gnu", "x86_64-unknown-linux-gnu")

DEPLOY_STUB = r'''#!/usr/bin/env bash
# stand-in for scripts/deploy-docs.sh: records the call and the tags that exist at that moment; refuses like the real one
echo "deploy $* tags=$(git -C "$(dirname "$0")/.." tag | wc -l | tr -d ' ')" >> "$CALLS"
case " $* " in
  *" --dry-run "*) [[ "${STUB_DRY:-ok}" == fail ]] && { echo "stub: dry run failed" >&2; exit 1; }; exit 0 ;;
  *" --yes "*) exit 0 ;;
esac
echo "stub: refused: not confirmed" >&2
exit 1
'''
GH_STUB = '#!/usr/bin/env bash\necho "gh $1 $2 tags=$(git -C "$STUB_REPO" tag | wc -l | tr -d \' \')" >> "$CALLS"\nexit 0\n'


def function_text(source: str, name: str) -> str:
    m = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", source, re.S | re.M)
    assert m, name
    return m.group(0)


class Scratch:
    """A scratch project on the release branch with a local bare origin."""

    def __init__(self, maintain: Path = MAINTAIN, branch="v1.x-pre-release", version=VERSION):
        self.dir = Path(tempfile.mkdtemp(prefix="release-order-"))
        self.repo = self.dir / "repo"
        self.version, self.tag = version, "v" + version
        (self.repo / "scripts").mkdir(parents=True)
        # the real release flow, called as a function: the dispatcher at the end is cut off and the heavy gates (tests, E2E, evidence) are
        # replaced by no-ops; everything else (arguments, steps, branch checks, the order of tag, GitHub release and docs) is the script's own
        text = maintain.read_text()
        text = text[:text.index('COMMAND="${1:-help}"')]
        text += "\nrelease_run_parallel_validation() { :; }\nrelease_run_evidenced_step() { :; }\ncmd_release \"$@\"\n"
        (self.repo / "scripts/maintain.sh").write_text(text)
        (self.repo / "scripts/deploy-docs.sh").write_text(DEPLOY_STUB)
        (self.repo / "scripts/deploy-docs.sh").chmod(0o755)
        (self.repo / ".devcontainer").mkdir()
        (self.repo / ".devcontainer/docker-compose.yml").write_text("services:\n  aibox:\n    container_name: aibox\n")
        (self.repo / "LICENSE").write_text("MIT License\n")
        (self.repo / "README.md").write_text("Unless otherwise noted, the copyright holder grants the MIT License for all versions of this repository, including historical commits and tags.\n")
        (self.repo / ".gitignore").write_text("dist/\n")
        self.git("init", "-q", "-b", branch)
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        subprocess.run(["git", "init", "-q", "--bare", str(self.dir / "origin.git")], check=True)
        self.git("remote", "add", "origin", str(self.dir / "origin.git"))
        self.git("push", "-q", "origin", branch)
        dist = self.repo / "dist"
        dist.mkdir()
        (dist / "RELEASE-NOTES.md").write_text(f"# aibox {self.tag}\n")
        for t in TOOLS:
            (dist / f"aibox-{self.tag}-{t}.tar.gz").write_text("x")
            (dist / f"aibox-{self.tag}-{t}.tar.gz.sha256").write_text("x")
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(GH_STUB)
        (self.bin / "gh").chmod(0o755)
        (self.bin / "rustc").write_text("#!/bin/sh\necho rustc stub\n")      # the release evidence fingerprints the toolchain
        (self.bin / "rustc").chmod(0o755)
        self.calls = self.dir / "calls"
        self.calls.write_text("")

    def git(self, *a):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t", *a], capture_output=True, text=True, check=True).stdout.strip()

    def record(self):
        (self.repo / "dist" / f"candidate-{self.tag}.json").write_text("{}")

    def env(self, **extra):
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}", "CALLS": str(self.calls), "STUB_REPO": str(self.repo),
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", **extra}
        env.pop("DOCS_DEPLOY_YES", None)
        env.pop("DOCS_CANDIDATE", None)
        env.update(extra)
        return env

    def release(self, *flags, stdin=subprocess.DEVNULL, **env):
        return subprocess.run(["bash", str(self.repo / "scripts/maintain.sh"), self.version, "--steps", STEPS, *flags],
                              cwd=self.repo, env=self.env(**env), stdin=stdin, capture_output=True, text=True, timeout=120)

    def release_with_terminal(self, answer: str):
        master, slave = pty.openpty()
        os.write(master, (answer + "\n").encode())
        try:
            return subprocess.run(["bash", str(self.repo / "scripts/maintain.sh"), self.version, "--steps", STEPS],
                                  cwd=self.repo, env=self.env(), stdin=slave, capture_output=True, text=True, timeout=120)
        finally:
            os.close(master)
            os.close(slave)

    def calls_list(self):
        return self.calls.read_text().splitlines()

    def tags(self):
        return self.git("tag").split()


class FullOrder(unittest.TestCase):
    def scratch(self):
        s = Scratch()
        self.addCleanup(shutil.rmtree, s.dir, True)
        return s

    def test_without_the_record_nothing_is_tagged_or_released(self):
        s = self.scratch()
        r = s.release("--yes")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Missing candidate record", r.stderr + r.stdout)
        self.assertEqual((s.tags(), s.calls_list()), ([], []))

    def test_a_failing_dry_run_stops_before_the_tag(self):
        s = self.scratch()
        s.record()
        r = s.release("--yes", STUB_DRY="fail")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(s.tags(), [])
        self.assertFalse(any(c.startswith("gh ") for c in s.calls_list()))

    def test_without_a_terminal_and_without_a_confirmation_nothing_is_tagged(self):
        s = self.scratch()
        s.record()
        r = s.release()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no terminal", r.stderr + r.stdout)
        self.assertEqual(s.tags(), [])
        self.assertEqual([c.split(" tags=")[0] for c in s.calls_list()], [f"deploy --line v1.x --version {TAG} --candidate {s.repo}/dist/candidate-{TAG}.json --dry-run"])

    def test_with_yes_the_whole_order_runs_unattended_to_the_end(self):
        s = self.scratch()
        s.record()
        r = s.release("--yes")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:] + r.stdout[-800:])
        calls = s.calls_list()
        # the dry run (no tag yet), then the GitHub release (tag exists), then the deployment WITH --yes (it is not refused after the tag)
        self.assertEqual([(c.split()[0], "--dry-run" in c, "--yes" in c, c.rsplit("tags=", 1)[1]) for c in calls],
                         [("deploy", True, False, "0"), ("gh", False, False, "1"), ("deploy", False, True, "1")])
        self.assertEqual(s.tags(), [TAG])

    def test_the_environment_confirms_like_yes(self):
        s = self.scratch()
        s.record()
        r = s.release(DOCS_DEPLOY_YES="1")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertTrue(s.calls_list()[-1].startswith("deploy") and "--yes" in s.calls_list()[-1])

    def test_at_a_terminal_the_confirmation_is_asked_before_the_tag(self):
        s = self.scratch()
        s.record()
        r = s.release_with_terminal("n")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(s.tags(), [])
        s2 = self.scratch()
        s2.record()
        r = s2.release_with_terminal("y")
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertEqual(s2.tags(), [TAG])
        self.assertIn("--yes", s2.calls_list()[-1])

    def test_a_docs_only_run_still_asks_at_the_deployment(self):
        s = self.scratch()
        s.record()
        r = subprocess.run(["bash", str(s.repo / "scripts/maintain.sh"), VERSION, "--steps", "docs"], cwd=s.repo, env=s.env(),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("--yes", " ".join(s.calls_list()))


class PortOrder(unittest.TestCase):
    """The lts/v0 port carries the same preflight, the same --yes and the same call order (its release flow differs, so the pieces are checked)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="release-order-port-"))
        base = subprocess.run(["git", "-C", str(ROOT), "show", "7d5b9310d4448785498742d53f30759afda61573:scripts/maintain.sh"], capture_output=True, text=True)
        if base.returncode != 0:
            raise unittest.SkipTest("the lts/v0 base commit is not available in this checkout")
        repo = cls.tmp / "v0"
        (repo / "scripts").mkdir(parents=True)
        (repo / "scripts/maintain.sh").write_text(base.stdout)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        applied = subprocess.run(["git", "-C", str(repo), "apply", "--include=scripts/maintain.sh", "--unidiff-zero", "--reject", str(PORT)], capture_output=True, text=True)
        cls.applied = applied
        cls.text = (repo / "scripts/maintain.sh").read_text()
        # apply() of a patch against the base needs the full tree for other files; only maintain.sh is taken from it

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_the_port_has_the_preflight_before_the_tag_and_yes_for_the_docs_step(self):
        t = self.text
        self.assertLess(t.index('release_docs_preflight "${version}" "${tag}"'), t.index("Tagging and pushing"))
        self.assertIn("--yes)\n        RELEASE_ASSUME_YES=true", t)
        self.assertRegex(t, r'cmd_docs_deploy --line "\$\{docs_line\}" --version "v\$\{version\}" --candidate "\$\{docs_candidate\}" \$\{RELEASE_DOCS_CONFIRMED:\+--yes\}')

    def test_the_ported_preflight_refuses_without_a_terminal_and_confirms_with_yes(self):
        fn = function_text(self.text, "release_docs_preflight")
        for assume, want_rc in (("false", 1), ("true", 0)):
            script = self.tmp / f"pf-{assume}.sh"
            script.write_text('die() { echo "die: $*" >&2; exit 1; }\ninfo() { :; }\nok() { :; }\n'
                              f'DIST_DIR={self.tmp}\nRELEASE_ASSUME_YES={assume}\nRELEASE_DOCS_CONFIRMED=""\n'
                              f'cmd_docs_deploy() {{ echo "$*" >> {self.tmp}/calls-{assume}; }}\n{fn}\n'
                              f'release_docs_preflight 0.35.9 v0.35.9\necho confirmed=${{RELEASE_DOCS_CONFIRMED}}\n')
            (self.tmp / "candidate-v0.35.9.json").write_text("{}")
            cp = subprocess.run(["bash", str(script)], capture_output=True, text=True, stdin=subprocess.DEVNULL)
            self.assertEqual(cp.returncode, want_rc, cp.stderr)
            if want_rc:
                self.assertIn("no terminal", cp.stderr)
            else:
                self.assertIn("confirmed=1", cp.stdout)


class Preflight(unittest.TestCase):
    """The preflight function alone."""

    def test_the_call_stands_before_the_tag_the_github_release_and_the_docs_step(self):
        text = MAINTAIN.read_text()
        call = text.index('release_docs_preflight "${version}" "${tag}"')
        self.assertLess(call, text.index('info "Tagging and pushing ${tag}..."'))
        self.assertLess(call, text.index('info "Creating GitHub release ${tag}..."'))
        self.assertLess(call, text.index('info "Deploying documentation..."'))

    def test_the_missing_record_message_names_the_producer(self):
        s = Scratch()
        try:
            r = s.release("--yes")
            self.assertIn("docs-matrix candidate record", r.stderr + r.stdout)
        finally:
            shutil.rmtree(s.dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
