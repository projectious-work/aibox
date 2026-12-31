"""`prepare` and `publish`: the whole release as two commands, from any clone or from inside the v0 dev container.

The release is built and published from a clean clone of its own (dist/release-source/v<version>) at the release commit, with the tools
of that commit. The branch, the local changes and the later commits of the checkout that runs this file do not matter.
Both commands can be repeated: a step that is done is skipped, judged by the release record, by origin and by the registry.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import build as candidate
from . import oci, toolbox
from .core import (
    REPOSITORY,
    ROOT,
    Record,
    Refused,
    git,
    read_json,
    run,
    sha256_file,
    version_of,
)

ORIGIN = f"https://github.com/{REPOSITORY}"
RELEASES = Path(__file__).resolve().parent / "releases"
SIGNATURE_NAMESPACE = "aibox-release"
KEYS = ("id_ed25519", "id_ecdsa", "id_rsa")


def say(text=""):
    print(text, flush=True)


def ask(question):
    if not sys.stdin.isatty():
        raise Refused(f"needs a terminal for the question: {question}")
    return input(f"{question} ").strip()


def use_gh_for_git():
    """git asks gh for the credentials of github.com, in this process and its children only. No configuration file changes."""
    os.environ.update({"GIT_CONFIG_COUNT": "2",
                       "GIT_CONFIG_KEY_0": "credential.https://github.com.helper", "GIT_CONFIG_VALUE_0": "",
                       "GIT_CONFIG_KEY_1": "credential.https://github.com.helper", "GIT_CONFIG_VALUE_1": "!gh auth git-credential"})


class Release:
    def __init__(self, version, commit=None):
        self.version = version_of(version)
        self.tag = f"v{self.version}"
        plan = RELEASES / f"{self.tag}.json"
        self.plan = read_json(plan) if plan.is_file() else {}
        self.commit = commit or self.plan.get("commit")
        if not self.commit:
            raise Refused(f"{plan.relative_to(ROOT)} does not exist: name the release commit with --commit")
        if self.plan and self.commit != self.plan["commit"]:
            raise Refused(f"{plan.relative_to(ROOT)} names the commit {self.plan['commit']}")
        if not re.fullmatch(r"[0-9a-f]{40}", self.commit):
            raise Refused("the release commit is a full commit id")
        self.directory = ROOT / "dist/release" / self.tag
        self.source = ROOT / "dist/release-source" / self.tag

    # ---------------------------------------------------------- the clean clone
    def git(self, *args, check=True):
        return run(["git", *args], cwd=self.source, check=check).stdout.strip()

    def checkout(self):
        if not self.source.is_dir():
            say(f"cloning {ORIGIN} into {self.source.relative_to(ROOT)}")
            self.source.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.source.parent) as tmp:
                # The own repository only saves download time; the clone does not depend on it afterwards.
                run(["git", "clone", "-q", "--no-checkout", "--reference-if-able", ROOT, "--dissociate", ORIGIN, Path(tmp) / "clone"])
                (Path(tmp) / "clone").rename(self.source)
        if self.git("remote", "get-url", "origin") != ORIGIN:
            raise Refused(f"origin of {self.source} is not {ORIGIN}")
        self.git("fetch", "-q", "origin", "main")
        if run(["git", "merge-base", "--is-ancestor", self.commit, "FETCH_HEAD"], cwd=self.source, check=False).returncode != 0:
            raise Refused(f"the release commit {self.commit[:12]} is not on main of {ORIGIN}")
        self.git("-c", "advice.detachedHead=false", "checkout", "-q", "--detach", self.commit)
        if self.git("status", "--porcelain", "--untracked-files=all"):
            raise Refused(f"{self.source} has local changes: remove that directory and repeat the command")
        for key in ("user.name", "user.email"):
            value = git("config", key, check=False)
            if value:
                self.git("config", key, value)

    def tool(self, *args, check=True, log=None):
        """Runs a script of the release commit. It keeps the terminal, or writes to a log file."""
        command = [sys.executable, self.source / "scripts/release-v1", *args] if args[0] != "deploy-docs" else [self.source / "scripts/deploy-docs.sh", *args[1:]]
        with open(log, "ab") if log else tempfile.TemporaryFile() as out:
            to = {"stdout": out, "stderr": subprocess.STDOUT} if log else {}
            code = subprocess.run([str(c) for c in command], cwd=self.source, check=False, **to).returncode
        if check and code != 0:
            raise Refused(f"{args[0]} stopped{f', read {log}' if log else ''}. Repeat the command when the reason is gone: finished steps are skipped")
        return code

    def step(self, name, *args):
        return self.tool(name, self.version, "--dir", self.directory, *args)

    # ---------------------------------------------------------- the candidate
    def record(self):
        return Record(self.directory)

    def passed(self, step):
        last = self.record().last(step)
        return bool(last and last["outcome"] == "passed")

    def check_candidate(self):
        """The candidate is of the release commit, complete, and its archives are the expected ones."""
        found = self.record().doc["source"]["commit"]
        if found != self.commit:
            raise Refused(f"{self.directory} holds a candidate of {found[:12]}, the release commit is {self.commit[:12]}: move that directory away")
        self.step("verify")
        wrong = [n for n, digest in self.plan.get("sha256", {}).items() if sha256_file(self.directory / "assets" / n) != digest]
        if wrong:
            raise Refused(f"these archives are not the ones that were tested, do not publish them: {', '.join(wrong)}")
        if self.plan.get("sha256"):
            say("the archives have the checksums of the tested candidate")

    def build(self):
        if not self.directory.exists():
            partial = self.directory.with_name(self.tag + ".partial")
            if partial.exists():
                shutil.rmtree(partial)  # an interrupted build of this command, never a candidate
            say("building the candidate (some minutes)")
            self.tool("build", self.version, "--dir", partial)
            partial.rename(self.directory)
        self.check_candidate()

    # ---------------------------------------------------------- the signature
    def sign(self, key, unsigned):
        """Signs with a key of this machine, or takes over a signature that was made elsewhere, for example on the host."""
        record, sums = self.record(), self.directory / "assets/SHA256SUMS"
        signature = sums.with_name("SHA256SUMS.sig")
        if self.passed("sign"):
            return
        if signature.exists():
            cp = subprocess.run(["ssh-keygen", "-Y", "check-novalidate", "-n", SIGNATURE_NAMESPACE, "-s", str(signature)],
                                input=sums.read_bytes(), capture_output=True, check=False)
            if cp.returncode != 0:
                raise Refused(f"{signature} is not a signature over SHA256SUMS: {cp.stderr.decode(errors='replace').strip()}")
            fingerprint = re.search(rb"SHA256:\S+", cp.stdout)
            record.step("sign", "passed", key=fingerprint[0].decode() if fingerprint else "unknown", made="elsewhere")
            return say("took over the existing signature")
        if unsigned:
            record.step("sign", "skipped", reason=unsigned)
            return say("the release stays unsigned, the reason is in the release record")
        key = key or next((p for p in (Path.home() / ".ssh" / k for k in KEYS) if p.is_file()), None)
        if key:
            return self.step("sign", "--key", Path(key).expanduser().resolve())
        raise Refused("no SSH key found here. Choose one:\n"
                      "  - name a key: --key PATH\n"
                      f"  - sign on the host, in the root of this repository, then repeat the command:\n      ssh-keygen -Y sign -f ~/.ssh/id_ed25519 -n {SIGNATURE_NAMESPACE} {sums.relative_to(ROOT)}\n"
                      "  - publish without a signature: --unsigned REASON")

    def unsigned_reason(self):
        last = self.record().last("sign")
        return last.get("reason") if last and last["outcome"] == "skipped" else None

    # ---------------------------------------------------------- the documentation
    def pages_schema(self):
        self.git("fetch", "-q", "origin", "+refs/heads/gh-pages:refs/remotes/origin/gh-pages")
        return json.loads(self.git("show", "refs/remotes/origin/gh-pages:releases.json")).get("schemaVersion")

    def docs_arguments(self):
        return ("--version", self.tag, "--candidate", self.directory / f"candidate-{self.tag}.json")

    def rehearse_docs(self):
        """Migrates and publishes the documentation in a disposable copy of the publication branch."""
        log = self.directory / "docs-rehearsal.log"
        log.write_bytes(b"")
        say("rehearsing the documentation in a local copy (some minutes)")
        with tempfile.TemporaryDirectory(prefix="aibox-pages-") as tmp:
            pages = Path(tmp) / "pages.git"
            run(["git", "clone", "-q", "--bare", "--depth=1", "--single-branch", "--branch", "gh-pages", ORIGIN, pages])
            before, os.environ["PAGES_REMOTE"] = os.environ.get("PAGES_REMOTE"), str(pages)
            try:
                if self.pages_schema() == 1:
                    self.tool("deploy-docs", "--line", "v1.x", "--migrate", "--yes", log=log)
                self.tool("deploy-docs", "--line", "v1.x", *self.docs_arguments(), "--yes", log=log)
            finally:
                del os.environ["PAGES_REMOTE"]
                if before is not None:
                    os.environ["PAGES_REMOTE"] = before
        self.record().step("docs-rehearsal", "passed", evidence=log.name)

    # ---------------------------------------------------------- publication
    def login(self):
        """One login for everything: gh gives the credentials for the release, for git and for the registry. Nothing is stored or printed."""
        if not shutil.which("gh"):
            raise Refused("gh is not installed. On macOS: brew install gh")
        token = run(["gh", "auth", "token", "--hostname", "github.com"], check=False).stdout.strip()
        if not token:
            raise Refused("not logged in to GitHub. Run this, then repeat the command:\n"
                          "  gh auth login --hostname github.com --git-protocol https --web --scopes write:packages")
        answer = run(["gh", "api", "--include", "user"]).stdout
        head, _, body = answer.replace("\r\n", "\n").partition("\n\n")
        scopes = re.search(r"(?im)^x-oauth-scopes:(.*)$", head)
        if not os.environ.get("AIBOX_REGISTRY_TOKEN"):
            if scopes and "write:packages" not in scopes[1]:
                raise Refused("the GitHub login may not write packages. Run this, then repeat the command:\n"
                              "  gh auth refresh --hostname github.com --scopes write:packages")
            os.environ.update({"AIBOX_REGISTRY_USER": json.loads(body)["login"], "AIBOX_REGISTRY_TOKEN": token})
        use_gh_for_git()
        cp = run(["git", "push", "--dry-run", "origin", f"{self.commit}:refs/tags/{self.tag}-push-test"], cwd=self.source, check=False)
        if cp.returncode != 0:
            raise Refused(f"this GitHub login may not push to {ORIGIN}: {cp.stderr.strip()[-500:]}")

    def tag_commit(self):
        """The commit of the annotated tag on origin, or None."""
        lines = self.git("ls-remote", "--tags", "origin", f"refs/tags/{self.tag}*").splitlines()
        refs = {ref: oid for oid, ref in (line.split("\t") for line in lines)}
        if f"refs/tags/{self.tag}" not in refs:
            return None
        return refs.get(f"refs/tags/{self.tag}^{{}}", "a lightweight tag")

    def push_tag(self):
        there = self.tag_commit()
        if there is None:
            if ask(f"Create the tag {self.tag} on {self.commit[:12]} and push it? A published tag is never moved. Type yes:") != "yes":
                raise Refused("not confirmed")
            if self.git("tag", "--list", self.tag) and self.git("rev-parse", f"{self.tag}^{{commit}}") != self.commit:
                raise Refused(f"the clone {self.source} has another tag {self.tag}: delete that directory and repeat the command")
            # The person may have set up signed tags, so git keeps the terminal.
            create = ["git", "tag", "-a", self.tag, "-m", f"aibox {self.tag}", self.commit]
            if not self.git("tag", "--list", self.tag) and subprocess.run(create, cwd=self.source, check=False).returncode != 0:
                raise Refused("git did not create the tag")
            self.git("push", "origin", f"refs/tags/{self.tag}")
        elif there != self.commit:
            raise Refused(f"{self.tag} on origin points to {there}, not to {self.commit}: nothing was published")
        else:
            self.git("fetch", "-q", "origin", f"refs/tags/{self.tag}:refs/tags/{self.tag}")

    def private_packages(self):
        bundle = oci.Bundle(self.directory / "oci")
        client = oci.Client(candidate.REGISTRY)
        items = sorted(bundle.tags.items())
        found = oci.each(lambda item: client.digest_of(item[0], min(item[1])), items)
        return [repository for (repository, _), digest in zip(items, found) if digest is None], len(items)

    def wait_until_public(self):
        while True:
            hidden, total = self.private_packages()
            if not hidden:
                return say(f"all {total} packages are public")
            for repository in hidden:
                owner, _, package = repository.partition("/")
                say(f"https://github.com/orgs/{owner}/packages/container/{package.replace('/', '%2F')}/settings")
            say(f"\n{len(hidden)} of {total} packages are still private. On each page: Change visibility, Public. GitHub offers no command for it.")
            if ask("Press Enter to check again, or type stop to go on later:") == "stop":
                raise Refused("stopped before the GitHub release. Repeat the command to go on here")


def prepare(a):
    release = Release(a.version, a.commit)
    say("1/6 tools")
    toolbox.ensure(say)
    say(f"2/6 source: {release.commit}")
    release.checkout()
    say("3/6 candidate")
    release.build()
    say("4/6 gates")
    for gate in ("rehearse", "scan"):
        if release.passed(gate):
            say(f"{gate} has already passed")
        else:
            release.step(gate)
    say("5/6 documentation")
    if release.passed("docs-rehearsal"):
        say("the rehearsal has already passed")
    else:
        release.rehearse_docs()
    say("6/6 signature")
    release.sign(a.key, a.unsigned)
    say(f"\n{release.tag} is ready in {release.directory.relative_to(ROOT)}. Nothing was published.\nNext: scripts/release-v1 publish {release.version}")


def publish(a):
    release = Release(a.version, a.commit)
    if not (release.directory / "release-record.json").is_file():
        raise Refused(f"there is no candidate: run scripts/release-v1 prepare {release.version} first")
    toolbox.ensure(say)
    release.checkout()
    release.check_candidate()
    reason = release.unsigned_reason()
    for gate in ("rehearse", "scan", "docs-rehearsal", "sign"):
        if not release.passed(gate) and not (gate == "sign" and reason):
            raise Refused(f"{gate} has not passed: run scripts/release-v1 prepare {release.version} first")
    waive = ("--waive", f"sign={reason}") if reason else ()
    if not a.dry_run:
        release.login()
    migrated, there = release.pages_schema() != 1, release.tag_commit()
    say(f"\n{release.tag} from {release.commit[:12]}\n"
        f"  1 migrate the documentation site   {'done' if migrated else 'open'}\n"
        f"  2 tag                              {'done' if there == release.commit else 'open' if there is None else 'another commit: ' + there}\n"
        f"  3 packages to ghcr.io              {'done' if release.passed('publish-oci') else 'open'}\n"
        "  4 make the packages public         checked when it is reached\n"
        f"  5 GitHub release                   {'done' if release.passed('publish-github') else 'open'}\n"
        "  6 check everything published\n  7 documentation\n")
    if a.dry_run:
        return say("dry run: nothing was published")

    say("1/7 migrate the documentation site")
    if not migrated:
        release.tool("deploy-docs", "--line", "v1.x", "--migrate")
    say("2/7 tag")
    release.push_tag()
    say("3/7 packages")
    if not release.passed("publish-oci"):
        release.step("publish-oci", *waive)
    say("4/7 visibility of the packages")
    release.wait_until_public()
    say("5/7 GitHub release")
    if not release.passed("publish-github"):
        release.step("publish-github", *waive)
    say("6/7 check of everything published")
    release.step("verify-published")
    say("7/7 documentation")
    release.tool("deploy-docs", "--line", "v1.x", *release.docs_arguments())
    say(f"\n{release.tag} is published: {ORIGIN}/releases/tag/{release.tag}")
