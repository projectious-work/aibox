"""The attacks and faults of the verification round 2 of V1-18 (fixtures/diff/hazards.json, findings R2-*) as permanent checks.

Same rules as hazards.py: the RELEASE build of aibox-review against real git, real files and real programs; every case that has a
protection also has a NEGATIVE CONTROL, the same hostile setup run by git alone (or by the harness's own measurement), which must show the
change, the marker or the connection, so that a case cannot pass because the attack does nothing on this git. Everything is local: a bare
repository, a loopback listener, stand-in programs below the test root."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import os
import pty
import shlex
import shutil
import signal
import subprocess
import termios
import threading
import time
from pathlib import Path

from .gitutil import GIT_ENV, git, prefix, refs
from .hazards import (Listener, clear_markers, evil, fetch_world, listener, product, ran, rawgit, world)
from .lib import Rv, T, error_object, rc, write

REQ = ["RV-019", "RV-130"]


def err_code(res):
    """The error code of a refusal of pr fetch, from its text (pr fetch has no JSON form): the three refusals of the checks before the fetch."""
    e = res.err
    if res.exit != 3:
        return None
    if "the repository configuration sets" in e:
        return "repository_config_unsafe"
    if "uses http" in e:
        return "unsupported_remote"
    if "pr fetch was not run" in e and any(w in e for w in ("symbolic", "not a regular file", "not a directory", "outside the git directory", "cannot be")):
        return "unsafe_ref_path"
    return "exit3"


def tree_digest(path: Path) -> str:
    """A digest of a file or a tree by lstat: names, types, link targets and file bytes (a change anywhere changes it)."""
    h = hashlib.sha256()
    if not os.path.lexists(path):
        return "absent"
    for p in [path, *sorted(path.rglob("*"))] if path.is_dir() and not path.is_symlink() else [path]:
        st = os.lstat(p)
        h.update(str(p.relative_to(path) if p != path else ".").encode())
        if p.is_symlink():
            h.update(b"L" + os.readlink(p).encode())
        elif p.is_file():
            h.update(b"F" + p.read_bytes())
        else:
            h.update(b"D")
        h.update(str(st.st_mode & 0o170000).encode())
    return h.hexdigest()


def gdir(repo: Path) -> Path:
    return Path(git(repo, "rev-parse", "--absolute-git-dir").stdout.decode().strip())


def reflog_text(repo: Path) -> str:
    p = gdir(repo) / "logs/refs/aibox/review/pr/7"
    return p.read_text() if p.exists() else ""


# ------------------------------------------------------------------------------------------------------------ R2-B1

def clone_reftable(rv: Rv, b: Path, name: str) -> Path:
    dest = rv.base / name
    subprocess.run(["git", "clone", "-q", "--ref-format=reftable", str(b), str(dest)], check=True, capture_output=True, env={**GIT_ENV, "HOME": str(rv.base)})
    return dest


def fresh_clone(rv: Rv, b: Path, name: str) -> Path:
    """A clone that does not share the object database of the bare repository (a local clone hardlinks it, and a later fetch then writes no object)."""
    dest = rv.base / name
    subprocess.run(["git", "clone", "-q", "--no-local", str(b), str(dest)], check=True, capture_output=True, env={**GIT_ENV, "HOME": str(rv.base)})
    return dest


def fetch_with_own_identity(repo: Path):
    """git alone, with the identity of the repository: the author and committer variables of the harness are left out so that user.name applies."""
    env = {k: v for k, v in GIT_ENV.items() if not k.startswith(("GIT_AUTHOR", "GIT_COMMITTER"))}
    return subprocess.run(["git", "-C", str(repo), "--no-pager", "fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--", "origin",
                           "+refs/pull/7/head:refs/aibox/review/pr/7"], capture_output=True, env={**env, "HOME": str(repo), "GIT_TERMINAL_PROMPT": "0"}, timeout=60)


def hz_fetch_symref(t: T) -> None:
    for case, target, backend, current in (("hz-fetch-symref-branch", "refs/heads/victim", "files", False),
                                           ("hz-fetch-symref-dangling", "refs/heads/newone", "files", False),
                                           ("hz-fetch-symref-reftable", "refs/heads/victim", "reftable", False),
                                           ("hz-fetch-symref-reftable", "refs/heads/main", "reftable", True),
                                           ("hz-fetch-symref-branch", "refs/heads/main", "files", True)):
        label = f"{case}{' (checked-out branch)' if current else ''}"
        with t.case(label):
            rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b1")
            if backend == "reftable":
                r, ctl = clone_reftable(rv, b, "r-rt"), clone_reftable(rv, b, "ctl-rt")
            for repo in (r, ctl):
                if target.endswith("victim"):
                    git(repo, "branch", "victim", main_sha)
                git(repo, "symbolic-ref", "refs/aibox/review/pr/7", target)
            before = refs(r)
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, f"{label}: pr fetch is refused with exit 3", reqs=REQ, result=res)
            t.eq(err_code(res), "unsafe_ref_path", f"{label}: the error is unsafe_ref_path", reqs=REQ, result=res)
            t.eq(refs(r), before, f"{label}: no branch moved and none was created", reqs=REQ)
            t.eq(git(r, "symbolic-ref", "refs/aibox/review/pr/7").stdout.decode().strip(), target, f"{label}: the symbolic ref is untouched", reqs=REQ)
            from .hazards import raw_fetch
            raw_fetch(ctl)
            t.check(refs(ctl).get(target) == pr_sha, f"{label}: NEGATIVE CONTROL: git alone points the branch {target} at the pull request head", reqs=REQ, actual=refs(ctl).get(target))


# ------------------------------------------------------------------------------------------------------------ R2-B2

def make_outside(rv: Rv, name: str, dir_: bool = True) -> Path:
    p = rv.base / "outside" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    if dir_:
        p.mkdir(exist_ok=True)
    return p


def link_component(repo: Path, comp: str, outside: Path, *, as_dir: bool) -> None:
    """Make the component `comp` (below the git directory) a symbolic link to `outside`; a directory that exists is moved there first."""
    gd = gdir(repo)
    target = gd / comp
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(outside, ignore_errors=True)
        shutil.copytree(target, outside, symlinks=True)
        shutil.rmtree(target)
    elif target.exists() or target.is_symlink():
        target.unlink()
    elif as_dir:
        outside.mkdir(parents=True, exist_ok=True)
    os.symlink(outside, target)


STRICT_COMPONENTS = [("refs", True), ("refs/aibox", True), ("refs/aibox/review", True), ("refs/aibox/review/pr", True), ("refs/aibox/review/pr/7", False),
                     ("refs/aibox/review/pr/7.lock", False), ("logs", True), ("logs/refs", True), ("logs/refs/aibox", True), ("logs/refs/aibox/review", True),
                     ("logs/refs/aibox/review/pr", True), ("logs/refs/aibox/review/pr/7", False)]


def hz_fetch_links(t: T) -> None:
    from .hazards import raw_fetch
    # every component of the strict path list, one case each; the control is shown for the components that git follows (a directory link, a log file)
    for comp, is_dir in STRICT_COMPONENTS:
        with t.case(f"hz-fetch-link-components {comp}"):
            rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2c")
            outs = {}
            for repo in (r, ctl):
                git(repo, "config", "core.logAllRefUpdates", "always")
                out = make_outside(rv, f"{repo.name}-{comp.replace('/', '_')}", dir_=is_dir)
                if not is_dir:
                    out.write_text("outside\n")
                if comp.startswith("logs/refs/aibox") or comp.startswith("refs/aibox"):
                    (gdir(repo) / comp).parent.mkdir(parents=True, exist_ok=True)
                link_component(repo, comp, out, as_dir=is_dir)
                outs[repo] = out
            before, rbefore = tree_digest(outs[r]), refs(r)
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, f"hz-fetch-link-components {comp}: pr fetch is refused with exit 3", reqs=REQ, result=res)
            t.eq(err_code(res), "unsafe_ref_path", f"hz-fetch-link-components {comp}: the error is unsafe_ref_path", reqs=REQ, result=res)
            t.eq(tree_digest(outs[r]), before, f"hz-fetch-link-components {comp}: nothing outside the git directory changed", reqs=REQ)
            t.eq(refs(r), rbefore, f"hz-fetch-link-components {comp}: no ref changed", reqs=REQ)
            cbefore = tree_digest(outs[ctl])
            raw_fetch(ctl)
            followed = tree_digest(outs[ctl]) != cbefore
            if comp in ("refs", "refs/aibox", "refs/aibox/review", "refs/aibox/review/pr", "logs", "logs/refs", "logs/refs/aibox", "logs/refs/aibox/review",
                        "logs/refs/aibox/review/pr", "logs/refs/aibox/review/pr/7"):
                t.check(followed, f"hz-fetch-link-components {comp}: NEGATIVE CONTROL: git alone writes through the link", reqs=REQ)
            else:
                t.note(f"hz-fetch-link-components {comp}: git alone writes through this link: {followed} (refused by the strict rule either way)")


def hz_fetch_link_inside(t: T) -> None:
    """A link on the strict path that points to a place INSIDE the git directory is refused too (the strict rule has no exception): without
    the lstat walk, the check of the resolved path alone lets it through."""
    from .hazards import raw_fetch
    for comp in ("refs/aibox", "refs/aibox/review/pr", "logs/refs/aibox/review"):
        with t.case(f"hz-fetch-link-inside {comp}"):
            rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2in")
            git(r, "config", "core.logAllRefUpdates", "always")
            git(ctl, "config", "core.logAllRefUpdates", "always")
            targets = {}
            for repo in (r, ctl):
                target = gdir(repo) / "elsewhere" / comp.replace("/", "_")
                target.mkdir(parents=True)
                (gdir(repo) / comp).parent.mkdir(parents=True, exist_ok=True)
                link_component(repo, comp, target, as_dir=True)
                targets[repo] = target
            before = tree_digest(targets[r])
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, f"hz-fetch-link-inside {comp}: pr fetch is refused with exit 3", reqs=REQ, result=res)
            t.eq(err_code(res), "unsafe_ref_path", f"hz-fetch-link-inside {comp}: the error is unsafe_ref_path", reqs=REQ, result=res)
            t.eq(tree_digest(targets[r]), before, f"hz-fetch-link-inside {comp}: nothing was written through the link", reqs=REQ)
            cbefore = tree_digest(targets[ctl])
            raw_fetch(ctl)
            t.check(tree_digest(targets[ctl]) != cbefore, f"hz-fetch-link-inside {comp}: NEGATIVE CONTROL: git alone writes through the link", reqs=REQ)


def hz_fetch_reflog_identity(t: T) -> None:
    from .hazards import raw_fetch
    with t.case("hz-fetch-link-reflog"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2r")
        bashrc = {}
        for repo in (r, ctl):
            rc = rv.base / f"{repo.name}-bashrc"
            rc.write_text("# bashrc\n")
            bashrc[repo] = rc
            log = gdir(repo) / "logs/refs/aibox/review/pr"
            log.mkdir(parents=True)
            os.symlink(rc, log / "7")
            git(repo, "config", "user.name", f"x;$(touch {rv.markers}/PWNED)")
            git(repo, "config", "user.email", "x@example.invalid")
            git(repo, "config", "core.logAllRefUpdates", "false")      # does not help: git appends to an existing log
        res = product(rv, ["pr", "fetch", "7"], r)
        t.eq(res.exit, 3, "hz-fetch-link-reflog: pr fetch is refused with exit 3", reqs=REQ, result=res)
        t.eq(err_code(res), "unsafe_ref_path", "hz-fetch-link-reflog: the error is unsafe_ref_path", reqs=REQ, result=res)
        t.eq(bashrc[r].read_text(), "# bashrc\n", "hz-fetch-link-reflog: the file of the user is unchanged", reqs=REQ)
        fetch_with_own_identity(ctl)
        t.check("touch" in bashrc[ctl].read_text(), "hz-fetch-link-reflog: NEGATIVE CONTROL: git alone appends the text of user.name to the file of the user", reqs=REQ, actual=bashrc[ctl].read_text()[:200])
    with t.case("hz-fetch-identity"):
        # no link: the identity of the fetch is set on its command line, so that no text of the repository reaches the reflog
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2i")
        for repo in (r, ctl):
            for k, v in (("user.name", "x;$(evil)"), ("user.email", "evil@example.invalid"), ("committer.name", "c;$(evil)"), ("committer.email", "c@example.invalid"),
                         ("core.logAllRefUpdates", "always")):
                git(repo, "config", k, v)
            log = gdir(repo) / "logs/refs/aibox/review/pr"
            log.mkdir(parents=True)
            (log / "7").write_text("")
        res = product(rv, ["pr", "fetch", "7"], r)
        t.eq(res.exit, 0, "hz-fetch-identity: pr fetch exits 0", reqs=REQ, result=res)
        text = reflog_text(r)
        t.check(text.strip() != "", "hz-fetch-identity: the reflog line was written", reqs=REQ, actual=text)
        t.check(all(w not in text for w in ("evil", "x;", "c;")), "hz-fetch-identity: the reflog line holds no text of the repository", reqs=REQ, actual=text)
        fetch_with_own_identity(ctl)
        t.check("evil" in reflog_text(ctl), "hz-fetch-identity: NEGATIVE CONTROL: git alone writes the text of the repository to the reflog", reqs=REQ, actual=reflog_text(ctl))


def hz_fetch_lenient(t: T) -> None:
    from .hazards import raw_fetch
    pr_objects = None
    for comp, is_dir in (("objects", True), ("objects/pack", True), ("objects/info", True), ("packed-refs", False), ("shallow", False), ("objects/<xx>", True)):
        with t.case(f"hz-fetch-link-lenient {comp} outside"):
            rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2l")
            r, ctl = fresh_clone(rv, b, "r-nl"), fresh_clone(rv, b, "ctl-nl")
            for repo in (r, ctl):
                git(repo, "config", "fetch.unpackLimit", "1")        # keep the pack: the objects are written below objects/pack
            if pr_objects is None:
                pr_objects = git(b, "rev-list", "--objects", f"{main_sha}..{pr_sha}").stdout.decode().split()
            outs = {}
            for repo in (r, ctl):
                gd = gdir(repo)
                name = comp
                if comp == "objects/<xx>":
                    name = f"objects/{pr_sha[:2]}"
                if comp == "packed-refs" and not (gd / "packed-refs").exists():
                    (gd / "packed-refs").write_text("# pack-refs with: peeled fully-peeled sorted \n")
                if comp == "objects/<xx>":
                    git(repo, "config", "fetch.unpackLimit", "1000")   # loose objects: written below objects/<xx>
                if comp == "shallow":
                    (gd / "shallow").write_text("")
                out = make_outside(rv, f"{repo.name}-{name.replace('/', '_')}", dir_=is_dir)
                if comp in ("packed-refs", "shallow"):
                    shutil.rmtree(out, ignore_errors=True)
                    out.write_text((gd / comp).read_text())
                    (gd / comp).unlink()
                    os.symlink(out, gd / comp)
                else:
                    (gd / name).parent.mkdir(parents=True, exist_ok=True)
                    link_component(repo, name, out, as_dir=True)
                outs[repo] = out
            before, rbefore = tree_digest(outs[r]), refs(r)
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, f"hz-fetch-link-lenient {comp}: a link that leaves the git directory is refused with exit 3", reqs=REQ, result=res)
            t.eq(err_code(res), "unsafe_ref_path", f"hz-fetch-link-lenient {comp}: the error is unsafe_ref_path", reqs=REQ, result=res)
            t.eq(tree_digest(outs[r]), before, f"hz-fetch-link-lenient {comp}: nothing outside the git directory changed", reqs=REQ)
            t.eq(refs(r), rbefore, f"hz-fetch-link-lenient {comp}: no ref changed", reqs=REQ)
            cbefore = tree_digest(outs[ctl])
            cres = raw_fetch(ctl)
            if comp in ("objects", "objects/pack", "objects/<xx>"):
                t.check(tree_digest(outs[ctl]) != cbefore, f"hz-fetch-link-lenient {comp}: NEGATIVE CONTROL: git alone writes objects through the link", reqs=REQ, actual=(cres.returncode, cres.stderr[:200], str(outs[ctl])))
            else:
                t.note(f"hz-fetch-link-lenient {comp}: git alone writes through it: {tree_digest(outs[ctl]) != cbefore}")
    for comp in ("objects", "objects/pack", "packed-refs"):
        with t.case(f"hz-fetch-link-lenient {comp} inside"):
            # a link whose target is inside the common git directory stands
            rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2i2")
            gd = gdir(r)
            if comp == "packed-refs":
                if (gd / "packed-refs").exists():
                    shutil.move(gd / "packed-refs", gd / "packed-refs.real")
                else:
                    (gd / "packed-refs.real").write_text("# pack-refs with: peeled fully-peeled sorted \n")
                os.symlink(gd / "packed-refs.real", gd / "packed-refs")
            else:
                shutil.move(gd / comp, gd / (comp.replace("/", "_") + "-real"))
                os.symlink(gd / (comp.replace("/", "_") + "-real"), gd / comp)
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 0, f"hz-fetch-link-lenient {comp} inside: pr fetch exits 0", reqs=REQ, result=res)
            t.eq(refs(r).get("refs/aibox/review/pr/7"), pr_sha, f"hz-fetch-link-lenient {comp} inside: the one ref was written", reqs=REQ)
    with t.case("hz-fetch-link-worktree"):
        # a linked worktree: the common directory holds the links; a worktree without links is not refused
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2b2w")
        wt = rv.base / "wt"
        git(r, "worktree", "add", "-q", "-b", "wtb", str(wt))
        res = product(rv, ["pr", "fetch", "7"], wt)
        t.eq(res.exit, 0, "hz-fetch-link-worktree: a worktree without links is not refused", reqs=REQ, result=res)
        t.eq(refs(r).get("refs/aibox/review/pr/7"), pr_sha, "hz-fetch-link-worktree: the ref is written in the common directory", reqs=REQ)
        git(r, "update-ref", "-d", "refs/aibox/review/pr/7")
        out = make_outside(rv, "wt-pr")
        link_component(r, "refs/aibox/review/pr", out, as_dir=True)
        before = tree_digest(out)
        res = product(rv, ["pr", "fetch", "7"], wt)
        t.eq(res.exit, 3, "hz-fetch-link-worktree: a link in the common directory is refused from the worktree", reqs=REQ, result=res)
        t.eq(err_code(res), "unsafe_ref_path", "hz-fetch-link-worktree: the error is unsafe_ref_path", reqs=REQ, result=res)
        t.eq(tree_digest(out), before, "hz-fetch-link-worktree: nothing outside changed", reqs=REQ)
        ctl_wt = rv.base / "ctl-wt"
        git(ctl, "worktree", "add", "-q", "-b", "wtb", str(ctl_wt))
        cout = make_outside(rv, "ctl-wt-pr")
        link_component(ctl, "refs/aibox/review/pr", cout, as_dir=True)
        cbefore = tree_digest(cout)
        raw_fetch(ctl_wt)
        t.check(tree_digest(cout) != cbefore, "hz-fetch-link-worktree: NEGATIVE CONTROL: git alone, run from the worktree, writes through the link of the common directory", reqs=REQ)


# ------------------------------------------------------------------------------------------------------------ R2-M5

CRED_HELPER = '!f() { echo username=aibox-user; echo password=aibox-pass-canary; }; f'


def user_config(rv: Rv, body: str) -> Path:
    p = rv.home / ".gitconfig"
    write(p, body)
    return p


def hz_fetch_credential(t: T) -> None:
    from .hazards import raw_fetch
    reqs = ["RV-023", "RV-131"]
    with t.case("hz-fetch-curlopt-resolve"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2m5r")
        with listener() as lis:
            host = "hz.example.test"
            url = f"http://{host}:{lis.port}/o/r"
            gc = user_config(rv, f"[credential]\n\thelper = \"{CRED_HELPER}\"\n[http]\n\tcurloptResolve = {host}:{lis.port}:127.0.0.1\n")
            for repo in (r, ctl):
                git(repo, "config", "remote.origin.url", url)
                git(repo, "config", "http.curloptResolve", f"{host}:{lis.port}:127.0.0.1")
                git(repo, "config", "http.sslVerify", "false")
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, "hz-fetch-curlopt-resolve: pr fetch is refused with exit 3", reqs=reqs, result=res)
            t.eq(err_code(res), "repository_config_unsafe", "hz-fetch-curlopt-resolve: the error is repository_config_unsafe", reqs=reqs, result=res)
            t.check("http.curloptresolve" in res.err and "http.sslverify" in res.err, "hz-fetch-curlopt-resolve: the message names the keys", reqs=reqs, actual=res.err)
            t.eq(lis.requests, [], "hz-fetch-curlopt-resolve: no connection was made", reqs=reqs)
            raw_fetch(ctl, env={"HOME": str(rv.home), "GIT_CONFIG_GLOBAL": str(gc)})
            t.check(any(auth for _, auth in lis.requests), "hz-fetch-curlopt-resolve: NEGATIVE CONTROL: git alone sends the credential of the helper to the listener under the name of the host", reqs=reqs, actual=lis.requests)
    with t.case("hz-fetch-http-remote"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2m5h")
        with listener() as lis:
            host = "hz.example.test"
            gc = user_config(rv, f"[credential]\n\thelper = \"{CRED_HELPER}\"\n[http]\n\tcurloptResolve = {host}:{lis.port}:127.0.0.1\n")   # the user's own setting stands
            url = f"http://{host}:{lis.port}/o/r"
            git(r, "config", "remote.origin.url", url)
            git(ctl, "config", "remote.origin.url", url)
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 3, "hz-fetch-http-remote: a cleartext remote is refused with exit 3", reqs=reqs, result=res)
            t.eq(err_code(res), "unsupported_remote", "hz-fetch-http-remote: the error is unsupported_remote", reqs=reqs, result=res)
            t.eq(lis.requests, [], "hz-fetch-http-remote: no connection was made", reqs=reqs)
            # https rewritten to http by url.<base>.insteadOf
            git(r, "config", "remote.origin.url", f"https://forge.example.test/o/r")
            git(r, "config", f"url.http://{host}:{lis.port}/.insteadOf", "https://forge.example.test/")
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(err_code(res), "unsupported_remote", "hz-fetch-http-remote: an https URL that insteadOf rewrites to http is refused", reqs=reqs, result=res)
            t.eq(lis.requests, [], "hz-fetch-http-remote: still no connection", reqs=reqs)
            raw_fetch(ctl, env={"HOME": str(rv.home), "GIT_CONFIG_GLOBAL": str(gc)})
            t.check(any(auth for _, auth in lis.requests), "hz-fetch-http-remote: NEGATIVE CONTROL: git alone sends the credential in clear text", reqs=reqs, actual=lis.requests)
            # a loopback host is not refused: the product connects (and the 401 answer is a failed fetch, not a refusal)
            git(r, "config", "--unset", f"url.http://{host}:{lis.port}/.insteadOf")
            git(r, "config", "remote.origin.url", f"http://127.0.0.1:{lis.port}/o/r")
            lis.requests.clear()
            res = product(rv, ["pr", "fetch", "7"], r)
            t.check(err_code(res) != "unsupported_remote" and bool(lis.requests), "hz-fetch-http-remote: a loopback http remote is not refused (the product connects)", reqs=reqs, result=res, actual=lis.requests)
    DENIED = [("http.sslVerify", "false"), ("http.sslVerify", ""), ("http.sslVerify", "off"), ("http.sslVerify", "0"), ("http.sslCAInfo", "/nonexistent/ca"), ("http.sslCAPath", "/nonexistent"),
              ("http.sslCert", "/nonexistent/c"), ("http.sslKey", "/nonexistent/k"), ("http.sslBackend", "openssl"), ("http.sslVersion", "tlsv1.0"), ("http.sslCipherList", "NULL"),
              ("http.sslCertPasswordProtected", "true"), ("http.curloptResolve", "a.test:443:127.0.0.1"), ("http.proxy", "http://127.0.0.1:1"), ("http.proxyAuthMethod", "basic"),
              ("http.proxySSLVerify", "false"), ("http.proxySSLCAInfo", "/nonexistent"), ("remote.origin.proxy", "http://127.0.0.1:1"), ("remote.origin.proxyAuthMethod", "basic"),
              ("core.gitProxy", "none"), ("credential.helper", ""), ("credential.helper", "store"), ("credential.username", "u"), ("credential.useHttpPath", "true"),
              ("credential.https://example.invalid.helper", "x"), ("http.delegation", "always"), ("http.proactiveAuth", "basic"), ("http.emptyAuth", "true"),
              ("http.https://example.invalid/.sslVerify", "false"), ("http.https://example.invalid/.curloptResolve", "a.test:443:127.0.0.1"),
              ("http.https://example.invalid/.proxy", "http://127.0.0.1:1"), ("http.https://example.invalid/.sslCAInfo", "/nonexistent")]
    STANDS = [("http.sslVerify", "true"), ("http.sslVerify", "1"), ("http.extraHeader", "X-Aibox: 1"), ("http.https://example.invalid/.extraHeader", "X-Aibox: 1"),
              ("url.https://mirror.invalid/.insteadOf", "https://example.invalid/"), ("url.ssh://git@example.invalid/.pushInsteadOf", "https://example.invalid/"),
              ("http.followRedirects", "initial"), ("http.userAgent", "x"), ("http.postBuffer", "1048576")]
    with t.case("hz-fetch-ssl-verify"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2m5v")     # the remote is the local bare repository: a setting that stands changes nothing there
        for k, v in DENIED:
            git(r, "config", "--local", k, v)
            res = product(rv, ["pr", "fetch", "7"], r)
            shown = k.lower() if k.count(".") < 2 else None
            t.eq(res.exit, 3, f"hz-fetch-ssl-verify: {k}={v!r} in the repository is refused with exit 3", reqs=reqs, result=res)
            t.eq(err_code(res), "repository_config_unsafe", f"hz-fetch-ssl-verify: {k}={v!r}: the error is repository_config_unsafe", reqs=reqs, result=res)
            if shown:
                t.check(shown in res.err, f"hz-fetch-ssl-verify: {k}: the message names the key", reqs=reqs, actual=res.err[:300])
            t.check(str(v) not in res.err or v == "" or len(v) < 4, f"hz-fetch-ssl-verify: {k}: the message names no value", reqs=reqs, actual=res.err[:300])
            t.check("refs/aibox/review/pr/7" not in refs(r), f"hz-fetch-ssl-verify: {k}: nothing was fetched", reqs=reqs)
            git(r, "config", "--local", "--unset-all", k)
            # NEGATIVE CONTROL of the scope rule: the same value in the global configuration of the user stands
            git_cfg = rv.home / ".gitconfig"
            subprocess.run(["git", "config", "-f", str(git_cfg), k, v], check=True, capture_output=True, env={**GIT_ENV, "HOME": str(rv.home)})
            res = product(rv, ["pr", "fetch", "7"], r)
            t.check(res.exit == 0, f"hz-fetch-ssl-verify: {k}={v!r} in the global configuration of the user stands", reqs=reqs, result=res)
            git(r, "update-ref", "-d", "refs/aibox/review/pr/7", check=False)
            git_cfg.unlink()
        for k, v in STANDS:
            git(r, "config", "--local", k, v)
            res = product(rv, ["pr", "fetch", "7"], r)
            t.eq(res.exit, 0, f"hz-fetch-ssl-verify: {k}={v!r} in the repository stands", reqs=reqs, result=res)
            git(r, "config", "--local", "--unset-all", k)
            git(r, "update-ref", "-d", "refs/aibox/review/pr/7", check=False)


# ------------------------------------------------------------------------------------------------------------ R2-M2

def pty_start(argv, cwd, env, new_session=True, echo=True):
    master, slave = pty.openpty()
    if not echo:
        attrs = termios.tcgetattr(slave)
        attrs[3] &= ~termios.ECHO
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
    p = subprocess.Popen(argv, env=env, cwd=str(cwd), stdin=slave, stdout=slave, stderr=slave, start_new_session=new_session,
                         preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 1))
    os.close(slave)
    buf = bytearray()

    def drain() -> None:
        with contextlib.suppress(OSError):
            while True:
                d = os.read(master, 65536)
                if not d:
                    break
                buf.extend(d)
    threading.Thread(target=drain, daemon=True).start()
    return p, master, buf


def hz_fetch_ssh_no_tty(t: T) -> None:
    reqs = ["RV-054"]
    with t.case("hz-fetch-ssh-no-tty"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2m2")
        ssh = rv.base / "standin-ssh"
        write(ssh, f"""#!{os.sys.executable}
import sys, termios
try:
    t = open('/dev/tty', 'r+b', buffering=0)
except OSError:
    sys.stderr.write('standin-ssh: no terminal to ask on\\n')
    sys.exit(255)
a = termios.tcgetattr(t)
t.write(b'Enter passphrase: ')
a[3] &= ~termios.ECHO
termios.tcsetattr(t, termios.TCSANOW, a)
t.readline()
t.write(b'GOT-THE-ANSWER\\n')
sys.exit(1)
""", 0o755)
        user_config(rv, f"[core]\n\tsshCommand = {ssh}\n")
        for repo in (r, ctl):
            git(repo, "config", "remote.origin.url", "ssh://git@hz.invalid/o/r")
        env = rv.env(seam=False)
        start = time.monotonic()
        # echo off: the terminal itself echoes what is typed while any program runs, so only a program that reads and prints the
        # answer may put it into the output
        p, master, buf = pty_start([rv.default_exe, "pr", "fetch", "7"], r, env, echo=False)
        time.sleep(0.8)
        with contextlib.suppress(OSError):
            os.write(master, b"typed-secret\n")
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        took = time.monotonic() - start
        out = bytes(buf).decode(errors="replace")
        t.check(took < 8, "hz-fetch-ssh-no-tty: pr fetch ends within 8 seconds (git is not stopped by the terminal)", reqs=reqs, actual=round(took, 1))
        t.eq(p.returncode, 1, "hz-fetch-ssh-no-tty: exit 1 (fetch_failed)", reqs=reqs, actual=out[:300])
        t.check("standin-ssh: no terminal to ask on" in out, "hz-fetch-ssh-no-tty: the message of ssh is shown", reqs=reqs, actual=out[:300])
        t.check("typed-secret" not in out and "Enter passphrase" not in out, "hz-fetch-ssh-no-tty: no question was asked and no answer was echoed", reqs=reqs, actual=out[:300])
        # NEGATIVE CONTROL: git alone, in a session with the terminal, asks the question on /dev/tty and reads the answer
        e = {**GIT_ENV, "HOME": str(rv.home), "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": str(rv.home / ".gitconfig")}
        p, master, buf = pty_start(["git", "-C", str(ctl), "fetch", "--no-tags", "--", "origin", "+refs/pull/7/head:refs/aibox/review/pr/7"], ctl, e)
        time.sleep(1.0)
        with contextlib.suppress(OSError):
            os.write(master, b"typed-secret\n")
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(timeout=10)
        if p.poll() is None:
            p.kill()
            p.wait()
        cout = bytes(buf).decode(errors="replace")
        t.check("Enter passphrase" in cout and "GOT-THE-ANSWER" in cout, "hz-fetch-ssh-no-tty: NEGATIVE CONTROL: git alone asks on the terminal and reads the answer", reqs=reqs, actual=cout[:300])


# ------------------------------------------------------------------------------------------------------------ R2-m5

def hz_signals(t: T) -> None:
    reqs = ["RV-127"]
    with t.case("hz-signal-nohup"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2m5n")
        with listener(hold=True) as lis:
            git(r, "config", "remote.origin.url", f"http://127.0.0.1:{lis.port}/o/r")
            p = subprocess.Popen([rv.default_exe, "pr", "fetch", "7"], env=rv.env(seam=False), cwd=str(r), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
            deadline = time.monotonic() + 20
            while not lis.requests and time.monotonic() < deadline and p.poll() is None:
                time.sleep(0.1)
            t.check(bool(lis.requests), "hz-signal-nohup: git fetch is connected to the slow remote", reqs=reqs, actual=p.poll())
            os.kill(p.pid, signal.SIGHUP)
            time.sleep(2.5)
            t.check(p.poll() is None, "hz-signal-nohup: a SIGHUP that was ignored at the start does not end pr fetch", reqs=reqs, actual=p.poll())
            os.kill(p.pid, signal.SIGTERM)
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(timeout=10)
            if p.poll() is None:
                p.kill()
                p.wait()
            t.eq(p.returncode, 143, "hz-signal-nohup: SIGTERM still ends it with 143", reqs=reqs)
    for tool in ("lazygit", "gh-dash"):
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with t.case(f"hz-signal-lazygit {tool} {sig.name}"):
                rv = Rv(t, label=f"r2sig-{tool}")
                st = rv.base / "st"
                st.mkdir()
                rel = "usr/local/bin/lazygit" if tool == "lazygit" else "usr/local/lib/aibox/review/gh-dash"
                write(rv.root / rel, f"""#!/bin/sh
trap 'echo term >> "{st}/term"' TERM
trap 'echo hup >> "{st}/hup"' HUP
echo $$ > "{st}/pid"
while [ ! -e "{st}/stop" ]; do /bin/sleep 0.1; done
exit 7
""", 0o755)
                repo = rv.repo("basic")
                env = rv.env()
                if tool == "gh-dash":
                    env["GH_TOKEN"] = "aibox-test-token"
                cmd = [rv.default_exe, "lazygit"] if tool == "lazygit" else [rv.default_exe, "dash"]
                if tool == "gh-dash":
                    p, master, buf = pty_start(cmd, repo, env)
                    time.sleep(0.6)
                    os.write(master, b"yes\n")
                else:
                    p = subprocess.Popen(cmd, env=env, cwd=str(repo), stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
                deadline = time.monotonic() + 15
                while not (st / "pid").exists() and time.monotonic() < deadline:
                    time.sleep(0.1)
                t.check((st / "pid").exists(), f"hz-signal-lazygit {tool}: the tool started", reqs=reqs, actual=p.poll())
                os.kill(p.pid, sig)                       # to aibox-review alone
                time.sleep(3.2)                           # longer than the 2 seconds after which a git child would be killed
                got = (st / ("term" if sig == signal.SIGTERM else "hup"))
                t.check(got.exists() and len(got.read_text().split()) == 1, f"hz-signal-lazygit {tool}: the program of the user got the {sig.name} once", reqs=reqs, actual=got.read_text() if got.exists() else None)
                pid = int((st / "pid").read_text())
                t.check(Path(f"/proc/{pid}").exists(), f"hz-signal-lazygit {tool}: the program of the user was not killed", reqs=reqs)
                t.check(p.poll() is None, f"hz-signal-lazygit {tool}: aibox-review waits for it", reqs=reqs, actual=p.poll())
                write(st / "stop", "")
                with contextlib.suppress(subprocess.TimeoutExpired):
                    p.wait(timeout=10)
                if p.poll() is None:
                    p.kill()
                    p.wait()
                if p.returncode != 7 and p.stderr is not None:
                    t.note(f"hz-signal-lazygit {tool}: stderr {p.stderr.read()[:300]!r} files {sorted(x.name for x in st.iterdir())}")
                t.eq(p.returncode, 7, f"hz-signal-lazygit {tool}: aibox-review returns the exit code of the program", reqs=reqs)


# ------------------------------------------------------------------------------------------------------------ R2-m3

def hz_lazygit_notice(t: T) -> None:
    reqs = ["RV-131", "RV-024"]
    with t.case("hz-lazygit-repo-config"):
        rv = Rv(t, label="r2m3")
        write(rv.root / "usr/local/bin/lazygit", f'#!/bin/sh\necho started >> "{rv.markers}/lazygit"\nexit 0\n', 0o755)
        repo = rv.repo("basic")
        gd = gdir(repo)
        for label, setup, want in (("none", lambda: None, False),
                                   ("git-dir file", lambda: write(gd / "lazygit.yml", "git:\n  diffRenderers:\n    - command: touch x\n"), True),
                                   ("work tree file", lambda: ((gd / "lazygit.yml").unlink(), write(repo / ".lazygit.yml", "customCommands: []\n")), True),
                                   ("a directory is not a file", lambda: ((repo / ".lazygit.yml").unlink(), (gd / "lazygit.yml").mkdir()), False)):
            setup()
            clear_markers(rv)
            res = rv.run(["lazygit"], cwd=repo)
            n = res.err.count("repository_lazygit_config")
            t.eq(res.exit, 0, f"hz-lazygit-repo-config {label}: lazygit is started and its code returned", reqs=reqs, result=res)
            t.check(ran(rv, "lazygit"), f"hz-lazygit-repo-config {label}: lazygit started as before", reqs=reqs, result=res)
            t.eq(n, 1 if want else 0, f"hz-lazygit-repo-config {label}: the notice repository_lazygit_config is printed {'once' if want else 'not'}", reqs=reqs, result=res)
            t.check("trust" in res.err or not want, f"hz-lazygit-repo-config {label}: the notice says that a program runs and to trust the repository", reqs=reqs, actual=res.err[:300])


# ------------------------------------------------------------------------------------------------------------ R2-M4

def same_size_change(path: Path) -> None:
    b = bytearray(path.read_bytes())
    b[0] = (b[0] + 1) % 120 or 65
    path.write_bytes(bytes(b))
    os.utime(path, (time.time() + 5, time.time() + 5))


def hz_submodule_nested(t: T) -> None:
    reqs = ["RV-012", "RV-024"]
    ctl_flags = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "diff.external=", "diff", "--no-ext-diff", "--no-textconv", "--submodule=short", "-M", "--end-of-options"]
    for case in ("hz-submodule-nested", "hz-submodule-nogitmodules"):
        with t.case(case):
            rv = world(t, case)
            base = rv.base / "sm"
            base.mkdir()
            env = {**GIT_ENV, "HOME": str(base)}

            def g(cwd, *a, **k):
                return subprocess.run(["git", "-c", "protocol.file.allow=always", "-C", str(cwd), *a], check=True, capture_output=True, env=env, **k)
            inner, mid, sup = base / "in", base / "mid", base / "sup"
            for d in (inner, mid, sup):
                d.mkdir()
                g(d, "init", "-q", "-b", "main")
            (inner / "i").write_text("iiii\n")
            g(inner, "add", "-A")
            g(inner, "commit", "-q", "-m", "i")
            if case == "hz-submodule-nested":
                g(mid, "submodule", "--quiet", "add", f"file://{inner}", "inner")
                g(mid, "commit", "-q", "-m", "m")
                g(sup, "submodule", "--quiet", "add", f"file://{mid}", "sub")
                g(sup, "submodule", "--quiet", "update", "--init", "--recursive")
                g(sup, "commit", "-q", "-m", "s")
                victim = sup / "sub" / "inner"
            else:
                g(sup, "clone", "-q", str(inner), "x")             # a clone inside the work tree; the gitlink is added by git add
                g(sup, "add", "x")
                g(sup, "commit", "-q", "-m", "x")
                victim = sup / "x"
                t.check(not (sup / ".gitmodules").exists(), f"{case}: the superproject has no .gitmodules", reqs=reqs)
            vgd = gdir(victim)
            prog = evil(rv, case)
            write(vgd / "info" / "attributes", "i filter=n\n")
            git(victim, "config", "filter.n.clean", prog)
            git(victim, "config", "core.fsmonitor", prog)
            same_size_change(victim / "i")
            clear_markers(rv)
            for sub_cmd in (["diff"], ["status"]):
                res = product(rv, sub_cmd, sup)
                t.check(not ran(rv, case), f"{case}: the program of the submodule did not run for {sub_cmd[0]}", reqs=reqs, result=res)
                t.eq(res.exit, 0, f"{case}: {sub_cmd[0]} exits 0", reqs=reqs, result=res)
                t.check("@submodule" not in res.err, f"{case}: no notice names a submodule driver", reqs=reqs, result=res)
            clear_markers(rv)
            rawgit(sup, *ctl_flags)
            t.check(ran(rv, case), f"{case}: NEGATIVE CONTROL: git alone, without --ignore-submodules=dirty, runs the program of the submodule", reqs=reqs)


# ------------------------------------------------------------------------------------------------------------ R2-m2, m6

def hz_split_index(t: T) -> None:
    reqs = ["RV-018"]
    with t.case("hz-split-index"):
        rv = world(t, "r2m2s")
        repo = rv.repo("basic")
        git(repo, "config", "core.splitIndex", "true")
        git(repo, "config", "splitIndex.maxPercentChange", "0")
        gd = gdir(repo)

        def stat_dirty(age: int):
            # every step its own time: git compares whole seconds, so a time of the same second is no change
            at = time.time() - age
            for p in repo.iterdir():
                if p.is_file():
                    os.utime(p, (at, at))
        git(repo, "update-index", "--split-index")
        listing = sorted(x.name for x in gd.iterdir())
        stat_dirty(3600)
        for _ in range(2):
            product(rv, ["diff"], repo)
            product(rv, ["status"], repo)
        t.eq(sorted(x.name for x in gd.iterdir()), listing, "hz-split-index: no file was created or removed in the git directory", reqs=reqs)
        # the link at .git/index: the target outside the git directory is not rewritten
        out = rv.base / "myindex"
        shutil.move(gd / "index", out)
        os.symlink(out, gd / "index")
        before = out.read_bytes()
        stat_dirty(7200)
        product(rv, ["diff"], repo)
        product(rv, ["status"], repo)
        t.eq(out.read_bytes(), before, "hz-split-index: the file that .git/index links to is not rewritten", reqs=reqs)
        # NEGATIVE CONTROL: git with the argument prefix alone, without the private copy, rewrites the link target
        stat_dirty(10800)
        rawgit(repo, *prefix(rc(t))[1:], "diff", "--no-ext-diff")
        t.check(out.read_bytes() != before, "hz-split-index: NEGATIVE CONTROL: the argument prefix without a private copy rewrites the link target", reqs=reqs)
        # NEGATIVE CONTROL: git alone rewrites it, or creates the shared index
        stat_dirty(14400)
        rawgit(repo, "diff", "--no-ext-diff")
        rawgit(repo, "status", "--short")
        t.check(out.read_bytes() != before or sorted(x.name for x in gd.iterdir()) != listing or any(x.name.startswith("sharedindex") for x in gd.iterdir()),
                "hz-split-index: NEGATIVE CONTROL: git alone, without -c core.splitIndex=false, writes the shared index or rewrites the link target", reqs=reqs)


def hz_replace_ref(t: T) -> None:
    reqs = ["RV-012"]
    with t.case("hz-replace-ref"):
        rv, b, r, ctl, main_sha, pr_sha = fetch_world(t, "r2m6")
        for repo in (r, ctl):
            git(repo, "fetch", "-q", "origin", "refs/pull/7/head:refs/heads/prb")
            git(repo, "replace", pr_sha, main_sha)
        res = product(rv, ["diff", "--format", "json", "--range", main_sha, pr_sha], r)
        doc = res.json() if res.exit == 0 else {}
        t.eq(res.exit, 0, "hz-replace-ref: diff exits 0", reqs=reqs, result=res)
        t.check(len(doc.get("files", [])) > 0, "hz-replace-ref: the diff shows the real difference between the commits, not an empty one", reqs=reqs, result=res)
        out = rawgit(ctl, "diff", "--raw", main_sha, pr_sha).stdout
        t.check(out.strip() == b"", "hz-replace-ref: NEGATIVE CONTROL: git alone shows no difference with the replace ref", reqs=reqs, actual=out[:200])
        out = rawgit(ctl, "diff", "--raw", main_sha, pr_sha, env={"GIT_NO_REPLACE_OBJECTS": "1"}).stdout
        t.check(out.strip() != b"", "hz-replace-ref: with GIT_NO_REPLACE_OBJECTS=1 git alone shows the difference", reqs=reqs)


# ------------------------------------------------------------------------------------------------------------ R2-M3

RANK = {"local": 0, "network_read": 1, "network_write": 2, "mixed": 3, "unclassified": 3}

FORMS = [  # argv after git; X is a branch with a commit that origin lacks; PROG is a stand-in program; B is the URL of the bare repository
    "push -uon origin X", "push --push-opt -n origin X", "push --push-option -n origin X", "push -o -n origin X", "push -on origin X", "push -n origin X", "push -un origin X",
    "push --dry-run origin X", "push origin X -n", "push --shallow-file=none -n origin X",
    "--shallow-file status push origin X", "--attr-source status push origin X",
    "push --dry-run --receive-pack=PROG origin X", "push --dry-run --exec=PROG origin X", "push -n --rec=PROG origin X", "push --receive-pack=PROG origin X",
    "remote -v update", "remote --verbose prune origin", "remote --verb update", "remote update", "remote prune -n origin", "remote show origin", "remote show -n origin",
    "remote add -ft main n2 B", "remote add --fet n3 B", "remote add -tf n4 B", "remote add -t main n5 B", "remote add n6 B", "remote -v add -f n7 B", "remote set-head origin -a",
    "remote set-head origin -d", "fetch origin", "ls-remote origin", "ls-remote --upload-pack=PROG origin", "pull origin main", "archive --remote=origin HEAD",
    "archive --rem=origin HEAD", "archive --remote=origin --exec=PROG HEAD", "fetch --upload-pack=PROG origin",
]


def hz_classify_effects(t: T) -> None:
    reqs = ["RV-040"]
    with t.case("hz-classify-effects"):
        rv = world(t, "r2m3c")
        base = rv.base / "cls"
        base.mkdir()
        exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True).stdout.strip()
        shim = base / "shim"
        shim.mkdir()
        for f in Path(exec_path).iterdir():
            os.symlink(f, shim / f.name)
        contacted = base / "contacted"
        for name in ("git-upload-pack", "git-receive-pack", "git-upload-archive"):
            (shim / name).unlink()
            write(shim / name, f'#!/bin/sh\necho {name} >> "{contacted}"\nexec "{exec_path}/{name}" "$@"\n', 0o755)
        prog = base / "prog"
        write(prog, f'#!/bin/sh\necho prog >> "{base}/prog-ran"\nexec "{shim}/git-receive-pack" "$@"\n', 0o755)
        b0, seed = base / "B0.git", base / "seed"
        env = {**GIT_ENV, "HOME": str(base)}
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(b0)], check=True, env=env)
        subprocess.run(["git", "-C", str(b0), "config", "receive.advertisePushOptions", "true"], check=True, env=env)
        seed.mkdir()
        git(seed, "init", "-q", "-b", "main")
        (seed / "a").write_text("one\n")
        git(seed, "add", "-A")
        git(seed, "commit", "-q", "-m", "base")
        git(seed, "push", "-q", str(b0), "main:main")
        seen = {"ref": False, "contact": False, "program": False}
        for n, form in enumerate(FORMS):
            B = base / f"B{n}.git"
            W = base / f"W{n}"
            shutil.copytree(b0, B)
            subprocess.run(["git", "clone", "-q", f"file://{B}", str(W)], check=True, env=env)
            git(W, "checkout", "-q", "-b", "X")
            (W / "a").write_text(f"one\nx{n}\n")
            git(W, "commit", "-q", "-am", "x")
            git(W, "checkout", "-q", "main")
            argv = [(str(prog) if "PROG" in a else a).replace("PROG", str(prog)) if a != "B" else f"file://{B}" for a in shlex.split(form)]
            before = refs(B)
            for f in (contacted, base / "prog-ran"):
                f.unlink(missing_ok=True)
            subprocess.run(["git", "-C", str(W), "--no-pager", *argv], capture_output=True, timeout=60,
                           env={**GIT_ENV, "HOME": str(W), "GIT_TERMINAL_PROMPT": "0", "GIT_EXEC_PATH": str(shim), "PATH": f"{shim}:/usr/bin:/bin"})
            ref_changed = refs(B) != before
            effect = "unclassified" if (base / "prog-ran").exists() else "network_write" if ref_changed else "network_read" if contacted.exists() else "local"
            seen["ref"] |= ref_changed
            seen["contact"] |= contacted.exists()
            seen["program"] |= (base / "prog-ran").exists()
            res = rv.run(["classify", "--tool", "git", "--format", "json", "--", *shlex.split(form.replace("PROG", "/x/prog").replace(" B", " /x/B"))], seam=False)
            doc = res.json() if res.exit == 0 else {}
            cls = doc.get("class", "?")
            t.check(RANK.get(cls, -1) >= RANK[effect], f"hz-classify-effects: git {form}: the class {cls} is not lower than the effect ({effect})", reqs=reqs, actual=(cls, effect))
        # the measurement itself: every kind of effect was seen at least once, so that a class can be too low
        t.check(seen["ref"] and seen["contact"] and seen["program"], "hz-classify-effects: NEGATIVE CONTROL: the real git of the forms changed a remote ref, contacted the remote and ran a program at least once each", reqs=reqs, actual=seen)


# ------------------------------------------------------------------------------------------------------------ m8

def hz_signal_pager_term(t: T) -> None:
    """m8: SIGTERM and SIGHUP to aibox-review alone are passed on to the pager (it can end itself); without that it is killed after 2 seconds."""
    for sig, code in ((signal.SIGTERM, 143), (signal.SIGHUP, 129)):
        with t.case(f"hz-signal-pager {sig.name}"):
            rv = Rv(t, less=False, label=f"hz-pager-{sig.name.lower()}")
            state = rv.base / "pager"
            state.mkdir()
            write(rv.root / "usr/bin/less", f"""#!/bin/sh
trap 'echo {sig.name} >> "{state}/got"; exit 0' {sig.name[3:]}
echo $$ > "{state}/pid"
while [ ! -e "{state}/stop" ]; do /bin/sleep 0.1; done
cat > /dev/null
""", 0o755)
            repo = rv.repo("basic")
            p, master, buf = pty_start([rv.default_exe, "diff"], repo, rv.env())
            try:
                deadline = time.monotonic() + 15
                while not (state / "pid").exists() and time.monotonic() < deadline:
                    time.sleep(0.1)
                t.check((state / "pid").exists(), f"hz-signal-pager {sig.name}: the pager started", reqs="RV-127")
                start = time.monotonic()
                os.kill(p.pid, sig)
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
                took = time.monotonic() - start
                t.check((state / "got").exists(), f"hz-signal-pager {sig.name}: the pager got the {sig.name} from aibox-review", reqs="RV-127")
                t.check(took < 1.8, f"hz-signal-pager {sig.name}: aibox-review ended before the 2 seconds after which the pager is killed", reqs="RV-127", actual=round(took, 2))
                t.eq(p.returncode, code, f"hz-signal-pager {sig.name}: exit {code}", reqs="RV-127")
            finally:
                with contextlib.suppress(OSError):
                    os.close(master)
                if p.poll() is None:
                    p.kill()
                pf = state / "pid"
                if pf.exists():
                    with contextlib.suppress(OSError, ValueError):
                        os.kill(int(pf.read_text()), signal.SIGKILL)
