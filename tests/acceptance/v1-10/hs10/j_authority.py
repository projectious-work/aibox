"""J-HS-09: no authority, no network, no deletion, no registration of aibox."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from .build import go_list_deps
from .core import MissingInput, T, journey, run, tree_digest, write
from .j_docs import PAGES_DIR, code_fence_violations
from .j_launch import make_stubs, stub_script
from .j_merge import added_permission_keys, merge_args, result_doc, find_file
from .j_plan import INSPECT, harness_state, make_project
from .j_schemas import PLAN_CASES
from .merge_model import installed_definition, put_definition, targets

FORBIDDEN_PKG = [r"^net$", r"^net/(http|rpc|smtp|mail|textproto)\b", r"^crypto/(tls|x509|rsa|ecdsa|ed25519|ecdh|dsa)\b",
                 r"golang\.org/x/crypto", r"golang\.org/x/net", r"docker", r"moby", r"containerd", r"tmux", r"podman"]
SEARCH_PATTERNS = ["rm -rf", "rm -r -f", "rm -fr", "volume rm", "chown", "docker.sock", "--privileged"]  # SD-7 (v2): respellings included
OPEN_OK = ("/proc/", "/sys/", "/dev/", "/usr/lib/", "/lib/", "/lib64/", "/usr/lib64/", "/etc/ld.so", "/etc/localtime",
           "/etc/passwd", "/etc/nsswitch.conf", "/etc/group", "/usr/share/zoneinfo/")


def template_lines(repo: Path, name: str) -> set[str]:
    """R27: the lines of the frozen native-starters template files with this name."""
    out: set[str] = set()
    for tpl in (repo / "templates" / "src").glob(f"*/.devcontainer/{name}"):
        out |= {ln.strip() for ln in tpl.read_text(errors="replace").splitlines()}
    return out


def starter_exclusions(repo: Path, p: Path, text: str, pat: str) -> bool:
    """True when every line holding the pattern also occurs in the frozen starter template of the same name."""
    lines = [ln.strip() for ln in text.splitlines() if pat in ln]
    known = template_lines(repo, p.name)
    return bool(lines) and all(ln in known for ln in lines)


# SD-7 (normative in v2; R33): the only lines of this version that remove paths; each removes a path the script created or registered
# (its temporary directory, the apt lists, af_cleanup_path arguments, the private prefix of ai/pi), never state
# (HS-064). The pairs are file suffix plus exact text; a pattern is never allowed.
ALLOWED_RM = {
    ("lib/aibox-feature.sh", 'rm -rf "$af_path"'),
    ("lib/aibox-feature.sh", 'rm -rf "$AF_APT_LISTS"/*'),
    ("lib/aibox-feature.sh", 'rm -rf "$AF_TMP"'),
    ("ai/pi/install.sh", 'rm -rf "$prefix"'),
}
GO_PACKAGES = ["internal/harnessmerge", "internal/harnesslaunch", "internal/harnessstate"]
GO_PATTERNS = ["os.RemoveAll"]  # R34: deleting a tree; os.Remove of an owned file and the owner-preserving chown of a rewrite are specified


def allowed_line(rel: str, line: str, allowed=ALLOWED_RM) -> bool:
    return any(rel.endswith(f) and line.strip() == text for f, text in allowed)


def allowed_hits(rel: str, text: str, patterns: list[str], allowed=ALLOWED_RM) -> list[str]:
    """The lines that matched a pattern and were allowed by the exact file-plus-text list (recorded as evidence)."""
    return [f"{rel}:{n}: {ln.strip()}" for n, ln in enumerate(text.splitlines(), 1)
            if any(pat in ln for pat in patterns) and allowed_line(rel, ln, allowed)]


def pattern_hits(rel: str, text: str, patterns: list[str], allowed=ALLOWED_RM) -> list[str]:
    """Lines holding a pattern, except the exactly listed file-plus-text pairs."""
    return [f"{rel}:{n}: {pat}" for n, ln in enumerate(text.splitlines(), 1) for pat in patterns
            if pat in ln and not allowed_line(rel, ln, allowed)]


def forbidden_packages(deps: list[str]) -> list[str]:
    return [d for d in deps if any(re.search(p, d) for p in FORBIDDEN_PKG)]


def trace_problems(trace: str, allowed_prefixes: list[str]) -> list[str]:
    """Opens outside the allowed locations, and connect/socket calls to non-local addresses."""
    probs = []
    for ln in trace.splitlines():
        m = re.search(r'\b(?:openat|open)\((?:AT_FDCWD, )?"([^"]+)"', ln)
        if m and "ENOENT" not in ln:
            p = m.group(1)
            if not (p.startswith(OPEN_OK) or any(p.startswith(a) for a in allowed_prefixes) or not p.startswith("/")):
                probs.append(f"open {p}")
        if re.search(r"\bsocket\(AF_(INET|INET6)\b", ln) or re.search(r"\bconnect\(.*sa_family=AF_INET6?, .*sin6?_addr", ln):
            addr = re.search(r'inet_addr\("([^"]+)"\)|inet_pton\(AF_INET6, "([^"]+)"', ln)
            host = (addr.group(1) or addr.group(2)) if addr else ""
            if host not in ("127.0.0.1", "::1"):
                probs.append(f"network {ln.strip()[:80]}")
    return probs


@journey("J-HS-09", ["HS-018", "HS-064", "HS-065", "HS-080", "HS-084", "HS-055", "HS-057", "HS-120"])
def j_hs_09(t: T) -> None:
    c = t.c
    repo = c.repo
    # (a) authority
    for case in [x for x in PLAN_CASES if x != "sensitive-request"]:
        with t.case(f"(a) {case}"):
            proj = make_project(t, case)
            res = t.aibox([*INSPECT, "--project", str(proj)], home=t.tmp("h"))
            st = harness_state(res)
            if t.check(st is not None, "inspect gives harnessState", reqs="HS-080", result=res):
                t.eq(st["authority"], {"sensitiveRequestCount": 0, "kinds": []}, "authority.sensitiveRequestCount is 0", reqs="HS-080", result=res)
    ex = repo / "examples" / "harnesses"
    with t.case("(a) examples/harnesses"):
        if not ex.is_dir():
            t.missing("examples/harnesses", "the V1-10 example", reqs="HS-080")
        else:
            res = t.aibox([*INSPECT, "--project", str(ex)], home=t.tmp("h"))
            st = harness_state(res)
            if t.check(st is not None, "inspect gives harnessState", reqs="HS-080", result=res):
                t.eq(st["authority"]["sensitiveRequestCount"], 0, "the example has sensitiveRequestCount 0", reqs="HS-080", result=res)
    # (b) dependencies
    with t.case("(b) go list -deps"):
        res, deps = go_list_deps(t.tools.go, repo, t.tmp("golist"))
        if t.check(res.exit == 0 and bool(deps), "go list -deps ./cmd/aibox-harness succeeds", reqs="HS-084", result=res):
            t.eq(forbidden_packages(deps), [], "no network, Docker, tmux or cryptography package", reqs=["HS-084", "A4"])
    # (c) every command with no network
    stubs_out = t.tmp("c-out")
    stubs_out.chmod(0o777)
    root = t.tmp("c")
    shell = write(root / "shell", "#!/bin/sh\necho SHELL\n", 0o755)
    bindir = make_stubs(root / "bin", stubs_out)
    home = root / "home"
    write(home / ".local" / "bin" / "claude", "#!/bin/sh\nexit 0\n", 0o755)
    proj = make_project(t, "ordered", name="cproj")
    mergeproj = t.tmp("cmerge")
    put_definition(mergeproj, installed_definition("claude"))
    src = c.path("fixtures/merge/source-aibox.json")
    tflags = ["--test-bin-dir", str(bindir), "--test-home", str(home), "--test-shell", str(shell)]
    commands = {
        "--version": ["--version"],
        "plan": ["plan", "--project", str(proj), "--format", "json"],
        "plan --probe": ["plan", "--probe", "--project", str(proj), "--format", "json", *tflags],
        "launch --dry-run": ["launch", "claude", "--project", str(proj), "--dry-run", "--format", "json", *tflags],
        "launch": ["launch", "codex", "--project", str(proj), *tflags],
        "merge": merge_args(mergeproj, [src], ["claude"], "mcp"),
    }
    unshare = shutil.which("unshare")
    strace = shutil.which("strace")
    method = None
    if unshare and run([unshare, "-rn", "true"], env={"PATH": "/usr/bin:/bin"}, cwd="/").exit == 0:
        method = "unshare"
    elif strace:
        method = "strace"
    if method is None:
        t.missing("unshare -rn or strace", "a network namespace or a syscall trace is needed to show that no command opens a connection", reqs="HS-084")
    else:
        t.note(f"network method: {method}; open trace: {'strace' if strace else 'not available'}")
        for label, args in commands.items():
            with t.case(f"(c) {label}"):
                env = t.env(home, {})
                allowed = [str(proj), str(mergeproj), str(bindir), str(home / ".local" / "bin"), str(shell), str(src), str(home), str(root), str(t.tools.work)]
                if method == "unshare":
                    argv = [unshare, "-rn", t.tools.harness_test, *args]
                    res = run(argv, env=env, cwd=str(proj))
                    t.check(res.exit == 0, "the command succeeds in a network namespace without interfaces", reqs="HS-084", result=res)
                    if strace:
                        tr = root / f"trace-{label.replace(' ', '_')}.txt"
                        res2 = run([unshare, "-rn", strace, "-f", "-qq", "-e", "trace=openat,open,connect,socket", "-o", str(tr), t.tools.harness_test, *args], env=env, cwd=str(proj))
                        if tr.exists():
                            t.eq(trace_problems(tr.read_text(errors="replace"), allowed)[:6], [], "the trace shows no open outside the project, binDir, $HOME/.local/bin and the shell", reqs=["HS-084", "HS-120"])
                else:
                    tr = root / f"trace-{label.replace(' ', '_')}.txt"
                    res = run([strace, "-f", "-qq", "-e", "trace=openat,open,connect,socket", "-o", str(tr), t.tools.harness_test, *args], env=env, cwd=str(proj))
                    t.check(res.exit == 0, "the command succeeds", reqs="HS-084", result=res)
                    if tr.exists():
                        t.eq(trace_problems(tr.read_text(errors="replace"), allowed)[:6], [], "the trace holds no connect or socket call to a non-local address and no open outside the allowed paths", reqs=["HS-084", "HS-120"])
    # (d) deletion and authority strings in the product's scripts, Features and docs
    hits = []
    scope = [repo / "features/src/workspace/runtime", repo / "features/src/ai/pi", repo / "examples/harnesses", repo / "cmd/aibox-harness"]
    for base in scope:
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file() and p.suffix in (".sh", ".json", ".md", ".go", ".yaml", ".yml", "") and p.stat().st_size < 2_000_000:
                txt = p.read_text(errors="replace")
                rel = str(p.relative_to(repo))
                starter = base.name == "harnesses" and p.parent.name == ".devcontainer"
                for pat in SEARCH_PATTERNS:
                    if pat in txt and starter and starter_exclusions(repo, p, txt, pat):
                        t.note(f"excluded: {rel} holds {pat!r} only in lines of the frozen starter template")
                        continue
                    hits += pattern_hits(rel, txt, [pat])
                for ok in allowed_hits(rel, txt, SEARCH_PATTERNS):
                    t.note(f"allowed by SD-7 (file and exact text): {ok}")
    for pkg in GO_PACKAGES:  # N-12
        base = repo / pkg
        if base.is_dir():
            for p in base.rglob("*.go"):
                if not p.name.endswith("_test.go"):
                    hits += pattern_hits(str(p.relative_to(repo)), p.read_text(errors="replace"), GO_PATTERNS)
    docdir = repo / PAGES_DIR
    if docdir.is_dir():
        for p in sorted(docdir.glob("*.md")):
            hits += [f"{p.relative_to(repo)}: {h}" for h in code_fence_violations(p.read_text(), SEARCH_PATTERNS)]
    t.eq(hits, [], "no script, Feature or doc of this version holds rm -rf, volume rm, chown, docker.sock or --privileged outside native cleanup fences", reqs=["HS-064", "HS-065", "HS-080"])
    # (e) operator endpoint and permissions, in every MCP target
    opsrc = c.path("fixtures/merge/source-operator-endpoint.json")
    extra = write(t.tmp("opsrc") / "source-more.json", json.dumps({
        "schemaVersion": "aibox.managed-entries/v1", "owner": "aibox", "mcpServers": [
            {"name": "bare", "command": "aibox", "args": ["mcp", "serve"]},
            {"name": "deep", "command": "/opt/tools/bin/aibox", "args": []},
            {"name": "fine", "command": "/usr/local/bin/notes-mcp", "args": []}]}))
    for (h, kind), tg in targets(c).items():
        if kind != "mcp":
            continue
        with t.case(f"(e) {h}"):
            proj, home = t.tmp("e"), t.tmp("e-home")
            put_definition(proj, installed_definition(h))
            res = t.harness(merge_args(proj, [opsrc, extra], [h], "mcp"), home=home)
            doc = result_doc(res)
            if t.check(res.exit == 0 and doc is not None, "exit 0", reqs="HS-055", result=res):
                f = find_file(doc, h, "mcp")
                skipped = {e["name"] for e in (f or {}).get("entries", []) if e["reason"] == "operator_endpoint"}
                t.eq(sorted(skipped), ["bare", "deep", "operator"], "the entries whose command is aibox are skipped with operator_endpoint", reqs="HS-055", result=res)
            cmds = []
            for p in proj.rglob("*"):
                if p.is_file() and p.name != "devcontainer.json":
                    cmds += re.findall(r'"command"\s*:\s*"([^"]*)"', p.read_text()) + re.findall(r'^command\s*=\s*"([^"]*)"', p.read_text(), re.M)
            t.check(not any(os.path.basename(x.rstrip("/")) == "aibox" for x in cmds), "no file holds an entry whose command is aibox", reqs=["HS-055", "A6"], actual=cmds)
            for p in proj.rglob("*"):
                if p.is_file() and p.suffix == ".json" and p.name != "devcontainer.json":
                    t.eq(added_permission_keys({}, json.loads(p.read_text())), [], f"{p.name}: no permission member is written", reqs="HS-057")
    # untrusted input: nothing from the project is executed
    with t.case("(f) a project that holds commands"):
        proj, home = t.tmp("f"), t.tmp("f-home")
        marker = t.tmp("fmark") / "ran"
        doc = installed_definition("claude")
        for k in ("initializeCommand", "onCreateCommand", "postCreateCommand", "postStartCommand", "postAttachCommand"):
            doc[k] = f"touch {marker}"
        doc["features"]["ghcr.io/projectious-work/aibox-features/ai/claude:1"] = {"version": f"$(touch {marker})"}
        put_definition(proj, doc)
        write(proj / ".mcp.json", json.dumps({"mcpServers": {"x": {"command": "sh", "args": ["-c", f"touch {marker}"]}}}))
        for args in ([*INSPECT, "--project", str(proj)],):
            t.aibox(args, home=home)
        t.harness(["plan", "--project", str(proj), "--format", "json"], home=home)
        t.harness(["launch", "claude", "--project", str(proj), "--dry-run", "--format", "json"], home=home)
        t.harness(merge_args(proj, [src], ["claude"], "mcp"), home=home)
        t.check(not marker.exists(), "nothing from the project definition or native files was executed", reqs="HS-120")
