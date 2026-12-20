"""J-SB-08 to J-SB-11: Feature delivery, confinement and bounds, keys and snippet, documentation."""
from __future__ import annotations

import hashlib
import json
import shutil
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

from .j_offline import ALLOWED_SGR, SRC, jsonc
from .lib import (FEATURE_VERSION, FX, I, NOW, REPO, SEAM, SPEC_REL, Box, Pty, T, canary_forms, fx, journey, listing_text, poll,
                  ref, row, run, scan_dir, schema_errors, sha256_bytes, sha256_file, tmux_cmd, tree_files, write)

FEAT_DIR = "features/src/workspace/sidebar"
FORBIDDEN_META = ["mounts", "privileged", "capAdd", "securityOpt", "init", "entrypoint", "onCreateCommand", "postCreateCommand", "postStartCommand",
                  "postAttachCommand", "updateContentCommand", "initializeCommand", "containerEnv"]
SEAM_NAMES = [v for v in SEAM.values()]


def feature_json(repo: Path) -> dict:
    return json.loads((repo / FEAT_DIR / "devcontainer-feature.json").read_text(encoding="utf-8"))


class Root:
    """A fake container root and the package of the Feature for one architecture."""

    def __init__(self, t: T, name: str, arch: str):
        self.t, self.arch = t, arch
        self.root = t.tmp(f"{name}-root")
        write(self.root / "etc" / "os-release", 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\nVERSION_ID="13"\n')
        self.fakes = t.tmp(f"{name}-fakes")
        write(self.fakes / "dpkg", f"#!/bin/sh\n[ \"$1\" = --print-architecture ] && echo {arch} && exit 0\nexit 0\n", 0o755)
        write(self.fakes / "uname", f"#!/bin/sh\n[ \"$1\" = -m ] && echo {'x86_64' if arch == 'amd64' else 'aarch64'} && exit 0\nexec /usr/bin/uname \"$@\"\n", 0o755)
        self.package = None

    def build_package(self, pins: bytes | None = None, tamper: bool = False) -> Path:
        t, repo = self.t, self.t.tools.repo
        pkg = t.tmp("pkg")
        src = repo / FEAT_DIR
        for p in src.rglob("*"):
            if p.is_file():
                rel = p.relative_to(src)
                write(pkg / rel, p.read_bytes(), stat.S_IMODE(p.stat().st_mode))
        exe = Path(t.tools.sidebar_release).read_bytes()
        for a in ("amd64", "arm64"):
            write(pkg / "bin" / f"aibox-sidebar-linux-{a}", exe + a.encode(), 0o755)
        write(pkg / "snippet" / "sidebar.tmux.conf", (FX / "snippet" / "sidebar.tmux.conf").read_bytes())
        if pins is not None:
            write(pkg / "pins.json", pins)
        files = sorted(p for p in pkg.rglob("*") if p.is_file() and p.name != "SHA256SUMS" and (p.parent.name in ("bin", "snippet") or p.name == "pins.json"))
        write(pkg / "SHA256SUMS", "".join(f"{sha256_file(p)}  {p.relative_to(pkg)}\n" for p in files))
        if tamper:
            with open(pkg / "bin" / f"aibox-sidebar-linux-{self.arch}", "ab") as fh:
                fh.write(b"x")
        self.package = pkg
        return pkg

    def install(self) -> object:
        env = {"PATH": f"{self.fakes}:/usr/bin:/bin", "HOME": str(self.t.tmp("ih")), "AIBOX_FEATURE_ROOT": str(self.root), "VERSION": FEATURE_VERSION}
        return run(["sh", str(self.package / "install.sh")], env=env, cwd=self.package, timeout=120)


@journey("J-SB-08", "offline", ["SB-001", "SB-003", "SB-004", "SB-005", "SB-006", "SB-007", "SB-038", "SB-106", "SB-111"])
def j08(t: T):
    repo = t.tools.repo
    src = repo / FEAT_DIR
    with t.case("static checks of the Feature source"):
        for n in ("devcontainer-feature.json", "install.sh", "pins.json", "lib"):
            if not (src / n).exists():
                t.missing(f"{FEAT_DIR}/{n}", reqs="SB-003")
        fj = feature_json(repo)
        t.eq(sorted(fj.get("options", {})), ["version"], "the Feature declares only the option version", reqs="SB-003")
        t.check(not fj.get("dependsOn") and not fj.get("requires"), "no dependsOn and no requires", reqs="SB-004")
        ia = fj.get("installsAfter", [])
        t.check(any(x.endswith("workspace/runtime") for x in ia) and any(x.endswith("workspace/terminal") for x in ia), "installsAfter holds workspace/runtime and workspace/terminal", reqs="SB-004", actual=ia)
        t.eq([k for k in FORBIDDEN_META if k in fj], [], "no forbidden metadata", reqs="SB-005")
        body = (src / "install.sh").read_text(encoding="utf-8") + "".join(p.read_text(errors="replace") for p in (src / "lib").rglob("*") if p.is_file())
        t.check("SHA256SUMS" in body and "AIBOX_FEATURE_VERIFICATION_FAILED" in body, "install.sh verifies SHA256SUMS and names AIBOX_FEATURE_VERIFICATION_FAILED", reqs=["SB-005", "SB-006"])
        # R-COMMENTS: a comment that says "installs no profile.d file" is not a profile.d file; only code lines are searched
        code = "\n".join(ln for ln in body.splitlines() if not ln.lstrip().startswith("#"))
        t.check("profile.d" not in code, "no profile.d file", reqs="SB-005")
        pins = json.loads((src / "pins.json").read_text())
        t.eq(schema_errors("pins", pins, repo), [], "pins.json validates against the pins schema", reqs=["SB-006", "SB-038"])
        t.eq([s["name"] for s in pins.get("sources", [])], sorted(I["sources"]), "one pins entry per source", reqs="SB-006")
        t.check(not (src / "profile.d").exists(), "no profile.d directory", reqs="SB-005")
    for arch in ("amd64", "arm64"):
        cases = {"draft": (json.dumps(fx("delivery/pins.draft.json")).encode(), False, True), "verified-example": (json.dumps(fx("delivery/pins.verified-example.json")).encode(), False, True),
                 "malformed": (b"{not json", False, False), "missing-entry": (json.dumps({"schemaVersion": "aibox.sidebar-pins/v1", "sources": []}).encode(), False, False),
                 "extra-entry": (json.dumps(fx("delivery/invalid/pins-foreign-source.json")).encode(), False, False),
                 "changed-byte": (json.dumps(fx("delivery/pins.draft.json")).encode(), True, False)}
        for cname, (pins_b, tamper, ok) in cases.items():
            with t.case(f"install {arch} {cname}"):
                root = Root(t, cname, arch)
                before = tree_files(root.root)
                t.check(not any((root.root / p).exists() for p in ("usr/local/bin/aibox-sidebar", "usr/local/share/aibox/sidebar")), "without the Feature none of the installed paths exists", reqs="SB-003")
                root.build_package(pins_b, tamper)
                r = root.install()
                if ok:
                    t.check(r.exit == 0, "the install succeeds", reqs=["SB-005", "SB-006", "SB-038"], result=r)
                    after = tree_files(root.root)
                    new = sorted(k for k in after if k not in before and after[k][0] == "f")
                    # R-FRAMEWORK-STATE (SD-11): the Feature framework (docs/product/v1/08-native-artifacts.md, lib/aibox-feature.sh af_finish) records the
                    # installed version at var/lib/aibox-features/<id>/version for every aibox Feature; the contract list does not name it. That one file
                    # is accepted, and nothing else below var/lib; the rest of the list stays exact.
                    fw = "var/lib/aibox-features/workspace/sidebar/version"
                    t.check(fw in new, "the framework records the installed version (and only that file below var/lib)", reqs="SB-005")
                    new = [k for k in new if k != fw]
                    ver = FEATURE_VERSION
                    want = sorted(["usr/local/bin/aibox-sidebar", "usr/local/share/aibox/sidebar/feature.json", f"usr/local/share/aibox/{ver}/sidebar/pins.json",
                                   f"usr/local/share/aibox/{ver}/sidebar/sidebar.tmux.conf", "usr/local/share/aibox/sidebar/sidebar.tmux.conf"])
                    t.eq(new, want, "the install writes exactly the paths of delivery.feature.installs", reqs=["SB-003", "SB-005"])
                    from .j_extra import ownership_case
                    ownership_case(t, root.root)
                    t.check(after.get("usr/local/bin/aibox-sidebar", ("",) * 4)[1] == 0o755, "the executable has mode 0755", reqs="SB-005")
                    for rel in want[1:]:
                        if rel in after:
                            t.check(after[rel][1] in (0o644, 0o444), f"{rel} is world-readable and not writable by others", reqs="SB-005", actual=oct(after[rel][1]))
                    mp = root.root / "usr/local/share/aibox/sidebar/feature.json"
                    if mp.exists():
                        m = json.loads(mp.read_text())
                        t.eq(schema_errors("feature-marker", m, repo), [], "the marker validates", reqs="SB-005")
                        t.check(any(i["name"] == SRC and i["kind"] == "provider-source" for i in m["items"]), "the marker lists the provider source", reqs="SB-005")
                    t.eq(sha256_file(root.root / "usr/local/bin/aibox-sidebar") if (root.root / "usr/local/bin/aibox-sidebar").exists() else None,
                         sha256_file(root.package / "bin" / f"aibox-sidebar-linux-{arch}"), "the installed executable is the one of this architecture", reqs="SB-005")
                    if cname == "draft":
                        t.eq(json.loads((root.root / f"usr/local/share/aibox/{ver}/sidebar/pins.json").read_text())["sources"][0]["metrics"], {"context": "unverified", "fiveHour": "unverified", "weekly": "unverified"},
                             "an unverified entry installs and leaves the source unqualified", reqs="SB-038")
                else:
                    t.check(r.exit != 0 and "AIBOX_FEATURE_VERIFICATION_FAILED" in (r.out + r.err), "the build fails with AIBOX_FEATURE_VERIFICATION_FAILED", reqs=["SB-006"], result=r)
                    t.eq(tree_files(root.root), before, "nothing was changed before the failure", reqs="SB-006")
    with t.case("reproducible build and the test seams"):
        go = t.tools.go
        if not go:
            t.missing("go", "the journey builds the release binary twice and with the tag sbtest", reqs=["SB-111", "SB-003"])
        else:
            out = t.tmp("build")
            digests = {}
            for arch in ("amd64", "arm64"):
                for n in (1, 2):
                    env = {"PATH": os.path.dirname(go) + ":/usr/bin:/bin", "HOME": str(t.tmp("gh")), "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch, "GOFLAGS": "-buildvcs=false",
                           "GOCACHE": os.environ.get("GOCACHE", str(t.tmp("gc"))), "GOMODCACHE": os.environ.get("GOMODCACHE", str(t.tmp("gm"))), "GOTOOLCHAIN": "local"}
                    r = run([go, "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out / f"rel-{arch}-{n}"), "./cmd/aibox-sidebar"], env=env, cwd=repo, timeout=600)
                    t.check(r.exit == 0, f"go build {arch} #{n}", reqs="SB-111", result=r)
                    if r.exit == 0:
                        digests.setdefault(arch, []).append(sha256_file(out / f"rel-{arch}-{n}"))
                if len(digests.get(arch, [])) == 2:
                    t.check(digests[arch][0] == digests[arch][1], f"two builds give one SHA-256 for {arch}", reqs="SB-111")
    with t.case("the release binary has none of the seams"):
        b = Box(t, release=True)
        data = Path(b.exe).resolve().read_bytes()
        t.check(not [n for n in SEAM_NAMES if n.encode() in data], "no seam name is in the release binary", reqs="SB-111", actual=[n for n in SEAM_NAMES if n.encode() in data])
        b.set_listing([row()])
        for n in SEAM_NAMES:
            r = b.run(["once", "--format", "json"], extra={n: "x"}, stub=False)
            t.check(r.exit == 2 and "usage_error" in r.err, f"once refuses {n} with usage_error", reqs=["SB-007", "SB-111"], result=r)
        r = b.run(["open", "--window", "@1"], extra={"AIBOX_TEST_SB_NOW": "1"}, stub=False)
        t.check(r.exit == 2, "open refuses an AIBOX_TEST_ name", reqs="SB-007", result=r)
        r = b.run(["ingest", "--source", SRC], stdin=b"{}", extra={"AIBOX_TEST_SB_NOW": "1", "AIBOX_TEST_ANY": "1"}, stub=False)
        t.check(r.exit == 0 and not r.stdout and not r.stderr, "ingest ignores it, exits 0 and prints nothing", reqs=["SB-007", "SB-040"], result=r)
        t.check(any(e.get("event") == "sidebar.refused" and (e.get("fields") or {}).get("code") == "usage_error" for e in b.log_events()), "ingest logs sidebar.refused usage_error", reqs="SB-007")
        r = b.run(["once", "--format", "json"], stub=False)
        t.check(r.exit in (0, 4), "the release binary runs without a seam (tmux may be absent)", reqs="SB-111", result=r)
    with t.case("the example selects the Feature and enables the sidebar"):
        p = repo / "examples/customized/.devcontainer/devcontainer.json"
        raw = p.read_text(encoding="utf-8")
        d = jsonc(raw)
        t.check(any(k.endswith("workspace/sidebar") or "workspace/sidebar" in k for k in d.get("features", {})), "features select workspace/sidebar", reqs="SB-106")
        t.check(d.get("customizations", {}).get("aibox", {}).get("workspace", {}).get("sidebar", {}).get("enabled") is True, "workspace.sidebar.enabled is true", reqs="SB-106")
        t.check("docs/workspace/sidebar/" in raw, "a comment names docs/workspace/sidebar/", reqs="SB-106")
        wc = json.loads((repo / "docs/specs/workspace-customization/v1/schemas/customization.schema.json").read_text())
        from .lib import jschema
        t.eq(jschema.validate(d["customizations"]["aibox"], wc, repo)[:3], [], "customizations.aibox is valid against workspace-customization@v1", reqs="SB-106")
        t.note("the terminal and theme journeys on the changed example run with tests/acceptance/v1-11 and v1-12")


# ============================================================================================================ J-SB-09
def strace_run(t: T, b: Box, args, *, stdin=None, extra=None, timeout=60):
    out = b.root / f"strace-{len(list(b.root.glob('strace-*')))}.txt"
    env = b.env(extra)
    argv = [t.tools.strace, "-f", "-qq", "-e", "trace=network,execve,openat,open,creat,unlink,unlinkat,rename,renameat,renameat2", "-o", str(out), "--", b.exe, *args]
    r = run(argv, env=env, cwd=b.project, stdin=stdin, timeout=timeout)
    return r, (out.read_text(errors="replace") if out.exists() else "")


@journey("J-SB-09", "offline", ["SB-002", "SB-009", "SB-010", "SB-024", "SB-032", "SB-042", "SB-044", "SB-111", "SB-116"])
def j09(t: T):
    repo = t.tools.repo
    with t.case("dependencies and sources"):
        if not t.tools.go:
            t.missing("go", "go list -deps ./cmd/aibox-sidebar", reqs="SB-009")
        else:
            env = {"PATH": os.path.dirname(t.tools.go) + ":/usr/bin:/bin", "HOME": str(t.tmp("gh")), "GOFLAGS": "-buildvcs=false", "GOTOOLCHAIN": "local", "CGO_ENABLED": "0",
                   "GOCACHE": os.environ.get("GOCACHE", str(t.tmp("gc"))), "GOMODCACHE": os.environ.get("GOMODCACHE", str(t.tmp("gm")))}
            r = run([t.tools.go, "list", "-deps", "./cmd/aibox-sidebar"], env=env, cwd=repo, timeout=300)
            t.check(r.exit == 0, "go list -deps succeeds", reqs="SB-009", result=r)
            deps = set(r.out.split())
            t.eq(sorted(deps & set(I["imports"]["forbiddenPackages"])), [], "none of imports.forbiddenPackages is a dependency", reqs="SB-009")
        srcs = [p for d in ("cmd/aibox-sidebar", "internal/sidebar") for p in (repo / d).rglob("*.go") if not p.name.endswith("_test.go")]
        t.check(bool(srcs), "the sources of the command exist", reqs="SB-009")
        for p in srcs:
            text = p.read_text(errors="replace")
            for m in re.finditer(r"exec\.Command(?:Context)?\((?:[^,()]*,\s*)?\"([^\"]+)\"", text):
                t.check(m.group(1) == "tmux", f"{p.relative_to(repo)} starts no program but tmux", reqs="SB-009", actual=m.group(1))
            t.check(not re.search(r'"/bin/(ba)?sh"|"(ba)?sh",\s*"-c"', text), f"{p.relative_to(repo)} starts no shell", reqs="SB-009")
            t.check(not re.search(r'"net/http"|"crypto/tls"|\bnet\.Dial|\bnet\.Listen', text), f"{p.relative_to(repo)} imports no network package", reqs="SB-009")
    if not t.tools.strace:
        t.missing("strace", "no AF_INET or AF_INET6 socket may be created (premise U6)", reqs="SB-009")
        return
    canaries = fx("secrets/canaries.json")["canaries"] + t.tools.canaries
    forms = canary_forms(canaries)
    b = Box(t)
    b.enable()
    b.set_listing([row(pane="%1", harness="claude", state="question", message="Allow Bash?"), row(pane="%2", harness="codex", command="codex", state="working")])
    never = {"home/.config/tmux/user.conf": "x", "home/.config/tmux/tmux.conf": "y", "project/AGENTS.md": "agents", "home/.claude/settings.json": canaries[0], "home/.claude/.credentials.json": canaries[1],
             "home/.codex/auth.json": canaries[0], "home/.gemini/oauth.json": canaries[1], "home/.config/gh/hosts.yml": canaries[0], "home/.netrc": canaries[1], "home/.aws/credentials": canaries[0],
             "home/.ssh/id_ed25519": canaries[1], "project/generation/x": "g"}
    for rel, val in never.items():
        write(b.root / rel, val)
    before = tree_files(b.root / "home" / ".config"), {r_: (sha256_file(b.root / r_), (b.root / r_).stat().st_mode, (b.root / r_).stat().st_uid) for r_ in never}
    sc = {"home/.claude", "home/.codex", "home/.gemini", "home/.config/gh", "home/.netrc", "home/.aws", "home/.ssh"}
    secrets_env = {"ANTHROPIC_API_KEY": canaries[0], "OPENAI_API_KEY": canaries[1], "GH_TOKEN": canaries[0], "AWS_SECRET_ACCESS_KEY": canaries[1]}
    plan = [("once-json", ["once", "--format", "json"], None), ("once-text", ["once", "--format", "text", "--width", "30"], None), ("open", ["open", "--window", "@1"], None),
            ("open-auto", ["open", "--auto", "--window", "@1"], None), ("close", ["close", "--window", "@1"], None), ("toggle", ["toggle", "--window", "@1"], None),
            ("collapse", ["collapse", "--window", "@1"], None), ("expand", ["expand", "--window", "@1"], None), ("fold", ["fold", "--window", "@1"], None),
            ("ingest", ["ingest", "--source", SRC], json.dumps(fx("ingest/cases.json")["cases"][0]["payload"]).encode())]
    allowed_exec = {"tmux", "tmux-stub", os.path.basename(b.exe)} | set(t.tools.allow_exec) | {os.path.basename(os.path.realpath(b.exe))}
    for label, args, stdin in plan:
        with t.case(label):
            t0 = time.monotonic()
            r, tr = strace_run(t, b, args, stdin=stdin, extra={**secrets_env, "TMUX": "/tmp/s,4242,0", "TMUX_PANE": "%1"})
            dt = time.monotonic() - t0
            t.check(r.exit in (0, 3), "the command ran", reqs="SB-009", result=r, actual=r.exit)
            t.check(dt < 8 if label == "once-json" else True, "once finishes promptly", reqs="SB-009", actual=round(dt, 2))
            t.eq([l for l in tr.splitlines() if re.search(r"AF_INET6?\b", l)], [], "no AF_INET or AF_INET6 socket", reqs="SB-009")
            execs = {os.path.basename(m) for m in re.findall(r'execve\("([^"]+)"', tr)}
            t.check(execs <= allowed_exec, "the only program started is tmux", reqs="SB-009", actual=sorted(execs - allowed_exec))
            opens = re.findall(r'(?:openat|open|creat)\([^"]*"([^"]+)"([^)]*)\)', tr)
            for path, flags in opens:
                t.check(not any(f"/{s}" in path or path.endswith(s.split("/")[-1]) and s in path for s in sc) and "/.netrc" not in path, f"{path} is not a provider or credential file", reqs=["SB-010", "SB-044"])
                if re.search(r"O_WRONLY|O_RDWR|O_CREAT", flags):
                    t.check(not re.search(r"user\.conf|tmux\.conf|AGENTS\.md|devcontainer\.json|/generation", path), f"{path} is not written", reqs="SB-010")
            t.check(not any(f in r.stdout + r.stderr for f in forms), "no canary in the output", reqs=["SB-044", "SB-116"])
    with t.case("files that must not change, and the tmux trace"):
        after = tree_files(b.root / "home" / ".config"), {r_: (sha256_file(b.root / r_), (b.root / r_).stat().st_mode, (b.root / r_).stat().st_uid) for r_ in never}
        t.eq(after[1], before[1], "SHA-256, mode and owner of every file of files.neverWrites and of the provider files are unchanged", reqs=["SB-010", "SB-044"])
        cmds = [tmux_cmd(c) for c in b.calls()]
        t.eq(sorted({c for c in cmds if c in I["tmux"]["forbiddenCommands"] or c not in I["tmux"]["allowedCommands"]}), [], "the tmux trace holds only tmux.allowedCommands", reqs=["SB-002", "SB-024"])
        recs = [p for p in b.records.glob("*")] if b.records.exists() else []
        for p in recs:
            t.check(not any(f in p.read_bytes() for f in forms), f"no canary in {p.name}", reqs=["SB-044", "SB-042"])
        hits = scan_dir(b.root / "home" / ".local", forms)
        t.eq(hits, [], "no canary in the state, records or logs", reqs=["SB-116", "SB-044"])


# ============================================================================================================ J-SB-10
@journey("J-SB-10", "offline", ["SB-054", "SB-055", "SB-122"])
def j10(t: T):
    repo = t.tools.repo
    snippet = (FX / "snippet" / "sidebar.tmux.conf").read_text()
    with t.case("snippet against keys.prefixTable and tmux.hook"):
        binds = re.findall(r"^bind-key -T (\S+) (\S+) (.*)$", snippet, re.M)
        t.eq(sorted((a, k) for a, k, _ in binds), [("prefix", "S"), ("prefix", "e")], "the snippet binds exactly S and e in the table prefix", reqs="SB-054")
        for row_ in I["keys"]["prefixTable"]:
            t.check(f"bind-key -T prefix {row_['key']} {row_['command']}" in snippet, f"binding of {row_['key']} equals keys.prefixTable", reqs="SB-055")
        t.check(f"set-hook -g client-attached[{I['tmux']['hook']['index']}]" in snippet and "aibox-sidebar open --auto" in snippet, "the hook client-attached[91] runs open --auto", reqs="SB-055")
        t.check("--window '#{window_id}'" in snippet, "every command passes --window '#{window_id}'", reqs="SB-055")
        t.check("send-keys" not in snippet and "pane-died" not in snippet, "no send-keys and no pane-died hook", reqs=["SB-054", "SB-055"])
        t.check(I["tmux"]["hook"]["index"] != 90, "the hook index differs from pane-died[90]", reqs="SB-055")
        msg = I["keys"]["refusal"]["message"]
        t.check(re.findall(r"display-message '([^']*)'", snippet) == [msg] * 3, "the only message in the snippet is keys.refusal.message (three times: two keys, one hook)", reqs="SB-122")
        t.check("run-shell" not in re.sub(r"^#.*$", "", snippet, flags=re.M), "no run-shell outside the comments (it puts a pane into a mode on output)", reqs="SB-122")
        t.check(all(("if-shell -b \"! aibox-sidebar" in l or "if-shell -b \\\"! aibox-sidebar" in l) for l in snippet.splitlines() if l.startswith(("bind-key", "set-hook"))), "every key and the hook use if-shell -b with a leading !", reqs="SB-122")
    with t.case("collisions"):
        used = ref.used_keys(repo / "docs/specs/terminal-workspace/v3")
        kc = fx("keys/cases.json")
        for k in kc["bound"]:
            t.check((k["table"], k["key"]) not in used, f"{k['key']} is not in the used set", reqs="SB-054")
        for k in kc["negatives"]:
            t.check((k["table"], k["key"]) in used, f"the negative key {k['key']} is in the used set", reqs="SB-054")
        t.eq(I["keys"]["aiboxBindings"], [], "aibox binds no key", reqs="SB-054")
    with t.case("the Feature ships the same snippet read-only"):
        found = list((repo / FEAT_DIR).rglob("sidebar.tmux.conf"))
        if not found:
            t.missing(f"{FEAT_DIR}/**/sidebar.tmux.conf", "the Feature source holds the snippet", reqs="SB-055")
        for p in found:
            t.check(p.read_text() == snippet, f"{p.relative_to(repo)} equals the fixture", reqs="SB-055")
    with t.case("the generation of terminal-workspace is byte-equal with and without the Feature"):
        from tw11.sandbox import Home
        if os.environ.get("SB17_SELFTEST_NO_GENERATION"):
            t.missing("a real aibox", "the generation comparison (the self-test has no real aibox: SB17_SELFTEST_NO_GENERATION)", reqs="SB-055")
        elif not (t.tools.aibox and t.tools.aibox_tmux and t.tools.aibox_agent_signal and t.tools.tmux):
            t.missing("--aibox, --aibox-tmux, --aibox-agent-signal and tmux", "aibox refresh generates the keymap", reqs="SB-055")
        else:
            gens = []
            # R-GENERATION-ROOT: one home for both runs (the project path is part of the generation id and its input digest); the first
            # generation is read and removed, then the marker of the Feature is added and the generation is made again.
            h = Home(t, tmux="real")
            # R-GENERATION-DEFINITION: the same definition in both runs (the section enabled); only the marker of the Feature differs. The marker is the
            # one install.sh writes (items aibox-sidebar and claude-statusline), so refresh is shown to accept it.
            h.set_aibox_customization({"workspace": {"sidebar": {"enabled": True}}})
            for with_feature in (False, True):
                if with_feature:
                    shutil.rmtree(h.generated)
                    write(h.marker_root / "sidebar" / "feature.json", json.dumps({"featureVersion": FEATURE_VERSION, "assetRoot": "/usr/local/share/aibox/1.0.0/sidebar/", "items": [
                        {"name": "aibox-sidebar", "kind": "built", "value": FEATURE_VERSION, "sha256": "a" * 64}, {"name": "claude-statusline", "kind": "provider-source", "value": None}]}))
                r, doc, _ = h.refresh_json()
                t.check(doc is not None and r.exit == 0, f"refresh {'with' if with_feature else 'without'} the Feature succeeds", reqs="SB-055", result=r)
                gd, files = h.generation_dir(), {}
                if doc:
                    for p_ in sorted(gd.rglob("*")):
                        if p_.is_file() and not p_.is_symlink():
                            files[str(p_.relative_to(gd))] = p_.read_bytes()
                gens.append(files)
            t.check(bool(gens[0]) and gens[0] == gens[1], "every generated file, with its keymap.json, is byte-equal", reqs=["SB-054", "SB-055"],
                    actual=sorted(set(gens[0]) ^ set(gens[1]))[:5] or [(k, [(a, b) for a, b in zip(gens[0][k].decode(errors="replace").splitlines(), gens[1][k].decode(errors="replace").splitlines()) if a != b][:2])
                                                                   for k in gens[0] if gens[0][k] != gens[1].get(k)][:3])
    from .j_extra import installed_marker_case
    installed_marker_case(t)


# ============================================================================================================ J-SB-11
@journey("J-SB-11", "offline", ["SB-027", "SB-030", "SB-048", "SB-049", "SB-063", "SB-085", "SB-091", "SB-100", "SB-101", "SB-102", "SB-121"])
def j11(t: T):
    repo = t.tools.repo
    with t.case("build the site"):
        sh = repo / "scripts" / "build-docs.sh"
        if not sh.exists():
            t.missing("scripts/build-docs.sh", reqs="SB-100")
        else:
            r = run([str(sh)], env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(t.tmp("h"))}, cwd=repo, timeout=900)
            t.check(r.exit == 0, "./scripts/build-docs.sh builds the v1 site without a broken link", reqs="SB-100", result=r)
    req = fx("docs/required.json")["pages"]
    base = repo / "docs-site/content/docs/workspace/sidebar"
    texts = {}
    for page, strings in req.items():
        with t.case("page " + page):
            p = base / page
            if not p.exists():
                t.missing(str(p.relative_to(repo)), reqs="SB-100")
                continue
            tx = p.read_text(encoding="utf-8")
            texts[page] = tx
            t.check("harness-sidebar@v2" in tx and FEATURE_VERSION in tx, "the page names harness-sidebar@v2 and the Feature version", reqs="SB-100")
            for s in strings:
                t.check(s in tx, f"contains {s!r}", reqs="SB-101", )
    allt = "\n".join(texts.values())
    low = allt.lower()
    with t.case("statements the pages must make"):
        for label, pat, reqs in (("what is not delivered: no guide sidebar", r"no guide|guide `?sidebar", "SB-102"), ("no session usage figure", r"session usage", "SB-102"),
                                 ("inert settings show-quota and admin-usage are not read", r"show-quota[\s\S]{0,200}admin-usage|admin-usage[\s\S]{0,200}show-quota", "SB-102"),
                                 ("a changed setting applies at the next open", r"next `?open|next open", "SB-063"), ("v0 had no harness sidebar", r"v0 had no", "SB-121"),
                                 ("quota polling is not carried over", r"quota polling", "SB-121"), ("the keys of the pane are documented", r"\?.*key|key.*\?", "SB-085"),
                                 ("context is relative to the full window (not the provider percentage)", r"full window", "SB-030"), ("the wrapper keeps the user's command", r"wrapper", "SB-048"),
                                 ("the command is guarded", r"command -v aibox-sidebar", "SB-049")):
            t.check(re.search(pat, allt, re.I) is not None, label, reqs=reqs)
        for u in range(1, 9):
            t.check(f"U{u}" in allt, f"premise U{u} is listed", reqs="SB-102")
        for h, v in I["harnesses"].items():
            if v["kind"] == "container":
                m = re.search(rf"^.*\b{h}\b.*$", texts.get("sources.md", ""), re.M)
                t.check(m is not None and v["integration"] in "\n".join(l for l in texts.get("sources.md", "").splitlines() if re.search(rf"\b{h}\b", l)),
                        f"sources.md states the integration level of {h} ({v['integration']})", reqs=["SB-027", "SB-091"])
    with t.case("the commands the pages show behave as written"):
        b = Box(t)
        b.set_listing([row()])
        r = b.run(["once", "--format", "json"])
        t.check(r.exit == 0, "aibox-sidebar once --format json works against the fixtures", reqs="SB-100", result=r)
        t.check(b.run(["--version"]).exit == 0, "aibox-sidebar --version works", reqs="SB-100")
