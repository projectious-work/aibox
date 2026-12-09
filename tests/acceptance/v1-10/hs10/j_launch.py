"""J-HS-07: the launcher, with stub executables and the test executable."""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

from . import schema as js
from .core import T, base_env, journey, run, tree_digest, write
from .j_plan import make_project
from .merge_model import put_definition

WARNING = re.compile(r"^aibox-harness: (no_selection|not_requested|not_in_catalog|host_only|binary_missing|binary_not_executable|harness_exited) harness=\S+( [^/\n]*)?$")
RUNTIME_SOCKETS = ["/var/run/docker.sock", "/run/docker.sock", "/run/podman/podman.sock"]


def stub_script(name: str, out: Path, version: str | None, exit_code: int = 0) -> str:
    ver = f'if [ "$1" = "--version" ]; then echo "{name} {version}"; exit 0; fi\n' if version else ""
    return ("#!/bin/sh\n" + ver +
            f'echo "$#" > "{out}/{name}.argc"\n'
            f'env | sed "s/=.*//" | sort > "{out}/{name}.env"\n'
            f'pwd -P > "{out}/{name}.cwd"\n'
            f'echo "STUB-{name}-STDOUT"\n'
            f'exit {exit_code}\n')


def make_stubs(root: Path, out: Path, claude_version: str = "2.1.308", codex_version: str = "0.165.0") -> Path:
    """claude (version ok, exit 0), codex (--version answers, run exits 3), opencode (not executable), no gemini."""
    b = root
    b.mkdir(parents=True, exist_ok=True)
    write(b / "claude", stub_script("claude", out, claude_version), 0o755)
    write(b / "codex", ("#!/bin/sh\n" f'if [ "$1" = "--version" ]; then echo "codex {codex_version}"; exit 3; fi\n'
                        f'echo "$#" > "{out}/codex.argc"\nexit 3\n'), 0o755)
    write(b / "opencode", "#!/bin/sh\nexit 0\n", 0o644)
    return b


def definition_text(t: T) -> str:
    """Case `ordered` extended with a gemini Feature and gemini in order; claude is made the first pane (see READINGS)."""
    doc = json.loads(t.c.text("fixtures/plan/ordered.devcontainer.json"))
    doc["features"]["ghcr.io/projectious-work/aibox-features/ai/gemini:1"] = {}
    doc["customizations"]["aibox"]["harnesses"]["order"] = ["claude", "opencode", "gemini"]
    return json.dumps(doc, indent=2) + "\n"


def parse_decision(res):
    try:
        return res.json()
    except ValueError:
        return None


@journey("J-HS-07", ["HS-012", "HS-014", "HS-018", "HS-023", "HS-024", "HS-025", "HS-026", "HS-027", "HS-028", "HS-029",
                     "HS-069", "HS-082", "HS-103", "HS-104", "HS-123", "HS-127"])
def j_hs_07(t: T) -> None:
    c = t.c
    ld = c.schema("launch-decision")
    hs = c.schema("harness-state")
    root = t.tmp("w")
    out, home = root / "out", root / "home"
    out.mkdir()
    out.chmod(0o777)
    home.mkdir()
    shell = write(root / "shell-stub", f'#!/bin/sh\necho "SHELL-STUB"\necho "$#" > "{out}/shell.argc"\nexit 0\n', 0o755)
    bindir = make_stubs(root / "bin", out)
    tmuxdir = root / "tmuxbin"
    write(tmuxdir / "tmux", f'#!/bin/sh\necho called > "{out}/tmux.called"\nexit 1\n', 0o755)
    write(tmuxdir / "gemini", f'#!/bin/sh\necho path > "{out}/path-decoy.called"\necho "gemini 0.66.0"\n', 0o755)  # a decoy on PATH: the launcher never searches PATH
    proj = make_project(t, "ordered", text=definition_text(t), name="proj")
    (root / "proj-link").symlink_to(proj)
    home_bin = home / ".local" / "bin"
    write(home_bin / "claude", f'#!/bin/sh\necho ran > "{out}/homecopy.ran"\necho "claude 9.9.9"\n', 0o755)
    path_env = f"{tmuxdir}:{t.tools.path_env}"
    flags = ["--test-bin-dir", str(bindir), "--test-home", str(home), "--test-shell", str(shell)]
    parent_extra = {"EXAMPLE_PARENT_MARK": "1"}

    def dry(id_args: list[str], **kw):
        return t.harness(["launch", *id_args, "--project", str(proj), "--dry-run", "--format", "json", *flags], home=home,
                         cwd=str(proj), path=path_env, extra_env=parent_extra, **kw)

    tree0 = tree_digest(root, content=True)
    expect = {
        "claude": ("exec", "launched", [str(bindir / "claude")], "claude"),
        "codex": ("exec", "launched", [str(bindir / "codex")], "codex"),
        "opencode": ("shell_fallback", "binary_not_executable", [], "opencode"),
        "gemini": ("shell_fallback", "binary_missing", [], "gemini"),
        "cursor": ("shell_fallback", "host_only", [], "cursor"),
        "aider": ("shell_fallback", "not_requested", [], "aider"),
    }
    warn_by_id = {}
    for hid, (dec, reason, argv, harness) in expect.items():
        with t.case(f"dry-run {hid}"):
            res = dry([hid])
            d = parse_decision(res)
            if not t.check(res.exit == 0 and d is not None, "exit 0 and one JSON document", reqs="HS-023", result=res):
                continue
            t.eq(js.validate(d, ld)[:5], [], "validates against launch-decision.schema.json", reqs="HS-023", result=res)
            t.eq((d["decision"], d["reason"], d["argv"], d["harness"]), (dec, reason, argv, harness), "decision, reason, argv and harness", reqs=["HS-023", "HS-024", "HS-025", "HS-103"], result=res)
            if dec == "exec":
                t.eq((d["warning"], d["environmentAdded"]), (None, ["AIBOX_AGENT_HARNESS"]), "no warning; one variable added", reqs=["HS-024", "HS-082"], result=res)
            else:
                t.check(isinstance(d["warning"], str) and WARNING.match(d["warning"]) is not None and len(d["warning"]) <= 300,
                        "the warning line has the launcher.warningLine format, at most 300 characters, no path", reqs=["HS-025", "HS-026"], result=res, actual=d.get("warning"))
                warn_by_id[hid] = d["warning"]
                t.eq(d["environmentAdded"], [], "no variable is added for a fallback", reqs="HS-082", result=res)
    for bad in ("NOSUCH", "BAD ID"):
        with t.case(f"dry-run {bad}"):
            res = dry([bad])
            d = parse_decision(res)
            if t.check(res.exit == 0 and d is not None, "exit 0 and one JSON document", reqs="HS-023", result=res):
                t.eq(js.validate(d, ld)[:5], [], "validates", reqs="HS-023", result=res)
                t.eq((d["decision"], d["reason"], d["harness"]), ("shell_fallback", "not_in_catalog", None), "not_in_catalog with harness null", reqs=["HS-023", "HS-017"], result=res)
                t.check(bad.split()[0] not in (d["warning"] or ""), "the id is not echoed in the warning", reqs=["HS-026", "HS-017"], result=res)
    with t.case("dry-run with no id"):
        d = parse_decision(dry([]))
        t.check(d is not None and d["harness"] == "claude" and d["decision"] == "exec", "the first pane (claude) is used", reqs="HS-023", actual=d)
    with t.case("no harnesses section"):
        p2 = make_project(t, "installed-only", name="p2")
        res = t.harness(["launch", "--project", str(p2), "--dry-run", "--format", "json", *flags], home=home, cwd=str(p2), path=path_env)
        d = parse_decision(res)
        if t.check(d is not None, "a decision is printed", reqs=["HS-012", "HS-023"], result=res):
            t.eq((d["decision"], d["reason"], d["harness"]), ("shell_fallback", "no_selection", None), "no_selection with harness null", reqs=["HS-012", "HS-023"], result=res)
            t.eq(js.validate(d, ld)[:5], [], "validates", reqs="HS-023")
    t.eq(tree_digest(root, content=True), tree0, "dry-runs install, download and write nothing (the tree digest is unchanged)", reqs=["HS-018", "HS-023"])

    # real runs
    with t.case("real launch claude"):
        before_env = _stub_env(t, bindir / "claude", out, home, parent_extra)
        res = t.harness(["launch", "claude", "--project", str(proj), *flags], home=home, cwd=str(proj), path=path_env, extra_env=parent_extra)
        t.eq(res.exit, 0, "the pane ends in the shell: exit 0", reqs="HS-024", result=res)
        t.check("STUB-claude-STDOUT" in res.out and "SHELL-STUB" in res.out, "the stub ran with inherited stdout, then the stub shell started", reqs=["HS-024"], result=res)
        t.check(res.out.index("STUB-claude-STDOUT") < res.out.index("SHELL-STUB") if "STUB-claude-STDOUT" in res.out and "SHELL-STUB" in res.out else False, "the harness ran before the shell", reqs="HS-024")
        argc = (out / "claude.argc").read_text().strip() if (out / "claude.argc").exists() else None
        t.eq(argc, "0", "the harness ran with zero arguments", reqs=["HS-024", "HS-027"], result=res)
        names = set((out / "claude.env").read_text().split()) if (out / "claude.env").exists() else set()
        t.eq(sorted(names - before_env), ["AIBOX_AGENT_HARNESS"], "the environment holds the parent's names plus AIBOX_AGENT_HARNESS only", reqs=["HS-024", "HS-082"], result=res)
        t.check("EXAMPLE_PARENT_MARK" in names and not names & {"DOCKER_HOST", "CONTAINER_HOST", "DOCKER_CONFIG"}, "the parent's variables pass; no runtime variable is added", reqs="HS-082")
        cwd = (out / "claude.cwd").read_text().strip() if (out / "claude.cwd").exists() else None
        t.eq(cwd, os.path.realpath(proj), "the current directory is unchanged", reqs=["HS-024", "HS-027"])
        t.check(not (out / "homecopy.ran").exists(), "the file in $HOME/.local/bin was never run", reqs="HS-103")
        t.check(res.err == "" or "harness_exited" not in res.err, "no harness_exited warning for status 0", reqs="HS-024", result=res)
    with t.case("real launch codex"):
        res = t.harness(["launch", "codex", "--project", str(proj), *flags], home=home, cwd=str(proj), path=path_env)
        t.check("aibox-harness: harness_exited harness=codex status=3" in res.err.splitlines(), "the warning line harness_exited harness=codex status=3 is printed", reqs=["HS-024", "HS-026"], result=res)
        t.check("SHELL-STUB" in res.out, "the shell is started after the harness", reqs="HS-024", result=res)
    with t.case("real launch with a fallback"):
        for hid in ("opencode", "gemini"):
            res = t.harness(["launch", hid, "--project", str(proj), *flags], home=home, cwd=str(proj), path=path_env)
            t.eq(res.err.strip(), warn_by_id.get(hid), f"{hid}: exactly the warning line of the dry-run is printed", reqs=["HS-025", "HS-026"], result=res)
            t.check("SHELL-STUB" in res.out and res.exit == 0, f"{hid}: the stub shell started", reqs="HS-025", result=res)
    with t.case("real launch without harnesses"):
        p2 = make_project(t, "installed-only", name="p3")
        res = t.harness(["launch", "--project", str(p2), *flags], home=home, cwd=str(p2), path=path_env)
        t.check("SHELL-STUB" in res.out and "no_selection" in res.err, "no_selection: the shell starts with its warning", reqs=["HS-012", "HS-025"], result=res)
    t.check(not (out / "tmux.called").exists(), "the tmux stub on PATH is never called", reqs="HS-029")

    # probe
    with t.case("plan --probe"):
        res = t.harness(["plan", "--probe", "--project", str(proj), "--format", "json", *flags], home=home, cwd=str(proj), path=path_env)
        d = parse_decision(res)
        if t.check(res.exit == 0 and d is not None, "exit 0", reqs="HS-028", result=res):
            t.eq(js.validate(d, hs)[:5], [], "the probe document validates", reqs="HS-028", result=res)
            t.eq(d.get("probed"), True, "probed is true", reqs="HS-028")
            byid = {h["id"]: h for h in d["harnesses"]}
            t.eq((byid["claude"].get("binaryPresent"), byid["claude"].get("binaryVersionMatches")), (True, True), "claude: present, version matches", reqs=["HS-028", "HS-104"])
            t.eq(byid["opencode"].get("binaryPresent"), False, "opencode: not executable, not present", reqs="HS-028")
            t.eq(byid["gemini"].get("binaryPresent"), False, "gemini: absent", reqs="HS-028")
            t.eq(byid["codex"].get("binaryVersionMatches"), None, "codex: --version exits non-zero: null", reqs="HS-028")
            codes = {(f["code"], f["harness"]) for f in d["findings"]}
            for want in (("home_copy_present", "claude"), ("binary_missing", "gemini"), ("binary_not_executable", "opencode")):
                t.check(want in codes, f"finding {want[0]} for {want[1]}", reqs=["HS-028", "HS-103", "HS-104"], actual=sorted(codes))
            t.check(not (out / "homecopy.ran").exists(), "the home copy was not run by the probe", reqs="HS-103")
            t.check(("binary_version_mismatch", "claude") not in codes, "no version mismatch for the matching stub", reqs="HS-104")
            if not any(os.path.exists(s) for s in RUNTIME_SOCKETS):
                t.eq(d["probe"]["runtimeEndpointVisible"], False, "runtimeEndpointVisible is false", reqs="HS-028")
    with t.case("plan --probe not-installed-cursor-unknown (HS-028, v2)"):
        pc = make_project(t, "not-installed-cursor-unknown", name="pcursor")
        res = t.harness(["plan", "--probe", "--project", str(pc), "--format", "json", *flags], home=home, cwd=str(pc), path=path_env)
        d = None
        try:
            d = res.json()
        except ValueError:
            d = None
        if t.check(res.exit == 0 and isinstance(d, dict), "the probe prints one document", reqs="HS-028", result=res):
            t.eq(js.validate(d, hs)[:5], [], "the probed document validates", reqs="HS-028", result=res)
            rows = {h["id"]: h for h in d["harnesses"]}
            cur = rows.get("cursor", {})
            t.check(cur.get("kind") == "host_only" and "binaryPresent" not in cur and "binaryVersionMatches" not in cur,
                    "the cursor row holds neither binaryPresent nor binaryVersionMatches", reqs=["HS-028", "HS-003"], result=res, actual=sorted(cur))
            cont = [h for h in d["harnesses"] if h.get("kind") == "container"]
            t.check(bool(cont) and all("binaryPresent" in h for h in cont), "every container row holds binaryPresent", reqs="HS-028", result=res)
    with t.case("plan --probe version mismatch"):
        other = make_stubs(root / "bin2", out, claude_version="0.0.1")
        res = t.harness(["plan", "--probe", "--project", str(proj), "--format", "json", "--test-bin-dir", str(other), "--test-home", str(home), "--test-shell", str(shell)],
                        home=home, cwd=str(proj), path=path_env)
        d = parse_decision(res)
        if t.check(d is not None, "a document is printed", reqs="HS-104", result=res):
            codes = {(f["code"], f["harness"]) for f in d["findings"]}
            t.check(("binary_version_mismatch", "claude") in codes, "binary_version_mismatch for claude", reqs="HS-104", result=res)
            byid = {h["id"]: h for h in d["harnesses"]}
            t.eq(byid["claude"].get("binaryVersionMatches"), False, "binaryVersionMatches is false", reqs="HS-104")
    with t.case("plan --probe with DOCKER_HOST set"):
        res = t.harness(["plan", "--probe", "--project", str(proj), "--format", "json", *flags], home=home, cwd=str(proj), path=path_env,
                        extra_env={"DOCKER_HOST": "unix:///nonexistent.sock"})
        d = parse_decision(res)
        if t.check(d is not None, "a document is printed", reqs="HS-028", result=res):
            t.eq(d["probe"]["runtimeEndpointVisible"], True, "runtimeEndpointVisible is true", reqs="HS-028")
            t.check(("runtime_endpoint_visible", None) in {(f["code"], f["harness"]) for f in d["findings"]}, "the runtime_endpoint_visible finding (harness null)", reqs="HS-028", result=res)
            t.check(b"nonexistent" not in res.stdout, "the value of DOCKER_HOST is not echoed", reqs="HS-026", result=res)
    with t.case("launch claude with a home copy"):
        res = t.harness(["launch", "claude", "--project", str(proj), *flags], home=home, cwd=str(proj), path=path_env)
        t.check(not (out / "homecopy.ran").exists(), "$HOME/.local/bin/claude is never run", reqs="HS-103", result=res)
        t.check(not (out / "tmux.called").exists(), "tmux is not called", reqs="HS-029")

    # unreadable state files, as uid 65534
    with t.case("unreadable state files as uid 65534"):
        priv = t.tools.priv
        priv.ensure()
        uhome = t.tmp("uhome")
        for d_ in (".claude", ".config/opencode", ".codex", ".gemini", ".pi", ".local/state/opencode"):
            write(uhome / d_ / "surrogate-login", "stand-in\n")
        priv.own(uhome)
        for d_ in (".claude", ".config/opencode", ".codex", ".gemini", ".pi", ".local/state/opencode"):
            (uhome / d_ / "surrogate-login").chmod(0)
        for q in (t.tmp("uroot"), ):
            priv.own(q)
        priv.own(proj)
        tree1 = tree_digest(uhome)
        for label, args in (("launch --dry-run", ["launch", "claude", "--dry-run", "--format", "json"]),
                            ("plan", ["plan", "--format", "json"]), ("plan --probe", ["plan", "--probe", "--format", "json"])):
            res = t.harness([*args, "--project", str(proj), "--test-bin-dir", str(bindir), "--test-home", str(uhome), "--test-shell", str(shell)],
                            home=uhome, cwd=str(proj), path=path_env, drop=True)
            t.check(res.exit == 0 and parse_decision(res) is not None, f"{label} succeeds with every state file unreadable", reqs=["HS-069", "HS-127"], result=res)
        res = t.harness(["launch", "claude", "--project", str(proj), "--test-bin-dir", str(bindir), "--test-home", str(uhome), "--test-shell", str(shell)],
                        home=uhome, cwd=str(proj), path=path_env, drop=True, extra_env={})
        t.check(res.exit == 0, "a real launch succeeds as uid 65534", reqs=["HS-069", "HS-127"], result=res)
        t.eq(tree_digest(uhome), tree1, "no state file was touched", reqs="HS-069")

    # the shipped binary
    with t.case("shipped aibox-harness"):
        marker = out / "env-shell.ran"
        envshell = write(root / "env-shell", f'#!/bin/sh\necho ran > "{marker}"\nexit 0\n', 0o755)
        realshell = write(root / "real-shell", f'#!/bin/sh\necho REAL-SHELL\necho ran > "{out}/real-shell.ran"\nexit 0\n', 0o755)
        env = {"AIBOX_HARNESS_BIN_DIR": str(bindir), "AIBOX_HARNESS_HOME": str(home), "AIBOX_HARNESS_SHELL": str(envshell), "SHELL": str(realshell)}
        res = t.shipped(["launch", "claude", "--project", str(proj), "--dry-run", "--format", "json"], home=home, cwd=str(proj), extra_env=env)
        d = parse_decision(res)
        if t.check(d is not None and res.exit == 0, "the shipped binary prints a decision", reqs="HS-123", result=res):
            t.check(str(bindir) not in json.dumps(d), "AIBOX_HARNESS_BIN_DIR is ignored: the stub path does not appear", reqs="HS-123", result=res)
            if os.access("/usr/local/bin/claude", os.X_OK):
                t.eq(d["argv"], ["/usr/local/bin/claude"], "binDir is /usr/local/bin", reqs="HS-123", result=res)
            else:
                t.eq((d["decision"], d["reason"]), ("shell_fallback", "binary_missing"), "binDir is /usr/local/bin (claude is absent there, the stub in the environment is not used)", reqs="HS-123", result=res)
        res = t.shipped(["launch", "gemini", "--project", str(proj)], home=home, cwd=str(proj), extra_env=env)
        t.check((out / "real-shell.ran").exists() and not marker.exists(), "AIBOX_HARNESS_SHELL is ignored: the real shell ($SHELL) starts", reqs="HS-123", result=res)
        for flag in ("--test-bin-dir", "--test-home", "--test-shell"):
            r = t.shipped(["launch", "claude", "--project", str(proj), "--dry-run", flag, str(bindir)], home=home, cwd=str(proj))
            t.eq(r.exit, 2, f"the shipped binary rejects {flag} as an unknown option with exit 2", reqs=["HS-123", "HS-127"], result=r)
        r = t.shipped(["plan", "--project", str(proj), "--format", "json", "--test-home", str(home)], home=home, cwd=str(proj))
        t.eq(r.exit, 2, "plan also rejects --test-home", reqs="HS-123", result=r)


def _stub_env(t: T, stub: Path, out: Path, home: Path, extra: dict[str, str]) -> set[str]:
    """The environment names a stub sees when it is started directly with the same parent environment."""
    env = base_env(home, f"{t.tools.path_env}", extra)
    # a one-line probe that prints the names the shell passes to a child
    cp = run(["/bin/sh", "-c", "env"], env=env, cwd=str(home))
    return {ln.split("=", 1)[0] for ln in cp.out.splitlines() if "=" in ln}
