"""Mutation check of the safety steps of the documentation tooling (V1-19 verification M1 and round 2 O6 to O9): remove or weaken one
step at a time in a clone of the committed repository and run the test that guards it. A mutant is CAUGHT only when the test run exits
non-zero because a named test FAILED (or errored) quickly; a run that passes (SURVIVED), a run that hangs or hits the timeout (HANG) and
a run that fails without naming a test (UNCLEAR) all count as NOT caught, and the exit status is 1.

Run in the gate image from the repository root, from a clean committed tree:
    python3 -B scripts/docs_matrix/tests/mutants.py [--timeout SECONDS] [--log FILE] [NAME ...]
One line per mutant: verdict, name, exit status of the test run, duration, the failing test names. The same lines go to --log."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
UT = [sys.executable, "-B", "-m", "unittest"]
T = "scripts.docs_matrix.tests."
DEPLOY = "scripts/docs_matrix/deploy.py"
ARCHIVE = "scripts/docs_matrix/archive.py"
HOST = "scripts/verify-v1-19-host.py"


def deploy_test(selector):
    return UT + [T + "test_deploy", "-k", selector]


# (name, file, old, new, command, environment)
MUTANTS = [
    ("archive-check-ignored", DEPLOY, 'problems += [f"archive check {plan.version}', '_unused = [f"archive check {plan.version}', deploy_test("staged_archive"), {}),
    ("preview-root-check-ignored", DEPLOY, 'problems += [f"preview root check', '_unused = [f"preview root check', deploy_test("staged_preview_root"), {}),
    ("no-confirmation", DEPLOY, "    if not a.yes:\n", "    if False:\n", deploy_test("without_yes"), {}),
    ("no-pages-source-probe", DEPLOY, "        pages_source_ok(remote, branch)\n", "        pass\n", deploy_test("pages_source"), {}),
    ("no-probe-after-publication", DEPLOY, "    if not local:\n        bad = probe_published(", "    if False:\n        bad = probe_published(", deploy_test("probed_at_its_canonical"), {}),
    ("old-root-files-kept", DEPLOY, "        clear_area(stage, prev_eff, line)\n", "        pass\n", deploy_test("old_current_area"), {}),
    ("v0-root-files-kept", DEPLOY, 'if kind == "current" and oline == line:', 'if kind == "current" and oline == line and line != "v0.x":',
     UT + [T + "test_deploy_units"], {}),
    ("no-single-parent-assertion", DEPLOY, "    if parents != [commit, fetched]:", "    if False:", deploy_test("second_parent"), {}),
    ("no-staged-audit", DEPLOY, "        aud = guard.audit(after_listing, manifest)", '        aud = {"verdict": "pass", "violations": []}', deploy_test("already_fails_its_audit"), {}),
    ("scp-address-is-local", DEPLOY, '    return url.startswith("file://") or os.path.exists(url)', '    return not url.startswith("https://")', deploy_test("scp_address"), {}),
    ("repeat-by-rebuild-only", DEPLOY, '            if not published.is_dir() or archive.tree_digest(published) != existing["docsTreeSha256"]:',
     "            if not published.is_dir():", deploy_test("lost_its_digest"), {}),
    ("repeat-without-stamp-comparison", DEPLOY, 'if st.get("candidateId") != rid or st.get("treeSha256") != existing["docsTreeSha256"]:', "if False:",
     deploy_test("replaced_stamp"), {}),
    ("repeat-without-site-audit", DEPLOY, '            if aud["verdict"] != "pass":\n                raise Refused("the published site fails its audit: nothing is repeated onto it", dict(report_flags, **aud))\n',
     "            pass\n", deploy_test("repeat_on_a_site_that_fails"), {}),
    ("build-without-time-limit", DEPLOY, "            rc = proc.wait(timeout=limit)\n", "            rc = proc.wait()\n", deploy_test("never_finishes"), {}),
    # round 2 O1: URLs are parsed and compared, a foreign URL is accepted only as code
    ("url-compared-as-string-prefix", ARCHIVE, "    return (url_inside(u, base) or url_inside(u, repo_url, True) or url_inside(u, \"http://www.sitemaps.org/\"))",
     '    return u.startswith(base) or u.startswith(repo_url + "/") or u.startswith("http://www.sitemaps.org/")', UT + [T + "test_checker.UrlContainmentIsParsed"], {}),
    ("code-url-prefix-allowed-in-sitemap", ARCHIVE, "        if any(not own_url_ok(u, base, repo_url) for u in URL_RE.findall(strict)):",
     "        if any(not own_url_ok(u, base, repo_url) and not any(u.startswith(c) for c in code_urls) for u in URL_RE.findall(strict)):",
     UT + [T + "test_checker.UrlContainmentIsParsed"], {}),
    ("prose-link-allowed-when-also-code", ARCHIVE, "contained.append((rel, markdown_prose(data), []))",
     'contained.append((rel, "\\n".join(u for u in URL_RE.findall(markdown_prose(data)) if u not in code_urls), []))', UT + [T + "test_checker.UrlContainmentIsParsed"], {}),
    # round 2 O2: code spans are compared for equality
    ("projection-substring-test", "scripts/docs_matrix/projection.py", "        if got != want:", "        if any(g not in body for g in got):", UT + [T + "test_projection"], {}),
    # round 2 O3: the current v0 site's allow-list
    ("v0-reference-rules-always-allowed", "scripts/docs_matrix/v0current.py", "    if not findings:  ", "    if True:  ", UT + [T + "test_checker.V0CurrentSite"], {}),
    ("v0-candidate-meta-always-allowed", "scripts/docs_matrix/v0current.py", "    if newest_is_candidate:  ", "    if True:  ", UT + [T + "test_checker.V0CurrentSite"], {}),
    # round 2 O4: the confirmation in the preflight and the --yes of the docs step
    ("docs-step-without-yes", "scripts/maintain.sh", " ${RELEASE_DOCS_CONFIRMED:+--yes}", "", [sys.executable, "-B", "scripts/docs_matrix/tests/test_release_order.py"], {}),
    ("preflight-does-not-need-a-confirmation", "scripts/maintain.sh", '    die "The documentation of ${tag} is deployed after the tag, and there is no terminal',
     '    RELEASE_DOCS_CONFIRMED=1; true "The documentation of ${tag} is deployed after the tag, and there is no terminal', [sys.executable, "-B", "scripts/docs_matrix/tests/test_release_order.py"], {}),
    ("preflight-after-the-tag-step", "scripts/maintain.sh", '  if release_step_requested tag || release_step_requested github-release; then\n    release_docs_preflight "${version}" "${tag}"\n  fi\n',
     "", [sys.executable, "-B", "scripts/docs_matrix/tests/test_release_order.py"], {}),
    # round 2 O5: the record command
    ("record-accepts-a-dirty-tree", "scripts/docs_matrix/record.py", '    if git(repo, "status", "--porcelain", "--untracked-files=all").strip():', "    if False:",
     [sys.executable, "-B", "scripts/docs_matrix/tests/test_record.py"], {}),
    ("record-overwrites-a-different-record", "scripts/docs_matrix/record.py",
     '        raise RecordRefused(f"{out} exists and differs from the record made now: inspect it, and remove it only if it is stale")\n', "        pass\n",
     [sys.executable, "-B", "scripts/docs_matrix/tests/test_record.py"], {}),
    ("record-ignores-a-missing-target", "scripts/docs_matrix/record.py", "        if t not in seen:\n", "        if False:\n", [sys.executable, "-B", "scripts/docs_matrix/tests/test_record.py"], {}),
    # round 2 O8: the MCP parity check of J-DM-33
    ("j33-parity-check-is-constant", HOST, 'j.check(parity_view(doc, doc.get("requestId") or "<none>", par) == parity_view(mdoc, "j-dm-33", par), "the MCP result equals the CLI result by parity.compare")',
     'j.check(True, "the MCP result equals the CLI result by parity.compare")', [sys.executable, "-B", HOST, "--selftest"], {"HOST_SELFTEST_K": "j33"}),
]

FAILED = re.compile(r"^(?:FAIL|ERROR): (\S+)", re.M)


def run_one(name, rel, old, new, cmd, env, timeout):
    with tempfile.TemporaryDirectory(prefix="mutant-") as tmp:
        work = Path(tmp) / "repo"
        subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ROOT), str(work)], check=True, capture_output=True)
        nm = ROOT / "docs-site/node_modules"
        if nm.is_dir():
            (work / "docs-site/node_modules").symlink_to(nm)
        p = work / rel
        text = p.read_text()
        if text.count(old) != 1:
            return "STALE", None, 0.0, [f"the mutation target occurs {text.count(old)} times in {rel}"]
        p.write_text(text.replace(old, new))
        subprocess.run(["git", "-C", str(work), "-c", "user.name=m", "-c", "user.email=m@m", "commit", "-qam", f"mutant {name}"], check=True, capture_output=True)
        t0 = time.time()
        try:
            proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout, env={**os.environ, **env})
        except subprocess.TimeoutExpired:
            return "HANG", None, time.time() - t0, []
        dt = time.time() - t0
        failing = sorted(set(FAILED.findall(proc.stderr + proc.stdout)))
        if proc.returncode != 0 and failing:
            return "caught", proc.returncode, dt, failing
        if proc.returncode == 0:
            return "SURVIVED", proc.returncode, dt, []
        return "UNCLEAR", proc.returncode, dt, [(proc.stderr.strip().splitlines() or [""])[-1][:160]]


def main(argv) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--log")
    ap.add_argument("names", nargs="*")
    a = ap.parse_args(argv)
    chosen = [m for m in MUTANTS if not a.names or m[0] in a.names]
    lines, bad = [], []
    for name, rel, old, new, cmd, env in chosen:
        verdict, rc, dt, failing = run_one(name, rel, old, new, cmd, env, a.timeout)
        line = f"{verdict:8} {name}  exit={rc}  {dt:.0f}s  failing: {', '.join(failing) if failing else '-'}"
        print(line, flush=True)
        lines.append(line)
        if verdict != "caught":
            bad.append(name)
    summary = f"{len(chosen) - len(bad)} of {len(chosen)} mutants caught (a hang, a timeout, a pass or an unnamed failure counts as not caught)"
    print(summary)
    lines.append(summary)
    if a.log:
        Path(a.log).write_text("\n".join(lines) + "\n")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
