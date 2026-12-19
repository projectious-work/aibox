"""J-DM-10: the deployment against local bare remotes (needs Hugo, Go and Node: the gate image).

Run: python3 -m unittest scripts.docs_matrix.tests.test_deploy   (from the repository root; slow, it builds with Hugo)
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from docs_matrix import archive, core, guard, testkit  # noqa: E402

ALPHA, BETA = "v1.1.0-alpha.1", "v1.1.0-beta.1"
DEPLOY_TIMEOUT = 900
os.environ.setdefault("DOCS_BUILD_TIMEOUT", "240")      # a Hugo build that stalls is killed and repeated once instead of hanging the run
HAVE_BUILD = all(shutil.which(t) for t in ("hugo", "go", "npm", "jq"))


def git(repo, *args):
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if proc.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {proc.stderr}")
    return proc.stdout.strip()


@unittest.skipUnless(HAVE_BUILD, "needs hugo, go, npm and jq (the gate image)")
class DeployTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="docs-deploy-test-"))
        cls.info = testkit.make_source(ROOT, cls.tmp / "src", [ALPHA, BETA])
        cls.src = cls.info["src"]
        cls.templates = cls.tmp / "templates"
        cls.templates.mkdir()
        testkit.seed_remote(cls.templates / "v2.git", 2)
        testkit.seed_remote(cls.templates / "v1.git", 1)
        shutil.copytree(cls.templates / "v2.git", cls.templates / "alpha.git")
        cls.before_alpha = git(cls.templates / "alpha.git", "rev-parse", "gh-pages")
        cls.first = cls.deploy_to(cls.templates / "alpha.git", ALPHA)
        shutil.copytree(cls.templates / "alpha.git", cls.templates / "both.git")
        cls.beta_run = cls.deploy_to(cls.templates / "both.git", BETA)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ------------------------------------------------------------ helpers
    @classmethod
    def checkout(cls, version):
        git(cls.src, "checkout", "-q", "--detach", cls.info["commits"][version])

    @classmethod
    def deploy_to(cls, remote, version, *extra, env=None, line="v1.x", at=None, record=None, dry=False):
        cls.checkout(at or version)
        cmd = [str(cls.src / "scripts/deploy-docs.sh"), "--line", line, *extra]
        if version and "--withdraw" not in extra and "--unlist" not in extra:
            cmd += ["--version", version]
        if record is not False:
            cmd += ["--candidate", str(cls.info["recordFiles"][record or version])]
        cmd.append("--dry-run" if dry else "--yes")
        try:
            return subprocess.run(cmd, cwd=cls.src, env={**os.environ, "PAGES_REMOTE": str(remote), **(env or {})}, capture_output=True, text=True, timeout=DEPLOY_TIMEOUT)
        except subprocess.TimeoutExpired as exc:       # a regression must fail the test, never hang the gate (round 2 O7)
            return subprocess.CompletedProcess(cmd, 124, exc.stdout or "", f"TIMEOUT after {DEPLOY_TIMEOUT} s: {' '.join(cmd)}")

    def remote(self, template):
        dest = self.tmp / f"r-{self._testMethodName}.git"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(self.templates / template, dest)
        return dest

    @staticmethod
    def head(remote):
        return git(remote, "rev-parse", "gh-pages")

    @staticmethod
    def files(remote, rev="gh-pages"):
        out = {}
        for row in git(remote, "ls-tree", "-r", rev).splitlines():
            meta, path = row.split("\t", 1)
            mode, _kind, oid = meta.split()
            out[path] = (mode, oid)
        return out

    def manifest(self, remote, rev="gh-pages"):
        return json.loads(git(remote, "show", f"{rev}:releases.json"))

    def stage(self, remote, rev="gh-pages"):
        dest = self.tmp / f"co-{self._testMethodName}"
        if dest.exists():
            shutil.rmtree(dest)
        subprocess.run(["git", "clone", "-q", "--no-checkout", str(remote), str(dest)], check=True)
        git(dest, "checkout", "-q", rev)
        return dest

    def assertUnchanged(self, remote, before):
        self.assertEqual(self.head(remote), before)

    # ------------------------------------------------------------ the first publication
    def test_first_run_pushes_one_fast_forward_commit(self):
        self.assertEqual(self.first.returncode, 0, self.first.stderr[-2000:])
        r = self.templates / "alpha.git"
        new = self.head(r)
        self.assertEqual(git(r, "rev-list", "--parents", "-n", "1", new).split(), [new, self.before_alpha])
        body = git(r, "log", "-1", "--format=%B", new)
        self.assertTrue(body.startswith(f"docs: deploy v1.x {ALPHA}"))
        for key in ("Source-Repository:", "Source-Commit:", "Source-Tree:", "Generator: Hugo ", "Build-Timestamp-Policy: none"):
            self.assertIn(key, body)
        changed = git(r, "diff", "--name-only", self.before_alpha, new).splitlines()
        for p in changed:
            self.assertTrue(p.startswith(f"v1.x/{ALPHA}/") or p.startswith("v1.x/") or p in ("releases.json", "releases/index.html", ".nojekyll"), p)
        self.assertFalse([p for p in changed if p.startswith("v0.x/") or p == "index.html"])
        self.assertFalse([p for p in self.files(r) if p.startswith(".github/workflows")])
        m = self.manifest(r)
        v1 = [ln for ln in m["lines"] if ln["line"] == "v1.x"][0]
        self.assertEqual([x["version"] for x in v1["releases"]], [ALPHA])
        self.assertEqual(v1["current"]["release"], ALPHA)
        co = self.stage(r)
        prof = ROOT / "docs-site/docs-matrix.json"
        pj = json.loads(prof.read_text())
        self.assertEqual(archive.check_archive(co / f"v1.x/{ALPHA}", m, f"{m['siteBase']}v1.x/{ALPHA}/", "archive", "v1.x", ALPHA, pj, self.src), [])
        self.assertEqual(archive.check_archive(co / "v1.x", m, f"{m['siteBase']}v1.x/", "preview-root", "v1.x", None, pj, self.src), [])
        stamp = json.loads((co / "v1.x/candidate.json").read_text())
        self.assertEqual((stamp["role"], stamp["version"]), ("preview-root", ALPHA))
        self.assertEqual(core.releases_page_digest(m), core.sha256_hex((co / "releases/index.html").read_bytes()))

    def test_second_candidate_builds_on_the_first(self):
        self.assertEqual(self.beta_run.returncode, 0, self.beta_run.stderr[-2000:])
        m = self.manifest(self.templates / "both.git")
        v1 = [ln for ln in m["lines"] if ln["line"] == "v1.x"][0]
        self.assertEqual([x["version"] for x in v1["releases"]], [BETA, ALPHA])
        self.assertEqual(v1["current"]["release"], BETA)
        self.assertEqual(core.manifest_errors(m), [])
        old = self.files(self.templates / "alpha.git")
        new = self.files(self.templates / "both.git")
        for p, v in old.items():
            if p.startswith(f"v1.x/{ALPHA}/") or p.startswith("v0.x/"):
                self.assertEqual(new.get(p), v, p)

    def test_dry_run_changes_nothing(self):
        r = self.remote("v2.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, dry=True)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        rep = json.loads(done.stdout)
        self.assertEqual((rep["verdict"], rep["authorizationChecked"], rep["pagesSourceChecked"]), ("pass", False, False))
        self.assertIn("changed paths", done.stderr)
        self.assertUnchanged(r, before)

    def test_repeat_changes_nothing(self):
        r = self.remote("alpha.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertUnchanged(r, before)

    def test_another_candidate_for_the_same_version_is_refused(self):
        r = self.remote("alpha.git")
        before = self.head(r)
        rec = json.loads(self.info["recordFiles"][ALPHA].read_text())
        rec["binaries"][0]["sha256"] = "f" * 64
        other = self.tmp / "other.record.json"
        other.write_text(json.dumps(rec))
        self.checkout(ALPHA)
        done = subprocess.run([str(self.src / "scripts/deploy-docs.sh"), "--line", "v1.x", "--version", ALPHA, "--candidate", str(other), "--yes"],
                              cwd=self.src, env={**os.environ, "PAGES_REMOTE": str(r)}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("manifest_identity_changed", done.stdout)
        self.assertUnchanged(r, before)

    # ------------------------------------------------------------ refusals before any build
    def test_usage_errors_exit_2_without_side_effect(self):
        r = self.remote("v2.git")
        before = self.head(r)
        env = {**os.environ, "PAGES_REMOTE": str(r)}
        self.checkout(ALPHA)
        deploy = str(self.src / "scripts/deploy-docs.sh")
        rec = str(self.info["recordFiles"][ALPHA])
        for args in (["--line", "v0.x", "--version", "v0.35.7", "--candidate", rec],      # another line than the profile's
                     ["--line", "v1.x", "--version", ALPHA],                               # no candidate
                     ["--line", "v1.x", "--version", "v1.1.0-rc.1", "--candidate", rec],   # rc is not a version
                     ["--line", "v1.x", "--version", ALPHA, "--withdraw", BETA, "--candidate", rec],
                     ["--version", ALPHA, "--candidate", rec],                              # no line
                     ["--line", "v1.x"]):                                                   # preview line, nothing to rebuild from
            done = subprocess.run([deploy, *args, "--yes"], cwd=self.src, env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 2, (args, done.stderr))
            self.assertEqual(done.stdout, "")
        self.assertUnchanged(r, before)

    def test_dirty_worktree_and_wrong_tree_are_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        self.checkout(ALPHA)
        (self.src / "stray.txt").write_text("x")
        try:
            done = self.deploy_to(r, ALPHA)
            self.assertEqual(done.returncode, 1)
            self.assertIn("not clean", done.stderr)
        finally:
            (self.src / "stray.txt").unlink()
        done = self.deploy_to(r, BETA, at=ALPHA)       # HEAD is the alpha tree, the record is the beta's
        self.assertEqual(done.returncode, 1)
        self.assertIn("sourceTree", done.stderr)
        self.assertUnchanged(r, before)

    def test_site_base_mismatch_is_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, env={"SITE_BASE_URL": "https://example.invalid/other/"})
        self.assertEqual(done.returncode, 1)
        self.assertIn("site_base_mismatch", done.stderr)
        self.assertUnchanged(r, before)

    # ------------------------------------------------------------ failures that leave the remote alone
    def shim_dir(self, name, body):
        d = self.tmp / f"shim-{name}"
        d.mkdir(exist_ok=True)
        real = shutil.which(name)
        f = d / name
        f.write_text(f"#!/bin/sh\nREAL={real}\n{body}\n")
        f.chmod(f.stat().st_mode | stat.S_IXUSR)
        return d

    def path_with(self, d):
        return {"PATH": f"{d}{os.pathsep}{os.environ['PATH']}"}

    def test_a_build_that_never_finishes_is_killed_and_refused_and_the_remote_is_left(self):
        r = self.remote("v2.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, env={**self.path_with(self.shim_dir("hugo", "sleep 60")), "DOCS_BUILD_TIMEOUT": "3"})
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("did not finish within 3 s in two attempts", done.stderr)
        self.assertUnchanged(r, before)

    def test_a_build_that_stalls_once_is_repeated_once(self):
        r = self.remote("v2.git")
        marker = self.tmp / f"stalled-{self._testMethodName}"
        marker.unlink(missing_ok=True)
        shim = self.shim_dir("hugo", f'if [ ! -e {marker} ]; then : > {marker}; sleep 300; fi\nexec "$REAL" "$@"')
        done = self.deploy_to(r, ALPHA, env={**self.path_with(shim), "DOCS_BUILD_TIMEOUT": "20"})
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn("made no progress", done.stderr)

    def test_failing_build_leaves_the_remote(self):
        r = self.remote("v2.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, env=self.path_with(self.shim_dir("hugo", "exit 3")))
        self.assertEqual(done.returncode, 1)
        self.assertUnchanged(r, before)

    def test_symlink_in_the_staged_tree_is_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        body = ('"$REAL" "$@" || exit $?\nfor a in "$@"; do if [ "$prev" = "--destination" ]; then ln -s /etc/passwd "$a/link.txt"; fi; prev="$a"; done')
        done = self.deploy_to(r, ALPHA, env=self.path_with(self.shim_dir("hugo", body)))
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("path_mode_forbidden", done.stdout)
        self.assertUnchanged(r, before)

    def test_a_remote_that_moves_before_the_push_is_never_overwritten(self):
        r = self.remote("v2.git")
        before = self.head(r)
        mover = self.tmp / "mover"
        subprocess.run(["git", "clone", "-q", str(r), str(mover)], check=True)
        git(mover, "-c", "user.name=m", "-c", "user.email=m@m", "commit", "-q", "--allow-empty", "-m", "another deployment")
        race = f"$REAL -C {mover} push -q origin HEAD:gh-pages"
        shim = self.shim_dir("git", f'case " $* " in *" push "*) case " $* " in *--dry-run*) ;; *) {race} ;; esac ;; esac\nexec "$REAL" "$@"')
        done = self.deploy_to(r, ALPHA, env=self.path_with(shim))
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertNotEqual(self.head(r), before)
        self.assertEqual(git(r, "log", "-1", "--format=%s", "gh-pages"), "another deployment")
        self.assertNotIn(ALPHA, "".join(self.files(r)))

    def test_a_killed_run_leaves_the_remote(self):
        r = self.remote("v2.git")
        before = self.head(r)
        shim = self.shim_dir("git", 'case " $* " in *" push "*) case " $* " in *--dry-run*) ;; *) sleep 120 ;; esac ;; esac\nexec "$REAL" "$@"')
        self.checkout(ALPHA)
        proc = subprocess.Popen([str(self.src / "scripts/deploy-docs.sh"), "--line", "v1.x", "--version", ALPHA, "--candidate",
                                 str(self.info["recordFiles"][ALPHA]), "--yes"], cwd=self.src, start_new_session=True, stdout=subprocess.DEVNULL,
                                stderr=subprocess.PIPE, text=True, env={**os.environ, "PAGES_REMOTE": str(r), **self.path_with(shim)})
        deadline = time.time() + 240
        seen = ""
        while time.time() < deadline and "changed paths" not in seen:
            line = proc.stderr.readline()
            if not line:
                break
            seen += line
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        self.assertIn("changed paths", seen)
        self.assertUnchanged(r, before)

    # ------------------------------------------------------------ B1: a repeat is judged by identity, not by a rebuild
    def test_repeat_of_an_earlier_release_after_a_later_one_changes_nothing(self):
        r = self.remote("both.git")                    # alpha, then beta: the dropdown of today is not the one of the alpha archive
        before = self.head(r)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertIn("nothing to change", done.stderr)
        self.assertUnchanged(r, before)

    def test_a_published_archive_that_lost_its_digest_is_not_accepted_as_a_repeat(self):
        r = self.remote("both.git")
        before = self.head(r)
        self.push_extra(r, f"v1.x/{ALPHA}/extra.txt")
        damaged = self.head(r)
        self.assertNotEqual(damaged, before)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("manifest_identity_changed", done.stdout)
        self.assertUnchanged(r, damaged)

    def push_files(self, remote, files, symlinks=None, message="hand edit"):
        """Commit several files (and symbolic links) onto the publication branch of a bare test remote."""
        w = self.tmp / f"hand-{self._testMethodName}"
        if w.exists():
            shutil.rmtree(w)
        subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", str(remote), str(w)], check=True)
        for path, content in files.items():
            (w / path).parent.mkdir(parents=True, exist_ok=True)
            (w / path).write_text(content)
        for path, target in (symlinks or {}).items():
            (w / path).parent.mkdir(parents=True, exist_ok=True)
            os.symlink(target, w / path)
        git(w, "add", "-A", "-f")
        git(w, "-c", "user.name=h", "-c", "user.email=h@h", "commit", "-q", "-m", message)
        git(w, "push", "-q", "origin", "HEAD:gh-pages")

    # round 2 O9: the repeat is sound only on a sound site and with the stamp of the entry
    def test_a_repeat_on_an_archive_with_a_replaced_stamp_is_refused(self):
        r = self.remote("both.git")
        self.push_files(r, {f"v1.x/{ALPHA}/candidate.json": "{}\n"})          # the stamp is outside the tree digest (DM-008)
        damaged = self.head(r)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("manifest_identity_changed", done.stdout)
        self.assertIn("stamp of the published archive", done.stderr)
        self.assertUnchanged(r, damaged)

    def test_a_repeat_on_a_site_that_fails_its_audit_is_refused(self):
        r = self.remote("both.git")
        self.push_files(r, {}, symlinks={f"v1.x/{ALPHA}/sneaky": "../../index.html"})     # a link is outside the digest too, the audit refuses it
        damaged = self.head(r)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertNotIn("nothing to change", done.stderr)
        self.assertIn("fails its audit", done.stderr)
        self.assertUnchanged(r, damaged)

    def push_extra(self, remote, path, content="x\n"):
        """Commit one extra file onto the publication branch of a bare test remote (a hand edit of the site)."""
        w = self.tmp / f"hand-{self._testMethodName}"
        if w.exists():
            shutil.rmtree(w)
        subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", str(remote), str(w)], check=True)
        (w / path).parent.mkdir(parents=True, exist_ok=True)
        (w / path).write_text(content)
        git(w, "add", "-A", "-f")
        git(w, "-c", "user.name=h", "-c", "user.email=h@h", "commit", "-q", "-m", "hand edit")
        git(w, "push", "-q", "origin", "HEAD:gh-pages")

    # ------------------------------------------------------------ M1: one test per safety step (each mutant is caught)
    INJECT = ('"$REAL" "$@" || exit $?\nprev=; for a in "$@"; do if [ "$prev" = "--destination" ]; then case "$a" in *%s) '
              'printf \'<a href="https://example.org/out">out</a>\' >> "$a/index.html" ;; esac; fi; prev="$a"; done')

    def test_a_staged_archive_that_breaks_an_archive_rule_is_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, env=self.path_with(self.shim_dir("hugo", self.INJECT % "/archive")))
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn(f"archive check {ALPHA}: reference_escapes_archive", done.stderr)
        self.assertUnchanged(r, before)

    def test_a_staged_preview_root_that_breaks_an_archive_rule_is_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, env=self.path_with(self.shim_dir("hugo", self.INJECT % "/current")))
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("preview root check: reference_escapes_archive", done.stderr)
        self.assertUnchanged(r, before)

    def test_nothing_is_pushed_without_yes_and_a_closed_stdin(self):
        r = self.remote("v2.git")
        before = self.head(r)
        self.checkout(ALPHA)
        done = subprocess.run([str(self.src / "scripts/deploy-docs.sh"), "--line", "v1.x", "--version", ALPHA, "--candidate",
                               str(self.info["recordFiles"][ALPHA])], cwd=self.src, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              env={**os.environ, "PAGES_REMOTE": str(r)})
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("not confirmed", done.stderr)
        self.assertUnchanged(r, before)

    def test_files_of_the_old_current_area_are_removed_by_a_root_rebuild(self):
        r = self.remote("alpha.git")
        self.push_extra(r, "v1.x/stale-page/index.html")
        self.assertIn("v1.x/stale-page/index.html", self.files(r))
        done = self.deploy_to(r, BETA)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        self.assertNotIn("v1.x/stale-page/index.html", self.files(r))
        self.assertIn(f"v1.x/{ALPHA}/index.html", self.files(r))           # an archive is never part of the area

    def test_a_site_that_already_fails_its_audit_is_not_extended(self):
        r = self.remote("alpha.git")
        self.push_extra(r, f"v1.x/{ALPHA}/extra.txt")                      # a hand edit of an immutable archive
        damaged = self.head(r)
        done = self.deploy_to(r, BETA)
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("archive_digest_mismatch", done.stdout)
        self.assertUnchanged(r, damaged)

    def test_a_commit_with_a_second_parent_is_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        # only `rev-list --parents` is captured; every other call (also `cat-file --batch`, which reads stdin) is exec'd, so nothing can deadlock
        shim = self.shim_dir("git", 'case " $* " in *" rev-list --parents "*) out=$("$REAL" "$@"); rc=$?; printf "%s 0123456789abcdef0123456789abcdef01234567\\n" "$out"; exit $rc ;; esac\n'
                                    'exec "$REAL" "$@"')
        done = self.deploy_to(r, ALPHA, env=self.path_with(shim))
        self.assertEqual(done.returncode, 1, done.stderr[-1500:])
        self.assertIn("exactly one parent", done.stderr)
        self.assertUnchanged(r, before)

    # hosted remotes: git is pointed at the local bare repository through insteadOf; gh and the network are stubs
    HOSTED = "https://github.com/owner/repo.git"

    def hosted(self, remote, *, pages, mode="ok", version=ALPHA):
        gh = self.shim_dir("gh", f"printf '%s' '{pages}'" if pages else "exit 1")
        log = self.tmp / f"probe-{self._testMethodName}.log"
        log.unlink(missing_ok=True)
        self.checkout(version)
        env = {**os.environ, **self.path_with(gh), "PAGES_REMOTE": self.HOSTED, "PROBE_LOG": str(log), "PROBE_MODE": mode, "PROBE_GIT": str(remote),
               "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"url.{remote}.insteadOf", "GIT_CONFIG_VALUE_0": self.HOSTED}
        env.pop("GH_TOKEN", None)
        env.pop("GITHUB_TOKEN", None)
        done = subprocess.run([sys.executable, "-B", str(self.src / "scripts/docs_matrix/tests/hosted_runner.py"), "--line", "v1.x", "--version", version,
                               "--candidate", str(self.info["recordFiles"][version]), "--yes"], cwd=self.src, env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)
        return done, (log.read_text().split() if log.exists() else [])

    def test_a_hosted_site_whose_pages_source_is_another_branch_is_refused(self):
        r = self.remote("v2.git")
        before = self.head(r)
        for pages in ('{"source":{"branch":"main","path":"/"}}', '{"source":{"branch":"gh-pages","path":"/docs"}}', "", "not json"):
            done, _ = self.hosted(r, pages=pages)
            self.assertEqual(done.returncode, 1, (pages, done.stderr[-800:]))
            self.assertIn("Pages source", done.stderr)
            self.assertUnchanged(r, before)

    def test_a_hosted_publication_is_probed_at_its_canonical_urls(self):
        r = self.remote("v2.git")
        done, urls = self.hosted(r, pages='{"source":{"branch":"gh-pages","path":"/"}}')
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        m = self.manifest(r)
        base = m["siteBase"]
        self.assertEqual(urls, [base + "v1.x/", base + "releases.json", base + "releases/", f"{base}v1.x/{ALPHA}/"])
        self.assertNotIn("WARNING", done.stderr)

    def test_a_probe_that_fails_or_sees_another_manifest_is_reported(self):
        for mode in ("down", "stale"):
            r = self.remote("v2.git")
            done, urls = self.hosted(r, pages='{"source":{"branch":"gh-pages","path":"/"}}', mode=mode)
            self.assertEqual(done.returncode, 0, done.stderr[-1500:])      # the branch is published; the reading is in READINGS (probe)
            self.assertIn("WARNING", done.stderr)
            self.assertIn("releases.json", done.stderr.split("WARNING", 1)[1])

    def test_an_scp_address_and_an_alias_are_not_local(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        from docs_matrix import deploy
        for url in ("github.com:owner/repo.git", "git@github.com:owner/repo.git", "myalias", "https://github.com/o/r.git"):
            self.assertFalse(deploy.is_local_remote(url), url)
        self.assertTrue(deploy.is_local_remote("file:///tmp/x.git"))
        self.assertTrue(deploy.is_local_remote(str(self.tmp)))

    # ------------------------------------------------------------ withdraw, unlist, backfill, refresh, migrate
    def test_withdraw_the_newest_rebuilds_the_root_from_the_remaining_release(self):
        r = self.remote("both.git")
        before = self.head(r)
        done = self.deploy_to(r, BETA, "--withdraw", BETA, at=ALPHA, record=ALPHA)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        old, new = self.files(r, before), self.files(r)
        for p, v in old.items():
            if p.startswith(f"v1.x/{ALPHA}/") or p.startswith(f"v1.x/{BETA}/") or p.startswith("v0.x/"):
                self.assertEqual(new.get(p), v, p)
        m = self.manifest(r)
        v1 = [ln for ln in m["lines"] if ln["line"] == "v1.x"][0]
        self.assertEqual([x["version"] for x in v1["releases"]], [ALPHA])
        self.assertEqual([(x["version"], x["status"]) for x in v1["hidden"]], [(BETA, "withdrawn")])
        co = self.stage(r)
        self.assertEqual(json.loads((co / "v1.x/candidate.json").read_text())["version"], ALPHA)

    def test_withdrawing_the_last_release_writes_the_empty_state(self):
        r = self.remote("alpha.git")
        done = self.deploy_to(r, ALPHA, "--withdraw", ALPHA, record=False)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        co = self.stage(r)
        stamp = json.loads((co / "v1.x/candidate.json").read_text())
        self.assertIsNone(stamp["candidateId"])
        self.assertIn("No prerelease has been published yet.", (co / "v1.x/index.html").read_text())
        self.assertTrue((co / f"v1.x/{ALPHA}/index.html").is_file())

    def test_withdrawing_the_newest_without_the_next_record_exits_2(self):
        r = self.remote("both.git")
        before = self.head(r)
        done = self.deploy_to(r, BETA, "--withdraw", BETA, record=False)
        self.assertEqual(done.returncode, 2)
        self.assertUnchanged(r, before)

    def test_unlist_moves_the_entry_and_changes_no_archive_file(self):
        r = self.remote("both.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA, "--unlist", ALPHA, at=BETA, record=BETA)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        m = self.manifest(r)
        v1 = [ln for ln in m["lines"] if ln["line"] == "v1.x"][0]
        self.assertEqual([(x["version"], x["status"]) for x in v1["hidden"]], [(ALPHA, "published")])
        changed = git(r, "diff", "--name-only", before, "gh-pages").splitlines()
        self.assertEqual(sorted(changed), ["releases.json"])      # the All releases page lists published entries, unlisted ones too

    def test_the_preview_line_is_rebuilt_only_from_the_record_of_its_newest_release(self):
        r = self.remote("both.git")
        before = self.head(r)
        self.checkout(ALPHA)
        done = subprocess.run([str(self.src / "scripts/deploy-docs.sh"), "--line", "v1.x", "--candidate", str(self.info["recordFiles"][ALPHA]), "--yes"],
                              cwd=self.src, env={**os.environ, "PAGES_REMOTE": str(r)}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr[-800:])      # the newest release is the beta
        self.checkout(BETA)
        done = subprocess.run([str(self.src / "scripts/deploy-docs.sh"), "--line", "v1.x", "--candidate", str(self.info["recordFiles"][BETA]), "--yes"],
                              cwd=self.src, env={**os.environ, "PAGES_REMOTE": str(r)}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-800:])
        self.assertUnchanged(r, before)                                # same tree, same bytes: nothing to change

    def test_a_backfill_leaves_the_root_and_the_pointer(self):
        # the beta is published first, then the older alpha
        r = self.remote("v2.git")
        self.assertEqual(self.deploy_to(r, BETA).returncode, 0)
        before = self.head(r)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        old, new = self.files(r, before), self.files(r)
        for p, v in old.items():
            if p.startswith("v1.x/") and not p.startswith(f"v1.x/{BETA}/") or p == "index.html":
                self.assertEqual(new.get(p), v, p)
        m = self.manifest(r)
        v1 = [ln for ln in m["lines"] if ln["line"] == "v1.x"][0]
        self.assertEqual([x["version"] for x in v1["releases"]], [BETA, ALPHA])
        self.assertEqual(v1["current"]["release"], BETA)

    def test_migration_keeps_every_old_archive_and_empties_the_preview_root(self):
        r = self.remote("v1.git")
        before = self.head(r)
        self.checkout(ALPHA)
        done = subprocess.run([str(self.src / "scripts/deploy-docs.sh"), "--line", "v1.x", "--migrate", "--yes"], cwd=self.src,
                              env={**os.environ, "PAGES_REMOTE": str(r)}, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        old, new = self.files(r, before), self.files(r)
        for p, v in old.items():
            if p.startswith("v0.x/") or p.startswith("v1.x/v1.0.0-alpha.1/") or p == "index.html":
                self.assertEqual(new.get(p), v, p)
        self.assertNotIn("v1.x/css/docsy.css", new)
        m = self.manifest(r)
        self.assertEqual(m["schemaVersion"], 2)
        v1 = [ln for ln in m["lines"] if ln["line"] == "v1.x"][0]
        self.assertEqual(v1["releases"], [])
        self.assertEqual([(x["version"], x["status"], x["identity"]) for x in v1["hidden"]], [("v1.0.0-alpha.1", "withdrawn", "legacy")])
        v0 = [ln for ln in m["lines"] if ln["line"] == "v0.x"][0]
        self.assertTrue(all(x["identity"] == "legacy" and x["status"] == "published" for x in v0["releases"]))
        # and the next publication on the migrated site works
        again = self.deploy_to(r, ALPHA)
        self.assertEqual(again.returncode, 0, again.stderr[-1500:])

    def test_a_schema_1_remote_needs_the_migration_first(self):
        r = self.remote("v1.git")
        before = self.head(r)
        done = self.deploy_to(r, ALPHA)
        self.assertEqual(done.returncode, 1)
        self.assertIn("migration", done.stderr)
        self.assertUnchanged(r, before)


if __name__ == "__main__":
    unittest.main()
