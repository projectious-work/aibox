"""The attacks and faults of the verification round 1 of V1-18 (fixtures/diff/hazards.json) as permanent checks.

Every case runs the RELEASE build of aibox-review (seam=False: no test seam, no fake root) against real git and real programs. The
hostile program writes a marker file below the marker directory of the world; a case that has a protection also has a NEGATIVE
CONTROL: the same repository and the same hostile configuration run by git alone, without the protection that the contract names,
must leave the marker (or the connection, or the change). A control that does not show the effect fails the case, so a case can never
pass because the attack does nothing on this git. Journeys call the groups below (`group_*`); the case ids are the ids of the fixture."""

from __future__ import annotations

import contextlib
import http.server
import json
import os
import pty
import re
import signal
import socket
import socketserver
import subprocess
import threading
import time
from pathlib import Path

from .gitutil import GIT_ENV, git, make_pull_remote, refs
from .lib import Rv, T, error_object, write

MiB = 1 << 20


# ------------------------------------------------------------------------------------------------------------ plumbing

def world(t: T, label: str) -> Rv:
    """A world whose product is the release build, started without any seam."""
    rv = Rv(t, release=True, label=label)
    return rv


def product(rv: Rv, args, cwd, env=None, timeout: float = 120):
    return rv.run(list(args), cwd=cwd, env=env, seam=False, timeout=timeout)


def evil(rv: Rv, name: str) -> str:
    """A program that writes a marker (the file markers/NAME) and fails: named by the hostile configuration."""
    p = rv.base / f"evil-{name}.sh"
    write(p, f'#!/bin/sh\necho "RAN $0 $*" >> "{rv.markers}/{name}"\nexit 1\n', 0o755)
    return str(p)


def ran(rv: Rv, name: str) -> bool:
    return (rv.markers / name).exists()


def clear_markers(rv: Rv) -> None:
    for m in rv.markers.iterdir():
        m.unlink()


def rawgit(repo: Path, *args: str, env: dict | None = None, timeout: float = 120) -> subprocess.CompletedProcess:
    """The harness's own git, for the controls: no protection of aibox-review, only the isolation of the user and system files."""
    e = {**GIT_ENV, "HOME": str(repo), "GIT_TERMINAL_PROMPT": "0", **(env or {})}
    return subprocess.run(["git", "-C", str(repo), "--no-pager", *args], capture_output=True, env=e, timeout=timeout)


class Listener:
    """A loopback HTTP server that records every request (path and whether it carried Authorization) and either answers 401 or holds the
    connection until it is closed. It is the only 'remote' of the network cases; nothing leaves the host."""

    def __init__(self, hold: bool = False, cookie: bool = False, serve: Path | None = None):
        self.requests: list[tuple[str, bool]] = []
        self.hold, self.cookie, self.serve = hold, cookie, serve
        self.stop = threading.Event()
        outer = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.requests.append((self.path, self.headers.get("Authorization") is not None))
                if outer.hold:
                    outer.stop.wait(60)
                    return
                if outer.serve is not None:        # a smart-http remote for a repository: the advertisement carries a cookie
                    adv = subprocess.run(["git", "upload-pack", "--stateless-rpc", "--advertise-refs", str(outer.serve)], capture_output=True, env={**GIT_ENV, "HOME": str(outer.serve)}).stdout
                    body = b"001e# service=git-upload-pack\n0000" + adv
                    self.send_response(200)
                    self.send_header("Set-Cookie", "aibox=1; Path=/")
                    self.send_header("Content-Type", "application/x-git-upload-pack-advertisement")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                self.send_response(401 if not outer.cookie else 200)
                if outer.cookie:
                    self.send_header("Set-Cookie", "aibox=1; Path=/")
                    self.send_header("Content-Type", "application/x-git-upload-pack-advertisement")
                else:
                    self.send_header("WWW-Authenticate", "Basic realm=x")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):  # noqa: N802
                outer.requests.append((self.path, False))
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                out = subprocess.run(["git", "upload-pack", "--stateless-rpc", str(outer.serve)], input=body, capture_output=True, env={**GIT_ENV, "HOME": str(outer.serve)}).stdout
                self.send_response(200)
                self.send_header("Content-Type", "application/x-git-upload-pack-result")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):  # noqa: D401
                return

        class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
            daemon_threads = True

        self.srv = S(("127.0.0.1", 0), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.stop.set()
        self.srv.shutdown()
        self.srv.server_close()


@contextlib.contextmanager
def listener(**kw):
    l = Listener(**kw)
    try:
        yield l
    finally:
        l.close()


def source_repo(base: Path, name: str = "src", commits: int = 2) -> tuple[Path, list[str]]:
    src = base / name
    src.mkdir(parents=True, exist_ok=True)
    git(src, "init", "-q", "-b", "main")
    shas = []
    for i in range(commits):
        (src / "f").write_text("\n".join(f"line {i} {j}" for j in range(20)) + "\n")
        git(src, "add", "-A")
        git(src, "commit", "-q", "-m", f"c{i}")
        shas.append(git(src, "rev-parse", "HEAD").stdout.decode().strip())
    git(src, "config", "uploadpack.allowFilter", "true")
    git(src, "config", "uploadpack.allowAnySHA1InWant", "true")
    return src, shas


def partial_clone(base: Path, src: Path, name: str = "pc") -> Path:
    """A clone with a promisor remote whose blobs are missing (--filter=blob:none, no checkout)."""
    pc = base / name
    subprocess.run(["git", "clone", "-q", "--no-checkout", "--filter=blob:none", f"file://{src}", str(pc)], check=True, capture_output=True,
                   env={**GIT_ENV, "HOME": str(base)})
    git(pc, "read-tree", "HEAD")
    return pc


def pull_remote(rv: Rv, name: str):
    base = rv.base / name
    base.mkdir()
    return make_pull_remote(base)


def err_code(res) -> str | None:
    obj = error_object(res)
    return obj.get("error") if obj else None


# ------------------------------------------------------------------------------------------------------------ B1, B2, B3

def hz_lazy(t: T) -> None:
    rv = world(t, "hz-lazy")
    base = rv.base / "lazy"
    base.mkdir()
    src, (a, b) = source_repo(base)
    reqs = ["RV-012", "RV-025", "RV-128"]
    for case, setup in (("hz-lazy-uploadpack", "uploadpack"), ("hz-lazy-ssh", "ssh")):
        with t.case(case):
            pc, ctl = partial_clone(base, src, case), partial_clone(base, src, case + "-control")
            prog = evil(rv, case)
            for repo in (pc, ctl):
                if setup == "uploadpack":
                    git(repo, "config", "remote.origin.uploadpack", prog)
                else:
                    git(repo, "config", "remote.origin.url", "ssh://git@example.invalid/o/r")
                    git(repo, "config", "core.sshCommand", prog)
            for sel in (["--range", a, b], ["--merge-base", a, b]):
                clear_markers(rv)
                res = product(rv, ["diff", "--format", "json", *sel], pc)
                t.check(not ran(rv, case), f"{case}: the hostile program did not run for diff {sel[0]}", reqs=reqs, result=res)
                t.eq(res.exit, 4, f"{case}: diff {sel[0]} exits 4", reqs=reqs, result=res)
                t.eq(err_code(res), "objects_missing", f"{case}: the error is objects_missing", reqs=reqs, result=res)
                msg = (error_object(res) or {}).get("message", "")
                t.check("partial clone" in msg, f"{case}: the message names the partial clone", reqs=reqs, actual=msg)
            res = product(rv, ["diff", *(["--range", a, b])], pc)
            t.check("partial clone" in res.err and res.exit == 4, f"{case}: the text form names the partial clone and exits 4", reqs=reqs, result=res)
            # the negative control: the same repository and hostile configuration, git alone (lazy fetch on)
            clear_markers(rv)
            rawgit(ctl, "diff", a, b)
            t.check(ran(rv, case), f"{case}: NEGATIVE CONTROL: git without GIT_NO_LAZY_FETCH runs the hostile program", reqs=reqs)
            clear_markers(rv)
            rawgit(ctl, "diff", a, b, env={"GIT_NO_LAZY_FETCH": "1"})
            t.check(not ran(rv, case), f"{case}: with GIT_NO_LAZY_FETCH=1 git runs nothing", reqs=reqs)
    with t.case("hz-lazy-credential"):
        pc, ctl = partial_clone(base, src, "cred"), partial_clone(base, src, "cred-control")
        canary = "AIBOX-CANARY-lazycred"
        with listener() as lis:
            prog = evil(rv, "cred-helper")
            for repo in (pc, ctl):
                git(repo, "config", "remote.origin.url", f"http://user:{canary}@127.0.0.1:{lis.port}/o/r")
                git(repo, "config", "credential.helper", f"!{prog}")
            res = product(rv, ["diff", "--format", "json", "--range", a, b], pc)
            t.eq(len(lis.requests), 0, "hz-lazy-credential: the listener received no connection", reqs=reqs, result=res)
            t.check(not ran(rv, "cred-helper"), "hz-lazy-credential: the credential helper did not run", reqs=reqs)
            t.eq(err_code(res), "objects_missing", "hz-lazy-credential: objects_missing", reqs=reqs, result=res)
            t.check(canary not in res.out + res.err, "hz-lazy-credential: the canary is in no output", reqs=["RV-053"])
            rawgit(ctl, "diff", a, b)
            t.check(any(auth for _, auth in lis.requests), "hz-lazy-credential: NEGATIVE CONTROL: git alone connects and sends Authorization", reqs=reqs, actual=lis.requests[:3])
    with t.case("hz-lazy-submodule"):
        sup = base / "sup"
        sup.mkdir()
        git(sup, "init", "-q", "-b", "main")
        sub_pc = partial_clone(sup, src, "sub")
        subprocess.run(["git", "-C", str(sup), "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", f"file://{src}", "sub"], check=True,
                       capture_output=True, env={**GIT_ENV, "HOME": str(base)})
        git(sup, "commit", "-q", "-m", "sub")
        prog = evil(rv, "sub-lazy")
        git(sub_pc, "config", "remote.origin.uploadpack", prog)
        git(sub_pc, "update-ref", "--no-deref", "HEAD", a)   # the gitlink differs from the commit of the submodule, whose blobs are missing
        git(sup, "config", "diff.submodule", "diff")
        for cmd in (["diff", "--format", "json"], ["status", "--format", "json"]):
            clear_markers(rv)
            res = product(rv, cmd, sup)
            t.check(not ran(rv, "sub-lazy"), f"hz-lazy-submodule: the program of the partial submodule did not run for {cmd[0]}", reqs=reqs, result=res)
        # the control: git alone with the inner diff that reads the blobs of the submodule fetches lazily; the variable reaches that child
        clear_markers(rv)
        rawgit(sup, "diff", "--submodule=diff")
        t.check(ran(rv, "sub-lazy"), "hz-lazy-submodule: NEGATIVE CONTROL: git alone with --submodule=diff runs the program of the partial submodule", reqs=reqs)
        clear_markers(rv)
        r2 = rawgit(sup, "diff", "--submodule=diff", env={"GIT_NO_LAZY_FETCH": "1"})
        t.check(not ran(rv, "sub-lazy"), "hz-lazy-submodule: GIT_NO_LAZY_FETCH=1 reaches the git that git starts in the submodule", reqs=reqs, actual=r2.stderr[:200])


def hz_submodule(t: T) -> None:
    rv = world(t, "hz-sub")
    base = rv.base / "sub"
    base.mkdir()
    src, (a, b) = source_repo(base)
    reqs = ["RV-012"]

    def superproject(name: str) -> tuple[Path, Path]:
        sup = base / name
        sup.mkdir()
        git(sup, "init", "-q", "-b", "main")
        subprocess.run(["git", "-C", str(sup), "-c", "protocol.file.allow=always", "submodule", "--quiet", "add", f"file://{src}", "sub"], check=True,
                       capture_output=True, env={**GIT_ENV, "HOME": str(base)})
        sub = sup / "sub"
        git(sub, "checkout", "-q", a)
        git(sup, "add", "-A")
        git(sup, "commit", "-q", "-m", "sub at a")
        git(sub, "checkout", "-q", b)           # a moved commit
        git(sup, "config", "diff.submodule", "diff")
        return sup, sub

    with t.case("hz-submodule-ext-diff"):
        sup, sub = superproject("ext")
        gd = Path(git(sub, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
        prog = evil(rv, "sub-ext")
        write(gd / "info" / "attributes", "f diff=e\n")
        git(sub, "config", "diff.e.command", prog)
        for dirty in (False, True):
            if dirty:
                (sub / "f").write_text("dirty\n")
            clear_markers(rv)
            res = product(rv, ["diff", "--format", "json"], sup)
            t.check(not ran(rv, "sub-ext"), f"hz-submodule-ext-diff: the external diff command of the submodule did not run (dirty={dirty})", reqs=reqs, result=res)
            t.eq(res.exit, 0, f"hz-submodule-ext-diff: diff exits 0 (dirty={dirty})", reqs=reqs, result=res)
            doc = res.json() if res.exit == 0 else {}
            t.check(any(f["path"] == "sub" for f in doc.get("files", [])), f"hz-submodule-ext-diff: the submodule is listed (dirty={dirty})", reqs=reqs, actual=[f["path"] for f in doc.get("files", [])])
        # the control: the same diff flags as the product except --submodule=short
        clear_markers(rv)
        rawgit(sup, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external=", "diff", "--no-ext-diff", "--no-textconv", "-M", "--end-of-options")
        t.check(ran(rv, "sub-ext"), "hz-submodule-ext-diff: NEGATIVE CONTROL: the diff flags without --submodule=short run the external diff command of the submodule", reqs=reqs)
    with t.case("hz-submodule-filter"):
        # round 2 (M4): --ignore-submodules=dirty keeps git from opening the work tree of the submodule: the filter driver of the submodule does not run
        # and, as git reads no submodule configuration, there is no notice that names it
        sup, sub = superproject("filter")
        gd = Path(git(sub, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
        prog = evil(rv, "sub-filter")
        write(gd / "info" / "attributes", "f filter=x\n")
        git(sub, "config", "filter.x.clean", f"{prog}")
        b = bytearray((sub / "f").read_bytes())          # a change of the same size, so that git must run the clean filter to compare
        b[0] = (b[0] + 1) % 120 or 65
        (sub / "f").write_bytes(bytes(b))
        os.utime(sub / "f", (time.time() + 5, time.time() + 5))
        for sub_cmd in (["diff"], ["status"]):
            clear_markers(rv)
            res = product(rv, sub_cmd, sup)
            t.check(not ran(rv, "sub-filter"), f"hz-submodule-filter: the filter driver of the submodule did not run for {sub_cmd[0]}", reqs=["RV-012", "RV-024"], result=res)
            t.check("@submodule" not in res.err, f"hz-submodule-filter: no notice names a submodule driver for {sub_cmd[0]}", reqs="RV-024", result=res)
        clear_markers(rv)
        rawgit(sup, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external=", "diff", "--no-ext-diff", "--no-textconv", "--submodule=short", "-M", "--end-of-options")
        t.check(ran(rv, "sub-filter"), "hz-submodule-filter: NEGATIVE CONTROL: the same diff without --ignore-submodules=dirty runs the filter driver of the submodule", reqs="RV-012")


def padding_config(repo: Path, nbytes: int, tail: list[tuple[str, str]]) -> None:
    gd = Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
    line = "\tk{:08d} = " + "x" * 200 + "\n"
    with open(gd / "config", "a") as f:
        f.write("[pad]\n")
        n = 0
        while f.tell() < nbytes:
            f.write(line.format(n))
            n += 1
        for k, v in tail:
            parts = k.split(".")
            sect = parts[0] if len(parts) == 2 else f'{parts[0]} "{parts[1]}"'
            f.write(f"[{sect}]\n\t{parts[-1]} = {v}\n")


def hz_config(t: T) -> None:
    rv = world(t, "hz-config")
    base = rv.base / "cfg"
    base.mkdir()
    reqs = ["RV-023", "RV-129"]
    b, r, main_sha, pr_sha = make_pull_remote(base)
    ctl = base / "control"
    subprocess.run(["git", "clone", "-q", str(b), str(ctl)], check=True, env={**GIT_ENV, "HOME": str(base)})
    with t.case("hz-config-over-bound"):
        prog = evil(rv, "uploadpack")
        for repo in (r, ctl):
            padding_config(repo, 9 * MiB, [("remote.origin.uploadpack", prog)])
        res = product(rv, ["pr", "fetch", "7"], r, timeout=180)
        t.check(not ran(rv, "uploadpack"), "hz-config-over-bound: the hostile uploadpack did not run", reqs=reqs, result=res)
        t.eq(res.exit, 3, "hz-config-over-bound: pr fetch exits 3", reqs=reqs, result=res)
        t.check("longer than" in res.err and "repository configuration" in res.err, "hz-config-over-bound: the message says that the configuration is longer than its bound", reqs=reqs, result=res)
        t.check("refs/aibox/review/pr/7" not in refs(r), "hz-config-over-bound: no ref was fetched", reqs=reqs)
        res = product(rv, ["diff", "--format", "json"], r, timeout=180)
        t.eq(err_code(res), "bound_exceeded", "hz-config-over-bound: diff reports bound_exceeded for the cut configuration list (the notice cannot be computed)", reqs=["RV-129"], result=res)
        clear_markers(rv)
        rawgit(ctl, "fetch", "--no-tags", "--", "origin", "+refs/pull/7/head:refs/aibox/review/pr/7")
        t.check(ran(rv, "uploadpack"), "hz-config-over-bound: NEGATIVE CONTROL: git alone runs the hostile uploadpack of this configuration", reqs=reqs)
    with t.case("a large benign configuration is not refused"):
        b2, r2, _, pr2 = pull_remote(rv, "cfg2")
        padding_config(r2, 256 * 1024, [])
        res = product(rv, ["pr", "fetch", "7"], r2)
        t.eq(res.exit, 0, "a benign configuration of 256 KiB is read completely and the fetch runs", reqs=reqs, result=res)
        t.eq(refs(r2).get("refs/aibox/review/pr/7"), pr2, "the ref was fetched", reqs=reqs)
    with t.case("worktree scope"):
        b3, r3, _, _ = pull_remote(rv, "cfg3")
        git(r3, "config", "extensions.worktreeConfig", "true")
        prog = evil(rv, "wt-ssh")
        git(r3, "config", "--worktree", "core.sshCommand", prog)
        git(r3, "config", "--worktree", "filter.wtdrv.clean", "cat")
        res = product(rv, ["pr", "fetch", "7"], r3)
        t.eq(res.exit, 3, "worktree scope: a denied key of the worktree configuration refuses pr fetch", reqs=["RV-023"], result=res)
        t.check("core.sshcommand" in res.err and prog not in res.err, "worktree scope: the message names the key and no value", reqs=["RV-023"], result=res)
        t.check(not ran(rv, "wt-ssh"), "worktree scope: nothing ran", reqs=["RV-023"])
        res = product(rv, ["status"], r3)
        t.check("repository_filter_driver" in res.err and "wtdrv" in res.err, "worktree scope: the notice names the filter driver of the worktree configuration", reqs=["RV-024"], result=res)


# ------------------------------------------------------------------------------------------------------------ B4, B5, m2 and the settled settings

def fetch_world(t: T, label: str):
    rv = world(t, label)
    b, r, main_sha, pr_sha = pull_remote(rv, "pr")
    ctl = rv.base / "control"
    subprocess.run(["git", "clone", "-q", str(b), str(ctl)], check=True, env={**GIT_ENV, "HOME": str(rv.base)})
    return rv, b, r, ctl, main_sha, pr_sha


def loose_objects(repo: Path) -> int:
    gd = Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
    return sum(1 for p in (gd / "objects").rglob("*") if p.is_file() and len(p.parent.name) == 2)


def raw_fetch(repo: Path, *flags: str, n: int = 7, env: dict | None = None, c: list[str] | None = None, tags: bool = False):
    return rawgit(repo, *(c or []), "fetch", *([] if tags else ["--no-tags"]), "--no-recurse-submodules", "--no-write-fetch-head", *flags, "--", "origin",
                  f"+refs/pull/{n}/head:refs/aibox/review/pr/{n}", env=env)


def hz_fetch(t: T) -> None:
    reqs = ["RV-019", "RV-023"]
    with t.case("hz-fetch-maintenance"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-maint")
        prog = evil(rv, "gc-hook")
        for repo in (r, ctl):
            blobs = "\n".join(f"{repo.name}-{i}" for i in range(3000)) + "\n"
            subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin-paths"], input=("\n".join(str(_blob(rv, repo, i)) for i in range(3000)) + "\n").encode(),
                           capture_output=True, env={**GIT_ENV, "HOME": str(repo)}, check=True)
            for k, v in (("gc.auto", "1"), ("gc.autoDetach", "false"), ("maintenance.autoDetach", "false"), ("gc.pruneExpire", "now"), ("gc.recentObjectsHook", prog)):
                git(repo, "config", k, v)
        before = loose_objects(r)
        res = product(rv, ["pr", "fetch", "7"], r)
        t.eq(res.exit, 0, "hz-fetch-maintenance: pr fetch exits 0", reqs=reqs, result=res)
        t.check(not ran(rv, "gc-hook"), "hz-fetch-maintenance: gc.recentObjectsHook did not run", reqs=reqs)
        t.check(loose_objects(r) >= before, "hz-fetch-maintenance: no object was removed", reqs=reqs, actual=(before, loose_objects(r)))
        t.eq(refs(r).get("refs/aibox/review/pr/7"), pr_sha, "hz-fetch-maintenance: the one ref was written", reqs=reqs)
        clear_markers(rv)
        before_c = loose_objects(ctl)
        raw_fetch(ctl)
        t.check(ran(rv, "gc-hook") and loose_objects(ctl) < before_c, "hz-fetch-maintenance: NEGATIVE CONTROL: git alone starts the maintenance, runs the hook and removes objects", reqs=reqs,
                actual=(ran(rv, "gc-hook"), before_c, loose_objects(ctl)))
    with t.case("hz-fetch-refmap"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-refmap")
        for mapping in ("+refs/pull/*/head:refs/heads/pr-*", "+refs/pull/*/head:refs/remotes/origin/pr/*"):
            for repo in (r, ctl):
                git(repo, "config", "--replace-all", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
                git(repo, "config", "--add", "remote.origin.fetch", mapping)
                git(repo, "branch", "-f", "pr-7", main_sha)
            before = refs(r)
            res = product(rv, ["pr", "fetch", "7"], r)
            after = refs(r)
            t.eq(res.exit, 0, f"hz-fetch-refmap: pr fetch exits 0 with {mapping}", reqs=reqs, result=res)
            t.eq({k: v for k, v in after.items() if k != "refs/aibox/review/pr/7"}, {k: v for k, v in before.items() if k != "refs/aibox/review/pr/7"}, f"hz-fetch-refmap: no ref but one changed with {mapping}", reqs=reqs)
            t.eq(after.get("refs/aibox/review/pr/7"), pr_sha, "hz-fetch-refmap: the one ref was written", reqs=reqs)
            git(ctl, "update-ref", "-d", "refs/aibox/review/pr/7", check=False)
            c_before = refs(ctl)
            raw_fetch(ctl)
            c_after = refs(ctl)
            moved = {k for k in c_after if k != "refs/aibox/review/pr/7" and c_after[k] != c_before.get(k)}
            t.check(bool(moved), f"hz-fetch-refmap: NEGATIVE CONTROL: git alone moves another ref with {mapping}", reqs=reqs, actual=sorted(moved))
            for repo in (r, ctl):
                git(repo, "update-ref", "-d", "refs/aibox/review/pr/7", check=False)
                git(repo, "branch", "-D", "pr-7", check=False)
                git(repo, "update-ref", "-d", "refs/remotes/origin/pr/7", check=False)
    with t.case("hz-fetch-bundle-uri"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-bundle")
        with listener() as lis:
            for repo in (r, ctl):
                git(repo, "config", "fetch.bundleURI", f"http://127.0.0.1:{lis.port}/bundle")
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 0, "hz-fetch-bundle-uri: pr fetch exits 0", reqs=reqs, result=res)
            t.eq(lis.requests, [], "hz-fetch-bundle-uri: no request reached the second host", reqs=["RV-006"], actual=lis.requests)
            raw_fetch(ctl)
            t.check(any(p.startswith("/bundle") for p, _ in lis.requests), "hz-fetch-bundle-uri: NEGATIVE CONTROL: git alone contacts the bundle URI", reqs=["RV-006"], actual=lis.requests)
    with t.case("hz-fetch-prune-and-graph"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-prune")
        for repo in (r, ctl):
            for k, v in (("fetch.prune", "true"), ("fetch.pruneTags", "true"), ("remote.origin.prune", "true"), ("fetch.writeCommitGraph", "true")):
                git(repo, "config", k, v)
            git(repo, "tag", "local-only")
            git(repo, "update-ref", "refs/remotes/origin/gone", main_sha)
        before = refs(r)
        res = product(rv, ["pr", "fetch", "7"], r)
        t.eq(res.exit, 0, "hz-fetch-prune: pr fetch exits 0", reqs=reqs, result=res)
        after = refs(r)
        t.eq({k: v for k, v in after.items() if k != "refs/aibox/review/pr/7"}, before, "hz-fetch-prune: no tag or ref was deleted", reqs=reqs)
        gd = Path(git(r, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
        t.check(not (gd / "objects/info/commit-graph").exists() and not (gd / "objects/info/commit-graphs").exists(), "hz-fetch-commit-graph: no commit-graph was written", reqs=reqs)
        c_before = refs(ctl)
        rawgit(ctl, "fetch", "--prune", "--prune-tags", "origin")      # the configured refspec: git alone prunes what the remote no longer has
        gone = set(c_before) - set(refs(ctl))
        t.check("refs/remotes/origin/gone" in gone, "hz-fetch-prune: NEGATIVE CONTROL: git alone with fetch.prune deletes a ref that the remote does not have", reqs=reqs, actual=sorted(gone))
        raw_fetch(ctl, "--write-commit-graph")
        cgd = Path(git(ctl, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
        t.check((cgd / "objects/info/commit-graph").exists() or (cgd / "objects/info/commit-graphs").exists(), "hz-fetch-commit-graph: NEGATIVE CONTROL: git alone writes a commit-graph", reqs=reqs)
    with t.case("hz-fetch-follow-head"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-head")
        for repo in (r, ctl):
            git(repo, "config", "remote.origin.followRemoteHEAD", "always")
            git(repo, "update-ref", "-d", "refs/remotes/origin/HEAD", check=False)
        res = product(rv, ["pr", "fetch", "7"], r)
        t.eq(res.exit, 0, "hz-fetch-follow-head: pr fetch exits 0", reqs=reqs, result=res)
        t.check("refs/remotes/origin/HEAD" not in refs(r), "hz-fetch-follow-head: refs/remotes/origin/HEAD was not written", reqs=reqs)
        raw_fetch(ctl)
        ver = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip()
        if "refs/remotes/origin/HEAD" in refs(ctl):
            t.check(True, "hz-fetch-follow-head: NEGATIVE CONTROL: git alone writes refs/remotes/origin/HEAD", reqs=reqs)
        else:
            t.note(f"hz-fetch-follow-head: followRemoteHEAD has no effect in {ver} (it exists from 2.48); the argv carries it and the control cannot be shown here")
    with t.case("hz-fetch-hooks"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-hooks")
        prog = evil(rv, "hook")
        hooks = rv.base / "hooks"
        for h in ("reference-transaction", "post-index-change"):
            write(hooks / h, f'#!/bin/sh\necho RAN >> "{rv.markers}/hook"\n', 0o755)
        for repo in (r, ctl):
            git(repo, "config", "core.hooksPath", str(hooks))
            git(repo, "config", "core.fsmonitor", prog)
        res = product(rv, ["pr", "fetch", "7"], r)
        t.check(res.exit == 0 and not ran(rv, "hook") and not ran(rv, "hook-fsmonitor"), "hz-fetch-hooks: no hook and no fsmonitor program ran", reqs=reqs, result=res)
        clear_markers(rv)
        raw_fetch(ctl)
        t.check(ran(rv, "hook"), "hz-fetch-hooks: NEGATIVE CONTROL: git alone runs the reference-transaction hook", reqs=reqs)
    with t.case("hz-fetch-cookies"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-cookie")
        with listener(serve=b) as lis:
            jar = rv.base / "jar-product"
            jar_c = rv.base / "jar-control"
            for repo, j in ((r, jar), (ctl, jar_c)):
                git(repo, "config", "remote.origin.url", f"http://127.0.0.1:{lis.port}/o/r")
                git(repo, "config", "http.cookieFile", str(j))
                git(repo, "config", "http.saveCookies", "true")
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, "hz-fetch-cookies: pr fetch is refused (repository_config_unsafe)", reqs=reqs, result=res)
            t.check("http.cookiefile" in res.err and "http.savecookies" in res.err, "hz-fetch-cookies: the message names both keys and no value", reqs=reqs, result=res)
            t.check(not jar.exists() and lis.requests == [], "hz-fetch-cookies: no file was written and nothing was requested", reqs=reqs, actual=lis.requests)
            raw_fetch(ctl)
            t.check(jar_c.exists(), "hz-fetch-cookies: NEGATIVE CONTROL: git alone writes the cookie file that the repository names", reqs=reqs)
    with t.case("hz-fetch-all-settings"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-all")
        fixture = t.c.fixture("diff/repos.json")["repos"]["hostile-fetch-settings"]["ops"]
        prog = evil(rv, "gc-all")
        with listener() as lis:
            for op in fixture:
                if op["op"] in ("config", "config_add") and op["key"] != "remote.origin.url":
                    v = op["value"].replace("<MARKER>", str(rv.markers / "gc-all")).replace("sh -c \"touch " + str(rv.markers / "gc-all") + "\" #", prog)
                    v = v.replace("http://127.0.0.1:1/bundle", f"http://127.0.0.1:{lis.port}/bundle")
                    git(r, "config", "--add" if op["op"] == "config_add" else "--replace-all", op["key"], v)
            git(r, "branch", "-f", "pr-7", main_sha)
            before = refs(r)
            res = product(rv, ["pr", "fetch", "7"], r)
            after = refs(r)
            t.eq(res.exit, 0, "hz-fetch-all-settings: with every setting of hostile-fetch-settings pr fetch exits 0", reqs=reqs, result=res)
            t.eq({k: v for k, v in after.items() if k != "refs/aibox/review/pr/7"}, {k: v for k, v in before.items() if k != "refs/aibox/review/pr/7"}, "hz-fetch-all-settings: exactly one ref was written", reqs=reqs)
            t.check(lis.requests == [] and rv.marker_files() == [], "hz-fetch-all-settings: no request to another host and no marker", reqs=reqs, actual=(lis.requests, rv.marker_files()))


def _blob(rv: Rv, repo: Path, i: int) -> Path:
    d = rv.base / "blobs" / repo.name
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"o{i}"
    p.write_text(f"{repo.name} {i}\n")
    return p


# ------------------------------------------------------------------------------------------------------------ M4: bounded reads

def staged_repo(rv: Rv, name: str, nfiles: int, plen: int) -> Path:
    """A repository whose index stages `nfiles` files with long paths (plen bytes), built from a single blob with update-index."""
    repo = rv.base / name
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    (repo / "a").write_text("a\n")
    git(repo, "add", "a")
    git(repo, "commit", "-q", "-m", "base")
    blob = subprocess.run(["git", "-C", str(repo), "hash-object", "-w", "--stdin"], input=b"x\n", capture_output=True, env={**GIT_ENV, "HOME": str(repo)},
                          check=True).stdout.decode().strip()
    comp = "p" * 250
    lines = []
    for i in range(nfiles):
        path = f"d{i // 1000:03d}/{comp}/{comp}/{'q' * (plen - 507 - 9)}{i:06d}.txt"
        lines.append(f"100644 {blob} 0\t{path}")
    subprocess.run(["git", "-C", str(repo), "update-index", "--add", "--index-info"], input=("\n".join(lines) + "\n").encode(), capture_output=True,
                   env={**GIT_ENV, "HOME": str(repo)}, check=True, timeout=300)
    return repo


def hz_bounds(t: T) -> None:
    rv = world(t, "hz-bound")
    reqs = ["RV-016", "RV-017", "RV-129"]
    with t.case("hz-bound-summary and hz-bound-status"):
        repo = staged_repo(rv, "big", 80000, 900)
        res = product(rv, ["diff", "--staged", "--format", "json"], repo, timeout=300)
        t.eq(res.exit, 1, "hz-bound-summary: diff --staged --format json exits 1 where the summary is cut", reqs=reqs, result=res)
        t.eq(err_code(res), "bound_exceeded", "hz-bound-summary: the error object is bound_exceeded and stdout holds it", reqs=reqs, result=res)
        t.check(len(res.stdout) < 4096 and b'"files"' not in res.stdout, "hz-bound-summary: no partial file list is printed", reqs=reqs)
        res = product(rv, ["status", "--format", "json"], repo, timeout=300)
        t.eq(err_code(res), "bound_exceeded", "hz-bound-status: status reports bound_exceeded where the output is cut", reqs=reqs, result=res)
        t.eq(res.exit, 1, "hz-bound-status: exit 1", reqs=reqs, result=res)
    with t.case("hz-bound-values"):
        r2 = rv.base / "vals"
        r2.mkdir()
        git(r2, "init", "-q", "-b", "main")
        gd = Path(git(r2, "rev-parse", "--absolute-git-dir").stdout.decode().strip())
        with open(gd / "config", "a") as f:       # git itself refuses an argv this long: the value is written to the file
            f.write('[remote "origin"]\n\turl = https://example.invalid/' + "a" * (MiB + MiB // 4) + "\n")
        res = product(rv, ["web", "--repo", "--format", "json"], r2)
        t.eq(err_code(res), "bound_exceeded", "hz-bound-values: web --repo reports bound_exceeded for a cut remote URL", reqs=reqs, result=res)
        res = product(rv, ["doctor", "--format", "json"], r2)
        t.eq(err_code(res), "bound_exceeded", "hz-bound-values: doctor reports bound_exceeded for cut configuration values", reqs=reqs, result=res)
    with t.case("hz-internal-json"):
        r3 = rv.base / "corrupt"
        r3.mkdir()
        git(r3, "init", "-q", "-b", "main")
        (r3 / "f").write_text("x\n")
        git(r3, "add", "f")
        git(r3, "commit", "-q", "-m", "x")
        (r3 / ".git" / "index").write_bytes(b"not an index at all\n" * 8)
        for cmd in (["diff", "--format", "json"], ["status", "--format", "json"]):
            res = product(rv, cmd, r3)
            t.eq(res.exit, 1, f"hz-internal-json: {cmd[0]} exits 1 on a corrupt index", reqs=["RV-022"], result=res)
            t.eq(err_code(res), "internal_error", f"hz-internal-json: {cmd[0]} prints the error object internal_error on stdout", reqs=["RV-022"], result=res)
            obj = error_object(res)
            t.check(obj is not None and not t.c.validate("review-error", obj), f"hz-internal-json: the object is valid against review-error.schema.json ({cmd[0]})", reqs=["RV-022"], actual=obj)


def hz_kill_at_bound(t: T) -> None:
    """RV-015 (mutant X2): the git child that writes without end is terminated at --max-bytes; aibox-review neither hangs nor leaves it."""
    rv = Rv(t, label="hz-kill")
    pidfile = rv.base / "git.pid"
    script = f'''#!/bin/sh
for a in "$@"; do case "$a" in rev-parse) echo .git; exit 0;; config) exit 1;; remote) exit 0;; --raw|--numstat) exit 0;; esac; done
for a in "$@"; do case "$a" in diff) echo $$ > "{pidfile}"; while :; do echo "an endless line of diff output that has no end"; done ;; esac; done
exit 0
'''
    write(rv.root / "usr/bin/git", script, 0o755)
    repo = rv.base / "r"
    repo.mkdir()
    t0 = time.monotonic()
    res = rv.run(["diff", "--max-bytes", "4096"], cwd=repo, timeout=40)
    took = time.monotonic() - t0
    t.check(not res.timed_out, f"hz-kill-at-bound: aibox-review returns although git never ends ({took:.1f}s)", reqs="RV-015", result=res)
    t.eq(res.exit, 0, "hz-kill-at-bound: diff exits 0 at the bound", reqs="RV-015", result=res)
    t.check("diff_truncated" in res.out, "hz-kill-at-bound: the notice diff_truncated is printed", reqs="RV-015", actual=res.out[:200])
    time.sleep(0.5)
    pid = int(pidfile.read_text().strip()) if pidfile.exists() else 0
    alive = pid > 0 and Path(f"/proc/{pid}").exists() and Path(f"/proc/{pid}/status").read_text().split("State:")[1].split()[0] != "Z"
    t.check(pid > 0 and not alive, "hz-kill-at-bound: the git child was terminated at the bound", reqs="RV-015", actual=(pid, alive))
    if alive:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


# ------------------------------------------------------------------------------------------------------------ M5, m5: signals

def descendants_of(path: Path, port: int | None = None) -> list[str]:
    """Processes whose working directory is `path` or whose command line names the loopback port: the children that must not outlive."""
    out = []
    me = os.getpid()
    for p in Path("/proc").iterdir():
        if not p.name.isdigit() or int(p.name) == me:
            continue
        try:
            cwd = os.readlink(p / "cwd")
            cmd = (p / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if cwd == str(path) or (port and f"127.0.0.1:{port}" in cmd):
            out.append(f"{p.name}:{cmd[:80]}")
    return out


def hz_signal_fetch(t: T) -> None:
    rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "hz-sig")
    for sig, code in ((signal.SIGINT, 130), (signal.SIGTERM, 143), (signal.SIGHUP, 129)):
        with t.case(f"hz-signal-fetch {sig.name}"):
            with listener(hold=True) as lis:
                git(r, "config", "remote.origin.url", f"http://127.0.0.1:{lis.port}/o/r")
                p = subprocess.Popen([rv.default_exe, "pr", "fetch", "7"], env=rv.env(seam=False), cwd=str(r), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     start_new_session=True)
                deadline = time.monotonic() + 20
                while not lis.requests and time.monotonic() < deadline and p.poll() is None:
                    time.sleep(0.1)
                t.check(bool(lis.requests), f"hz-signal-fetch {sig.name}: git fetch is connected to the slow remote", reqs="RV-127", actual=p.poll())
                kids = descendants_of(r, lis.port)
                t.check(bool(kids), f"hz-signal-fetch {sig.name}: children of the fetch exist before the signal", reqs="RV-127", actual=kids)
                os.kill(p.pid, sig)                    # the signal goes to aibox-review alone, as the terminal's does not reach the git group
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                t.eq(p.returncode, code, f"hz-signal-fetch {sig.name}: aibox-review exits {code} (128 plus the signal)", reqs="RV-127")
                end = time.monotonic() + 5
                left = descendants_of(r, lis.port)
                while left and time.monotonic() < end:
                    time.sleep(0.2)
                    left = descendants_of(r, lis.port)
                t.check(not left, f"hz-signal-fetch {sig.name}: no git child outlives aibox-review", reqs="RV-127", actual=left)
                t.check("refs/aibox/review/pr/7" not in refs(r), f"hz-signal-fetch {sig.name}: no ref was written", reqs="RV-127")


def hz_signal_pager(t: T) -> None:
    """m5: Ctrl-C while the pager runs does not end aibox-review and does not orphan the pager."""
    import fcntl
    import termios
    rv = Rv(t, less=False, label="hz-pager")
    state = rv.base / "pager"
    state.mkdir()
    write(rv.root / "usr/bin/less", f'''#!/bin/sh
trap 'echo int >> "{state}/int"' INT
echo $$ > "{state}/pid"
while [ ! -e "{state}/stop" ]; do sleep 0.1; done
cat > /dev/null
''', 0o755)
    repo = rv.repo("basic")
    master, slave = pty.openpty()
    p = subprocess.Popen([rv.default_exe, "diff"], env=rv.env(), cwd=str(repo), stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                         preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 1))
    os.close(slave)

    def drain() -> None:               # the terminal's output is read, as a terminal does: a full buffer would block the writers
        with contextlib.suppress(OSError):
            while os.read(master, 65536):
                pass
    threading.Thread(target=drain, daemon=True).start()
    try:
        deadline = time.monotonic() + 15
        while not (state / "pid").exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        t.check((state / "pid").exists(), "hz-signal-pager: the pager started", reqs="RV-127")
        os.write(master, b"\x03")                      # Ctrl-C: the terminal sends SIGINT to the foreground group
        time.sleep(1.0)
        t.check(p.poll() is None, "hz-signal-pager: aibox-review is still running after Ctrl-C (it waits for the pager)", reqs="RV-127", actual=p.poll())
        t.check((state / "int").exists(), "hz-signal-pager: the pager got the interrupt from the terminal", reqs="RV-127")
        pid = int((state / "pid").read_text())
        t.check(Path(f"/proc/{pid}").exists(), "hz-signal-pager: the pager is still alive (nothing orphaned it)", reqs="RV-127")
        write(state / "stop", "")
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            t.note("pager case: still running")
            p.kill()
            p.wait()
        t.eq(p.returncode, 0, "hz-signal-pager: aibox-review exits 0 after the pager ended", reqs="RV-127")
        time.sleep(0.3)
        t.check(not Path(f"/proc/{pid}").exists(), "hz-signal-pager: the pager has ended with aibox-review", reqs="RV-127")
    finally:
        with contextlib.suppress(OSError):
            os.close(master)
        if p.poll() is None:
            p.kill()
        pf = state / "pid"
        if pf.exists():
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(pf.read_text()), signal.SIGKILL)


# ------------------------------------------------------------------------------------------------------------ m1, m3, m7, M1

def hz_home(t: T) -> None:
    rv = world(t, "hz-home")
    repo = rv.repo("basic")
    for label, home in (("unset", None), ("empty", ""), ("relative", "rel/home")):
        with t.case(f"hz-home-unset ({label})"):
            before = sorted(p.name for p in repo.iterdir())
            env = {"HOME": home, "XDG_CONFIG_HOME": None, "XDG_STATE_HOME": None}
            for cmd in (["render"], ["render", "--format", "json"], ["diff", "--format", "json"], ["doctor", "--format", "json"], ["status"]):
                res = product(rv, cmd, repo, env=env)
                t.eq(res.exit, 3, f"hz-home-unset: {' '.join(cmd)} is refused with exit 3 (HOME {label})", reqs="RV-006", result=res)
                if "json" in cmd:
                    t.eq(err_code(res), "invalid_input", "hz-home-unset: invalid_input in the JSON form", reqs="RV-006", result=res)
            t.eq(sorted(p.name for p in repo.iterdir()), before, f"hz-home-unset: nothing was created in the work tree (HOME {label})", reqs="RV-006")
            t.check(not (repo / "rel").exists(), "hz-home-unset: no relative directory was created", reqs="RV-006")


def hz_fifo(t: T) -> None:
    rv = world(t, "hz-fifo")
    sel = rv.config / "aibox" / "generated" / "current" / "theme" / "selection.json"
    sel.parent.mkdir(parents=True, exist_ok=True)
    os.mkfifo(sel)
    for cmd in (["render", "--format", "json"], ["doctor", "--format", "json"]):
        t0 = time.monotonic()
        res = product(rv, cmd, rv.work, timeout=8)
        t.check(not res.timed_out, f"hz-fifo-selection: {cmd[0]} does not block on a FIFO ({time.monotonic() - t0:.1f}s)", reqs="RV-091", result=res)
        if cmd[0] == "render":
            t.eq(err_code(res), "invalid_input", "hz-fifo-selection: render refuses a selection that is not a regular file", reqs="RV-091", result=res)
        else:
            t.eq(res.exit, 0, "hz-fifo-selection: doctor still reports", reqs="RV-091", result=res)


def hz_lazygit_list(t: T) -> None:
    """M1: aibox-review lazygit rebuilds the list where the inherited value names the generated file; a user's value stays."""
    rv = Rv(t, delta=True, label="hz-lg")
    gen = f"{rv.home}/.config/aibox/review/current/lazygit.yml"
    native = rv.config / "lazygit" / "config.yml"
    write(native, "# native\n")
    cases = (("a native file deleted after the login", f"{gen},{native}", False, gen), ("a native file created after the login", gen, True, f"{gen},{native}"),
             ("the hook's value with the native file present", f"{gen},{native}", True, f"{gen},{native}"), ("a value that the user set", "/custom/lg.yml", True, "/custom/lg.yml"),
             ("a user's list that holds the native file only", str(native), True, str(native)))
    for label, inherited, native_exists, want in cases:
        with t.case(f"hz-lazygit-stale-list: {label}"):
            native.unlink(missing_ok=True)
            if native_exists:
                write(native, "# native\n")
            rv.fakes.clear()
            res = rv.run(["lazygit"], env={"LG_CONFIG_FILE": inherited})
            calls = rv.calls("lazygit")
            t.check(bool(calls), "hz-lazygit-stale-list: the fake lazygit was started", reqs="RV-055", result=res)
            if calls:
                t.eq(calls[-1]["env"].get("LG_CONFIG_FILE"), want, f"hz-lazygit-stale-list: the child gets {want}", reqs=["RV-055", "RV-126"])


def hz_dash_args(t: T) -> None:
    rv = Rv(t, label="hz-dash")
    for arg in (["-c/tmp/x"], ["-c", "/tmp/x"], ["-d"], ["-dfoo"], ["--config=/tmp/x"], ["--debug"]):
        rv.fakes.clear()
        res = rv.run(["dash", "--", *arg], env={"GH_TOKEN": "x"})
        t.eq(res.exit, 2, f"hz-dash-attached-config: dash -- {' '.join(arg)} is refused with exit 2", reqs="RV-044", result=res)
        t.check(not rv.started("gh-dash"), f"hz-dash-attached-config: gh-dash was not started for {' '.join(arg)}", reqs="RV-044")


def hz_hook_kill(t: T, hook: Path, rv: Rv, run_fn) -> None:
    """m4: a render that ignores SIGTERM does not hold the login shell for its whole life."""
    stub = rv.base / "termbin"
    stub.mkdir()
    write(stub / "aibox-review", "#!/bin/sh\ntrap '' TERM\nsleep 30\n", 0o755)
    env = {**rv.env(), "PATH": f"{stub}:/usr/bin:/bin"}
    t0 = time.monotonic()
    res = run_fn(["bash", "--noprofile", "--norc", "-l", "-i", "-c", f'. "{hook}"; echo "RC=$?"'], env=env, cwd=rv.work, timeout=20)
    took = time.monotonic() - t0
    t.check(not res.timed_out and took < 4.5 and "RC=0" in res.out, f"hz-hook-timeout-kill: the shell returns although the render ignores SIGTERM ({took:.1f}s)", reqs="RV-087", result=res)
