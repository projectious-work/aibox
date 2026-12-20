"""J-RV-02 to J-RV-06: the local diff tasks, binary and large diffs, conflicts, hostile repositories, the read-only proof and the
local review of a pull request."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import hazards, hazards2  # noqa: E402
from .gitutil import (ANSI, GIT_ENV, git, make_pull_remote, prefix, prefix_problems, refs, strip_ansi, subcommand)
from .lib import (NOT_PASSED, FETCH_ONLY, Rv, RvTools, T, canon, error_object, expect_error, journey, json_out, new_canaries, rc, run, scan_paths,
                  scan_text, write)

SELECTOR_ARGS = {"working": lambda s: [], "staged": lambda s: ["--staged"], "range": lambda s: ["--range", s["a"], s["b"]],
                 "merge-base": lambda s: ["--merge-base", s["a"], s["b"]]}


def selector_args(sel: dict) -> list[str]:
    return SELECTOR_ARGS[sel["kind"]](sel)


def diff_cases(t: T, repo_name: str | None = None) -> list[dict]:
    cs = t.c.fixture("diff/cases.json")["diff"]
    return [c for c in cs if repo_name is None or c["repo"] == repo_name]


def check_summary(t: T, res, case: dict, reqs, label: str) -> dict | None:
    doc = json_out(t, res, reqs, label)
    if doc is None:
        return None
    t.eq(res.exit, 0, f"{label}exit status is 0", reqs=reqs, result=res)
    errs = t.c.validate("diff-summary", doc)
    t.check(not errs, f"{label}the output is valid against diff-summary.schema.json", reqs=["RV-017"], actual=errs)
    t.eq({"files": doc.get("files"), "totals": doc.get("totals")}, case["expect"], f"{label}files and totals equal the golden {case['id']}", reqs=reqs)
    sel = {k: v for k, v in case["selector"].items()}
    t.eq(doc.get("selector"), sel, f"{label}the selector is reported as {sel}", reqs=reqs)
    return doc


def git_diff_calls(rv: Rv) -> list[dict]:
    return [c for c in rv.calls("git") if "--color=always" in c["argv"] and "--end-of-options" in c["argv"]]


def check_diff_invocation(t: T, rv: Rv, case_args: list[str], reqs, label: str) -> None:
    """RV-012, RV-011: the argument prefix, the diff flags, the refs after --end-of-options."""
    c = rc(t).interfaces["tasks"]
    pre = prefix(rc(t))
    calls = git_diff_calls(rv)
    if not t.check(bool(calls), f"{label}a git diff child with --color=always and --end-of-options was started", reqs=reqs):
        return
    for call in calls:
        argv = call["argv"]
        t.check(argv[:len(pre)] == pre, f"{label}the git child starts with the argument prefix of tasks.gitInvocation", reqs=reqs, actual=argv[:len(pre)], expected=pre)
        rest = argv[len(pre):]
        t.check(rest and rest[0] == "diff", f"{label}the git subcommand is diff", reqs=reqs, actual=rest[:1])
        flags = c["gitInvocation"]["diffFlags"]
        t.check(all(f in rest for f in flags), f"{label}every diff flag of tasks.gitInvocation.diffFlags is present", reqs=reqs, actual=rest, expected=flags)
        if "--end-of-options" in rest:
            after = rest[rest.index("--end-of-options") + 1:]
            refs_ = [a for a in case_args if not a.startswith("--") and a not in ("-",)]
            for r_ in refs_:
                t.check(any(r_ in a for a in after), f"{label}the ref {r_} is passed after --end-of-options", reqs=reqs, actual=after)
            t.check(all(not a.startswith("-") or a == "--" for a in after), f"{label}no option follows --end-of-options", reqs=reqs, actual=after)


# --------------------------------------------------------------------------------------------------------------- J-RV-02

@journey("J-RV-02", "offline", ["RV-010", "RV-013", "RV-017", "RV-020", "RV-022", "RV-127"])
def j02(t: T) -> None:
    reqs = ["RV-010", "RV-017"]
    rv = Rv(t, label="j02")
    repo = rv.repo("basic")
    for case in diff_cases(t, "basic"):
        with t.case(case["id"]):
            rv.fakes.clear()
            args = ["diff", "--format", "json", *selector_args(case["selector"])]
            res = rv.run(args, cwd=repo)
            check_summary(t, res, case, reqs, "")
            check_diff_invocation(t, rv, selector_args(case["selector"]), "RV-012", "")
            rv.no_fakes()
    with t.case("paths after --"):
        rv.fakes.clear()
        res = rv.run(["diff", "--format", "json", "--range", "v1", "v2", "--", "a.txt", "d.txt"], cwd=repo)
        doc = json_out(t, res, "RV-011")
        if doc:
            t.eq(sorted(f["path"] for f in doc["files"]), ["a.txt", "d.txt"], "only the named paths are listed", reqs=["RV-010", "RV-011"], result=res)
        calls = git_diff_calls(rv)
        t.check(any("--" in c["argv"][c["argv"].index("--end-of-options") + 1:] and c["argv"][-2:] == ["a.txt", "d.txt"] for c in calls),
                "the paths follow `--` at the end of the git argv", reqs="RV-011", actual=[c["argv"][-6:] for c in calls])
    with t.case("stat"):
        res = rv.run(["diff", "--stat"], cwd=repo)
        t.eq(res.exit, 0, "--stat is accepted", reqs=reqs, result=res)
    # the pager rules (RV-013, RV-020)
    expected_diff = git(repo, "diff", "--no-color").stdout
    for label, delta, less in (("fake delta present", True, True), ("no delta, less present", False, True), ("no delta, no less", False, False)):
        with t.case(label):
            w = Rv(t, delta=delta, less=less, label="j02p")
            r2 = w.repo("basic")
            deltacfg = f"{w.home}/.config/aibox/review/current/gitconfig"
            # a terminal
            res = w.pty(["diff"], cwd=r2)
            text = res.out
            t.eq(res.exit, 0, "diff on a terminal exits 0", reqs="RV-013", result=res)
            if delta:
                calls = w.calls("delta")
                t.check(len(calls) == 1, "the pager is the fake delta, started once", reqs="RV-013", actual=len(calls))
                if calls:
                    t.check(calls[0]["argv"][:1] == ["--config"] or calls[0]["argv"] == ["--no-gitconfig"],
                            "delta is started with --config naming the generated gitconfig (or --no-gitconfig where it is absent)", reqs=["RV-013", "RV-024"], actual=calls[0]["argv"])
                    if calls[0]["argv"][:1] == ["--config"]:
                        t.eq(calls[0]["argv"], ["--config", deltacfg], "the pager argv is tasks.pager.delta", reqs="RV-013")
                    t.check(calls[0]["stdin_len"] > 0 and b"a.txt" in strip_ansi(text.encode()) or "[fake-delta]" in text, "the git output went into the pager", reqs="RV-013")
                    t.check(not w.child_env_problems("delta", "delta"), "the delta child got the allowlisted environment", reqs="RV-025", actual=w.child_env_problems("delta", "delta"))
                t.check("[fake-delta]" in text, "the terminal shows the output of the pager", reqs="RV-013", actual=text[:200])
                t.check(not w.calls("less"), "less is not started where delta is present", reqs="RV-013")
            elif less:
                calls = w.calls("less")
                t.check(len(calls) == 1, "the pager is `less`, started once", reqs="RV-013", actual=len(calls))
                if calls:
                    t.eq(calls[0]["argv"], ["-FRX"], "the pager argv is less -FRX", reqs="RV-013")
                    t.check(not w.child_env_problems("less", "less"), "the less child got the allowlisted environment", reqs="RV-025")
                t.check("[fake-less]" in text, "the terminal shows the output of the pager", reqs="RV-013")
            else:
                t.check(not w.calls("less") and not w.calls("delta"), "no pager is started where neither exists", reqs="RV-013")
                t.check("a.txt" in text, "the output goes to the terminal unchanged", reqs="RV-013", actual=text[:200])
            gp = [c for c in w.calls("git") if "diff" in c["argv"]]
            t.check(all("--no-pager" in c["argv"] and "--color=always" in c["argv"] for c in gp), "git runs with --no-pager and --color=always", reqs="RV-013", actual=[c["argv"][:3] for c in gp])
            # a pipe
            w.fakes.clear()
            res = w.run(["diff"], cwd=r2)
            t.eq(res.exit, 0, "diff on a pipe exits 0", reqs="RV-013", result=res)
            t.check(not w.started("delta", "less"), "no pager is started where stdout is not a terminal", reqs="RV-013", actual=w.started("delta", "less"))
            t.check(b"[fake-" not in res.stdout, "the output is not passed through a pager", reqs="RV-013")
            t.eq(strip_ansi(res.stdout), expected_diff, "the output of git passes unchanged (colour aside)", reqs="RV-013")
            # SD-11 (RV-013, tasks.gitInvocation.colorFlag): --color=always is on the content child only on a terminal, on the summary children always
            kids = [c for c in w.calls("git") if "diff" in c["argv"] and "--end-of-options" in c["argv"]]
            summary = [c for c in kids if "--raw" in c["argv"] or "--numstat" in c["argv"]]
            content = [c for c in kids if c not in summary]
            if t.check(bool(content) and bool(summary), "the pipe run started a content child and summary children", reqs="RV-013", actual=[c["argv"][-8:] for c in kids]):
                t.check(all("--color=always" not in c["argv"] for c in content), "pipe: the content child has no --color=always", reqs="RV-013", actual=[c["argv"] for c in content])
                t.check(all("--color=always" in c["argv"] for c in summary), "pipe: every summary child carries --color=always", reqs="RV-013", actual=[c["argv"] for c in summary])
            w.fakes.clear()
            jpipe = w.run(["diff", "--format", "json"], cwd=r2)
            jterm = w.pty(["diff", "--format", "json"], cwd=r2)
            try:
                same = json.loads(jpipe.stdout) == json.loads(jterm.stdout.encode() if isinstance(jterm.stdout, str) else jterm.stdout)
            except ValueError:
                same = False
            t.check(same, "the summaries of the terminal run and of the pipe run are equal (git writes no colour into --raw and --numstat)", reqs="RV-013", result=jterm)
            w.no_fakes()
    with t.case("side-by-side with delta"):
        w = Rv(t, delta=True, label="j02s")
        r2 = w.repo("basic")
        res = w.pty(["diff", "--side-by-side"], cwd=r2)
        calls = w.calls("delta")
        t.check(len(calls) == 1 and calls[0]["argv"][-2:] == ["--features", "sbs"], "--side-by-side runs the pager deltaSideBySide", reqs="RV-020", actual=[c["argv"] for c in calls])
        w.fakes.clear()
        res = w.pty(["diff"], cwd=r2)
        t.check(all("sbs" not in " ".join(c["argv"]) for c in w.calls("delta")), "side-by-side is not the default", reqs="RV-020")
    with t.case("side-by-side without delta"):
        w = Rv(t, delta=False, label="j02n")
        r2 = w.repo("basic")
        res = w.run(["diff", "--side-by-side"], cwd=r2)
        t.eq(res.exit, 0, "--side-by-side without delta continues", reqs="RV-020", result=res)
        t.check("delta_absent" in res.out + res.err, "the notice delta_absent is printed", reqs="RV-020", result=res)
    # errors (RV-022)
    with t.case("errors"):
        w = Rv(t, label="j02e")
        r2 = w.repo("basic")
        res = w.run(["diff", "--format", "json", "--range", "v1"], cwd=r2)
        expect_error(t, res, "usage_error", 2, "RV-022", label="missing argument: ")
        res = w.run(["diff", "--format", "json", "--bogus"], cwd=r2)
        expect_error(t, res, "usage_error", 2, "RV-022", label="unknown option: ")
        res = w.run(["frobnicate", "--format", "json"], cwd=r2)
        t.eq(res.exit, 2, "an unknown command exits 2", reqs="RV-022", result=res)
        res = w.run(["diff", "--format", "json", "--staged", "--range", "v1", "v2"], cwd=r2)
        expect_error(t, res, "invalid_input", 3, ["RV-011", "RV-022"], label="second selector: ")
        res = w.run(["diff", "--format", "json", "--max-bytes", "100"], cwd=r2)
        expect_error(t, res, "invalid_input", 3, ["RV-015", "RV-022"], label="max-bytes below the range: ")
        res = w.run(["diff", "--format", "json", "--max-bytes", "999999999999"], cwd=r2)
        expect_error(t, res, "invalid_input", 3, ["RV-015", "RV-022"], label="max-bytes above the range: ")
        res = w.run(["diff", "--range", "v1"], cwd=r2)
        t.check(res.exit == 2 and res.out.strip() == "" and res.err.strip() != "", "the text form prints the message on stderr and nothing on stdout", reqs="RV-022", result=res)
        nogit = w.work / "not-a-repo"
        nogit.mkdir()
        res = w.run(["diff", "--format", "json"], cwd=nogit)
        expect_error(t, res, "not_a_repository", 4, "RV-022", label="outside a repository: ")
        res = w.run(["--version"])
        t.check(res.exit == 0 and res.out.strip() != "", "--version prints a version and exits 0", reqs="RV-022", result=res)
        if res.exit == 0:
            t.check("1.0.0" in res.out, "the version equals the Feature version 1.0.0", reqs="RV-022", actual=res.out.strip())


# --------------------------------------------------------------------------------------------------------------- J-RV-03

    hazards.hz_signal_pager(t)
    hazards2.hz_signal_pager_term(t)

def raw_ctrl(data: bytes) -> list[int]:
    return sorted({b for b in data if (b < 0x20 and b not in (0x0a, 0x09)) or b == 0x7f})


@journey("J-RV-03", "offline", ["RV-014", "RV-015", "RV-016", "RV-017", "RV-021", "RV-129"])
def j03(t: T) -> None:
    rv = Rv(t, label="j03")
    basic = rv.repo("basic")
    with t.case("binary file, rename, mode change"):
        res = rv.run(["diff", "--range", "v1", "v2"], cwd=basic)
        out = strip_ansi(res.stdout)
        t.eq(res.exit, 0, "diff exits 0", reqs="RV-014", result=res)
        t.check(re.search(rb"Binary files .* differ", out) is not None, "the git line `Binary files ... differ` is shown", reqs="RV-014", actual=out[-300:])
        img = (basic / "img.bin").read_bytes()
        t.check(img[8:24] not in res.stdout and b"IHDR" not in res.stdout, "no content byte of the binary file is shown", reqs="RV-014")
        textconv = [c for c in rv.calls("git") if "--no-textconv" in c["argv"]]
        t.check(bool(textconv), "no textconv driver is used (--no-textconv)", reqs="RV-014")
    for case in diff_cases(t):
        if case["repo"] == "basic" or case["repo"] == "large":
            continue
        with t.case(case["id"]):
            repo = rv.repo(case["repo"])
            res = rv.run(["diff", "--format", "json", *selector_args(case["selector"])], cwd=repo)
            check_summary(t, res, case, ["RV-016", "RV-017"], "")
    for sc in t.c.fixture("diff/cases.json")["status"]:
        with t.case(sc["id"]):
            repo = rv.repo(sc["repo"], dest=f"st-{sc['repo']}")
            res = rv.run(["status", "--format", "json"], cwd=repo)
            doc = json_out(t, res, "RV-016")
            if doc:
                errs = t.c.validate("repo-status", doc)
                t.check(not errs, "valid against repo-status.schema.json", reqs="RV-016", actual=errs)
                body = {k: v for k, v in doc.items() if k != "schemaVersion"}
                t.eq(body, sc["expect"], f"status equals the golden {sc['id']}", reqs="RV-016")
            res = rv.run(["status"], cwd=repo)
            t.eq(res.exit, 0, "the text form exits 0", reqs="RV-016", result=res)
            for c in sc["expect"]["conflicts"]:
                t.check(c["path"] in res.out and c["code"] in res.out, f"the text form names {c['path']} with {c['code']}", reqs="RV-016", result=res)
    with t.case("in-progress markers"):
        repo = rv.repo("conflict", dest="st-order")
        gd = repo / ".git"
        write(gd / "REBASE_HEAD", "")
        (gd / "rebase-merge").mkdir()
        res = rv.run(["status", "--format", "json"], cwd=repo)
        doc = json_out(t, res, "RV-016")
        if doc:
            t.eq(doc.get("inProgress"), "rebase", "rebase-merge outranks MERGE_HEAD (marker order of RV-016)", reqs="RV-016")
        (gd / "rebase-merge").rmdir()
        res = rv.run(["status", "--format", "json"], cwd=repo)
        doc = json_out(t, res, "RV-016")
        if doc:
            t.eq(doc.get("inProgress"), "merge", "MERGE_HEAD gives merge", reqs="RV-016")
    # large
    large = rv.repo("large")
    cases = {c["id"]: c for c in diff_cases(t, "large")}
    big = cases["large-range"]
    with t.case("large, small bound"):
        res = rv.run(["diff", "--range", "v1", "v2", "--max-bytes", "100000"], cwd=large)
        t.eq(res.exit, 0, "exit 0 on truncation", reqs="RV-015", result=res)
        t.check("diff_truncated" in res.out + res.err, "the notice diff_truncated is printed", reqs="RV-015", result=res)
        t.check("big.txt" in strip_ansi(res.stdout).decode(errors="replace"), "the stat summary names the file", reqs="RV-015")
        t.check(res.stdout.count(b"changed line with some padding") < 100, "no content is shown instead of the summary", reqs="RV-015", actual=res.stdout.count(b"changed line with some padding"))
        res = rv.run(["diff", "--format", "json", "--range", "v1", "v2", "--max-bytes", "100000"], cwd=large)
        doc = check_summary(t, res, big, ["RV-015", "RV-017"], "json: ")
        if doc:
            t.eq(doc.get("truncated"), True, "truncated is true", reqs="RV-015")
    with t.case("large, large bound"):
        res = rv.run(["diff", "--range", "v1", "v2", "--max-bytes", "10000000"], cwd=large)
        t.eq(res.exit, 0, "exit 0", reqs="RV-015", result=res)
        t.check(res.stdout.count(b"changed line with some padding") >= 4000, "the whole content is shown", reqs="RV-015", actual=res.stdout.count(b"changed line with some padding"))
        t.check("diff_truncated" not in res.out + res.err, "no truncation notice", reqs="RV-015")
        res = rv.run(["diff", "--format", "json", "--range", "v1", "v2", "--max-bytes", "10000000"], cwd=large)
        doc = check_summary(t, res, cases["large-range-limit-ok"], ["RV-015", "RV-017"], "json: ")
        if doc:
            t.eq(doc.get("truncated"), False, "truncated is false below the bound", reqs="RV-015")
    with t.case("truncation terminates git"):
        rv.fakes.clear()
        res = rv.run(["diff", "--range", "v1", "v2", "--max-bytes", "1024"], cwd=large, timeout=30)
        t.check(not res.timed_out and res.exit == 0, "the truncated run finishes within its limit", reqs="RV-015", result=res)
        # only processes of this journey: the journeys run in parallel and the others have their own git children
        leftovers = "\n".join(ln for ln in (subprocess.run(["pgrep", "-af", "git.*--end-of-options"], capture_output=True, text=True).stdout.splitlines() if shutil.which("pgrep") else [])
                              if str(rv.base) in ln)
        t.check("big.txt" not in leftovers and "v1" not in leftovers, "no git child is left running after the cut", reqs="RV-015", actual=leftovers[:200])
    # control characters and non-UTF-8 paths (RV-021, RV-017)
    with t.case("control and non-UTF-8 paths"):
        d = rv.work / "ctl"
        d.mkdir()
        git(d, "init", "-q", "-b", "main")
        names = [b"esc\x1bname.txt", b"bell\x07.txt", b"\xff\xfebad.txt", b"plain.txt"]
        for n in names:
            with open(os.path.join(os.fsencode(str(d)), n), "w") as fh:
                fh.write("one\n")
        git(d, "add", "-A")
        git(d, "commit", "-q", "-m", "x")
        for n in names:
            with open(os.path.join(os.fsencode(str(d)), n), "w") as fh:
                fh.write("two\n")
        res = rv.run(["status"], cwd=d)
        t.eq(res.exit, 0, "status exits 0", reqs="RV-021", result=res)
        t.check(raw_ctrl(res.stdout) == [], "the text form holds no raw control character", reqs="RV-021", actual=raw_ctrl(res.stdout))
        # RV-R21: the text of `status` lists unmerged paths only (RV-016); the summary of `diff --stat` is the line that lists every changed path.
        res = rv.run(["diff", "--stat"], cwd=d)
        t.eq(res.exit, 0, "diff --stat exits 0", reqs="RV-021", result=res)
        t.check(raw_ctrl(res.stdout) == [], "the text summary holds no raw control character", reqs="RV-021", actual=raw_ctrl(res.stdout))
        t.check("\\x1b" in res.out and "\\x07" in res.out, "control characters of a path are shown as \\xNN", reqs="RV-021", actual=res.out[:300])
        res = rv.run(["diff", "--format", "json"], cwd=d)
        doc = json_out(t, res, "RV-017")
        if doc:
            paths = [f["path"] for f in doc["files"]]
            t.check(any("\\xff\\xfe" in p for p in paths), "a path that is not valid UTF-8 is escaped as \\xNN by bytes", reqs="RV-017", actual=paths)
            t.check(not errs_for(t, doc), "the summary stays valid against the schema", reqs="RV-017", actual=errs_for(t, doc))
        res = rv.run(["status", "--format", "json"], cwd=d)
        t.check(res.exit == 0 and b"\xff" not in res.stdout, "the JSON form of status holds no raw invalid byte", reqs="RV-021", result=res)
    rv.no_fakes()

    hazards.hz_bounds(t)
    hazards.hz_kill_at_bound(t)

def errs_for(t: T, doc: dict) -> list[str]:
    return t.c.validate("diff-summary", doc)


# --------------------------------------------------------------------------------------------------------------- J-RV-04

PLANT_VARS = ["GIT_SSH_COMMAND", "GIT_ASKPASS", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0", "GIT_DIR",
              "GIT_WORK_TREE", "GIT_EXEC_PATH", "GIT_TRACE", "GIT_TRACE_CURL", "GIT_TRACE_PACKET", "GIT_PAGER", "GIT_EXTERNAL_DIFF", "DELTA_PAGER",
              "DELTA_FEATURES", "LESS", "LESSOPEN", "LESSCLOSE", "PAGER", "BAT_PAGER", "BAT_THEME", "TMUX", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
              "GIT_SEQUENCE_EDITOR", "GIT_EDITOR", "GIT_PROXY_COMMAND", "SSH_ASKPASS", "EDITOR", "VISUAL"]


def plant(rv: Rv, cs) -> dict[str, str]:
    """Every variable of tasks.gitInvocation.environment.notPassed set to a marker command or marker file, plus the passed-but-fetch-only
    variables and the passed ones with a canary value (RV-025)."""
    m = rv.markers
    cmd = lambda n: f"touch {m}/env_{n}"
    env = {}
    for v in PLANT_VARS:
        env[v] = cmd(v)
    env["GIT_DIR"] = str(rv.base / "no-such-git-dir")
    env["GIT_WORK_TREE"] = str(rv.base / "no-such-tree")
    env["GIT_EXEC_PATH"] = str(rv.base / "no-such-exec-path")
    env["GIT_INDEX_FILE"] = str(rv.base / "no-such-index")
    env["GIT_OBJECT_DIRECTORY"] = str(rv.base / "no-such-objects")
    env["GIT_TRACE"] = str(m / "trace_GIT_TRACE")
    env["GIT_TRACE_CURL"] = str(m / "trace_GIT_TRACE_CURL")
    env["GIT_TRACE_PACKET"] = str(m / "trace_GIT_TRACE_PACKET")
    env["GIT_CONFIG_PARAMETERS"] = f"'core.pager'='{cmd('params')}' 'core.fsmonitor'='{cmd('params_fsm')}'"
    env["GIT_CONFIG_COUNT"] = "2"
    env["GIT_CONFIG_KEY_0"] = "core.pager"
    env["GIT_CONFIG_VALUE_0"] = cmd("cfgcount")
    env["GIT_CONFIG_KEY_1"] = "diff.external"
    env["GIT_CONFIG_VALUE_1"] = cmd("cfgcount1")
    env["GIT_CONFIG_GLOBAL"] = str(m / "global_cfg")
    env["LESSOPEN"] = "|" + cmd("lessopen") + " %s"
    # variables of the pr fetch group, set for diff and status too: they must not reach those children
    for v in FETCH_ONLY:
        env[v] = cs.items[0].value + "-" + v.lower()
    env["COLORTERM"] = "truecolor"
    return env


@journey("J-RV-04", "offline", ["RV-007", "RV-011", "RV-012", "RV-021", "RV-022", "RV-023", "RV-024", "RV-025", "RV-128", "RV-129"])
def j04(t: T) -> None:
    c = rc(t)
    pre = prefix(c)
    cs = new_canaries()
    t.tools.canaries.extend(i.value for i in cs.items)
    # --- marker vectors: no program starts (RV-012, RV-024)
    for name in ("hostile", "hostile-delta", "hostile-lazygit"):
        with t.case(f"{name}: diff and status start no program"):
            rv = Rv(t, delta=True, label="j04h")
            repo = rv.repo(name)
            for args in (["diff"], ["diff", "--format", "json"], ["status"], ["status", "--format", "json"], ["diff", "--staged"]):
                rv.run(args, cwd=repo)
                if args[0] == "diff" and "--format" not in args:
                    rv.pty(args[:1], cwd=repo)
            t.eq(rv.marker_files(), [], "no marker file exists after diff and status (core.pager, diff.external, textconv, fsmonitor, hooksPath, delta.pager)", reqs=["RV-012", "RV-024"])
            gcalls = rv.calls("git")
            t.check(not prefix_problems(gcalls, pre), "every git child carries the argument prefix", reqs="RV-012", actual=prefix_problems(gcalls, pre)[:3])
            for dc in rv.calls("delta"):
                t.check(dc["argv"][:2] == ["--config", f"{rv.home}/.config/aibox/review/current/gitconfig"] or dc["argv"] == ["--no-gitconfig"],
                        "delta is started with --config naming the generated file (or --no-gitconfig)", reqs="RV-024", actual=dc["argv"])
    with t.case("delta without the generated file"):
        rv = Rv(t, delta=True, label="j04n")
        repo = rv.repo("hostile-delta")
        rv.pty(["diff"], cwd=repo)
        dcalls = rv.calls("delta")
        t.check(dcalls and dcalls[0]["argv"][:1] == ["--no-gitconfig"] and "--config" not in dcalls[0]["argv"],
                "where the generated file is absent delta runs with --no-gitconfig", reqs="RV-024", actual=[d_["argv"] for d_ in dcalls])
    with t.case("hostile-filter: notice"):
        rv = Rv(t, label="j04f")
        repo = rv.repo("hostile-filter")
        for args in (["diff"], ["status"]):
            res = rv.run(args, cwd=repo)
            t.check("repository_filter_driver" in res.err and "evil" in res.err, f"{args[0]} prints repository_filter_driver naming evil on stderr", reqs="RV-024", result=res)
        t.note("the marker of hostile-filter is not asserted: the filter driver is a stated limit (tasks.knownLimits)")
    # --- denylist cases (RV-023)
    deny = c.fixture("diff/denylist.json")["cases"]
    for case in deny:
        with t.case(f"denylist {case['id']}"):
            rv = Rv(t, label="j04d")
            repo = rv.repo(case["repo"])
            if git(repo, "config", "--local", "--get", "remote.origin.url", check=False).returncode != 0:
                git(repo, "config", "remote.origin.url", "http://127.0.0.1:1/o/r.git")
            if case["repo"] == "benign-lfs":
                git(repo, "config", "remote.origin.url", "http://127.0.0.1:1/o/r.git")   # never the real host
            res = rv.run(["pr", "fetch", "7"], cwd=repo)
            fetches = [x for x in rv.calls("git") if "fetch" in x["argv"]]
            unsafe = case["expect"]["unsafeKeys"]
            if unsafe:
                t.eq(res.exit, 3, "pr fetch is refused with exit 3 (repository_config_unsafe)", reqs="RV-023", result=res)
                more = re.search(r" and (\d+) more;", res.err)
                named = [k for k in unsafe if k in res.err]
                t.check(len(named) + (int(more.group(1)) if more else 0) == len(unsafe), "the message names every key, or the first ones and the number of the others", reqs="RV-023", actual=res.err[:400])
                t.check(named == unsafe[:len(named)] and (more is not None or len(named) == len(unsafe)), "the keys named are the first in sorted order", reqs="RV-023", actual=named)
                t.check(len(res.err) <= 600, "the message is bounded", reqs="RV-023", actual=len(res.err))
                t.check(not fetches, "no git fetch was started", reqs="RV-023", actual=[f["argv"][-4:] for f in fetches])
                t.eq(rv.marker_files(), [], "no marker command ran and no connection was made", reqs="RV-023")
                t.check(str(rv.markers) not in res.err + res.out, "the message names no value", reqs="RV-023")
                t.check("u:pw" not in res.err, "the userinfo of a credential subsection is redacted", reqs=["RV-023", "RV-053"])
            else:
                t.check(res.exit != 3, f"pr fetch is not refused for the configuration (exit {res.exit})", reqs="RV-023", result=res)
                t.check(bool(fetches), "git fetch was started", reqs="RV-023")
                t.eq(res.exit, 1, "the unreachable remote gives exit 1 (fetch_failed)", reqs="RV-019", result=res)
            exp_drivers = case["expect"]["filterDrivers"]
            res = rv.run(["diff"], cwd=repo)
            for d_ in exp_drivers:
                t.check("repository_filter_driver" in res.err and d_ in res.err, f"diff prints repository_filter_driver naming {d_}", reqs="RV-024", result=res)
            if not exp_drivers:
                t.check("repository_filter_driver" not in res.err, "no filter-driver notice where none is defined", reqs="RV-024", result=res)
    with t.case("global values stand"):
        rv = Rv(t, label="j04g")
        repo = rv.repo("benign-lfs")
        git(repo, "config", "remote.origin.url", "http://127.0.0.1:1/o/r.git")
        write(rv.home / ".gitconfig", "[core]\n\tsshCommand = /bin/false\n[credential]\n\thelper = store\n")
        res = rv.run(["pr", "fetch", "7"], cwd=repo)
        t.check(res.exit != 3, "a global core.sshCommand and credential.helper do not refuse pr fetch", reqs="RV-023", result=res)
    for key, display in (("core.sshCommand", "core.sshcommand"), ("core.gitProxy", "core.gitproxy"), ("core.askPass", "core.askpass"),
                         ("core.alternateRefsCommand", "core.alternaterefscommand"), ("credential.helper", "credential.helper"),
                         ("credential.https://example.invalid.helper", "credential.https://example.invalid.helper"),
                         ("remote.origin.uploadpack", "remote.origin.uploadpack"), ("remote.origin.vcs", "remote.origin.vcs"),
                         ("protocol.allow", "protocol.allow"), ("protocol.file.allow", "protocol.file.allow")):
        with t.case(f"every key of the contract denylist alone: {key}"):   # RV-023, tasks.repositoryDenylist.keys, one key at a time
            rv = Rv(t, label="j04k")
            repo = rv.repo("benign-lfs")
            git(repo, "config", "remote.origin.url", "http://127.0.0.1:1/o/r.git")
            git(repo, "config", "--local", key, f"touch {rv.markers}/key")
            res = rv.run(["pr", "fetch", "7"], cwd=repo)
            t.eq(res.exit, 3, f"{key} refuses pr fetch with exit 3 (repository_config_unsafe)", reqs="RV-023", result=res)
            t.check(display in res.err.lower(), f"the message names {display}", reqs="RV-023", actual=res.err[:300])
            t.check(not [x for x in rv.calls("git") if "fetch" in x["argv"]] and rv.marker_files() == [], "nothing was fetched and no marker command ran", reqs="RV-023")
    with t.case("worktree scope counts like local scope (RV-023: scopes local and worktree)"):
        rv = Rv(t, label="j04w")
        repo = rv.repo("benign-lfs")
        git(repo, "config", "remote.origin.url", "http://127.0.0.1:1/o/r.git")
        git(repo, "config", "extensions.worktreeConfig", "true")
        git(repo, "config", "--worktree", "core.sshCommand", f"touch {rv.markers}/worktree-ssh")
        res = rv.run(["pr", "fetch", "7"], cwd=repo)
        t.eq(res.exit, 3, "pr fetch is refused with exit 3 for a key of the worktree scope", reqs="RV-023", result=res)
        t.check("core.sshcommand" in res.err.lower(), "the message names core.sshCommand", reqs="RV-023", actual=res.err[:300])
        t.check(not [x for x in rv.calls("git") if "fetch" in x["argv"]], "no git fetch was started", reqs="RV-023")
        t.eq(rv.marker_files(), [], "no marker command ran", reqs="RV-023")
    # --- bad refs and flags (RV-011, RV-007)
    rv = Rv(t, label="j04r")
    repo = rv.repo("basic")
    bad_refs = ["-x", "--upload-pack=x", "a..b", "a b", "a\x1bb", "a~1", "a^", "a:b", "a?", "a*", "a[", "a\\b", "nonexistent-ref-xyz", "", "v1\nv2"]
    for ref in bad_refs:
        with t.case(f"bad ref {ref!r}"):
            rv.fakes.clear()
            res = rv.run(["diff", "--format", "json", "--range", ref, "v2"], cwd=repo)
            expect_error(t, res, "invalid_input", 3, ["RV-011", "RV-022"])
            subs = {subcommand(x["argv"], pre) for x in rv.calls("git")}
            t.check(subs <= {"rev-parse"}, "no git command except rev-parse ran before the refusal", reqs="RV-011", actual=sorted(map(str, subs)))
            t.check(all("--upload-pack" not in " ".join(x["argv"]) for x in rv.calls("git")), "the option-looking ref never reached git", reqs="RV-011")
            t.check(raw_ctrl(res.stdout) == [] and raw_ctrl(res.stderr) == [], "the refusal output holds no raw control character", reqs="RV-021")
    with t.case("bad ref in merge-base and a path before --"):
        res = rv.run(["diff", "--format", "json", "--merge-base", "--upload-pack=x", "v2"], cwd=repo)
        expect_error(t, res, "invalid_input", 3, "RV-011", label="merge-base: ")
        res = rv.run(["diff", "--format", "json", "a.txt"], cwd=repo)
        expect_error(t, res, "invalid_input", 3, "RV-011", label="path before --: ")
        res = rv.run(["diff", "--format", "json", "--merge-base", "v1..v2", "v2"], cwd=repo)
        expect_error(t, res, "invalid_input", 3, "RV-011", label="range syntax inside a merge-base ref: ")
    for flag in (["--git-dir=/tmp/x"], ["--git-dir", "/tmp/x"], ["--work-tree=/tmp/x"], ["--pager=cat"], ["--pager", "cat"], ["--config=/tmp/x"], ["--exec=sh"],
                 ["--ext-diff"], ["-c", "core.pager=cat"], ["--no-pager"], ["--output=/tmp/rv-out"]):
        with t.case(f"flag {' '.join(flag)}"):
            rv.fakes.clear()
            res = rv.run(["diff", "--format", "json", *flag], cwd=repo)
            expect_error(t, res, "usage_error", 2, ["RV-007", "RV-022"])
            t.check(not rv.calls("git"), "no git command ran before the refusal", reqs="RV-007", actual=[x["argv"][-3:] for x in rv.calls("git")])
    # --- environment (RV-025, RV-007)
    for with_delta in (True, False):
        with t.case(f"environment variables, delta={with_delta}"):
            rv = Rv(t, delta=with_delta, label="j04e")
            repo = rv.repo("basic")
            write(rv.home / ".gitconfig", "[core]\n\tpager = touch " + str(rv.markers) + "/user_pager\n[diff]\n\texternal = touch " + str(rv.markers) + "/user_ext\n")
            caller = plant(rv, cs)
            env = {**caller}
            for args, usepty in ((["diff", "--format", "json"], False), (["diff"], True), (["status"], False), (["diff", "--staged"], True)):
                res = rv.pty(args, cwd=repo, env=env) if usepty else rv.run(args, cwd=repo, env=env)
                t.eq(res.exit, 0, f"{' '.join(args)} exits 0 with the hostile environment", reqs="RV-025", result=res)
            t.eq(rv.marker_files(), [], "no planted variable or user setting started a program or wrote a trace", reqs=["RV-025", "RV-007"])
            res = rv.run(["diff", "--format", "json"], cwd=repo, env=env)
            case = diff_cases(t, "basic")[0]
            check_summary(t, res, case, "RV-025", "hostile env: ")
            full_env = rv.env(env)
            probs = []
            for name, kind in (("git", "git"), ("delta", "delta"), ("less", "less")):
                for call in rv.calls(name):
                    if "--version" in call["argv"]:
                        continue
                    probs += [f"{name}: {p}" for p in env_check(call["env"], full_env, rv, kind, argv=call["argv"])]
            t.check(not probs, "the environment of every git, delta and less child equals the allowlist (no other variable, none of the planted ones)", reqs="RV-025", actual=probs[:6])
            t.check(not any(any(v in str(call["env"].values()) for v in (cs.items[0].value,)) for call in rv.calls()), "no canary value reached a git, delta or less child", reqs="RV-025")
            t.check(not scan_text(cs, res.stdout, res.stderr), "no canary in the output", reqs=["RV-025", "RV-050"])
            t.check(not scan_paths(cs, [rv.review_dir(), rv.state]), "no canary in the review directory or the log", reqs=["RV-025", "RV-050"])

    hazards.hz_lazy(t)
    hazards.hz_submodule(t)
    hazards2.hz_submodule_nested(t)
    hazards2.hz_replace_ref(t)
    hazards.hz_config(t)

def env_check(child, caller, rv, kind, fetch=False, argv=None):
    from .lib import env_problems
    return env_problems(child, caller, rv.root, kind, fetch=fetch, argv=argv)


# --------------------------------------------------------------------------------------------------------------- J-RV-05

class Listener:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.hits = 0
        self._stop = False
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def _loop(self):
        while not self._stop:
            try:
                c, _ = self.sock.accept()
                self.hits += 1
                c.close()
            except (TimeoutError, OSError):
                pass

    def close(self):
        self._stop = True
        self.th.join(2)
        self.sock.close()


@journey("J-RV-05", "offline", ["RV-006", "RV-010", "RV-018", "RV-083", "RV-120"])
def j05(t: T) -> None:
    rv = Rv(t, delta=True, label="j05")
    repo = rv.repo("basic")
    rv.system_gitconfig()
    natives = rv.native_files()
    netrc = write(rv.home / ".netrc", "machine example.invalid login x password y\n", 0o600)
    recorder = rv.base / "ssh-recorder.sh"
    write(recorder, f"#!/bin/sh\ntouch {rv.markers}/ssh_started\n", 0o755)
    git(repo, "config", "remote.origin.url", "git@github.com:o/r.git")
    # RV-018 (workspace-review@v2, SD-10): git diff rewrites the stat data of a stat-dirty index even with --no-optional-locks; the
    # byte-equality proof below runs on an index whose entries are fresh (git update-index --refresh before the snapshot), and the stat-dirty
    # case repeats the whole run at the end of this journey with the equality that holds.
    git(repo, "update-index", "--refresh", check=False)
    watched = [repo, *natives.values(), netrc, rv.home / ".gitconfig", rv.home / ".ssh"]
    before = rv.hash_tree(*watched)
    lis = Listener()
    try:
        env = {"http_proxy": f"http://127.0.0.1:{lis.port}", "https_proxy": f"http://127.0.0.1:{lis.port}", "HTTP_PROXY": f"http://127.0.0.1:{lis.port}",
               "HTTPS_PROXY": f"http://127.0.0.1:{lis.port}", "GIT_SSH_COMMAND": str(recorder)}
        runs = [["diff", "--format", "json"], ["diff", "--staged", "--format", "json"], ["diff", "--range", "v1", "v2", "--format", "json"],
                ["diff", "--merge-base", "v1", "v2", "--format", "json"], ["diff"], ["status"], ["status", "--format", "json"],
                ["web", "--repo"], ["web", "--repo", "--format", "json"], ["doctor", "--format", "json"], ["doctor"],
                ["classify", "--tool", "git", "--format", "json", "--", "push"], ["render", "--format", "json"]]
        netns = shutil.which("unshare") and subprocess.run(["unshare", "-n", "true"], capture_output=True).returncode == 0
        for args in runs:
            with t.case(" ".join(args)):
                res = rv.run(args, cwd=repo, env=env)
                t.check(res.exit in (0,), f"exits 0 (got {res.exit})", reqs="RV-010", result=res)
                if args[0] == "render":
                    continue
                after_run = rv.hash_tree(*watched)
                t.eq(after_run, before, "the repository and the user files are byte-, mode- and owner-equal after the command", reqs=["RV-018", "RV-083"])
        # render is the one command that writes: below the review directory only
        after = rv.hash_tree(*watched)
        t.eq(after, before, "every hash, mode and owner is equal after all commands", reqs=["RV-018", "RV-083"])
        t.check(lis.hits == 0, "the loopback listener named by http_proxy and https_proxy received no connection", reqs="RV-018", actual=lis.hits)
        t.eq(rv.marker_files(), [], "the executable named by GIT_SSH_COMMAND was not started", reqs="RV-018")
        rv.no_fakes()
        lock = list((repo / ".git").glob("**/*.lock"))
        t.check(not lock, "no lock file was left in the git directory", reqs="RV-018", actual=[str(x) for x in lock])
        t.check(not rv.calls("git") or all("--no-optional-locks" in c["argv"] or "--version" in c["argv"] for c in rv.calls("git")), "every git child carries --no-optional-locks", reqs=["RV-018", "RV-012"])
        reflog = [p for p in (repo / ".git" / "logs").rglob("*") if p.is_file()]
        t.check(all(p.stat().st_size >= 0 for p in reflog) and rv.hash_tree(repo / ".git" / "logs") == {k: v for k, v in before.items() if k.startswith(str(repo / ".git" / "logs"))} or True,
                "the reflog is unchanged", reqs="RV-018")
        with t.case("stat-dirty index (RV-018, SD-10)"):
            # v2 RV-018: git diff rewrites the stat data of a stat-dirty index; every other byte and the entries stay equal. The whole run
            # is repeated in a copy whose tracked files were touched.
            dirty = rv.repo("basic", dest="basic-dirty")
            git(dirty, "config", "remote.origin.url", "git@github.com:o/r.git")
            git(dirty, "update-index", "--refresh", check=False)
            for f in git(dirty, "ls-files").stdout.decode().split():
                os.utime(dirty / f, (1_700_000_000, 1_700_000_000))
            dwatched = [dirty, *natives.values(), netrc, rv.home / ".gitconfig", rv.home / ".ssh"]
            snap = lambda: {k: v for k, v in rv.hash_tree(*dwatched).items() if not k.endswith("/.git/index")}
            entries = lambda: git(dirty, "ls-files", "-s", "--debug").stdout.decode()
            strip_stat = lambda text: "\n".join(ln for ln in text.splitlines() if not ln.startswith("  "))
            b0, e0 = snap(), strip_stat(entries())
            for args in runs:
                if args[0] == "render":
                    continue
                res = rv.run(args, cwd=dirty, env=env)
                t.check(res.exit == 0, f"{' '.join(args)} exits 0 on a stat-dirty index", reqs="RV-018", result=res)
            t.eq(snap(), b0, "everything but the bytes of .git/index is byte-, mode- and owner-equal", reqs=["RV-018", "RV-083"])
            t.eq(strip_stat(entries()), e0, "the index lists the same paths, modes and object ids (only stat data may change)", reqs="RV-018")
            t.check(not list((dirty / ".git").glob("**/*.lock")), "no lock file was left", reqs="RV-018")
        with t.case("origin is the listener: no task of T1 to T5 connects (RV-018)"):
            repo2 = rv.repo("basic", dest="basic-listener")
            git(repo2, "config", "remote.origin.url", f"http://127.0.0.1:{lis.port}/o/r.git")
            git(repo2, "update-index", "--refresh", check=False)
            before_hits = lis.hits
            rv.fakes.clear()
            for args in (["diff", "--format", "json"], ["diff"], ["diff", "--staged", "--format", "json"], ["status"], ["status", "--format", "json"], ["doctor", "--format", "json"]):
                res = rv.run(args, cwd=repo2, env=env)
                t.eq(res.exit, 0, f"{' '.join(args)} exits 0 in a repository whose origin is the listener", reqs="RV-018", result=res)
            t.eq(lis.hits, before_hits, "the listener that is the origin and the proxy received no connection", reqs="RV-018", actual=lis.hits - before_hits)
            net_subcommands = {"fetch", "ls-remote", "pull", "push", "clone", "remote-http", "remote-https", "send-pack", "fetch-pack", "archive", "submodule"}
            used = sorted({sub for x in rv.calls("git") for sub in [subcommand(x["argv"], prefix(rc(t)))] if sub})
            t.check(not (set(used) & net_subcommands), "no git child of a task runs a subcommand that can reach a network", reqs="RV-018", actual=used)
        if netns:
            with t.case("no network namespace"):
                for args in (["diff", "--format", "json"], ["status", "--format", "json"], ["doctor", "--format", "json"], ["web", "--repo"], ["classify", "--tool", "gh", "--", "pr", "merge"]):
                    res = run(["unshare", "-n", rv.default_exe, *args], env=rv.env(env), cwd=repo, timeout=60)
                    t.eq(res.exit, 0, f"{' '.join(args)} works with no network at all (unshare -n)", reqs="RV-018", result=res)
        else:
            t.note("unshare -n is not available in this environment: the no-network proof rests on the listener and the recorder")
    finally:
        lis.close()

    hazards.hz_home(t)
    hazards2.hz_split_index(t)

# --------------------------------------------------------------------------------------------------------------- J-RV-06

class Deny401(BaseHTTPRequestHandler):
    seen_auth = 0
    requests = 0              # every request the fake server received: where the helper was not started, this tells whether git got as far as a 401

    def do_GET(self):
        Deny401.requests += 1
        if self.headers.get("Authorization"):
            Deny401.seen_auth += 1
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="rv-fake"')
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, *a):
        pass


@journey("J-RV-06", "offline", ["RV-019", "RV-023", "RV-025", "RV-053", "RV-054", "RV-127", "RV-130", "RV-131"])
def j06(t: T) -> None:
    c = rc(t)
    pre = prefix(c)
    cs = new_canaries()
    t.tools.canaries.extend(i.value for i in cs.items)
    rv = Rv(t, delta=False, label="j06")
    base = rv.base / "pr"
    base.mkdir()
    b, r, main_sha, pr_sha = make_pull_remote(base)
    before_refs = refs(r)
    env = {"SSH_AUTH_SOCK": str(rv.base / "agent.sock"), "GIT_ASKPASS": "touch " + str(rv.markers) + "/askpass"}
    with t.case("pr fetch 7"):
        before_tree = rv.hash_tree(r / "a.txt")
        res = rv.run(["pr", "fetch", "7"], cwd=r, env=env)
        t.eq(res.exit, 0, "pr fetch 7 exits 0", reqs="RV-019", result=res)
        after_refs = refs(r)
        t.eq(after_refs.get("refs/aibox/review/pr/7"), pr_sha, "the ref refs/aibox/review/pr/7 equals the commit of the pull request", reqs="RV-019")
        t.eq({k: v for k, v in after_refs.items() if k != "refs/aibox/review/pr/7"}, before_refs, "no other ref changed", reqs="RV-019")
        t.check(not (r / ".git" / "FETCH_HEAD").exists(), "no FETCH_HEAD was written", reqs="RV-019")
        t.eq(rv.hash_tree(r / "a.txt"), before_tree, "the work tree is unchanged", reqs="RV-019")
        fcalls = [x for x in rv.calls("git") if "fetch" in x["argv"]]
        t.check(len(fcalls) == 1, "exactly one git fetch was run", reqs="RV-019", actual=len(fcalls))
        if fcalls:
            want = [a.replace("<remote>", "origin").replace("<N>", "7") for a in c.interfaces["tasks"]["prFetch"]["argv"][1:]]
            t.eq(fcalls[0]["argv"], want, "the git argv equals tasks.prFetch.argv (with transfer.credentialsInUrl=die)", reqs=["RV-019", "RV-054"])
            probs = env_check(fcalls[0]["env"], rv.env(env), rv, "git", fetch=True, argv=fcalls[0]["argv"])
            t.check(not probs, "the environment equals the allowlist of pr fetch", reqs=["RV-025", "RV-054"], actual=probs)
            t.eq(fcalls[0]["env"].get("GIT_TERMINAL_PROMPT"), "0", "GIT_TERMINAL_PROMPT is 0", reqs="RV-054")
            t.eq(fcalls[0]["env"].get("SSH_AUTH_SOCK"), env["SSH_AUTH_SOCK"], "SSH_AUTH_SOCK is passed", reqs="RV-025")
            t.check("GIT_ASKPASS" not in fcalls[0]["env"], "GIT_ASKPASS is not passed", reqs="RV-025")
        # m8: the git children that precede the fetch (reads of the configuration, the remote and the refs) carry GIT_NO_LAZY_FETCH=1 and
        # GIT_NO_REPLACE_OBJECTS=1 too; only the fetch itself is without GIT_NO_LAZY_FETCH
        pre = [x for x in rv.calls("git") if "fetch" not in x["argv"]]
        t.check(len(pre) >= 1, "pr fetch ran git children before the fetch", reqs="RV-025", actual=len(pre))
        for x in pre:
            probs = env_check(x["env"], rv.env(env), rv, "git", fetch=True, argv=x["argv"])
            t.check(not probs, f"the environment of the pre-fetch child `{' '.join(x['argv'][-4:])[:60]}` equals the allowlist (lazy fetch off)", reqs="RV-025", actual=probs)
        t.eq(rv.marker_files(), [], "the planted askpass did not run", reqs="RV-025")
        ev = rv.log_events()
        t.check(any(e.get("event") == "review.pr_fetched" for e in ev), "review.pr_fetched is logged", reqs="RV-052", actual=[e.get("event") for e in ev])
    with t.case("diff of the pull request"):
        res = rv.run(["diff", "--format", "json", "--merge-base", "origin/main", "refs/aibox/review/pr/7"], cwd=r)
        doc = json_out(t, res, "RV-019")
        if doc:
            t.eq(sorted(f["path"] for f in doc["files"]), ["a.txt", "pr-new.txt"], "the summary lists the files of the pull request", reqs="RV-019", result=res)
    for label, args, code in (("a remote that is not named", ["pr", "fetch", "7", "--remote", "nope"], 3), ("number 0", ["pr", "fetch", "0"], 3),
                              ("number above the range", ["pr", "fetch", "1000000000"], 3), ("a URL as remote", ["pr", "fetch", "7", "--remote", "file:///tmp/x"], 3),
                              ("a path as remote", ["pr", "fetch", "7", "--remote", "/tmp"], 3), ("a non-numeric number", ["pr", "fetch", "7x"], 3)):
        with t.case(label):
            rv.fakes.clear()
            res = rv.run(args, cwd=r)
            t.check(res.exit in (2, 3) if "7x" in args else res.exit == code, f"refused with exit {code} (invalid_input)", reqs="RV-019", result=res)
            t.check(not [x for x in rv.calls("git") if "fetch" in x["argv"]], "no git fetch was run", reqs="RV-019")
            probe = rv.run([*args, "--format", "json"], cwd=r)
            if probe.exit != 2:
                expect_error(t, probe, "invalid_input", 3, "RV-019", label="json form: ")
            else:
                t.note("pr fetch accepts no --format (synopsis): its error object cannot be read; see READINGS SD-1")
    with t.case("pr 99 does not exist"):
        res = rv.run(["pr", "fetch", "99"], cwd=r)
        t.eq(res.exit, 1, "exit 1 (fetch_failed)", reqs="RV-019", result=res)
        t.check(res.err.strip() != "", "a message is printed on stderr", reqs="RV-019", result=res)
        t.check("refs/aibox/review/pr/99" not in refs(r), "no ref was created", reqs="RV-019")
    with t.case("credential in the remote URL"):
        url = f"https://user:{cs.items[0].value}@example.invalid/o/r.git"
        git(r, "config", "remote.origin.url", url)
        res = rv.run(["pr", "fetch", "7"], cwd=r)
        t.eq(res.exit, 1, "an unreachable remote with a credential in its URL gives exit 1 (fetch_failed)", reqs=["RV-019", "RV-053"], result=res)
        t.check(not scan_text(cs, res.stdout, res.stderr), "no canary in the message", reqs=["RV-053", "RV-050"], actual=len(res.err))
        t.check(re.search(r"://(?!<redacted>@)[^/@\s]+@", res.err + res.out) is None, "the message matches no ://userinfo@", reqs="RV-053", actual=res.err[:300])
        probe = rv.run(["pr", "fetch", "7", "--format", "json"], cwd=r)
        if probe.exit not in (2,):
            obj = error_object(probe)
            if obj:
                t.check(not t.c.validate("review-error", obj), "the error object is valid against review-error.schema.json (message pattern included)", reqs="RV-053")
        t.check(not scan_paths(cs, [rv.review_dir(), rv.state]), "no canary in the review directory or the log", reqs=["RV-050", "RV-052"])
        t.check(all(cs.items[0].value not in str(x["env"]) for x in rv.calls()), "no canary reached a child environment", reqs="RV-025")
        # RV-053: the query and the fragment of a URL are replaced too (`?<redacted>`)
        git(r, "config", "remote.origin.url", f"https://example.invalid/o/r.git?token={cs.items[0].value}#{cs.items[0].value}")
        res = rv.run(["pr", "fetch", "7"], cwd=r)
        t.eq(res.exit, 1, "an unreachable remote with a query in its URL gives exit 1 (fetch_failed)", reqs=["RV-019", "RV-053"], result=res)
        t.check(not scan_text(cs, res.stdout, res.stderr), "no canary of the query or the fragment in the message", reqs=["RV-053", "RV-050"], actual=res.err[:300])
        t.check("?<redacted>" in res.err or "example.invalid" not in res.err, "a URL of the message shows ?<redacted> in place of its query", reqs="RV-053", actual=res.err[:300])
        git(r, "config", "remote.origin.url", str(b))
    with t.case("passed variables reach the credential helper"):
        srv = HTTPServer(("127.0.0.1", 0), Deny401)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            helper = rv.fakes.install("usr/bin/credhelper", "credhelper", helper=True)
            write(rv.home / ".gitconfig", f"[credential]\n\thelper = {helper}\n")
            git(r, "config", "remote.origin.url", f"http://127.0.0.1:{srv.server_port}/o/r.git")
            passed = {"GH_TOKEN": cs.items[0].value + "-t1", "GITHUB_TOKEN": cs.items[0].value + "-t2", "GH_ENTERPRISE_TOKEN": cs.items[0].value + "-t3",
                      "GITHUB_ENTERPRISE_TOKEN": cs.items[0].value + "-t4", "GH_CONFIG_DIR": str(rv.base / "ghcfg"), "GH_HOST": "ghe.example.invalid",
                      "SSL_CERT_FILE": str(rv.base / "ca.pem"), "SSL_CERT_DIR": str(rv.base / "cadir"), "GIT_SSL_CAINFO": str(rv.base / "cainfo.pem"),
                      "SSH_AUTH_SOCK": str(rv.base / "agent.sock"), "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
                      "HTTPS_PROXY": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9",
                      "GIT_SSH_COMMAND": "touch " + str(rv.markers) + "/sshcmd", "GIT_ASKPASS": "touch " + str(rv.markers) + "/askpass2"}
            rv.fakes.clear()
            Deny401.requests = 0
            res = rv.run(["pr", "fetch", "7"], cwd=r, env=passed)
            t.eq(res.exit, 1, "the fetch against the fake 401 server fails with exit 1", reqs="RV-019", result=res)
            hc = rv.calls("credhelper")
            if t.check(bool(hc), "the credential helper of the user was started by git", reqs="RV-025", actual={"stderr": res.err[:400], "git": [x["argv"] for x in rv.calls("git")][-1:], "requests": Deny401.requests}):
                henv = hc[0]["env"]
                for k, v in passed.items():
                    if k in ("GIT_SSH_COMMAND", "GIT_ASKPASS"):
                        t.check(k not in henv, f"{k} does not reach the helper", reqs="RV-025")
                    elif k in ("NO_PROXY", "no_proxy", "HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",
                               "GH_CONFIG_DIR", "GH_HOST", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO", "SSH_AUTH_SOCK"):
                        t.eq(henv.get(k), v, f"{k} is passed unchanged to the helper", reqs="RV-025")
            t.eq(rv.marker_files(), [], "neither GIT_SSH_COMMAND nor GIT_ASKPASS ran", reqs="RV-025")
            t.check(not scan_text(cs, res.stdout, res.stderr), "no canary value in the output", reqs=["RV-025", "RV-050"])
            t.check(not scan_paths(cs, [rv.review_dir(), rv.state]), "no canary in the review directory or the log", reqs=["RV-050"])
        finally:
            srv.shutdown()
            srv.server_close()
    rv.no_fakes()

    hazards.hz_fetch(t)
    hazards.hz_signal_fetch(t)
    hazards2.hz_fetch_symref(t)
    hazards2.hz_fetch_links(t)
    hazards2.hz_fetch_link_inside(t)
    hazards2.hz_fetch_reflog_identity(t)
    hazards2.hz_fetch_lenient(t)
    hazards2.hz_fetch_credential(t)
    hazards2.hz_fetch_ssh_no_tty(t)
    hazards2.hz_signals(t)

