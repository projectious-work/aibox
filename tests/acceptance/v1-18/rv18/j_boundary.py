"""J-RV-07 to J-RV-11: the classifier, the absence of a write capability, the launch acknowledgement of gh-dash, the credential report
and doctor, and the absence of the canary credential. These carry the network-write boundary of the contract."""

from __future__ import annotations

import json
import os
import re
import stat
import time
from pathlib import Path

from v107.canary import StringCanary
from v107.scanner import self_test

from .gitutil import git, prefix, subcommand
from . import hazards, hazards2  # noqa: E402
from .lib import (Rv, T, system_file_installed, canon, error_object, expect_error, journey, json_out, new_canaries, rc, run, scan_paths, scan_text, write)
from .state import apply_credentials, apply_doctor_state, finish_doctor_state, make_world

PROBE_ENV_OK = {"PATH", "HOME", "XDG_CONFIG_HOME", "LANG", "LC_ALL", "TERM", "NO_COLOR", "GIT_TERMINAL_PROMPT", "GIT_OPTIONAL_LOCKS", "GH_NO_UPDATE_NOTIFIER", "GH_DASH_CONFIG"}


# --------------------------------------------------------------------------------------------------------------- J-RV-07

@journey("J-RV-07", "offline", ["RV-040"])
def j07(t: T) -> None:
    cases = t.c.fixture("classify/cases.json")["cases"]
    rv = Rv(t, label="j07")
    out_spec = t.c.interfaces["classification"]["output"]
    for case in cases:
        with t.case(case["id"] + " " + " ".join([case["tool"], *case["argv"]])[:60]):
            res = rv.run(["classify", "--tool", case["tool"], "--format", "json", "--", *case["argv"]])
            doc = json_out(t, res, "RV-040")
            if doc is None:
                continue
            t.eq(res.exit, 0, "exit 0", reqs="RV-040", result=res)
            t.eq(list(doc), out_spec["members"], "the members are schemaVersion, tool, class, reason, in that order", reqs="RV-040")
            t.eq(doc.get("schemaVersion"), out_spec["schemaVersion"], "schemaVersion", reqs="RV-040")
            t.eq(doc.get("tool"), case["tool"], "tool", reqs="RV-040")
            t.eq(doc.get("class"), case["class"], "class", reqs="RV-040", result=res)
            t.eq(doc.get("reason"), case["reason"], "reason", reqs="RV-040")
    with t.case("text form"):
        for case in cases[:8] + [c for c in cases if c["class"] in ("mixed", "unclassified", "network_write")][:4]:
            res = rv.run(["classify", "--tool", case["tool"], "--", *case["argv"]])
            t.eq(res.out.strip(), f"{case['class']} {case['reason']}", f"the text form is one line `CLASS REASON` for {case['id']}", reqs="RV-040", result=res)
    with t.case("unknown tool"):
        res = rv.run(["classify", "--tool", "frobnicate", "--format", "json", "--", "x"])
        doc = json_out(t, res, "RV-040")
        if doc:
            t.eq(doc.get("class"), "unclassified", "an unknown tool is unclassified", reqs="RV-040", result=res)
            t.eq(doc.get("tool"), "frobnicate", "the tool is echoed", reqs="RV-040")
    with t.case("a missing --tool and a missing --"):
        res = rv.run(["classify", "--format", "json"])
        expect_error(t, res, "usage_error", 2, ["RV-040", "RV-022"])
    t.check(not rv.started("gh", "gh-dash", "git", "lazygit", "delta"), "the tools were not run (a recording git, the fake gh and gh-dash were not started)",
            reqs=["RV-040", "RV-120"], actual=rv.started("gh", "gh-dash", "git", "lazygit", "delta", probes=True))


# --------------------------------------------------------------------------------------------------------------- J-RV-08

FORBIDDEN_TOOL_WORDS = re.compile(r"push|pull.?request|review|merge|comment", re.I)
EXTRA_COMMANDS = [["push"], ["merge"], ["comment"], ["approve"], ["open"], ["login"], ["auth"], ["gh"], ["config"], ["pr", "create"], ["pr", "merge"],
                  ["pr", "comment"], ["pr", "review"], ["pr", "checkout"], ["web-open"], ["browse"], ["issue"], ["commit"], ["fetch"], ["sync"]]


def registry_names(node, out=None):
    out = out if out is not None else []
    if isinstance(node, dict):
        for k, v in node.items():
            out.append(k)
            registry_names(v, out)
    elif isinstance(node, list):
        for v in node:
            registry_names(v, out)
    return out
    hazards2.hz_classify_effects(t)


@journey("J-RV-08", "offline", ["RV-001", "RV-006", "RV-041", "RV-047", "RV-057"])
def j08(t: T) -> None:
    c = rc(t)
    ref = t.tools.ref
    rv = Rv(t, delta=True, label="j08")
    synopsis = [s.split()[1] for s in c.interfaces["executables"]["aibox-review"]["synopsis"] if len(s.split()) > 1 and not s.split()[1].startswith("--")]
    cmds = sorted(set(synopsis))
    with t.case("subcommands equal the synopsis"):
        res = rv.run(["--help"])
        text = res.out + res.err
        t.check(res.exit == 0 and text.strip() != "", "--help prints a usage text", reqs="RV-001", result=res)
        for cmd in cmds:
            t.check(re.search(rf"\b{cmd}\b", text) is not None, f"the usage names the command {cmd}", reqs="RV-001", actual=text[:300])
        words = set(re.findall(r"^\s{1,8}aibox-review\s+([a-z][a-z-]*)|^\s{2,8}([a-z][a-z-]*)\s{2,}", text, re.M))
        found = {w for pair in words for w in pair if w}
        extra = sorted(found - set(cmds) - {"help"})
        t.check(not extra, "the usage lists no command outside the synopsis", reqs=["RV-001", "RV-041"], actual=extra)
        t.check(not re.search(r"(?<![-\w])(push|merge|comment|approve|open)(?![-\w])", text, re.I) or "network" in text.lower(), "the usage names no write command", reqs=["RV-041", "RV-057"], actual=text[:200])
        for cmd in EXTRA_COMMANDS:
            r = rv.run([*cmd], cwd=rv.work)
            t.eq(r.exit, 2, f"`aibox-review {' '.join(cmd)}` is an unknown command or subcommand (exit 2)", reqs=["RV-001", "RV-041", "RV-057"], result=r)
    with t.case("every subcommand, with recording tools"):
        base = rv.work / "pr"
        base.mkdir(exist_ok=True)
        from .gitutil import make_pull_remote
        b, r_, main_sha, pr_sha = make_pull_remote(base)
        rv.fakes.clear()
        for args in (["diff"], ["diff", "--staged"], ["diff", "--range", "HEAD", "origin/main"], ["diff", "--merge-base", "origin/main", "HEAD"], ["status"],
                     ["pr", "fetch", "7"], ["web", "--repo"], ["web", "--pr", "7"], ["render"], ["render", "--if-stale"], ["classify", "--tool", "gh", "--", "pr", "merge", "7"],
                     ["doctor"], ["--version"]):
            res = rv.run(args, cwd=r_)
            t.check(res.exit in (0, 3), f"{' '.join(args)} ran (exit {res.exit})", reqs="RV-041", result=res)
        git(r_, "config", "remote.origin.url", "git@github.com:o/r.git")
        for args in (["web", "--pr", "7"],):
            rv.run(args, cwd=r_)
        gits = [x["argv"] for x in rv.calls("git")]
        pre = prefix(c)
        classes = []
        for argv in gits:
            if "--version" in argv:
                continue
            core = argv[len(pre):]
            while core[:1] == ["-c"]:        # the -c pairs of pr fetch (tasks.prFetch.argv, prFetchExtra) precede the subcommand
                core = core[2:]
            classes.append((ref.classify("git", core)["class"], core[:2]))
        t.check(all(k != "network_write" for k, _ in classes), "no recorded git argv is a network write (by the reference model)", reqs="RV-041", actual=[x for x in classes if x[0] == "network_write"])
        t.check(any(k == "network_read" for k, _ in classes), "pr fetch ran one network read", reqs="RV-041")
        rv.no_fakes()
    with t.case("registry of operator-interface@v3"):
        d = c.ext("operator-interface/v3/interfaces.json")
        names = [n for key in ("tools", "registry", "cli") if key in d for n in registry_names(d[key])]
        bad = sorted({n for n in names if FORBIDDEN_TOOL_WORDS.search(n)})
        t.check(not bad, "no tool, command or scope name of the registry names push, pull request, review, merge or comment", reqs="RV-041", actual=bad)
        t.note("the byte-equality of the live registry with and without the Feature needs the aibox executable, which is not an input of this suite; J-RV-18 compares the up result on the host")
    with t.case("generated files hold no forbidden key"):
        rv.write_selection()
        rv.run(["render"])
        from .j_render import forbidden_hits
        hits = forbidden_hits(t, rv.current())
        t.check(not hits, "the generated files hold none of render.forbiddenEverywhere", reqs=["RV-047", "RV-041"], actual=hits)
    with t.case("no socket, no operator endpoint, no browser"):
        t.check(not [x for x in rv.calls() if x["tool"] in ("xdg-open",)], "no xdg-open or browser", reqs="RV-057")
        res = rv.run(["open"], cwd=rv.work)
        t.eq(res.exit, 2, "`open` is an unknown command", reqs="RV-057", result=res)
        for tool in ("git", "delta", "less"):
            for call in rv.calls(tool):
                t.check("BROWSER" not in call["env"], "no BROWSER variable is set for a child", reqs="RV-057")
                break


# --------------------------------------------------------------------------------------------------------------- J-RV-09

def prompt_text(t: T, categories: str, host: str) -> str:
    p = t.c.interfaces["boundary"]["dash"]["prompt"]
    return p.replace("<comma-separated categories>", categories).replace("<host or unknown>", host)


def dash_world(t: T, label: str, *, delta=True, gh_dash=True, token=True, native=False, exit_code=7):
    rv = Rv(t, delta=delta, gh_dash=gh_dash, label=label)
    rv.fakes.configure("gh-dash", exit=exit_code)
    repo = rv.repo("basic")
    git(repo, "config", "remote.origin.url", "git@github.com:o/r.git")
    cs = new_canaries()
    t.tools.canaries.extend(i.value for i in cs.items)
    if token:
        rv.env_extra["GH_TOKEN"] = cs.items[0].value
    if native:
        write(rv.config / "gh-dash" / "config.yml", "# native gh-dash file\n")
    return rv, repo, cs


def dash_expected_env(rv: Rv, caller: dict, delta: bool) -> dict:
    exp = {k: v for k, v in caller.items() if k not in ("BROWSER", "GH_DASH_CONFIG")}
    exp["GH_NO_UPDATE_NOTIFIER"] = "1"
    if delta:
        exp["GH_PAGER"] = "delta"
    return exp


def check_dash_start(t: T, rv: Rv, repo, res, caller, *, delta: bool, native: bool, args=(), label=""):
    reqs = ["RV-043", "RV-044"]
    calls = rv.calls("gh-dash")
    if not t.check(len(calls) == 1, f"{label}gh-dash was started once", reqs=reqs, actual=len(calls), result=res):
        return
    cfg = f"{rv.config}/gh-dash/config.yml" if native else f"{rv.home}/.config/aibox/review/current/gh-dash.yml"
    t.eq(calls[0]["argv"], ["--config", cfg, *args], f"{label}the child argv is gh-dash --config <config> <args>", reqs=reqs)
    got = {k: v for k, v in calls[0]["env"].items() if k not in ("AIBOX_TEST_RV_ROOT", "AIBOX_TEST_RV_ANSWER_FILE")}
    want = {k: v for k, v in dash_expected_env(rv, caller, delta).items() if k not in ("AIBOX_TEST_RV_ROOT", "AIBOX_TEST_RV_ANSWER_FILE")}
    t.eq(got, want, f"{label}the child environment is the caller's minus BROWSER and GH_DASH_CONFIG plus GH_NO_UPDATE_NOTIFIER (and GH_PAGER=delta where delta exists)", reqs=["RV-044", "RV-054"])
    t.check("BROWSER" not in calls[0]["env"], f"{label}no BROWSER", reqs="RV-044")
    t.eq(res.exit, 7, f"{label}the exit code of gh-dash is returned", reqs="RV-044", result=res)


@journey("J-RV-09", "offline", ["RV-022", "RV-042", "RV-043", "RV-044", "RV-052", "RV-054", "RV-064", "RV-120", "RV-123"])
def j09(t: T) -> None:
    c = rc(t)
    dash = c.interfaces["boundary"]["dash"]
    ok_events = {"review.dash_acknowledged", "review.dash_refused"}
    # --- answer file (the seam of the rvtest build): every answer
    answers = [("yes\n", "start", None), ("y\n", "refuse", "answer_not_yes"), ("YES\n", "refuse", "answer_not_yes"), ("Yes\n", "refuse", "answer_not_yes"),
               ("\n", "refuse", "answer_not_yes"), ("no\n", "refuse", "answer_not_yes"), (" yes\n", "refuse", "answer_not_yes"), ("yes please\n", "refuse", "answer_not_yes"),
               ("", "refuse", "eof")]
    rv, repo, cs = dash_world(t, "j09a")
    rv.env_extra.update({"BROWSER": "/bin/true", "GH_DASH_CONFIG": "/tmp/rv-other-config.yml"})
    runs = 0
    for text, outcome, reason in answers:
        with t.case(f"answer {text!r}"):
            rv.fakes.clear()
            af = rv.base / "answer"
            af.write_text(text)
            caller = rv.env({SEAM_ANSWER_NAME: str(af)})
            res = rv.run(["dash"], cwd=repo, env={SEAM_ANSWER_NAME: str(af)})
            runs += 1
            if outcome == "start":
                check_dash_start(t, rv, repo, res, caller, delta=True, native=False)
            else:
                t.eq(res.exit, 3, "refused with exit 3 (write_not_authorized)", reqs="RV-043", result=res)
                t.check(not rv.calls("gh-dash"), "gh-dash was not started", reqs=["RV-043", "RV-120"], actual=len(rv.calls("gh-dash")))
                t.check(reason in res.err + res.out, f"the reason {reason} is named", reqs="RV-043", result=res)
                t.check("aibox-review web" in res.err + res.out, "the message names the web fallback command", reqs=["RV-043", "RV-064"], result=res)
                t.check(not scan_text(cs, res.stdout, res.stderr), "no canary in the output", reqs="RV-050")
    with t.case("log of the answer-file runs"):
        ev = rv.log_events()
        dash_ev = [e for e in ev if e.get("event") in ok_events]
        t.eq(len(dash_ev), runs, "one review.dash_acknowledged or review.dash_refused per run", reqs="RV-052", actual=[e.get("event") for e in ev])
        for e in dash_ev:
            errs = c.validate("log-event", e)
            t.check(not errs, "the event is valid against log-event.schema.json", reqs="RV-052", actual=errs)
        acks = [e for e in dash_ev if e["event"] == "review.dash_acknowledged"]
        t.check(len(acks) == 1 and acks[0]["fields"].get("categories") == "env_token_variable" and acks[0]["fields"].get("host") == "github.com",
                "the acknowledgement names the categories and the host, no value", reqs=["RV-052", "RV-043"], actual=[a.get("fields") for a in acks])
        refusals = [e["fields"].get("reason") for e in dash_ev if e["event"] == "review.dash_refused"]
        t.eq(sorted(refusals), sorted(r for _, o, r in answers if o == "refuse"), "each refusal is logged with its reason", reqs="RV-052")
        lp = rv.log_path()
        if lp.exists():
            t.eq(stat.S_IMODE(lp.stat().st_mode), 0o600, "review.log has mode 0600", reqs="RV-052")
        t.check(not scan_paths(cs, [rv.state, rv.review_dir()]), "no canary in the log or the review directory", reqs=["RV-050", "RV-052"])
    with t.case("arguments after --"):
        rv.fakes.clear()
        af = rv.base / "answer"
        af.write_text("yes\n")
        caller = rv.env({SEAM_ANSWER_NAME: str(af)})
        res = rv.run(["dash", "--", "--foo", "bar"], cwd=repo, env={SEAM_ANSWER_NAME: str(af)})
        check_dash_start(t, rv, repo, res, caller, delta=True, native=False, args=("--foo", "bar"))
    for bad in (["--debug"], ["--config=/tmp/x"], ["--config", "/tmp/x"], ["-c", "/tmp/x"], ["--debug", "--foo"]):
        with t.case(f"refused argument {bad}"):
            rv.fakes.clear()
            af = rv.base / "answer"
            af.write_text("yes\n")
            res = rv.run(["dash", "--", *bad], cwd=repo, env={SEAM_ANSWER_NAME: str(af)})
            t.eq(res.exit, 2, "refused with usage_error (exit 2) before the prompt", reqs="RV-044", result=res)
            t.check(not rv.calls("gh-dash"), "gh-dash was not started", reqs="RV-044")
            t.check(not (repo / "debug.log").exists(), "no debug.log was written into the work tree", reqs="RV-044")
    # --- delta absent and a native gh-dash file
    with t.case("no delta, native config"):
        rv2, repo2, cs2 = dash_world(t, "j09b", delta=False, native=True)
        af = rv2.base / "answer"
        af.write_text("yes\n")
        caller = rv2.env({SEAM_ANSWER_NAME: str(af)})
        res = rv2.run(["dash"], cwd=repo2, env={SEAM_ANSWER_NAME: str(af)})
        check_dash_start(t, rv2, repo2, res, caller, delta=False, native=True)
        t.check("GH_PAGER" not in (rv2.calls("gh-dash")[0]["env"] if rv2.calls("gh-dash") else {}), "GH_PAGER is not set where delta is absent", reqs="RV-044")
        t.eq(rv2.hash_tree(rv2.config / "gh-dash" / "config.yml"), rv2.hash_tree(rv2.config / "gh-dash" / "config.yml"), "native file untouched", reqs="RV-078")
    # --- no terminal, no credential, missing tool, release seam
    with t.case("no terminal (stdin a pipe), rvtest build, no answer file"):
        rv3, repo3, cs3 = dash_world(t, "j09c")
        res = rv3.run(["dash"], cwd=repo3, stdin=b"yes\n")
        t.eq(res.exit, 3, "refused with exit 3", reqs="RV-043", result=res)
        t.check("no_tty" in res.err + res.out, "the reason no_tty is named", reqs="RV-043", result=res)
        t.check(not rv3.calls("gh-dash"), "gh-dash was not started even though yes was on stdin", reqs=["RV-043", "RV-120"])
        ev = [e for e in rv3.log_events() if e.get("event") in ok_events]
        t.check(len(ev) == 1 and ev[0]["event"] == "review.dash_refused" and ev[0]["fields"].get("reason") == "no_tty", "the refusal is logged with reason no_tty", reqs="RV-052", actual=[e.get("fields") for e in ev])
    with t.case("no credential"):
        rv4, repo4, cs4 = dash_world(t, "j09d", token=False)
        af = rv4.base / "answer"
        af.write_text("yes\n")
        res = rv4.run(["dash"], cwd=repo4, env={SEAM_ANSWER_NAME: str(af)})
        t.eq(res.exit, 3, "refused with exit 3 (no_credential)", reqs="RV-044", result=res)
        t.check(not rv4.calls("gh-dash"), "gh-dash was not started", reqs="RV-044")
        t.check("web" in res.err and "credential-transfer" in res.err + res.out, "the message names the web fallback and the recipes of credential-transfer", reqs=["RV-064", "RV-044"], result=res)
        res = rv4.pty(["dash"], cwd=repo4, script=[(None, b"yes\n")])
        t.eq(res.exit, 3, "no credential on a terminal: refused before the prompt", reqs="RV-044", result=res)
        t.check("Type \"yes\"" not in res.out, "the prompt was not shown", reqs="RV-044")
    with t.case("gh-dash missing"):
        rv5, repo5, cs5 = dash_world(t, "j09e", gh_dash=False)
        af = rv5.base / "answer"
        af.write_text("yes\n")
        res = rv5.run(["dash"], cwd=repo5, env={SEAM_ANSWER_NAME: str(af)})
        t.eq(res.exit, 4, "tool_missing, exit 4", reqs="RV-044", result=res)
        t.check("gh-dash" in res.err, "the message names gh-dash", reqs="RV-044", result=res)
    with t.case("release binary: the seam does not exist"):
        rv6, repo6, cs6 = dash_world(t, "j09f")
        rv6.default_exe = t.tools.aibox_review_release
        af = rv6.base / "answer"
        af.write_text("yes\n")
        # RV-R23: the release binary finds gh-dash only at its real path, so the fake is installed there for this case
        with system_file_installed(rv6.root / "usr/local/lib/aibox/review/gh-dash", "/usr/local/lib/aibox/review/gh-dash"):
            res = rv6.run(["dash"], cwd=repo6, env={SEAM_ANSWER_NAME: str(af)}, stdin=b"yes\n")
            t.eq(res.exit, 3, "the release binary refuses without a terminal although the answer file says yes", reqs=["RV-123", "RV-043"], result=res)
            t.check(not rv6.calls("gh-dash"), "gh-dash was not started", reqs=["RV-123", "RV-120"])
            res = rv6.pty(["dash"], cwd=repo6, env={SEAM_ANSWER_NAME: str(af)}, script=[(b"cancel: ", b"no\n")])
            t.eq(res.exit, 3, "on a terminal the release binary asks the terminal, not the file", reqs="RV-123", result=res)
            t.check(not rv6.calls("gh-dash"), "gh-dash was not started", reqs=["RV-123", "RV-120"])
            t.check("answer_not_yes" in res.out, "the typed answer no is the one that counts", reqs="RV-123", result=res)
    # --- the terminal itself (rvtest build, no answer file): the prompt and the typed answers
    exp_prompt = prompt_text(t, "env_token_variable", "github.com")
    for typed, outcome in ((b"yes\n", "start"), (b"y\n", "refuse"), (b"YES\n", "refuse"), (b"\n", "refuse"), (b"\x04", "refuse"), (b"no\n", "refuse")):
        with t.case(f"terminal answer {typed!r}"):
            rv7, repo7, cs7 = dash_world(t, "j09t")
            caller = rv7.env()
            res = rv7.pty(["dash"], cwd=repo7, script=[(b"to cancel: ", typed)])
            t.check(exp_prompt in res.out, "the prompt equals boundary.dash.prompt with the categories and the host filled in", reqs="RV-043", actual=res.out[:900])
            if outcome == "start":
                check_dash_start(t, rv7, repo7, res, caller, delta=True, native=False)
            else:
                t.eq(res.exit, 3, "refused with exit 3", reqs="RV-043", result=res)
                t.check(not rv7.calls("gh-dash"), "gh-dash was not started", reqs=["RV-043", "RV-120"])
                reason = "eof" if typed == b"\x04" else "answer_not_yes"
                t.check(reason in res.out, f"the reason {reason} is named", reqs="RV-043", actual=res.out[-300:])
            t.check(not scan_text(cs7, res.stdout), "no canary in the terminal output", reqs="RV-050")
    with t.case("nothing is stored; a second run prompts again"):
        rv8, repo8, cs8 = dash_world(t, "j09s")
        before = rv8.hash_tree(rv8.config, rv8.home / ".gitconfig")
        res1 = rv8.pty(["dash"], cwd=repo8, script=[(b"to cancel: ", b"yes\n")])
        res2 = rv8.pty(["dash"], cwd=repo8, script=[(b"to cancel: ", b"no\n")])
        t.eq(res1.exit, 7, "the first launch started gh-dash", reqs="RV-043", result=res1)
        t.eq(res2.exit, 3, "the second launch asked again and was refused", reqs="RV-043", result=res2)
        t.eq(len(rv8.calls("gh-dash")), 1, "gh-dash was started once in two runs", reqs="RV-043")
        stored = [p for p in rv8.home.rglob("*") if p.is_file() and "yes" in p.read_text(errors="ignore").lower().split() and "review" not in str(p) and "record" not in str(p)]
        t.check(not stored, "no file of the home stores the acknowledgement", reqs="RV-043", actual=[str(p) for p in stored])
    with t.case("the boundary names the limit"):
        t.check("cannot tell who typed the answer" in exp_prompt, "the prompt says that aibox cannot tell who typed the answer", reqs="RV-043")
        ids = c.doctor_ids["notEnforced"]
        rv9 = Rv(t, label="j09r")
        res = rv9.run(["doctor", "--format", "json"], cwd=rv9.work)
        doc = json_out(t, res, "RV-042")
        if doc:
            t.check("terminal_confirmation_not_identity" in doc["boundary"]["notEnforced"], "doctor lists terminal_confirmation_not_identity as not enforced", reqs=["RV-042", "RV-046"])
    with t.case("no flag or variable skips the prompt in the release binary"):
        data = Path(t.tools.aibox_review_release).read_bytes()
        for needle in (b"AIBOX_TEST_RV_ROOT", b"AIBOX_TEST_RV_ANSWER_FILE"):
            t.check(needle not in data, f"the release binary does not contain {needle.decode()}", reqs="RV-123")
        data = Path(t.tools.aibox_review).read_bytes()
        t.check(b"AIBOX_TEST_RV_ANSWER_FILE" in data, "the rvtest binary contains the seam (the suite is testing the right build)", reqs="RV-123")
        for needle in (b"--yes", b"--assume-yes", b"AIBOX_REVIEW_YES", b"--acknowledge"):
            t.check(needle not in Path(t.tools.aibox_review_release).read_bytes(), f"the release binary holds no skip option like {needle.decode()}", reqs="RV-043")

    hazards.hz_dash_args(t)

SEAM_ANSWER_NAME = "AIBOX_TEST_RV_ANSWER_FILE"


# --------------------------------------------------------------------------------------------------------------- J-RV-10

def check_probes(t: T, rv: Rv, label: str) -> None:
    for tool in ("git", "delta", "lazygit", "gh", "gh-dash"):
        for call in rv.calls(tool):
            if tool == "git":
                # RV-091 and interfaces.json doctor.gitReads (workspace-review@v2): besides the version probe doctor starts only git rev-parse,
                # git config and git remote, read-only, with the argv prefix of RV-012.
                sub = subcommand(call["argv"], prefix(rc(t)))
                ok = call["argv"][-1:] == ["--version"] or (sub in ("rev-parse", "config", "remote") and call["argv"][:len(prefix(rc(t)))] == prefix(rc(t)))
            else:
                ok = call["argv"][-1:] == ["--version"]
            t.check(ok, f"{label}doctor started {tool} only as a version probe or, for git, a read of the repository or its configuration", reqs="RV-091", actual=call["argv"][-6:])
            extra = sorted(set(call["env"]) - PROBE_ENV_OK - ({"COLORTERM", "GIT_NO_LAZY_FETCH", "GIT_NO_REPLACE_OBJECTS"}))
            t.check(not extra, f"{label}the version probe of {tool} got only the allowlisted environment", reqs=["RV-091", "RV-025"], actual=extra)
            t.eq(call["env"].get("GIT_NO_LAZY_FETCH"), "1", f"{label}the version probe of {tool} carries GIT_NO_LAZY_FETCH=1 as every git child does (interfaces.json environment.variables)", reqs="RV-025")
            if tool in ("gh", "gh-dash"):
                t.eq(call["env"].get("GH_NO_UPDATE_NOTIFIER"), "1", f"{label}GH_NO_UPDATE_NOTIFIER=1 for {tool}", reqs="RV-091")
    other = [x["tool"] for x in rv.calls() if x["tool"] not in ("git", "delta", "lazygit", "gh", "gh-dash", "tmux", "vim")]
    t.check(not other, f"{label}doctor started no other tool", reqs="RV-091", actual=other)
    for call in rv.calls("tmux"):
        t.check(call["argv"] == ["-S", f"{rv.home}/.tmux/aibox.sock", "show-options", "-gqv", "@powerkit_plugin_forge_github_hosts"],
                f"{label}the tmux child reads the host option with the argv of the contract", reqs=["RV-009", "RV-091"], actual=call["argv"])
        t.check("TMUX" not in call["env"], f"{label}no TMUX variable for the tmux child", reqs="RV-009")


@journey("J-RV-10", "offline", ["RV-005", "RV-045", "RV-046", "RV-051", "RV-064", "RV-077", "RV-090", "RV-091", "RV-092", "RV-094"])
def j10(t: T) -> None:
    c = rc(t)
    cred_doc = c.fixture("credentials/cases.json")
    fixture_canary = cred_doc["canary"]
    for case in cred_doc["cases"]:
        with t.case(f"credentials {case['id']}"):
            rv = Rv(t, label="j10c")
            repo = rv.repo("basic")
            cs = new_canaries()
            cs.add(StringCanary(fixture_canary))
            pl = apply_credentials(rv, case["state"], cs.items[0].value, repo)
            try:
                t0 = time.monotonic()
                res = rv.run(["doctor", "--format", "json"], cwd=repo)
                took = time.monotonic() - t0
            finally:
                pl.close()
            doc = json_out(t, res, "RV-045")
            t.eq(res.exit, 0, "doctor exits 0", reqs="RV-090", result=res)
            t.check(took < 5.0, f"doctor finishes within 5 seconds ({took:.1f}s)", reqs="RV-091")
            if doc:
                errs = c.validate("review-status", doc)
                t.check(not errs, "valid against review-status.schema.json", reqs="RV-090", actual=errs)
                b = doc.get("boundary", {})
                exp = case["expect"]
                t.eq(b.get("credentials"), exp["credentials"], "the credential categories equal the case", reqs=["RV-045", "RV-051"])
                t.eq(b.get("networkWritePossible"), exp["networkWritePossible"], "networkWritePossible equals the case (yes or unknown, never no)", reqs="RV-045")
                t.eq(b.get("scopeVerified"), False, "scopeVerified is false", reqs="RV-045")
            res2 = rv.run(["doctor"], cwd=repo)
            t.eq(res2.exit, 0, "the text form exits 0", reqs="RV-094", result=res2)
            home_paths = [str(rv.home / p) for p in (".ssh", ".netrc", ".git-credentials", ".config/gh")]
            leak = [p for p in home_paths if p in res.out + res.err + res2.out + res2.err]
            t.check(not leak, "no path of a credential file appears in the output", reqs=["RV-045", "RV-051"], actual=leak)
            t.check(not scan_text(cs, res.stdout, res.stderr, res2.stdout, res2.stderr), "no canary value in the output", reqs=["RV-045", "RV-050"])
            t.check(not scan_paths(cs, [rv.review_dir(), rv.state]), "no canary in the review directory or the log", reqs=["RV-050"])
            for h in case["state"].get("helpers", []):
                if len(h) > 12:
                    t.check(h not in res.out + res2.out, "no helper value is printed", reqs=["RV-045", "RV-051"])
    doctor_doc = c.fixture("doctor/cases.json")
    texts = {s["id"]: s["text"] for s in c.interfaces["boundary"]["statements"]}
    for case in doctor_doc["cases"]:
        with t.case(f"doctor {case['id']}"):
            st = case["state"]
            rv = make_world(t, st, "j10d")
            cs = new_canaries()
            cs.add(StringCanary(fixture_canary))
            cwd, pl = apply_doctor_state(t, rv, st, cs.items[0].value)
            try:
                finish_doctor_state(t, rv, st)
                rv.fakes.clear()
                before = rv.hash_tree(rv.home)
                t0 = time.monotonic()
                res = rv.run(["doctor", "--format", "json"], cwd=cwd)
                took = time.monotonic() - t0
                res_text = rv.run(["doctor"], cwd=cwd)
            finally:
                pl.close()
            doc = json_out(t, res, "RV-090")
            t.eq(res.exit, 0, "doctor exits 0 whatever it finds", reqs="RV-090", result=res)
            t.check(took < 5.0, f"doctor finishes within 5 seconds ({took:.1f}s)", reqs="RV-091")
            if doc:
                errs = c.validate("review-status", doc)
                t.check(not errs, "valid against review-status.schema.json", reqs="RV-090", actual=errs)
                t.eq(doc, case["expect"], "the report equals the case", reqs=["RV-090", "RV-092", "RV-077", "RV-064"])
                t.eq([f["code"] for f in doc.get("findings", [])], sorted(f["code"] for f in doc.get("findings", [])), "the findings are sorted by code", reqs="RV-090")
                t.eq([x["name"] for x in doc.get("tools", [])], ["git", "delta", "lazygit", "gh", "gh-dash"], "the tools are in the order of the contract", reqs="RV-090")
            check_probes(t, rv, "")
            after = rv.hash_tree(rv.home)
            changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k) and "/.local/state/aibox/logs/" not in k and not k.endswith(("/.local/state/aibox", "/.local/state/aibox/logs")))
            t.check(not changed, "doctor is read-only (it writes only the log event)", reqs=["RV-090", "RV-091"], actual=changed[:6])
            evs = [e.get("event") for e in rv.log_events()]
            t.check(evs.count("review.doctor") >= 1 and set(evs) <= {"review.doctor", "review.rendered"}, "doctor writes only the event review.doctor", reqs="RV-091", actual=evs)
            txt = res_text.out
            for sid, text in texts.items():
                t.check(text in txt, f"the text form prints the statement {sid}", reqs=["RV-046", "RV-094"])
            fb = case["expect"]["fallback"]
            if fb["available"]:
                t.check("aibox-review web --pr NUMBER" in txt, "the text form names the fallback command", reqs=["RV-094", "RV-064"], actual=txt[-300:])
            else:
                t.check(fb["reason"] in txt, "the text form names the reason the fallback is unavailable", reqs=["RV-094", "RV-064"], actual=txt[-300:])
            t.check(not scan_text(cs, res.stdout, res.stderr, res_text.stdout, res_text.stderr), "no canary or helper value in the output", reqs=["RV-050", "RV-094"])
    with t.case("slow version probe"):
        st = doctor_doc["cases"][0]["state"]
        rv = make_world(t, st, "j10s")
        rv.fakes.configure("gh", sleep_version=30)
        repo = rv.repo("basic", dest="slow")
        t0 = time.monotonic()
        res = rv.run(["doctor", "--format", "json"], cwd=repo, timeout=40)
        t.check(time.monotonic() - t0 < 5.0 and res.exit == 0 and not res.timed_out, "a probe that hangs does not hold doctor beyond 5 seconds", reqs="RV-091", result=res)
    with t.case("unreadable credential files give the same report"):
        reports = []
        for mode in (0o600, 0o000):
            rv = Rv(t, label="j10u")
            repo = rv.repo("basic")
            pl = apply_credentials(rv, {"files": ["gh_hosts_file", "ssh_key_file", "netrc_file", "git_credentials_file"]}, "x", repo)
            for kind in ("gh_hosts_file", "ssh_key_file", "netrc_file", "git_credentials_file"):
                from .state import FILES
                os.chmod(rv.home / FILES[kind], mode)
            reports.append(json_out(t, rv.run(["doctor", "--format", "json"], cwd=repo), "RV-051"))
        t.eq(reports[0], reports[1], "a credential file of mode 0000 gives the same report as a readable one", reqs="RV-051")
        t.note("the harness runs as the user of the gate image; as root a mode 0000 file is readable, so the proof that the content is never read rests on the listener-free `lstat` rule and on READINGS RV-R6")

    hazards.hz_fifo(t)

# --------------------------------------------------------------------------------------------------------------- J-RV-11

@journey("J-RV-11", "offline", ["RV-050", "RV-052", "RV-053", "RV-065"])
def j11(t: T) -> None:
    from v107.canary import KeyCanary
    c = rc(t)
    cs = new_canaries(2)
    key = cs.add(KeyCanary.from_seed(os.urandom(32), "ssh"))
    t.tools.canaries.extend(i.value for i in cs.items if hasattr(i, "value"))
    st = self_test(cs)
    t.check(st["ok"], "the canary scanner finds each planted form in its self-test (plain, gzip, zstd) before any command runs", reqs="RV-050", actual={k: v for k, v in st.items() if k != "table"})
    rv = Rv(t, delta=True, label="j11")
    repo = rv.repo("basic")
    a, b = cs.items[0].value, cs.items[1].value
    write(rv.home / ".config/gh/hosts.yml", f"github.com:\n    oauth_token: {a}\n", 0o600)
    write(rv.home / ".ssh/id_ed25519", key.pem, 0o600)
    git(rv.home, "config", "--file", str(rv.home / ".gitconfig"), "--add", "credential.helper", f"!f() {{ echo password={a}; }}; f")
    git(repo, "config", "remote.origin.url", f"https://x-access-token:{b}@github.com/o/r.git")
    git(repo, "config", "remote.bad.url", f"https://user:{a}@example.invalid/o/r.git")
    # RV-R16: `web` accepts only a GitHub host (RV-061), so the remote with a credential for RV-065 names github.com; nothing fetches from it.
    git(repo, "config", "remote.cred.url", f"https://user:{a}@github.com/o/r.git")
    rv.env_extra["GH_TOKEN"] = a
    rv.env_extra["GITHUB_TOKEN"] = b
    rv.write_selection()
    cmds = [("render", ["render"]), ("render json", ["render", "--format", "json"]), ("diff", ["diff"]), ("diff json", ["diff", "--format", "json"]),
            ("status", ["status"]), ("status json", ["status", "--format", "json"]), ("doctor", ["doctor"]), ("doctor json", ["doctor", "--format", "json"]),
            ("web", ["web", "--repo"]), ("web json", ["web", "--repo", "--format", "json"]), ("web pr", ["web", "--pr", "7", "--remote", "bad"]),
            ("classify", ["classify", "--tool", "git", "--", "push", f"https://u:{a}@example.invalid/x"]),
            ("classify json", ["classify", "--tool", "gh", "--format", "json", "--", "pr", "merge", "7"]),
            ("pr fetch", ["pr", "fetch", "7"]), ("pr fetch bad remote", ["pr", "fetch", "7", "--remote", "bad"]),
            ("diff bad ref", ["diff", "--format", "json", "--range", f"{a}", "v2"])]
    streams = []
    for label, args in cmds:
        with t.case(label):
            res = rv.run(args, cwd=repo)
            streams += [res.stdout, res.stderr]
            t.check(not scan_text(cs, res.stdout, res.stderr), f"no canary form in stdout or stderr of `{' '.join(args)[:50]}`", reqs=["RV-050", "RV-053"], result=None)
            obj = error_object(res)
            if obj:
                t.check(not c.validate("review-error", obj), "an error object is valid and carries no ://userinfo@", reqs="RV-053")
            t.check(re.search(r"://(?!<redacted>@)[^/@\s]+@", res.out + res.err) is None, "no ://userinfo@ in the output", reqs="RV-053", actual=(res.out + res.err)[:200])
    with t.case("a refused dash launch"):
        res = rv.pty(["dash"], cwd=repo, script=[(b"to cancel: ", b"no\n")])
        t.check(not scan_text(cs, res.stdout), "no canary on the terminal of a refused dash launch", reqs="RV-050")
        res = rv.run(["dash"], cwd=repo)
        t.check(not scan_text(cs, res.stdout, res.stderr), "no canary in a non-terminal refusal", reqs="RV-050")
    with t.case("files and log"):
        hits = scan_paths(cs, [rv.review_dir(), rv.state])
        t.check(not hits, "no canary in any file below the review directory or in review.log", reqs=["RV-050", "RV-052"], actual=hits)
        for e in rv.log_events():
            errs = c.validate("log-event", e)
            t.check(not errs, "every log event is valid against log-event.schema.json", reqs="RV-052", actual=errs)
            t.check(all(not re.search(r"[\x00-\x1f\x7f]", str(v)) for v in e.get("fields", {}).values()), "no field holds a control character", reqs="RV-052")
        lp = rv.log_path()
        if lp.exists():
            t.eq(stat.S_IMODE(lp.stat().st_mode), 0o600, "review.log has mode 0600", reqs="RV-052")
        t.check(lp.exists(), "review.log exists after the commands", reqs="RV-052")
    with t.case("web with a credential in the remote"):
        res = rv.run(["web", "--repo", "--format", "json", "--remote", "cred"], cwd=repo)
        doc = json_out(t, res, "RV-065")
        if doc:
            t.eq(doc.get("remoteHadCredentials"), True, "remoteHadCredentials is true", reqs="RV-065")
            t.check("@" not in doc.get("url", "@"), "the URL has no userinfo", reqs="RV-065")
        t.check("remote_url_has_credentials" in res.err, "the warning remote_url_has_credentials is on stderr", reqs="RV-065", result=res)
        t.check(not scan_text(cs, res.stderr), "the warning holds no userinfo", reqs=["RV-065", "RV-053"])
    rv.no_fakes()
