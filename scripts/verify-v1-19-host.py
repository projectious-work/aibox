#!/usr/bin/env python3
"""V1-19 host and network journeys J-DM-30 to J-DM-33 of docs/specs/docs-matrix/v1.

Every network or publishing step needs an explicit option; nothing here ever pushes to the real `gh-pages` branch.

  --selftest                         offline self test of this harness, no product needed
  --confirm-disposable               the operator confirms a disposable linux/amd64 host (required for every journey)
  J-DM-30  --site-dir DIR --observations FILE  (or a tty)   browser matrix on a local static server
  J-DM-31  --real-remote URL --confirm-network-read         dry runs against the real publication branch (reads only)
  J-DM-32  --fork-remote URL --fork-base-url URL --site-dir DIR --confirm-publish   disposable Pages fork
  J-DM-33  --published-url URL --binary FILE --confirm-network-read   published artifact and documentation

A real Pages deploy (J-DM-32 pushes to the disposable fork) refuses to run without --confirm-publish, refuses the
real repository, and runs the whole sequence as dry runs first; the pushes follow only when every dry run passed.
The facts a browser alone can establish are never inferred: they come from --observations (written by the human or a
headless driver) or from an interactive question; a missing answer fails the journey.
"""
from __future__ import annotations

import argparse
import contextlib
import functools
import http.server
import itertools
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests" / "acceptance" / "v1-19"))
from dm19 import model as M  # noqa: E402
from dm19 import schema as JS  # noqa: E402
from dm19.mcp import MCPSession, structured  # noqa: E402

SPEC = REPO / "docs" / "specs" / "docs-matrix" / "v1"
REAL_REPO = re.compile(r"github\.com[:/]projectious-work/aibox(\.git)?/?$", re.I)
JOURNEYS = ("J-DM-30", "J-DM-31", "J-DM-32", "J-DM-33")
FACTS = ["archiveTreeSha256Matches", "menuCandidateMatches", "v0PreservedAfterV1Deploy", "v1PreservedAfterV0Deploy", "noJavascriptMenuComplete",
         "keyboardOperable", "missingPageFallsBack", "searchWorks", "legacyScriptListUnchanged", "allReleasesPageCurrent"]
BROWSER_FACTS = {  # asked of the human or the headless driver, never inferred
    "noJavascriptMenuComplete": "With JavaScript disabled, does the dropdown list the whole build-time list on each of the four sites?",
    "keyboardOperable": "Do Enter, Space, Escape and Tab behave as menu.keyboard, with exactly one aria-current item?",
    "missingPageFallsBack": "Does an entry without an equivalent page land on the target's home page with the explanation?",
    "searchWorks": "Do in-page search and the assets work on every site?",
    "legacyScriptListUnchanged": "On the v0.28-v0.33 and the v0.35 legacy archive pages, with JavaScript on: no withdrawn or unlisted entry, no 'Current (' prerelease or null item?",
    "allReleasesPageCurrent": "Is the All releases page current and listing the shown entries?",
    "failingManifestKeepsList": "With the manifest request failing, does the list stay and no error show?",
}


class Refusal(Exception):
    """A refusal to run: exit 2."""


class Missing(Exception):
    """A missing input: the journey fails with 'missing input: ...'."""


LOG_DIR: Path | None = None       # complete stdout and stderr of every child process are written here (M4)
_SEQ = itertools.count(1)


class Journey:
    def __init__(self, jid: str):
        self.id, self.checks, self.failures, self.notes, self.t0, self.lines = jid, 0, [], [], time.time(), []

    def check(self, ok: bool, what: str, detail: str = "") -> bool:
        self.checks += 1
        self.lines.append(f"{'ok  ' if ok else 'FAIL'} {what}" + (f"\n       {detail}" if detail else ""))
        if not ok:
            self.failures.append(what + (f" ({detail})" if detail else ""))
        return bool(ok)

    def missing(self, what: str):
        self.checks += 1
        self.failures.append(f"missing input: {what}")
        self.lines.append(f"FAIL missing input: {what}")

    def note(self, text: str):
        self.notes.append(text)
        self.lines.append(f"note {text}")

    def record(self) -> dict:
        return {"id": self.id, "passed": not self.failures and self.checks > 0, "checks": max(self.checks, 1), "failures": len(self.failures),
                "durationSeconds": round(time.time() - self.t0, 3)}


class Res:
    def __init__(self, rc, out, err, files):
        self.returncode, self.out, self.err, self.files = rc, out, err, files

    @property
    def stdout(self):             # bytes, as subprocess gives them (the callers decode where they need text)
        return self.out

    @property
    def stderr(self):
        return self.err

    def text(self) -> str:
        return self.out.decode(errors="replace") + self.err.decode(errors="replace")

    def where(self) -> str:
        return " ".join(str(f) for f in self.files)


def sh(argv, cwd=None, env=None, timeout=900, check=False, name=None) -> Res:
    """Run a child process; its COMPLETE stdout and stderr go to files in LOG_DIR (also after a timeout), never only to a tail."""
    n = next(_SEQ)
    stem = f"{n:03d}-{name or Path(str(argv[0])).name}"
    try:
        cp = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, timeout=timeout)
        rc, out, err = cp.returncode, cp.stdout, cp.stderr
    except subprocess.TimeoutExpired as e:
        rc, out = 124, e.stdout or b""
        err = (e.stderr or b"") + f"\nTIMEOUT after {timeout} s: {' '.join(str(a) for a in argv)}\n".encode()
    files = []
    if LOG_DIR is not None:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / f"{stem}.cmd").write_text(" ".join(str(a) for a in argv) + (f"\n(cwd {cwd})" if cwd else "") + f"\nexit {rc}\n")
        (LOG_DIR / f"{stem}.stdout").write_bytes(out)
        (LOG_DIR / f"{stem}.stderr").write_bytes(err)
        files = [LOG_DIR / f"{stem}.stdout", LOG_DIR / f"{stem}.stderr"]
    res = Res(rc, out, err, files)
    if check and rc:
        raise RuntimeError(f"{argv} failed (exit {rc}): {res.where()}")
    return res


def git(args, cwd=None, check=True):
    return sh(["git", *args], cwd=cwd, check=check)


def evidence_errors(doc: dict) -> list[str]:
    schema = json.loads((SPEC / "schemas" / "host-evidence.schema.json").read_text())
    return JS.validate(doc, schema)


# ---------------------------------------------------------------- publication safety
def refuse_unsafe_publish(remote: str, confirm_publish: bool, base_url: str | None) -> None:
    if not confirm_publish:
        raise Refusal("a real Pages deploy needs an explicit --confirm-publish (and runs a dry run first)")
    if REAL_REPO.search(remote):
        raise Refusal(f"{remote} is the real repository; the harness publishes to a disposable fork only")
    if base_url and base_url.rstrip("/").lower() in ("https://projectious-work.github.io/aibox",):
        raise Refusal("the fork base URL is the real site")
    if not base_url:
        raise Refusal("--fork-base-url is required")


def refuse_unconfirmed_host(args) -> None:
    if not args.confirm_disposable:
        raise Refusal("--confirm-disposable is required: run this on a disposable linux/amd64 host")
    if not args.allow_other_platform and (platform.system(), platform.machine()) not in (("Linux", "x86_64"), ("Linux", "amd64")):
        raise Refusal("this host is not linux/amd64")


# ---------------------------------------------------------------- the local static server
class Handler(http.server.SimpleHTTPRequestHandler):
    prefix = "/aibox/"
    fail_flag: Path | None = None

    def translate_path(self, path):
        p = path.split("?", 1)[0]
        if not p.startswith(self.prefix):
            return str(Path(self.directory) / "__none__")
        return super().translate_path("/" + p[len(self.prefix):])

    def do_GET(self):
        if self.fail_flag and self.fail_flag.exists() and self.path.split("?")[0].endswith("/releases.json"):
            self.send_error(503, "manifest unavailable (J-DM-30: the request is made to fail)")
            return
        super().do_GET()

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def static_server(site: Path, port: int = 0, fail_flag: Path | None = None):
    h = type("H", (Handler,), {"fail_flag": fail_flag})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(h, directory=str(site)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()


def fetch(url: str, timeout: float = 30) -> tuple[int, bytes]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, b""


# ---------------------------------------------------------------- observations (never inferred)
def read_observations(path: str | None, interactive: bool) -> dict:
    if path:
        return json.loads(Path(path).read_text())
    if not interactive:
        return {}
    out = {}
    for k, q in BROWSER_FACTS.items():
        a = input(f"{q} [y/n] ").strip().lower()
        if a in ("y", "n"):
            out[k] = a == "y"
    return out


def browser_facts(j: Journey, obs: dict) -> dict:
    facts = {}
    for k, q in BROWSER_FACTS.items():
        v = obs.get(k)
        if isinstance(v, bool):
            facts[k] = v
            j.check(v, f"browser observation {k}: {q}")
        else:
            j.missing(f"the observation '{k}' (a human or a headless browser must answer: {q})")
    return facts


# ---------------------------------------------------------------- site checks that are mechanical
def site_stamps(site: Path):
    for p in sorted(site.rglob("candidate.json")):
        yield p.parent, json.loads(p.read_text())


def home_menu(d: Path):
    home = d / "index.html"
    return M.extract_menu(M.remove_scripts(home.read_text(errors="replace"))) if home.is_file() else None


def mechanical_site_facts(j: Journey, site: Path, manifest: dict) -> dict:
    """The facts of J-DM-30 that need no browser. Each starts unproven; a missing site kind, a page without its dropdown, a stamp
    that is not the manifest's or a digest that differs makes it false, so nothing is true by default (verification M3)."""
    tree_ok = menu_ok = True
    kinds_seen: set = set()
    legacy_seen: set = set()
    for ln in manifest["lines"]:
        root = site / ln["currentPath"]
        kind = "v0 root" if ln["role"] == "stable" else "v1 root"
        if j.check((root / "index.html").is_file(), f"the site has the home page of the {kind}"):
            kinds_seen.add(kind)
            menu = home_menu(root)
            if not j.check(menu is not None, f"the home page of the {kind} has the Releases dropdown"):
                menu_ok = False
        else:
            menu_ok = False
        if ln["role"] == "preview" and (root / "candidate.json").is_file():
            stamp = json.loads((root / "candidate.json").read_text())
            if not j.check(M.tree_digest(root, root_of_line=True) == stamp.get("treeSha256"), f"treeSha256 of the {kind} equals its stamp"):
                tree_ok = False
        for r, _shown in M.entries(ln):
            d = site / ln["archivePath"] / r["version"]
            if r["identity"] == "legacy":
                m = re.match(r"^v0\.(\d+)\.", r["version"])
                if m and d.is_dir():
                    legacy_seen.add("v0.35" if int(m[1]) == 35 else "v0.28-33" if 28 <= int(m[1]) <= 33 else "other")
                continue
            if not d.is_dir():
                continue
            stamp_file = d / "candidate.json"
            if not j.check(stamp_file.is_file(), f"the archive {r['version']} has its stamp"):
                tree_ok = menu_ok = False
                continue
            stamp = json.loads(stamp_file.read_text())
            kinds_seen.add(f"{r['channel']} archive")
            if not j.check(M.tree_digest(d) == stamp.get("treeSha256") == r["docsTreeSha256"], f"treeSha256 of the archive {r['version']} equals its stamp and the manifest entry"):
                tree_ok = False
            menu = home_menu(d)
            cur = [i for g in menu["groups"] for i in g["items"] if i["current"]] if menu else []
            if not j.check(menu is not None and [i["candidateId"] for i in cur] == [r["candidate"]["candidateId"]] == [stamp.get("candidateId")],
                           f"the single active dropdown entry of the archive {r['version']} carries its candidateId"):
                menu_ok = False
    for need in ("v0 root", "v1 root", "alpha archive", "beta archive"):
        if not j.check(need in kinds_seen, f"the site has a {need} (the four sites of J-DM-11)"):
            tree_ok = menu_ok = False
    for need in ("v0.28-33", "v0.35"):
        j.check(need in legacy_seen, f"the site has a legacy v0 archive page of the {need} family (a published release-menu.js blob)")
    return {"archiveTreeSha256Matches": tree_ok, "menuCandidateMatches": menu_ok}


# ---------------------------------------------------------------- journeys
def j30(args, out: Path, state: dict) -> tuple[Journey, dict]:
    j = Journey("J-DM-30")
    facts: dict = {}
    if not args.site_dir:
        j.missing("--site-dir (the matrix of J-DM-11 built with SITE_BASE_URL=http://127.0.0.1:<port>/aibox/)")
    if not args.port:
        j.missing("--port (the port the matrix was built for; the manifest's siteBase must name it)")
    if j.failures:
        return j, facts
    site = Path(args.site_dir)
    if not (site / "releases.json").is_file():
        j.missing(f"{site}/releases.json")
        return j, facts
    manifest = json.loads((site / "releases.json").read_text())
    base = f"http://127.0.0.1:{args.port}/aibox/"
    j.check(manifest.get("siteBase") == base, f"the manifest's siteBase is {base}", f"it is {manifest.get('siteBase')}")
    facts.update(mechanical_site_facts(j, site, manifest))
    flag = out / "fail-manifest"
    with static_server(site, args.port, flag) as port:
        st, body = fetch(base + "releases.json")
        j.check(st == 200 and body == (site / "releases.json").read_bytes(), "the served manifest equals the built one")
        print(f"J-DM-30: serving {base}  (make the manifest request fail with: touch {flag})", flush=True)
        if args.serve_only:
            print("Ctrl-C to stop", flush=True)
            with contextlib.suppress(KeyboardInterrupt):
                while True:
                    time.sleep(1)
        obs = read_observations(args.observations, sys.stdin.isatty())
        facts.update(browser_facts(j, obs))
        state["browser"] = obs.get("browser")
    return j, facts


def deploy(src: Path, remote: str, args: list[str], extra_env: dict | None = None, timeout=1800, name="docs-deploy") -> Res:
    env = {**os.environ, "PAGES_REMOTE": remote, "PAGES_BRANCH": "gh-pages", **(extra_env or {})}
    return sh(["scripts/maintain.sh", "docs-deploy", *args], cwd=src, env=env, timeout=timeout, name=name)


def guard_report(text: str) -> dict | None:
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text):
        try:
            v, _ = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(v, dict) and "verdict" in v:
            return v
    return None


def ls_remote_head(remote: str) -> str | None:
    cp = git(["ls-remote", remote, "refs/heads/gh-pages"], check=False)
    return cp.stdout.decode().split()[0] if cp.returncode == 0 and cp.stdout.strip() else None


def head_manifest(remote: str, work: Path, label: str):
    """(clone, manifest) of the publication branch head; the manifest is None when it cannot be read."""
    clone = work / f"head-{label}"
    if not clone.exists():
        cp = git(["clone", "-q", "--no-checkout", remote, str(clone)], check=False)
        if cp.returncode:
            return clone, None
        git(["checkout", "-q", "--detach", "origin/gh-pages"], cwd=clone, check=False)
    f = clone / "releases.json"
    try:
        return clone, json.loads(f.read_text())
    except (OSError, ValueError):
        return clone, None


def audit_head(j: Journey, args, remote: str, work: Path, label: str):
    """site audit on the fetched head (a schema version 2 head only: a schema 1 manifest holds no digests)."""
    clone, manifest = head_manifest(remote, work, label)
    if manifest is None:
        j.check(False, f"the head ({label}) holds a readable releases.json")
        return None
    if manifest.get("schemaVersion") != 2:
        j.note(f"site audit of the head ({label}) is not run: its manifest is schema version {manifest.get('schemaVersion')} and holds no digests (READINGS R-17)")
        return manifest
    lst = work / f"audit-{label}.listing.json"
    lst.write_text(json.dumps(M.listing_doc(M.git_listing(clone, "HEAD"))))
    cp = sh([args.docs_matrix, "site", "audit", "--listing", lst, "--manifest", clone / "releases.json"], name=f"audit-{label}")
    rep = guard_report(cp.stdout.decode())
    j.check(cp.returncode == 0 and rep is not None and rep.get("verdict") == "pass", f"site audit of the fetched head ({label}) passes", cp.where())
    return manifest


def changed_paths(text: str) -> list[str]:
    """The paths a deployment printed ("  A\tpath" lines after 'changed paths:')."""
    return [m.group(1) for m in re.finditer(r"^  [AMDRT]\d*\t([^\t\n]+)", text, re.M)]


def expected_path(manifest: dict, path: str, line: str, version: str | None) -> bool:
    """A path a deployment of `line` may change: shared files, the line's current area and the archive of the deployed version."""
    kind, who = M.owner(path, manifest)
    return kind == "shared" or (kind == "current" and who == line) or (kind == "archive" and who == f"{line}/{version}")


def j31(args, out, state):
    j = Journey("J-DM-31")
    for need in ("real_remote", "v1_version", "v1_record", "v0_worktree", "v0_version", "v0_record", "src", "docs_matrix"):
        if not getattr(args, need):
            j.missing("--" + need.replace("_", "-"))
    if not args.confirm_network_read:
        j.missing("--confirm-network-read (the dry run fetches from the real remote)")
    if j.failures:
        return j, {}
    before = ls_remote_head(args.real_remote)
    j.check(before is not None, "the real remote answers")
    work = Path(tempfile.mkdtemp(prefix="dm-j31-", dir=out))
    _, current = head_manifest(args.real_remote, work, "before")
    schema = (current or {}).get("schemaVersion")
    j.check(schema in (1, 2), "the head's releases.json is readable and of schema version 1 or 2", f"schemaVersion {schema}")
    if schema == 1:
        # the contract expects "schema version 1 migrated in staging", but one dry run cannot stage the migration and a release: the
        # migration is run as a dry run, and the v0 release run is possible only after it (READINGS R-17)
        plan = [("v1 migration", Path(args.src), "v1.x", ["--line", "v1.x", "--migrate"], None)]
        j.note("the head is schema version 1: the migration is dry-run; the v1 and v0 release dry runs need a schema version 2 head (READINGS R-17)")
    else:
        plan = [("v1", Path(args.src), "v1.x", ["--line", "v1.x", "--version", args.v1_version, "--candidate", args.v1_record], args.v1_version),
                ("v0", Path(args.v0_worktree), "v0.x", ["--line", "v0.x", "--version", args.v0_version, "--candidate", args.v0_record], args.v0_version)]
    for label, src, line, argv, version in plan:
        cp = deploy(src, args.real_remote, [*argv, "--dry-run"], name=f"dry-run-{label.replace(' ', '-')}")
        txt = cp.text()
        rep = guard_report(txt)
        j.check(cp.returncode == 0, f"{label}: the dry run exits 0", cp.where())
        j.check(rep is not None and rep.get("verdict") == "pass", f"{label}: the guard report passes", cp.where())
        paths = changed_paths(txt)
        j.check(bool(paths), f"{label}: the dry run lists the changed paths", cp.where())
        if current and schema == 2:
            ok = all(expected_path(current, p, line, version) for p in paths)
            j.check(ok and any(p.startswith(f"{M.line_of(current, line)['archivePath']}{version}/") for p in paths),
                    f"{label}: only expected paths change and the new archive's files are among them", ", ".join(p for p in paths[:5]))
        j.check(ls_remote_head(args.real_remote) == before, f"{label}: the remote head is unchanged")
    audit_head(j, args, args.real_remote, work, "real")
    return j, {}


def plan_errors(plan) -> list[str]:
    """The five deployments of J-DM-32 in order: migration, v1 alpha, v0 release, v1 beta, repeat of the alpha."""
    errs = []
    if not isinstance(plan, list) or len(plan) != 5:
        return [f"the steps file holds {len(plan) if isinstance(plan, list) else 'no list of'} steps, the journey needs five"]
    want = (("migration", "v1", lambda a: "--migrate" in a), ("v1 alpha", "v1", lambda a: "--version" in a and "-alpha." in a[a.index("--version") + 1]),
            ("v0 release", "v0", lambda a: "--version" in a and "-" not in a[a.index("--version") + 1][1:]),
            ("v1 beta", "v1", lambda a: "--version" in a and "-beta." in a[a.index("--version") + 1]), ("repeat of the alpha", "v1", lambda a: "--version" in a))
    for n, (label, tree, ok) in enumerate(want):
        st = plan[n] if isinstance(plan[n], dict) else {}
        if st.get("tree") != tree or not isinstance(st.get("args"), list) or not ok(st["args"]):
            errs.append(f"step {n + 1} must be the {label} (tree {tree})")
    if not errs and (plan[4]["args"] != plan[1]["args"] or not plan[4].get("repeat")):
        errs.append("step 5 must repeat step 1's alpha deployment with \"repeat\": true")
    return errs


def preserved(manifest: dict, before: dict, after: dict, other_line: str) -> list[str]:
    """Paths owned by other_line (and not shared) that differ between two listings, additions and removals included."""
    def mine(path):
        kind, who = M.owner(path, manifest)
        return kind in ("archive", "current") and (who == other_line or (who or "").startswith(other_line + "/"))
    changed = []
    for p in sorted({*before, *after}):
        if mine(p) and before.get(p) != after.get(p):
            changed.append(p)
    return changed


def j32(args, out, state):
    j = Journey("J-DM-32")
    try:
        refuse_unsafe_publish(args.fork_remote or "", args.confirm_publish, args.fork_base_url)
    except Refusal as e:
        j.missing(str(e))
        return j, {}
    for need in ("src", "v0_worktree", "docs_matrix"):
        if not getattr(args, need):
            j.missing("--" + need.replace("_", "-"))
    steps = args.fork_steps_file
    if not steps:
        j.missing("--fork-steps-file (JSON list of the five deployments: migration, v1 alpha, v0 release, v1 beta, repeat alpha)")
    if j.failures:
        return j, {}
    plan = json.loads(Path(steps).read_text())
    errs = plan_errors(plan)
    if errs:
        for e in errs:
            j.check(False, e)
        return j, {}
    work = Path(tempfile.mkdtemp(prefix="dm-j32-", dir=out))
    srcs = {"v1": Path(args.src), "v0": Path(args.v0_worktree)}
    env = {"SITE_BASE_URL": args.fork_base_url}
    facts: dict = {}
    for n, step in enumerate(plan):
        name = step["name"]
        slug = f"{n + 1}-" + re.sub(r"[^a-z0-9]+", "-", name.lower())
        # the dry run comes just before its own push, against the head the previous step left (the first step finds a schema 1 branch)
        head0 = ls_remote_head(args.fork_remote)
        dry = deploy(srcs[step["tree"]], args.fork_remote, [*step["args"], "--dry-run"], env, name=f"dry-run-{slug}")
        rep = guard_report(dry.text())
        if not j.check(dry.returncode == 0 and rep is not None and rep.get("verdict") == "pass", f"dry run of {name} passes", dry.where()):
            return j, {}
        j.check(ls_remote_head(args.fork_remote) == head0, f"dry run of {name} pushed nothing")
        real = deploy(srcs[step["tree"]], args.fork_remote, [*step["args"], "--yes"], env, name=f"deploy-{slug}")
        j.check(real.returncode == 0, f"{name} deploys", real.where())
        now = ls_remote_head(args.fork_remote)
        if step.get("repeat"):
            j.check(now == head0, f"{name} changes nothing")
        else:
            j.check(now is not None and now != head0, f"{name} pushed a commit")
        manifest = audit_head(j, args, args.fork_remote, work, slug)
        if manifest is None or manifest.get("schemaVersion") != 2:
            j.check(False, f"{name}: the head holds a schema version 2 manifest")
            continue
        version = step["args"][step["args"].index("--version") + 1] if "--version" in step["args"] else None
        # the canonical URLs answer 200 and the served manifest is the pushed one (DM-075)
        pushed = git(["show", f"{now}:releases.json"], cwd=_clone(now, args.fork_remote, work), check=False).stdout
        line_name = "v1.x" if step["tree"] == "v1" else "v0.x"
        urls = [M.line_of(manifest, line_name)["current"]["url"], manifest["siteBase"] + "releases.json", manifest["siteBase"] + "releases/"]
        if version:
            urls.append(manifest["siteBase"] + M.line_of(manifest, line_name)["archivePath"] + version + "/")
        for u in urls:
            st, body = probe(u, args.probe_retries, args.probe_wait)
            j.check(st == 200, f"{name}: {u} answers 200", f"status {st}")
            if u.endswith("/releases.json") and st == 200:
                j.check(body == pushed, f"{name}: the served manifest equals the pushed one")
        # the other line is untouched in both directions: every path it owns, additions and removals included (never true by default)
        if head0 and not step.get("repeat"):
            other, key = ("v0.x", "v0PreservedAfterV1Deploy") if step["tree"] == "v1" else ("v1.x", "v1PreservedAfterV0Deploy")
            before = M.git_listing(_clone(head0, args.fork_remote, work), "HEAD")
            after = M.git_listing(_clone(now, args.fork_remote, work), "HEAD")
            diff = preserved(manifest, before, after, other)
            ok = j.check(not diff, f"{name}: every path of {other} is equal before and after", ", ".join(diff[:5]))
            facts[key] = facts.get(key, True) and ok
    for key in ("v0PreservedAfterV1Deploy", "v1PreservedAfterV0Deploy"):
        if key not in facts:
            j.check(False, f"the fact {key} was established by at least one deployment")
            facts[key] = False
    # the candidate of the alpha, for the evidence
    _, final = head_manifest(args.fork_remote, work, "final")
    alpha = plan[1]["args"][plan[1]["args"].index("--version") + 1]
    entry = next((r for _l, r, _s in M.all_entries(final or {"lines": []}) if r["version"] == alpha), None)
    if entry and entry.get("candidate"):
        state["candidateId"], state["aiboxVersion"] = entry["candidate"]["candidateId"], alpha
    return j, facts


def probe(url: str, retries: int, wait: float):
    st, body = 0, b""
    for n in range(max(1, retries)):
        try:
            st, body = fetch(url)
        except Exception:  # noqa: BLE001 - a refused connection is a probe failure
            st, body = 0, b""
        if st == 200:
            break
        if n + 1 < retries:
            time.sleep(wait)
    return st, body


def _clone(rev, remote, work):
    d = work / f"c-{rev[:10]}"
    if not d.exists():
        git(["clone", "-q", "--no-checkout", remote, str(d)])
        git(["checkout", "-q", "--detach", rev], cwd=d)
    return d


def j33(args, out, state):
    j = Journey("J-DM-33")
    for need in ("published_url", "binary", "aibox_version", "docs_matrix"):
        if not getattr(args, need):
            j.missing("--" + need.replace("_", "-"))
    if not args.confirm_network_read:
        j.missing("--confirm-network-read")
    if j.failures:
        return j, {}
    base = args.published_url.rstrip("/") + "/"
    st, body = fetch(base + "releases.json")
    if not j.check(st == 200, "the published manifest answers 200"):
        return j, {}
    work = Path(tempfile.mkdtemp(prefix="dm-j33-", dir=out))
    mpath = work / "releases.json"
    mpath.write_bytes(body)
    m = json.loads(body)
    entry = next((r for _l, r, _s in M.all_entries(m) if r["version"] == args.aibox_version), None)
    if not j.check(entry is not None and entry.get("candidate"), f"the manifest has a candidate entry for {args.aibox_version}"):
        return j, {}
    binary = Path(args.binary)
    want = next((b["sha256"] for b in entry["candidate"]["binaries"] if b["target"] == "linux/amd64"), None)
    j.check(want is not None and M.sha256_file(binary) == want.split(":")[-1], "the binary digest equals the manifest's linux/amd64 digest")
    vo = sh([binary, "version"], name="aibox-version").stdout.decode()
    j.check(args.aibox_version.lstrip("v") == vo.strip().lstrip("v"), "aibox version prints the version", repr(vo[:80]))
    # the archive of the version, fetched from the site: stamp, home page and the page the stamp names for the journey
    arch = work / "archive"
    arch.mkdir()
    stamp_st, stamp = fetch(entry["url"] + "candidate.json")
    sd = {}
    if j.check(stamp_st == 200, "the archive stamp answers 200"):
        (arch / "candidate.json").write_bytes(stamp)
        sd = json.loads(stamp)
        j.check(sd.get("candidateId") == entry["candidate"]["candidateId"], "the stamp and the manifest entry agree on candidateId")
        (arch / "index.html").write_bytes(fetch(entry["url"] + "index.html")[1])
        menu = M.extract_menu(M.remove_scripts((arch / "index.html").read_text(errors="replace")))
        cur = [i for g in (menu or {"groups": []})["groups"] for i in g["items"] if i["current"]]
        j.check([i["candidateId"] for i in cur] == [sd.get("candidateId")], "the active dropdown entry carries the candidateId")
        journeys = sd.get("journeys") or []
        if j.check(bool(journeys), "the stamp names the documented journey (page and command)"):
            jr = journeys[0]
            doc_st, doc = fetch(entry["url"] + jr["page"])
            text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", doc.decode(errors="replace")))
            import html as _html
            text = _html.unescape(text)
            j.check(doc_st == 200 and " ".join(jr["command"]) in re.sub(r"\s+", " ", text), f"the documented command is on the archive's page {jr['page']}", f"status {doc_st}")
    cp = sh([args.docs_matrix, "match", "--manifest", mpath, "--version", args.aibox_version, "--archive", arch, "--binary", binary,
             "--target", "linux/amd64", "--version-output", vo.strip()], name="match")
    try:
        rep = json.loads(cp.stdout)
    except ValueError:
        rep = {}
    j.check(cp.returncode == 0 and rep.get("verdict") == "pass", "match passes", cp.where())
    # the demo journey and the same request through MCP
    proj = work / "demo"
    shutil.copytree(REPO / "examples" / "minimal", proj / "examples" / "minimal")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work / "home"), "LANG": "C"}
    (work / "home").mkdir(exist_ok=True)
    cli = sh([binary, "inspect", "--context", "local", "--project", "examples/minimal", "--format", "json"], cwd=proj, env=env, name="demo-inspect")
    try:
        doc = json.loads(cli.stdout)
    except ValueError:
        doc = None
    j.check(cli.returncode == 0 and isinstance(doc, dict), "the demo journey exits 0 with one JSON object", cli.where())
    mdoc = None
    sess = MCPSession([str(binary), "mcp", "serve", "--context", "local"], env, str(proj))
    try:
        sess.initialize()
        mdoc = structured(sess.call_tool("inspect_workspace", {"requestId": "j-dm-33", "projectRoot": os.path.realpath(proj / "examples" / "minimal")}))
    except Exception as e:  # noqa: BLE001
        j.check(False, f"MCP session: {e}")
    sess.close()
    if doc and mdoc:
        from dm19.j_candidate import parity_view
        par = json.loads((REPO / "docs/specs/operator-interface/v2/interfaces.json").read_text())["parity"]
        j.check(parity_view(doc, doc.get("requestId") or "<none>", par) == parity_view(mdoc, "j-dm-33", par), "the MCP result equals the CLI result by parity.compare")
    else:
        j.check(False, "both the CLI and the MCP result exist")
    state["candidateId"] = entry["candidate"]["candidateId"]
    state["aiboxVersion"] = args.aibox_version
    return j, {}


RUNNERS = {"J-DM-30": j30, "J-DM-31": j31, "J-DM-32": j32, "J-DM-33": j33}


def build_evidence(args, results: list[tuple[Journey, dict]], state: dict) -> tuple[dict, list[str]]:
    facts: dict = {}
    for _, f in results:
        for k, v in f.items():
            facts[k] = facts.get(k, True) and v
    facts.pop("failingManifestKeepsList", None)
    doc = {"schema": "docs-matrix.host-evidence/v1",
           "run": {"target": "linux/amd64", "aiboxVersion": state.get("aiboxVersion") or args.aibox_version or "", "candidateId": state.get("candidateId") or args.candidate_id or "",
                   "hugo": args.hugo_version or "", "browser": state.get("browser") or {"name": args.browser_name or "", "version": args.browser_version or ""},
                   "siteKind": args.site_kind, "operatorConfirmedDisposable": bool(args.confirm_disposable),
                   "gateImageDigest": args.gate_image_digest or "", "lts0Commit": args.lts0_commit or ""},
           "journeys": [j.record() for j, _ in results], "facts": {k: facts[k] for k in FACTS if k in facts}}
    return doc, evidence_errors(doc)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a = ap.add_argument
    a("--selftest", action="store_true")
    a("--confirm-disposable", action="store_true")
    a("--allow-other-platform", action="store_true", help="for the self test only")
    a("--confirm-network-read", action="store_true")
    a("--confirm-publish", action="store_true")
    a("--journey", action="append", choices=JOURNEYS)
    a("--output")
    a("--docs-matrix")
    a("--src", help="the main checkout (worktree) holding scripts/maintain.sh")
    a("--v0-worktree", help="a worktree of the recorded lts/v0 commit")
    a("--site-dir")
    a("--observations")
    a("--serve-only", action="store_true")
    a("--port", type=int, default=0)
    a("--real-remote")
    a("--v1-version")
    a("--v1-record")
    a("--v0-version")
    a("--v0-record")
    a("--fork-remote")
    a("--fork-base-url")
    a("--fork-steps-file")
    a("--published-url")
    a("--binary")
    a("--aibox-version")
    a("--candidate-id")
    a("--hugo-version")
    a("--browser-name")
    a("--browser-version")
    a("--site-kind", default="local-static-server", choices=("local-static-server", "disposable-pages-fork", "published-site"))
    a("--probe-retries", type=int, default=12, help="canonical URL probes of J-DM-32 (Pages needs time to publish)")
    a("--probe-wait", type=float, default=10.0)
    a("--gate-image-digest")
    a("--lts0-commit")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        refuse_unconfirmed_host(args)
        if not args.output:
            raise Refusal("--output DIR is required")
        out = Path(args.output)
        if out.exists():
            raise Refusal(f"{out} exists; --output must be new")
        if "J-DM-32" in (args.journey or JOURNEYS):
            if args.fork_remote or args.confirm_publish:
                refuse_unsafe_publish(args.fork_remote or "", args.confirm_publish, args.fork_base_url)
    except Refusal as e:
        print(f"verify-v1-19-host: refusing: {e}", file=sys.stderr)
        return 2
    out.mkdir(parents=True)
    global LOG_DIR
    LOG_DIR = out / "logs"
    state: dict = {}
    results = []
    failure_text = []
    for jid in args.journey or JOURNEYS:
        try:
            results.append(RUNNERS[jid](args, out, state))
        except Exception as e:  # noqa: BLE001
            import traceback
            j = Journey(jid)
            j.check(False, f"harness error: {type(e).__name__}: {e}", traceback.format_exc())
            results.append((j, {}))
        j = results[-1][0]
        (out / f"{jid}.txt").write_text("\n".join(j.lines) + "\n")       # every check, passed or failed, in full
        print(f"{jid} {'passed' if not j.failures and j.checks else 'FAILED'}  ({j.checks} checks; details in {out / (jid + '.txt')})")
        for f in j.failures:
            print("   - " + f)
            failure_text.append(f"{jid}: {f}")
    (out / "failures.txt").write_text("\n".join(failure_text) + ("\n" if failure_text else ""))
    doc, errs = build_evidence(args, results, state)
    complete = len(doc["facts"]) == len(FACTS) and not errs and all(j.record()["passed"] for j, _ in results)
    (out / ("host-run.json" if not errs else "host-run.partial.json")).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    if errs:
        print("the evidence is incomplete and does not validate against host-evidence.schema.json (not a pass): " + "; ".join(errs[:4]), file=sys.stderr)
    return 0 if complete else 1


# ---------------------------------------------------------------- a stand-in deployment, for the self test only
# The journeys run the product's `scripts/maintain.sh docs-deploy`. In the self test that command is a stand-in written to a
# temporary source directory (python3 scripts/verify-v1-19-host.py --stub-deploy ...): it does what the product does to the
# publication branch (migration, archive, current area, manifest, All releases page, one commit pushed to PAGES_REMOTE) with tiny
# pages, using the checker's own library, and can misbehave on demand (STUB_MODE) so that the facts of the journeys are shown to fail.
STUB_MODES = ("ok", "v1_overwrites_v0_home", "v0_adds_to_v1_archive", "repeat_commits", "push_on_dry_run")


def _kit():
    sys.path.insert(0, str(REPO / "scripts"))
    from docs_matrix import archive, core, guard, gitio, stamping, testkit  # noqa: E402
    return archive, core, guard, gitio, stamping, testkit


BUILT = {"hugo": "0.167.0", "theme": {"module": "github.com/projectious-work/brand-theme-hugo-vanilla", "version": "v0.3.4"}}


def fx_record(version: str, line: str, binaries=None) -> dict:
    *_, testkit = _kit()
    rec = testkit.make_record(version, line, "a" * 40, "b" * 40, "c" * 64)
    if binaries:
        rec["binaries"] = binaries
    return rec


def fx_profile() -> dict:
    return json.loads((REPO / "docs-site/docs-matrix.json").read_text())


def fx_write_home(d: Path, manifest: dict, active_base: str, extra: str = "") -> None:
    _a, core, *_ = _kit()
    d.mkdir(parents=True, exist_ok=True)
    menu = core.render_menu_html(core.menu_model(manifest, active_base), manifest["siteBase"] + "releases.json", fx_profile())
    (d / "index.html").write_text(f"<!doctype html><html><head><meta charset=utf-8></head><body>{menu}{extra}</body></html>\n")


def fx_write_archive(d: Path, pre_manifest: dict, rec: dict, url: str) -> str:
    """An archive of a record: home page with its dropdown, the page of the documented journey, the stamp. Returns the tree digest."""
    archive, core, _g, _gi, stamping, _t = _kit()
    jr = rec["journeys"][0]
    fx_write_home(d, pre_manifest, url)
    page = d / jr["page"]
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(f"<!doctype html><html><body><pre><code>{' '.join(jr['command'])}</code></pre></body></html>\n")
    stamp = archive.build_stamp(d, rec, "archive", rec["line"], url, BUILT)
    stamping._write_stamp_file(d, stamp)
    return stamp["treeSha256"]


def fx_publish(stage: Path, manifest: dict, rec: dict) -> dict:
    """Add the archive of rec to the tree at stage and return the new manifest (the root of the line is rebuilt by the caller)."""
    archive, core, *_ = _kit()
    ln = core.find_line(manifest, rec["line"])
    url = manifest["siteBase"] + ln["archivePath"] + rec["version"] + "/"
    pre = core.next_manifest(manifest, rec, "0" * 64)
    digest = fx_write_archive(stage / ln["archivePath"] / rec["version"], pre, rec, url)
    return core.next_manifest(manifest, rec, digest)


def fx_write_root(stage: Path, manifest: dict, line: str, rec) -> None:
    archive, core, _g, _gi, stamping, _t = _kit()
    ln = core.find_line(manifest, line)
    root = stage / ln["currentPath"]
    if ln["role"] == "preview" and rec is None:
        for name in ("index.html", "candidate.json"):
            (root / name).unlink(missing_ok=True)
        stamping.write_empty_preview(root, manifest, fx_profile(), ln["current"]["url"], BUILT)
        return
    fx_write_home(root, manifest, ln["current"]["url"])
    if ln["role"] == "preview":
        stamping._write_stamp_file(root, archive.build_stamp(root, rec, "preview-root", line, ln["current"]["url"], BUILT))


def fx_shared(stage: Path, manifest: dict) -> None:
    _a, core, *_ = _kit()
    (stage / "releases").mkdir(exist_ok=True)
    (stage / "releases/index.html").write_text(core.render_releases_page(manifest))
    (stage / "releases.json").write_text(core.canonical_manifest_text(manifest))
    (stage / ".nojekyll").write_text("")


def fx_matrix_site(root: Path, base: str, binaries=None, versions=("v1.1.0-alpha.1", "v1.1.0-beta.1")) -> dict:
    """A built matrix as J-DM-30 serves it: v0 root, legacy archives (v0.28 to v0.33 and v0.35 families), v1 root, alpha and beta archives."""
    archive, core, _g, _gi, _s, testkit = _kit()
    manifest = testkit.initial_manifest(base, ("v0.35.6", "v0.30.0"))
    for ln in manifest["lines"]:
        for r in ln["releases"]:
            d = root / ln["archivePath"] / r["version"]
            d.mkdir(parents=True, exist_ok=True)
            (d / "index.html").write_text(f"<!doctype html><title>{r['version']}</title><p>legacy archive</p>\n")
            r["docsTreeSha256"] = core.digest_items(archive.tree_files(d))
    rec = None
    for v in versions:
        rec = fx_record(v, "v1.x", binaries if v == versions[0] else None)
        manifest = fx_publish(root, manifest, rec)
    fx_write_root(root, manifest, "v0.x", None)
    fx_write_root(root, manifest, "v1.x", rec)
    fx_shared(root, manifest)
    return manifest


def stub_main(argv: list[str]) -> int:
    archive, core, guard, gitio, stamping, testkit = _kit()
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd")
    ap.add_argument("--line")
    ap.add_argument("--version")
    ap.add_argument("--candidate")
    ap.add_argument("--migrate", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    mode, tree = os.environ.get("STUB_MODE", "ok"), os.environ.get("STUB_TREE", "v1")
    remote, base = os.environ["PAGES_REMOTE"], os.environ["SITE_BASE_URL"] if "SITE_BASE_URL" in os.environ else None
    work = Path(tempfile.mkdtemp(prefix="stub-deploy-"))
    stage = work / "stage"
    subprocess.run(["git", "clone", "-q", "--branch", "gh-pages", remote, str(stage)], check=True, capture_output=True)
    prev = json.loads((stage / "releases.json").read_text())
    if base is not None and prev["siteBase"] != base:
        print("stub: site_base_mismatch", file=sys.stderr)
        return 1
    manifest = prev
    rec = json.loads(Path(a.candidate).read_text()) if a.candidate else None
    if a.migrate:
        if prev.get("schemaVersion") != 1:
            print("stub: nothing to migrate", file=sys.stderr)
            return 1
        lines = json.loads((REPO / "docs-site/docs-matrix-lines.json").read_text())
        manifest = core.migrate_legacy(prev, lines, gitio.listing_of(stage, "HEAD"))
        fx_write_root(stage, manifest, "v1.x", None)
    elif prev.get("schemaVersion") != 2:
        print("stub: schema version 1: run the one-off migration first", file=sys.stderr)
        return 1
    else:
        ln = core.find_line(manifest, a.line)
        existing = next((r for r, _s in core.entries(ln) if r["version"] == a.version), None)
        if existing is None:
            manifest = fx_publish(stage, manifest, rec)
            ln = core.find_line(manifest, a.line)
            fx_write_root(stage, manifest, a.line, rec if ln["role"] == "preview" else None)
        elif mode == "repeat_commits":
            (stage / "stray.txt").write_text("a repeat must not change anything\n")
        if mode == "v1_overwrites_v0_home" and tree == "v1" and existing is None:
            (stage / "index.html").write_text("<p>overwritten by a v1 deployment</p>\n")
        if mode == "v0_adds_to_v1_archive" and tree == "v0":
            (stage / "v1.x/v1.1.0-alpha.1/added-by-v0.txt").write_text("x\n")
    fx_shared(stage, manifest)
    subprocess.run(["git", "-C", str(stage), "add", "-A", "-f"], check=True)
    changed = subprocess.run(["git", "-C", str(stage), "diff", "--cached", "--name-status"], capture_output=True, text=True).stdout.splitlines()
    print(f"docs-deploy: {len(changed)} changed paths:", file=sys.stderr)
    for line in changed:
        print(f"  {line}", file=sys.stderr)
    print(json.dumps({"authorizationChecked": False, "pagesSourceChecked": False, "verdict": "pass", "violations": []}))
    if changed and (not a.dry_run or mode == "push_on_dry_run"):
        subprocess.run(["git", "-C", str(stage), "-c", "user.name=stub", "-c", "user.email=stub@localhost", "commit", "-q", "-m", "stub deploy"], check=True)
        subprocess.run(["git", "-C", str(stage), "push", "-q", remote, "HEAD:refs/heads/gh-pages"], check=True, capture_output=True)
    shutil.rmtree(work, ignore_errors=True)
    return 0


@contextlib.contextmanager
def pages_simulator(bare: Path, port: int = 0):
    """GitHub Pages in miniature: serves the files of the head of gh-pages of a bare repository under /aibox/."""
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            p = self.path.split("?", 1)[0]
            if not p.startswith("/aibox/"):
                self.send_error(404)
                return
            rel = p[len("/aibox/"):]
            for cand in ([rel + "index.html"] if rel == "" or rel.endswith("/") else [rel, rel + "/index.html"]):
                cp = subprocess.run(["git", "-C", str(bare), "show", f"gh-pages:{cand}"], capture_output=True)
                if cp.returncode == 0:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(cp.stdout)))
                    self.end_headers()
                    self.wfile.write(cp.stdout)
                    return
            self.send_error(404)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()


def seed_schema1_remote(bare: Path, base: str) -> None:
    """A publication branch as published today: v0 archives, an old v1 alpha and a v1 root, releases.json of schema version 1."""
    w = bare.parent / (bare.name + "-seed")
    shutil.rmtree(w, ignore_errors=True)
    w.mkdir(parents=True)
    git(["init", "-q", "-b", "gh-pages"], cwd=w)
    files = {".nojekyll": "", "index.html": "<p>v0 current</p>\n", "v1.x/index.html": "<p>old v1 root</p>\n", "v1.x/v1.0.0-alpha.1/index.html": "<p>old alpha</p>\n"}
    for v in ("v0.35.6", "v0.30.0"):
        files[f"v0.x/{v}/index.html"] = f"<p>archive {v}</p>\n"
    manifest = {"schemaVersion": 1, "siteBase": base, "lines": [
        {"line": "v0.x", "current": {"version": "v0.35.6", "url": base}, "releases": [{"version": v, "url": f"{base}v0.x/{v}/"} for v in ("v0.35.6", "v0.30.0")]},
        {"line": "v1.x", "current": {"version": "preview", "url": base + "v1.x/"}, "releases": [{"version": "v1.0.0-alpha.1", "url": f"{base}v1.x/v1.0.0-alpha.1/"}]}]}
    files["releases.json"] = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
    for rel, text in files.items():
        (w / rel).parent.mkdir(parents=True, exist_ok=True)
        (w / rel).write_text(text)
    git(["add", "-A"], cwd=w)
    git(["-c", "user.name=s", "-c", "user.email=s@s", "commit", "-q", "-m", "seed"], cwd=w)
    git(["init", "-q", "--bare", str(bare)])
    git(["push", "-q", str(bare), "HEAD:refs/heads/gh-pages"], cwd=w)
    git(["symbolic-ref", "HEAD", "refs/heads/gh-pages"], cwd=bare)


def stub_src(root: Path, name: str, tree: str, mode: str) -> Path:
    src = root / name
    (src / "scripts").mkdir(parents=True)
    (src / "scripts/maintain.sh").write_text(f"#!/bin/sh\nSTUB_TREE={tree} STUB_MODE={mode} exec {sys.executable} -B {Path(__file__).resolve()} --stub-deploy \"$@\"\n")
    (src / "scripts/maintain.sh").chmod(0o755)
    return src


def selftest_plan(root: Path, v1_alpha="v1.1.0-alpha.1", v1_beta="v1.1.0-beta.1", v0="v0.35.8") -> tuple[Path, dict]:
    recs = {}
    for v, line in ((v1_alpha, "v1.x"), (v1_beta, "v1.x"), (v0, "v0.x")):
        recs[v] = root / f"{v}.record.json"
        recs[v].write_text(json.dumps(fx_record(v, line), indent=2, sort_keys=True))
    steps = [{"name": "migration", "tree": "v1", "args": ["--line", "v1.x", "--migrate"]},
             {"name": "v1 alpha", "tree": "v1", "args": ["--line", "v1.x", "--version", v1_alpha, "--candidate", str(recs[v1_alpha])]},
             {"name": "v0 release", "tree": "v0", "args": ["--line", "v0.x", "--version", v0, "--candidate", str(recs[v0])]},
             {"name": "v1 beta", "tree": "v1", "args": ["--line", "v1.x", "--version", v1_beta, "--candidate", str(recs[v1_beta])]},
             {"name": "repeat alpha", "tree": "v1", "args": ["--line", "v1.x", "--version", v1_alpha, "--candidate", str(recs[v1_alpha])], "repeat": True}]
    f = root / "steps.json"
    f.write_text(json.dumps(steps))
    return f, recs


def ns(**kw):
    base = dict(site_dir=None, confirm_network_read=False, confirm_publish=False, fork_remote=None, fork_base_url=None, real_remote=None, v1_version=None,
                v1_record=None, v0_worktree=None, v0_version=None, v0_record=None, src=None, published_url=None, binary=None, aibox_version=None,
                docs_matrix=str(REPO / "scripts/docs-matrix"), fork_steps_file=None, observations=None, serve_only=False, port=0, probe_retries=1,
                probe_wait=0.0)
    base.update(kw)
    return argparse.Namespace(**base)


def run_journey(fn, args, out: Path):
    global LOG_DIR
    out.mkdir(parents=True, exist_ok=True)
    LOG_DIR = out / "logs"
    return fn(args, out, {})


# ---------------------------------------------------------------- self test
def selftest() -> int:
    import unittest

    class T(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            cls.tmp = Path(tempfile.mkdtemp(prefix="dm-host-selftest-"))
            cls.n = itertools.count(1)

        @classmethod
        def tearDownClass(cls):
            shutil.rmtree(cls.tmp, ignore_errors=True)

        def fresh(self, name):
            d = self.tmp / f"{next(self.n)}-{name}"
            d.mkdir()
            return d

        def test_example_validates_and_invalid_do_not(self):
            ex = SPEC / "fixtures" / "evidence"
            self.assertEqual(evidence_errors(json.loads((ex / "host-evidence.example.json").read_text())), [])
            for n in ("invalid-missing-fact.json", "invalid-not-disposable.json"):
                self.assertTrue(evidence_errors(json.loads((ex / n).read_text())), n)

        def test_publish_refusals(self):
            with self.assertRaises(Refusal):
                refuse_unsafe_publish("/tmp/fork.git", False, "https://x.github.io/aibox/")
            for url in ("https://github.com/projectious-work/aibox.git", "git@github.com:projectious-work/aibox", "https://github.com/projectious-work/aibox/"):
                with self.assertRaises(Refusal, msg=url):
                    refuse_unsafe_publish(url, True, "https://x.github.io/aibox/")
            with self.assertRaises(Refusal):
                refuse_unsafe_publish("/tmp/fork.git", True, "https://projectious-work.github.io/aibox/")
            with self.assertRaises(Refusal):
                refuse_unsafe_publish("/tmp/fork.git", True, None)
            refuse_unsafe_publish("/tmp/fork.git", True, "https://someone.github.io/aibox/")

        def test_host_confirmation_is_required(self):
            with self.assertRaises(Refusal):
                refuse_unconfirmed_host(argparse.Namespace(confirm_disposable=False, allow_other_platform=True))

        def test_browser_facts_are_never_inferred(self):
            j = Journey("J-DM-30")
            browser_facts(j, {})
            self.assertEqual(len(j.failures), len(BROWSER_FACTS))
            self.assertTrue(all(f.startswith("missing input") for f in j.failures))
            j = Journey("J-DM-30")
            browser_facts(j, {k: True for k in BROWSER_FACTS})
            self.assertEqual(j.failures, [])
            j = Journey("J-DM-30")
            browser_facts(j, {**{k: True for k in BROWSER_FACTS}, "searchWorks": False})
            self.assertEqual(len(j.failures), 1)
            j = Journey("J-DM-30")
            browser_facts(j, {k: "yes" for k in BROWSER_FACTS})
            self.assertEqual(len(j.failures), len(BROWSER_FACTS))

        def test_static_server_serves_under_prefix_and_fails_manifest_on_demand(self):
            d = self.fresh("static")
            (d / "releases.json").write_text("{}")
            (d / "index.html").write_text("hi")
            flag = d.parent / f"flag-{os.getpid()}"
            with static_server(d, 0, flag) as port:
                base = f"http://127.0.0.1:{port}/aibox/"
                self.assertEqual(fetch(base)[0], 200)
                self.assertEqual(fetch(base + "releases.json")[0], 200)
                self.assertEqual(fetch(f"http://127.0.0.1:{port}/index.html")[0], 404)
                flag.write_text("")
                try:
                    self.assertEqual(fetch(base + "releases.json")[0], 503)
                finally:
                    flag.unlink()

        def test_missing_journey_inputs_fail_and_never_pass(self):
            d = self.fresh("missing")
            for jid, fn in RUNNERS.items():
                j, _ = run_journey(fn, ns(), d / jid)
                self.assertFalse(j.record()["passed"], jid)
                self.assertTrue(j.failures and all(f.startswith("missing input") for f in j.failures), (jid, j.failures))

        def test_evidence_with_missing_facts_does_not_validate(self):
            args = argparse.Namespace(aibox_version="v1.1.0-alpha.1", candidate_id="sha256:" + "a" * 64, hugo_version="0.165.0", browser_name="chromium",
                                      browser_version="1", site_kind="local-static-server", confirm_disposable=True, gate_image_digest="sha256:" + "1" * 64,
                                      lts0_commit="2" * 40)
            j = Journey("J-DM-30")
            j.check(True, "x")
            doc, errs = build_evidence(args, [(j, {"archiveTreeSha256Matches": True})], {})
            self.assertTrue(errs)
            doc, errs = build_evidence(args, [(j, {k: True for k in FACTS})], {})
            self.assertEqual(errs, [])

        def test_guard_report_is_found_in_mixed_output(self):
            self.assertEqual(guard_report('noise {"verdict": "pass", "violations": []}\nM\tx'), {"verdict": "pass", "violations": []})
            self.assertIsNone(guard_report("nothing"))

        def test_main_refuses_without_confirmation_and_with_existing_output(self):
            self.assertEqual(main(["--output", "/tmp/dm-never"]), 2)
            d = self.fresh("main")
            self.assertEqual(main(["--confirm-disposable", "--allow-other-platform", "--output", str(d)]), 2)
            self.assertEqual(main(["--confirm-disposable", "--allow-other-platform", "--journey", "J-DM-32", "--fork-remote", "https://github.com/projectious-work/aibox.git",
                                   "--confirm-publish", "--fork-base-url", "https://x.github.io/aibox/", "--output", str(d / "new")]), 2)

        def test_main_missing_inputs_exit_1_with_partial_evidence_and_failure_files(self):
            d = self.fresh("partial")
            self.assertEqual(main(["--confirm-disposable", "--allow-other-platform", "--journey", "J-DM-33", "--output", str(d / "o")]), 1)
            self.assertTrue((d / "o" / "host-run.partial.json").is_file())
            self.assertFalse((d / "o" / "host-run.json").exists())
            self.assertIn("missing input", (d / "o" / "failures.txt").read_text())
            self.assertIn("missing input", (d / "o" / "J-DM-33.txt").read_text())

        # ---- M4: the complete output of every child process is kept
        def test_child_output_is_kept_complete_and_a_timeout_keeps_what_was_printed(self):
            global LOG_DIR
            d = self.fresh("logs")
            LOG_DIR = d
            r = sh(["sh", "-c", "yes x | head -c 50000; printf 'E%.0s' $(seq 1 3000) >&2; exit 3"], name="big")
            self.assertEqual(r.returncode, 3)
            self.assertEqual(len((d / "001-big.stdout").read_bytes()), 50000)
            self.assertEqual(len((d / "001-big.stderr").read_bytes()), 3000)
            r = sh(["sh", "-c", "echo before; sleep 20"], timeout=1, name="slow")
            self.assertEqual(r.returncode, 124)
            self.assertIn("before", (d / "002-slow.stdout").read_text())
            self.assertIn("TIMEOUT after 1 s", (d / "002-slow.stderr").read_text())

        # ---- J-DM-30 on a matrix fixture and a local static server
        def j30(self, port, mutate=None, obs=None):
            d = self.fresh("j30")
            site = d / "site"
            base = f"http://127.0.0.1:{port}/aibox/"
            fx_matrix_site(site, base)
            if mutate:
                mutate(site)
            ob = d / "obs.json"
            ob.write_text(json.dumps(obs if obs is not None else {k: True for k in BROWSER_FACTS}))
            return run_journey(j30, ns(site_dir=str(site), port=port, observations=str(ob)), d / "out")

        def free_port(self):
            import socket
            s = socket.socket()
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
            s.close()
            return p

        def test_j30_passes_on_a_complete_matrix_and_proves_the_mechanical_facts(self):
            j, facts = self.j30(self.free_port())
            self.assertEqual(j.failures, [], j.lines)
            self.assertEqual(facts.get("archiveTreeSha256Matches"), True)
            self.assertEqual(facts.get("menuCandidateMatches"), True)

        def test_j30_fails_on_an_archive_without_the_dropdown(self):
            def strip_menu(site):
                p = site / "v1.x/v1.1.0-beta.1/index.html"
                p.write_text("<html><body>no dropdown</body></html>")
            j, facts = self.j30(self.free_port(), strip_menu)
            self.assertFalse(j.record()["passed"])
            self.assertFalse(facts["menuCandidateMatches"])
            self.assertFalse(facts["archiveTreeSha256Matches"])        # the page changed, so the digest of the stamp no longer matches

        def test_j30_fails_when_a_site_kind_is_missing(self):
            j, facts = self.j30(self.free_port(), lambda site: shutil.rmtree(site / "v1.x/v1.1.0-beta.1"))
            self.assertFalse(j.record()["passed"])
            self.assertTrue(any("beta archive" in f for f in j.failures), j.failures)
            self.assertFalse(facts["archiveTreeSha256Matches"] and facts["menuCandidateMatches"])

        def test_j30_fails_when_the_manifest_is_for_another_site_base(self):
            def other_base(site):
                m = json.loads((site / "releases.json").read_text())
                m["siteBase"] = "https://example.invalid/aibox/"
                (site / "releases.json").write_text(json.dumps(m))
            j, _ = self.j30(self.free_port(), other_base)
            self.assertTrue(any("siteBase" in f for f in j.failures), j.failures)

        def test_j30_needs_every_observation(self):
            j, _ = self.j30(self.free_port(), obs={k: True for k in list(BROWSER_FACTS)[:-1]})
            self.assertTrue(any(f.startswith("missing input") for f in j.failures))

        # ---- J-DM-32 and J-DM-31 against a local bare remote, the stand-in deployment and a Pages simulator
        def j32(self, mode="ok", plan_mutator=None):
            d = self.fresh("j32-" + mode)
            bare = d / "fork.git"
            port = self.free_port()
            sim_base = f"http://127.0.0.1:{port}/aibox/"
            seed_schema1_remote(bare, sim_base)
            steps, recs = selftest_plan(d)
            if plan_mutator:
                data = json.loads(steps.read_text())
                plan_mutator(data)
                steps.write_text(json.dumps(data))
            v1 = stub_src(d, "src-v1", "v1", mode)
            v0 = stub_src(d, "src-v0", "v0", mode)
            with pages_simulator(bare, port):
                out = d / "out"
                res = run_journey(j32, ns(fork_remote=str(bare), fork_base_url=sim_base, confirm_publish=True, fork_steps_file=str(steps), src=str(v1),
                                          v0_worktree=str(v0)), out)
            return res, d, bare, out

        def test_j32_runs_all_five_deployments_and_proves_both_preservation_facts(self):
            (j, facts), d, bare, out = self.j32()
            self.assertEqual(j.failures, [], "\n".join(j.lines))
            self.assertEqual(facts, {"v0PreservedAfterV1Deploy": True, "v1PreservedAfterV0Deploy": True})
            logs = sorted(p.name for p in (out / "logs").iterdir())
            self.assertGreaterEqual(len([n for n in logs if n.endswith(".stdout")]), 10)          # five dry runs, five deployments, the audits
            self.assertTrue(any("deploy-5-repeat-alpha" in n for n in logs))

        def test_j32_fact_v0_preserved_fails_when_a_v1_deployment_overwrites_the_v0_home_page(self):
            (j, facts), *_ = self.j32("v1_overwrites_v0_home")
            self.assertFalse(facts["v0PreservedAfterV1Deploy"])
            self.assertTrue(facts["v1PreservedAfterV0Deploy"])
            self.assertFalse(j.record()["passed"])

        def test_j32_fact_v1_preserved_fails_when_a_v0_deployment_adds_a_file_to_a_v1_archive(self):
            (j, facts), *_ = self.j32("v0_adds_to_v1_archive")
            self.assertFalse(facts["v1PreservedAfterV0Deploy"])
            self.assertTrue(facts["v0PreservedAfterV1Deploy"])
            self.assertFalse(j.record()["passed"])

        def test_j32_fails_when_the_repeat_changes_something(self):
            (j, facts), *_ = self.j32("repeat_commits")
            self.assertTrue(any("changes nothing" in f for f in j.failures), j.failures)

        def test_j32_fails_when_a_dry_run_pushes(self):
            (j, facts), *_ = self.j32("push_on_dry_run")
            self.assertTrue(any("pushed nothing" in f for f in j.failures), j.failures)

        def test_j32_refuses_a_steps_file_that_is_not_the_five_deployments(self):
            (j, _), *_ = self.j32(plan_mutator=lambda steps: steps.pop())
            self.assertTrue(any("five" in f for f in j.failures), j.failures)
            (j, _), *_ = self.j32(plan_mutator=lambda steps: steps.reverse())
            self.assertFalse(j.record()["passed"])

        def test_j32_fails_when_the_served_manifest_is_not_the_pushed_one(self):
            d = self.fresh("j32-stale")
            bare = d / "fork.git"
            port = self.free_port()
            base = f"http://127.0.0.1:{port}/aibox/"
            seed_schema1_remote(bare, base)
            steps, _ = selftest_plan(d)
            v1, v0 = stub_src(d, "src-v1", "v1", "ok"), stub_src(d, "src-v0", "v0", "ok")

            class Stale(http.server.BaseHTTPRequestHandler):       # a CDN that serves an old manifest
                def do_GET(self):
                    body = b"{}" if self.path.endswith("releases.json") else b"<html></html>"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def log_message(self, *a):
                    pass
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Stale)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                j, _ = run_journey(j32, ns(fork_remote=str(bare), fork_base_url=base, confirm_publish=True, fork_steps_file=str(steps), src=str(v1), v0_worktree=str(v0)), d / "out")
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertTrue(any("served manifest equals the pushed one" in f for f in j.failures), j.failures)

        def test_j31_dry_runs_a_migrated_head_and_a_schema_1_head_and_fails_when_a_dry_run_pushes(self):
            d = self.fresh("j31")
            bare = d / "real.git"
            base = "http://127.0.0.1:9/aibox/"
            seed_schema1_remote(bare, base)
            v1, v0 = stub_src(d, "src-v1", "v1", "ok"), stub_src(d, "src-v0", "v0", "ok")
            steps, recs = selftest_plan(d)
            common = dict(real_remote=str(bare), confirm_network_read=True, src=str(v1), v0_worktree=str(v0), v1_version="v1.1.0-alpha.1",
                          v1_record=str(recs["v1.1.0-alpha.1"]), v0_version="v0.35.8", v0_record=str(recs["v0.35.8"]))
            j, _ = run_journey(j31, ns(**common), d / "o1")                       # schema 1: the migration is dry-run, the rest is recorded
            self.assertEqual(j.failures, [], "\n".join(j.lines))
            self.assertTrue(any("schema version 1" in n for n in j.notes))
            # migrate for real through the stand-in, then both release dry runs against the schema 2 head
            env = {**os.environ, "PAGES_REMOTE": str(bare), "SITE_BASE_URL": base}
            subprocess.run(["sh", str(v1 / "scripts/maintain.sh"), "docs-deploy", "--line", "v1.x", "--migrate", "--yes"], env=env, check=True, capture_output=True)
            j, _ = run_journey(j31, ns(**common), d / "o2")
            self.assertEqual(j.failures, [], "\n".join(j.lines))
            self.assertTrue(any("site audit" in line and line.startswith("ok") for line in j.lines))
            bad = stub_src(d, "src-bad", "v1", "push_on_dry_run")
            j, _ = run_journey(j31, ns(**{**common, "src": str(bad)}), d / "o3")
            self.assertTrue(any("remote head is unchanged" in f for f in j.failures), j.failures)

        # ---- J-DM-33 on a simulated published site and the real aibox binary
        def j33(self, mutate_binary=False, differing_cli=False):
            go = shutil.which("go")
            self.assertIsNotNone(go, "the self test of J-DM-33 builds the product: go must be on PATH (the gate image has it)")
            d = self.fresh("j33")
            real = d / "aibox-real"
            cp = subprocess.run([go, "build", "-o", str(real), "./cmd/aibox"], cwd=REPO, capture_output=True, text=True)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            wrapper = d / "aibox"
            cli = ('if [ "$1" = inspect ]; then ' + real.as_posix() + ' "$@" | python3 -c \'import json,sys; d=json.load(sys.stdin); d["outcome"]="mutated"; print(json.dumps(d))\'; exit $?; fi\n'
                   if differing_cli else "")
            wrapper.write_text(f"#!/bin/sh\nif [ \"$1\" = version ]; then echo 1.1.0-alpha.1; exit 0; fi\n{cli}exec {real} \"$@\"\n")
            wrapper.chmod(0o755)
            port = self.free_port()
            base = f"http://127.0.0.1:{port}/aibox/"
            site = d / "site"
            binaries = [{"target": "linux/amd64", "file": "aibox_v1.1.0-alpha.1_linux_amd64", "sha256": M.sha256_file(wrapper)},
                        {"target": "linux/arm64", "file": "aibox_v1.1.0-alpha.1_linux_arm64", "sha256": "e" * 64}]
            fx_matrix_site(site, base, binaries, versions=("v1.1.0-alpha.1",))
            if mutate_binary:
                wrapper.write_text(wrapper.read_text() + "# tampered\n")
            with static_server(site, port):
                return run_journey(j33, ns(published_url=base, binary=str(wrapper), aibox_version="v1.1.0-alpha.1", confirm_network_read=True), d / "out")

        def test_j33_passes_for_a_matching_binary_and_fails_for_another(self):
            j, _ = self.j33()
            self.assertEqual(j.failures, [], "\n".join(j.lines))
            self.assertTrue(any("demo journey exits 0" in line and line.startswith("ok") for line in j.lines))
            self.assertTrue(any("MCP result equals the CLI result" in line and line.startswith("ok") for line in j.lines))
            j, _ = self.j33(mutate_binary=True)
            self.assertTrue(any("binary digest" in f for f in j.failures), j.failures)

        def test_j33_fails_when_the_mcp_result_differs_from_the_cli_result(self):
            j, _ = self.j33(differing_cli=True)                        # round 2 O8: the parity check is not a constant
            self.assertEqual([f for f in j.failures if "MCP result equals the CLI result" not in f], [], j.failures)
            self.assertTrue(any("MCP result equals the CLI result" in f for f in j.failures), j.failures)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(T)
    only = os.environ.get("HOST_SELFTEST_K")                    # a name fragment: run only the matching tests (the mutation check uses it)
    if only:
        suite = unittest.TestSuite(t for t in suite if only in t.id())
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--stub-deploy"]:
        sys.exit(stub_main(sys.argv[2:]))
    sys.exit(main())
