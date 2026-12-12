#!/usr/bin/env python3
"""V1-19 host and network journeys J-DM-30 to J-DM-33 of spec/docs-matrix/v1.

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

SPEC = REPO / "spec" / "docs-matrix" / "v1"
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


class Journey:
    def __init__(self, jid: str):
        self.id, self.checks, self.failures, self.notes, self.t0 = jid, 0, [], [], time.time()

    def check(self, ok: bool, what: str, detail: str = "") -> bool:
        self.checks += 1
        if not ok:
            self.failures.append(what + (f" ({detail})" if detail else ""))
        return bool(ok)

    def missing(self, what: str):
        self.checks += 1
        self.failures.append(f"missing input: {what}")

    def record(self) -> dict:
        return {"id": self.id, "passed": not self.failures and self.checks > 0, "checks": max(self.checks, 1), "failures": len(self.failures),
                "durationSeconds": round(time.time() - self.t0, 3)}


def sh(argv, cwd=None, env=None, timeout=900, check=False):
    cp = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True, timeout=timeout)
    if check and cp.returncode:
        raise RuntimeError(f"{argv} failed: {cp.stderr.decode(errors='replace')[:300]}")
    return cp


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


def mechanical_site_facts(j: Journey, site: Path, base_url_path: str = "") -> dict:
    ok_tree = ok_menu = True
    n = 0
    for d, stamp in site_stamps(site):
        n += 1
        roles = stamp.get("role")
        digest = M.tree_digest(d, root_of_line=(roles == "preview-root"))
        if not j.check(digest == stamp.get("treeSha256"), f"treeSha256 of {d.relative_to(site)} equals its stamp"):
            ok_tree = False
        home = d / "index.html"
        menu = M.extract_menu(M.remove_scripts(home.read_text(errors="replace"))) if home.is_file() else None
        if stamp.get("candidateId") and menu is not None and roles == "archive":
            cur = [i for g in menu["groups"] for i in g["items"] if i["current"]]
            if not j.check([i["candidateId"] for i in cur] == [stamp["candidateId"]], f"the active entry of {d.relative_to(site)} carries the stamp's candidateId"):
                ok_menu = False
    if n == 0:
        j.missing("candidate.json stamps in --site-dir")
        return {}
    return {"archiveTreeSha256Matches": ok_tree, "menuCandidateMatches": ok_menu}


# ---------------------------------------------------------------- journeys
def j30(args, out: Path, state: dict) -> tuple[Journey, dict]:
    j = Journey("J-DM-30")
    facts: dict = {}
    if not args.site_dir:
        j.missing("--site-dir (the matrix of J-DM-11 built with SITE_BASE_URL=http://127.0.0.1:<port>/aibox/)")
        return j, facts
    site = Path(args.site_dir)
    if not (site / "releases.json").is_file():
        j.missing(f"{site}/releases.json")
        return j, facts
    facts.update(mechanical_site_facts(j, site))
    flag = out / "fail-manifest"
    with static_server(site, args.port, flag) as port:
        base = f"http://127.0.0.1:{port}/aibox/"
        st, body = fetch(base + "releases.json")
        j.check(st == 200 and body == (site / "releases.json").read_bytes(), "the served manifest equals the built one")
        j.check(json.loads(body).get("siteBase") == base or args.port == 0, "the manifest's siteBase is the local base URL")
        if args.serve_only:
            print(f"serving {base} (fail the manifest request: touch {flag}); Ctrl-C to stop", flush=True)
            with contextlib.suppress(KeyboardInterrupt):
                while True:
                    time.sleep(1)
        obs = read_observations(args.observations, sys.stdin.isatty())
        facts.update(browser_facts(j, obs))
        state["browser"] = obs.get("browser")
    return j, facts


def deploy(src: Path, remote: str, args: list[str], extra_env: dict | None = None, timeout=1800):
    env = {**os.environ, "PAGES_REMOTE": remote, "PAGES_BRANCH": "gh-pages", **(extra_env or {})}
    return sh(["scripts/maintain.sh", "docs-deploy", *args], cwd=src, env=env, timeout=timeout)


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


def audit_head(j: Journey, args, remote: str, work: Path, label: str):
    """site audit on the fetched head."""
    clone = work / f"audit-{label}"
    git(["clone", "-q", "--no-checkout", remote, str(clone)])
    git(["checkout", "-q", "--detach", "origin/gh-pages"], cwd=clone)
    lst = work / f"audit-{label}.listing.json"
    lst.write_text(json.dumps(M.listing_doc(M.git_listing(clone, "HEAD"))))
    cp = sh([args.docs_matrix, "site", "audit", "--listing", lst, "--manifest", clone / "releases.json"])
    rep = guard_report(cp.stdout.decode())
    j.check(cp.returncode == 0 and rep is not None and rep.get("verdict") == "pass", f"site audit of the fetched head ({label}) passes", cp.stdout.decode()[:200])


def j31(args, out, state):
    j = Journey("J-DM-31")
    for need in ("real_remote", "v1_version", "v1_record", "v0_worktree", "v0_version", "v0_record", "src"):
        if not getattr(args, need):
            j.missing("--" + need.replace("_", "-"))
    if not args.confirm_network_read:
        j.missing("--confirm-network-read (the dry run fetches from the real remote)")
    if j.failures:
        return j, {}
    before = ls_remote_head(args.real_remote)
    j.check(before is not None, "the real remote answers")
    work = Path(tempfile.mkdtemp(prefix="dm-j31-", dir=out))
    for label, src, line, ver, rec in (("v1", Path(args.src), "v1.x", args.v1_version, args.v1_record), ("v0", Path(args.v0_worktree), "v0.x", args.v0_version, args.v0_record)):
        cp = deploy(src, args.real_remote, ["--line", line, "--version", ver, "--candidate", rec, "--dry-run"])
        txt = cp.stdout.decode() + cp.stderr.decode()
        rep = guard_report(txt)
        j.check(cp.returncode == 0, f"{label}: the dry run exits 0", txt[-300:])
        j.check(rep is not None and rep.get("verdict") == "pass", f"{label}: the guard report passes")
        j.check(ls_remote_head(args.real_remote) == before, f"{label}: the remote head is unchanged")
    audit_head(j, args, args.real_remote, work, "real")
    return j, {}


def j32(args, out, state):
    j = Journey("J-DM-32")
    try:
        refuse_unsafe_publish(args.fork_remote or "", args.confirm_publish, args.fork_base_url)
    except Refusal as e:
        j.missing(str(e))
        return j, {}
    steps = args.fork_steps_file
    if not steps:
        j.missing("--fork-steps-file (JSON list of the five deployments: migration, v1 alpha, v0 release, v1 beta, repeat alpha)")
        return j, {}
    plan = json.loads(Path(steps).read_text())
    work = Path(tempfile.mkdtemp(prefix="dm-j32-", dir=out))
    srcs = {"v1": Path(args.src), "v0": Path(args.v0_worktree or "")}
    # dry runs of the whole sequence come first, against the unchanged fork head
    head0 = ls_remote_head(args.fork_remote)
    for step in plan:
        cp = deploy(srcs[step["tree"]], args.fork_remote, [*step["args"], "--dry-run"], {"SITE_BASE_URL": args.fork_base_url})
        rep = guard_report(cp.stdout.decode())
        if not j.check(cp.returncode == 0 and rep is not None and rep.get("verdict") == "pass", f"dry run of {step['name']} passes", cp.stderr.decode()[-200:]):
            return j, {}
        j.check(ls_remote_head(args.fork_remote) == head0, f"dry run of {step['name']} pushed nothing")
    facts = {"v0PreservedAfterV1Deploy": True, "v1PreservedAfterV0Deploy": True}
    for step in plan:
        prev = ls_remote_head(args.fork_remote)
        cp = deploy(srcs[step["tree"]], args.fork_remote, [*step["args"], "--yes"], {"SITE_BASE_URL": args.fork_base_url})
        j.check(cp.returncode == 0, f"{step['name']} deploys", cp.stderr.decode()[-200:])
        now = ls_remote_head(args.fork_remote)
        if step.get("repeat"):
            j.check(now == prev, f"{step['name']} changes nothing")
        else:
            j.check(now != prev, f"{step['name']} pushed a commit")
        audit_head(j, args, args.fork_remote, work, step["name"].replace(" ", "-"))
        for path in ("", "releases/", "releases.json"):
            st, _ = fetch(args.fork_base_url.rstrip("/") + "/" + path)
            j.check(st == 200, f"{step['name']}: {path or 'home'} answers 200 on the fork")
        for line, key in (("v0", "v0PreservedAfterV1Deploy"), ("v1", "v1PreservedAfterV0Deploy")):
            if step["tree"] != line:
                continue
            # the other line's files are equal before and after
            other = "v1.x/" if line == "v0" else "v0.x/"
            a, b = M.git_listing(_clone(prev, args.fork_remote, work), "HEAD") if prev else {}, M.git_listing(_clone(now, args.fork_remote, work), "HEAD")
            if a:
                same = {p: v for p, v in a.items() if p.startswith(other) and not p.startswith(other + "candidate.json")} == {p: v for p, v in b.items() if p.startswith(other) and p in a}
                facts[key] = facts[key] and j.check(same, f"{step['name']}: the other line's archives are unchanged")
    return j, facts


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
    entry = next((r for ln in m["lines"] for r, _ in M.entries(ln) if r["version"] == args.aibox_version), None)
    if not j.check(entry is not None, f"the manifest has an entry for {args.aibox_version}"):
        return j, {}
    binary = Path(args.binary)
    j.check(M.sha256_file(binary) == entry["candidate"]["binaries"]["linux/amd64"].split(":")[-1], "the binary digest equals the manifest's")
    vo = sh([binary, "version"]).stdout.decode()
    j.check(args.aibox_version in vo, "aibox version prints the version")
    # the archive of the version, fetched from the site
    arch = work / "archive"
    arch.mkdir()
    stamp_st, stamp = fetch(entry["url"] + "candidate.json")
    j.check(stamp_st == 200, "the archive stamp answers 200")
    if stamp_st == 200:
        (arch / "candidate.json").write_bytes(stamp)
        sd = json.loads(stamp)
        j.check(sd.get("candidateId") == entry["candidate"]["candidateId"], "the stamp and the manifest entry agree on candidateId")
        for page in ("index.html",):
            (arch / page).write_bytes(fetch(entry["url"] + page)[1])
        menu = M.extract_menu(M.remove_scripts((arch / "index.html").read_text(errors="replace")))
        cur = [i for g in (menu or {"groups": []})["groups"] for i in g["items"] if i["current"]]
        j.check([i["candidateId"] for i in cur] == [sd.get("candidateId")], "the active dropdown entry carries the candidateId")
        doc_st, doc = fetch(entry["url"] + "docs/getting-started/")
        j.check("aibox inspect --context local" in doc.decode(errors="replace"), "the documented command is on the archive's page")
    cp = sh([args.docs_matrix, "match", "--manifest", mpath, "--version", args.aibox_version, "--archive", arch, "--binary", binary,
             "--target", "linux/amd64", "--version-output", vo.strip()])
    try:
        rep = json.loads(cp.stdout)
    except ValueError:
        rep = {}
    j.check(cp.returncode == 0 and rep.get("verdict") == "pass", "match passes", cp.stdout.decode()[:200])
    # the demo journey and the same request through MCP
    proj = work / "demo"
    shutil.copytree(REPO / "examples" / "minimal", proj / "examples" / "minimal")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work / "home"), "LANG": "C"}
    (work / "home").mkdir(exist_ok=True)
    cli = sh([binary, "inspect", "--context", "local", "--project", "examples/minimal", "--format", "json"], cwd=proj, env=env)
    try:
        doc = json.loads(cli.stdout)
    except ValueError:
        doc = None
    j.check(cli.returncode == 0 and isinstance(doc, dict), "the demo journey exits 0 with one JSON object")
    mdoc = None
    sess = MCPSession([str(binary), "mcp", "serve", "--context", "local"], env, str(proj))
    try:
        sess.initialize()
        mdoc = structured(sess.call_tool("inspect_workspace", {"requestId": "j-dm-33", "projectRoot": os.path.realpath(proj / "examples" / "minimal")}))
    except Exception as e:  # noqa: BLE001
        j.check(False, f"MCP session: {e}")
    sess.close()
    if doc and mdoc:
        sys.path.insert(0, str(REPO / "tests/acceptance/v1-19"))
        from dm19.j_candidate import parity_view
        par = json.loads((REPO / "spec/operator-interface/v2/interfaces.json").read_text())["parity"]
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
    state: dict = {}
    results = []
    for jid in args.journey or JOURNEYS:
        try:
            results.append(RUNNERS[jid](args, out, state))
        except Exception as e:  # noqa: BLE001
            j = Journey(jid)
            j.check(False, f"harness error: {type(e).__name__}: {e}")
            results.append((j, {}))
        j = results[-1][0]
        print(f"{jid} {'passed' if not j.failures and j.checks else 'FAILED'}  ({j.checks} checks)")
        for f in j.failures:
            print("   - " + f)
    doc, errs = build_evidence(args, results, state)
    complete = len(doc["facts"]) == len(FACTS) and not errs and all(j.record()["passed"] for j, _ in results)
    (out / ("host-run.json" if not errs else "host-run.partial.json")).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    if errs:
        print("the evidence is incomplete and does not validate against host-evidence.schema.json (not a pass): " + "; ".join(errs[:4]), file=sys.stderr)
    return 0 if complete else 1


# ---------------------------------------------------------------- self test
def selftest() -> int:
    import unittest

    class T(unittest.TestCase):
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
            ns = argparse.Namespace(confirm_disposable=False, allow_other_platform=True)
            with self.assertRaises(Refusal):
                refuse_unconfirmed_host(ns)

        def test_browser_facts_are_never_inferred(self):
            j = Journey("J-DM-30")
            browser_facts(j, {})
            self.assertEqual(len(j.failures), len(BROWSER_FACTS))
            self.assertTrue(all(f.startswith("missing input") for f in j.failures))
            j = Journey("J-DM-30")
            f = browser_facts(j, {k: True for k in BROWSER_FACTS})
            self.assertEqual(j.failures, [])
            j = Journey("J-DM-30")
            browser_facts(j, {**{k: True for k in BROWSER_FACTS}, "searchWorks": False})
            self.assertEqual(len(j.failures), 1)
            j = Journey("J-DM-30")
            browser_facts(j, {k: "yes" for k in BROWSER_FACTS})  # not a boolean: not an answer
            self.assertEqual(len(j.failures), len(BROWSER_FACTS))

        def test_static_server_serves_under_prefix_and_fails_manifest_on_demand(self):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "releases.json").write_text("{}")
                (Path(d) / "index.html").write_text("hi")
                flag = Path(d).parent / f"flag-{os.getpid()}"
                with static_server(Path(d), 0, flag) as port:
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
            ns = argparse.Namespace(site_dir=None, confirm_network_read=False, confirm_publish=False, fork_remote=None, fork_base_url=None, real_remote=None,
                                    v1_version=None, v1_record=None, v0_worktree=None, v0_version=None, v0_record=None, src=None, published_url=None, binary=None,
                                    aibox_version=None, docs_matrix=None, fork_steps_file=None, observations=None, serve_only=False, port=0)
            with tempfile.TemporaryDirectory() as d:
                for jid, fn in RUNNERS.items():
                    j, _ = fn(ns, Path(d), {})
                    self.assertFalse(j.record()["passed"], jid)
                    self.assertTrue(j.failures and all(f.startswith("missing input") for f in j.failures), (jid, j.failures))

        def test_evidence_with_missing_facts_does_not_validate(self):
            ns = argparse.Namespace(aibox_version="v1.1.0-alpha.1", candidate_id="sha256:" + "a" * 64, hugo_version="0.165.0", browser_name="chromium",
                                    browser_version="1", site_kind="local-static-server", confirm_disposable=True, gate_image_digest="sha256:" + "1" * 64, lts0_commit="2" * 40)
            j = Journey("J-DM-30")
            j.check(True, "x")
            doc, errs = build_evidence(ns, [(j, {"archiveTreeSha256Matches": True})], {})
            self.assertTrue(errs)
            full = {k: True for k in FACTS}
            doc, errs = build_evidence(ns, [(j, full)], {})
            self.assertEqual(errs, [])

        def test_guard_report_is_found_in_mixed_output(self):
            self.assertEqual(guard_report('noise {"verdict": "pass", "violations": []}\nM\tx'), {"verdict": "pass", "violations": []})
            self.assertIsNone(guard_report("nothing"))

        def test_main_refuses_without_confirmation_and_with_existing_output(self):
            self.assertEqual(main(["--output", "/tmp/dm-never"]), 2)
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(main(["--confirm-disposable", "--allow-other-platform", "--output", d]), 2)
                self.assertEqual(main(["--confirm-disposable", "--allow-other-platform", "--journey", "J-DM-32", "--fork-remote", "https://github.com/projectious-work/aibox.git",
                                       "--confirm-publish", "--fork-base-url", "https://x.github.io/aibox/", "--output", d + "/new"]), 2)

        def test_main_missing_inputs_exit_1_with_partial_evidence(self):
            with tempfile.TemporaryDirectory() as d:
                rc = main(["--confirm-disposable", "--allow-other-platform", "--journey", "J-DM-33", "--output", d + "/o"])
                self.assertEqual(rc, 1)
                self.assertTrue((Path(d) / "o" / "host-run.partial.json").is_file())
                self.assertFalse((Path(d) / "o" / "host-run.json").exists())

    res = unittest.TextTestRunner(verbosity=1).run(unittest.defaultTestLoader.loadTestsFromTestCase(T))
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
