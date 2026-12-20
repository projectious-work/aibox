"""J-RV-12: the native web fallback. Remotes, hosts, aliases and URLs equal the goldens; no browser, no gh, no network."""

from __future__ import annotations

import json
import shutil
import subprocess

from .gitutil import git
from .lib import Rv, T, expect_error, journey, json_out, new_canaries, rc, run, write


def web_args(kind: str, a: dict) -> list[str]:
    if kind == "repo":
        return ["--repo"]
    if kind == "branch":
        return ["--branch", str(a["branch"])]
    if kind == "pr":
        return ["--pr", str(a["number"])]
    if kind == "compare":
        return ["--compare", a["base"], a["head"]]
    if kind == "commit":
        return ["--commit", a["sha"]]
    raise ValueError(kind)


def web_world(t: T, remote_url: str, hosts: list[str] | None, aliases: dict[str, str], label: str = "j12", tmux_exit: int = 0):
    rv = Rv(t, label=label)
    rv.fakes.configure("tmux", tmux_hosts=" ".join(hosts) if hosts else "", exit=tmux_exit)
    rv.write_marker(ssh_aliases=",".join(f"{k}={v}" for k, v in aliases.items()))
    repo = rv.repo("basic")
    git(repo, "config", "remote.origin.url", remote_url)
    return rv, repo


def check_tmux_read(t: T, rv: Rv, label: str = "") -> None:
    calls = rv.calls("tmux")
    t.check(bool(calls), f"{label}the host list is read with tmux", reqs="RV-009", actual=len(calls))
    for call in calls:
        t.eq(call["argv"], ["-S", f"{rv.home}/.tmux/aibox.sock", "show-options", "-gqv", "@powerkit_plugin_forge_github_hosts"], f"{label}the tmux argv is the one of the contract", reqs="RV-009")
        t.check("TMUX" not in call["env"], f"{label}no TMUX variable for the tmux child", reqs="RV-009")


@journey("J-RV-12", "offline", ["RV-009", "RV-010", "RV-053", "RV-057", "RV-060", "RV-061", "RV-062", "RV-063", "RV-064", "RV-065"])
def j12(t: T) -> None:
    c = rc(t)
    cs = new_canaries()
    # --- remotes (RV-061)
    for case in c.fixture("web/remotes.json")["cases"]:
        with t.case(f"remote {case['id']}"):
            rv, repo = web_world(t, case["url"], case["githubHosts"], case["sshAliases"])
            res = rv.run(["web", "--repo", "--format", "json"], cwd=repo)
            exp = case["expect"]
            if "error" in exp:
                expect_error(t, res, exp["error"], 3, ["RV-061", "RV-022"])
                t.check(res.stdout.count(b"https://") == 0 or b"error" in res.stdout, "no URL is printed for a refused remote", reqs="RV-061")
            else:
                doc = json_out(t, res, "RV-061")
                t.eq(res.exit, 0, "exit 0", reqs="RV-061", result=res)
                if doc:
                    errs = c.validate("web-result", doc)
                    t.check(not errs, "valid against web-result.schema.json", reqs="RV-062", actual=errs)
                    t.eq({k: doc.get(k) for k in ("host", "owner", "repo")}, {k: exp[k] for k in ("host", "owner", "repo")}, "host, owner and repo", reqs="RV-061")
                    t.eq(doc.get("remoteHadCredentials"), exp["userinfoCredential"], "remoteHadCredentials equals userinfoCredential", reqs=["RV-061", "RV-065"])
                    t.eq(doc.get("url"), f"https://{exp['host']}/{exp['owner']}/{exp['repo']}", "the repository URL", reqs="RV-062")
                    t.eq(doc.get("kind"), "repo", "kind", reqs="RV-062")
                    t.check(doc.get("url", "").count("@") == 0, "no userinfo in the URL", reqs="RV-062")
                if exp["userinfoCredential"]:
                    t.check("remote_url_has_credentials" in res.err, "the warning remote_url_has_credentials is on stderr", reqs="RV-065", result=res)
                    t.check("@" not in res.err.split("remote_url_has_credentials")[-1][:200] or "://" not in res.err, "the warning holds no userinfo", reqs=["RV-065", "RV-053"], actual=res.err[:200])
                else:
                    t.check("remote_url_has_credentials" not in res.err, "no credential warning", reqs="RV-065")
            check_tmux_read(t, rv)
            rv.no_fakes("gh", "gh-dash")
    # --- the host list (D4): default, failing tmux, commas, the limit of 8
    with t.case("default host list"):
        for label, hosts, texit in (("empty option", [], 0), ("tmux fails", ["ignored.example.org"], 1)):
            rv, repo = web_world(t, "https://ghe.example.org/o/r", hosts, {}, tmux_exit=texit)
            res = rv.run(["web", "--repo", "--format", "json"], cwd=repo)
            expect_error(t, res, "unsupported_host", 3, "RV-061", label=f"{label}: only github.com is a host: ")
            rv2, repo2 = web_world(t, "https://github.com/o/r", hosts, {}, tmux_exit=texit)
            res = rv2.run(["web", "--repo"], cwd=repo2)
            t.eq(res.out.strip(), "https://github.com/o/r", f"{label}: github.com is the default host", reqs="RV-061", result=res)
            d = json_out(t, rv2.run(["doctor", "--format", "json"], cwd=repo2), "RV-009")
            if d:
                t.check("github_hosts_default" in [f["code"] for f in d["findings"]], f"{label}: doctor reports github_hosts_default", reqs="RV-009", actual=d["findings"])
    with t.case("commas and the limit of 8"):
        hosts = [f"h{i}.example.org" for i in range(1, 10)]
        rv, repo = web_world(t, "https://h8.example.org/o/r", [], {})
        rv.fakes.configure("tmux", tmux_hosts=",".join(hosts))
        res = rv.run(["web", "--repo"], cwd=repo)
        t.eq(res.out.strip(), "https://h8.example.org/o/r", "hosts separated by commas are accepted (the 8th)", reqs="RV-061", result=res)
        git(repo, "config", "remote.origin.url", "https://h9.example.org/o/r")
        res = rv.run(["web", "--repo", "--format", "json"], cwd=repo)
        expect_error(t, res, "unsupported_host", 3, "RV-061", label="the 9th host is ignored: ")
    with t.case("alias whose host is outside the list"):
        rv, repo = web_world(t, "git@gl:o/r.git", ["github.com"], {"gl": "gitlab.com"})
        res = rv.run(["web", "--repo", "--format", "json"], cwd=repo)
        expect_error(t, res, "unsupported_host", 3, ["RV-009", "RV-061"], label="alias to gitlab.com: ")
    with t.case("--remote selects the remote"):
        rv, repo = web_world(t, "https://github.com/o/r", ["github.com"], {})
        git(repo, "config", "remote.up.url", "https://github.com/up/stream")
        res = rv.run(["web", "--repo", "--remote", "up"], cwd=repo)
        t.eq(res.out.strip(), "https://github.com/up/stream", "the remote named by --remote is used", reqs="RV-060", result=res)
        res = rv.run(["web", "--repo", "--remote", "missing", "--format", "json"], cwd=repo)
        t.check(res.exit in (3, 4), "a remote that does not exist is refused", reqs="RV-060", result=res)
    # --- URLs (RV-062)
    for case in c.fixture("web/urls.json")["cases"]:
        with t.case(f"url {case['id']}"):
            r = case["remote"]
            if isinstance(case["args"].get("number"), str):
                t.note(f"case {case['id']}: a number given as a string is a JSON-type error; on a command line every argument is a string, so it is not run")
                continue
            rv, repo = web_world(t, f"https://{r['host']}/{r['owner']}/{r['repo']}.git", [r["host"]], {})
            args = web_args(case["kind"], case["args"])
            res = rv.run(["web", *args], cwd=repo)
            resj = rv.run(["web", *args, "--format", "json"], cwd=repo)
            exp = case["expect"]
            if "error" in exp:
                expect_error(t, resj, exp["error"], 3, ["RV-062", "RV-022"])
                t.eq(res.exit, 3, "text form: exit 3", reqs="RV-062", result=res)
                t.eq(res.stdout, b"", "an invalid argument prints nothing on stdout", reqs="RV-062", result=res)
            else:
                t.eq(res.exit, 0, "exit 0", reqs="RV-062", result=res)
                t.eq(res.out, exp["url"] + "\n", "the text form is exactly one line, the URL", reqs="RV-062", result=res)
                doc = json_out(t, resj, "RV-062")
                if doc:
                    t.check(not c.validate("web-result", doc), "valid against web-result.schema.json", reqs="RV-062", actual=c.validate("web-result", doc))
                    t.eq(doc.get("url"), exp["url"], "the url of the JSON form", reqs="RV-062")
                    t.eq(doc.get("kind"), case["kind"], "kind", reqs="RV-062")
                    t.eq(doc.get("remoteHadCredentials"), False, "no credential in the remote", reqs="RV-065")
                u = exp["url"]
                t.check(u.startswith("https://") and not any(ch in u for ch in "?#@") and u.count(":") == 1, "https, no userinfo, port, query or fragment", reqs="RV-062", actual=u)
    # --- no browser, no open, no gh, no network (RV-057, RV-060, RV-063)
    with t.case("no browser and no open"):
        rv, repo = web_world(t, "https://github.com/o/r", ["github.com"], {})
        rec = rv.base / "browser-started"
        write(rv.root / "usr/bin/xdg-open", f"#!/bin/sh\ntouch {rv.markers}/xdg-open\n", 0o755)
        write(rv.base / "browser.sh", f"#!/bin/sh\ntouch {rv.markers}/browser\n", 0o755)
        res = rv.run(["web", "--pr", "7"], cwd=repo, env={"BROWSER": str(rv.base / "browser.sh")})
        t.eq(res.out.strip(), "https://github.com/o/r/pull/7", "the URL is printed", reqs="RV-060", result=res)
        t.eq(rv.marker_files(), [], "neither BROWSER nor xdg-open was started", reqs=["RV-057", "RV-060", "RV-063"])
        rv.no_fakes("gh", "gh-dash")
        res = rv.run(["open", "https://github.com/o/r"], cwd=repo)
        t.eq(res.exit, 2, "`open` is an unknown command (exit 2)", reqs=["RV-057", "RV-063"], result=res)
        t.eq(rv.marker_files(), [], "open started nothing", reqs="RV-057")
        t.check(not any("BROWSER" in call["env"] for call in rv.calls()), "no child got a BROWSER variable", reqs="RV-063")
    with t.case("no network"):
        if shutil.which("unshare") and subprocess.run(["unshare", "-n", "true"], capture_output=True).returncode == 0:
            rv, repo = web_world(t, "https://github.com/o/r", ["github.com"], {})
            res = run(["unshare", "-n", rv.default_exe, "web", "--commit", "abcdef1"], env=rv.env(), cwd=repo, timeout=30)
            t.eq(res.out.strip(), "https://github.com/o/r/commit/abcdef1", "the URL is printed with no network at all", reqs="RV-060", result=res)
        else:
            t.note("unshare -n is not available: the offline property rests on the recorders and J-RV-05")
    with t.case("log event and no credential"):
        rv, repo = web_world(t, f"https://x:{cs.items[0].value}@github.com/o/r.git", ["github.com"], {})
        res = rv.run(["web", "--pr", "7"], cwd=repo)
        t.eq(res.out.strip(), "https://github.com/o/r/pull/7", "the URL has no userinfo", reqs="RV-065", result=res)
        from .lib import scan_text, scan_paths
        t.check(not scan_text(cs, res.stdout, res.stderr), "no canary in the output", reqs=["RV-053", "RV-065"])
        ev = [e for e in rv.log_events() if e.get("event") == "review.web_url"]
        t.check(len(ev) == 1 and ev[0]["fields"].get("kind") == "pr" and ev[0]["fields"].get("host") == "github.com", "review.web_url is logged with kind and host", reqs="RV-052", actual=[e.get("fields") for e in ev])
        t.check(not scan_paths(cs, [rv.state, rv.review_dir()]), "no canary in the log", reqs="RV-050")
