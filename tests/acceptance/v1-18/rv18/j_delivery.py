"""J-RV-15 (the Feature, its install, absence, the example, the seams, reproducible builds) and J-RV-16 (keys, popups, collisions)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from v107 import jsonc

from .gitutil import git
from .lib import MissingInput, Rv, T, system_paths_exclusive, journey, json_out, rc, run, sha256_file, write

FEATURE = "features/src/workspace/review"
FROZEN_FEATURES = ["features/src/workspace/runtime", "features/src/workspace/terminal", "features/src/workspace/theme", "features/src/git-ui"]
PRODUCT_WORDS = re.compile(r"processkit|claude|codex|gemini|openai|copilot|cursor", re.I)


def sh(t: T, argv: list[str], timeout: int = 300, env: dict | None = None, cwd=None):
    e = {"PATH": "/usr/local/bin:/usr/local/go/bin:/usr/bin:/bin", "HOME": str(t.tmp("home")), "LC_ALL": "C.UTF-8"}
    e.update(env or {})
    return run(argv, env=e, cwd=cwd or t.tools.repo, timeout=timeout)


def base_ref(t: T) -> str | None:
    # RV-R17: V1-18 may be built on a branch that main has not merged yet (a stack); ACCEPTANCE_FROZEN_BASE then names the commit
    # that the features workspace/terminal and workspace/theme are compared with (default: origin/main, then main).
    for ref in (os.environ.get("ACCEPTANCE_FROZEN_BASE", ""), "origin/main", "main"):
        if not ref:
            continue
        if subprocess.run(["git", "rev-parse", "--verify", f"{ref}^{{commit}}"], cwd=t.tools.repo, capture_output=True).returncode == 0:
            return ref
    return None


def feature_files(repo: Path) -> list[Path]:
    base = repo / FEATURE
    return sorted(p for p in base.rglob("*") if p.is_file()) if base.exists() else []


@journey("J-RV-15", "offline", ["RV-002", "RV-003", "RV-004", "RV-005", "RV-008", "RV-009", "RV-063", "RV-079", "RV-082", "RV-087", "RV-095", "RV-123"])
def j15(t: T) -> None:
    c = rc(t)
    repo = t.tools.repo
    deliv = c.interfaces["delivery"]
    feat = deliv["feature"]
    base = repo / FEATURE
    with t.case("static: the Feature manifest"):
        if not base.exists():
            t.missing(FEATURE, "the Feature workspace/review (devcontainer-feature.json, install.sh, pins.json, lib/)", reqs="RV-002")
        else:
            for name in ("devcontainer-feature.json", "install.sh", "pins.json"):
                t.check((base / name).is_file(), f"{FEATURE}/{name} exists", reqs=["RV-002", "RV-003"])
            t.check((base / "lib").is_dir(), f"{FEATURE}/lib exists", reqs="RV-002")
            try:
                m = json.loads((base / "devcontainer-feature.json").read_text())
            except (OSError, ValueError) as exc:
                t.check(False, f"devcontainer-feature.json is valid JSON ({exc})", reqs="RV-009")
                m = {}
            opts = m.get("options", {})
            t.eq(sorted(opts), ["sshAliases", "version"], "the options are version and sshAliases (no githubHosts)", reqs="RV-009")
            t.eq(opts.get("version", {}).get("enum"), feat["options"]["version"]["enum"], "the option version enum", reqs="RV-009")
            t.eq(opts.get("version", {}).get("default"), "1.0.0", "the option version default", reqs="RV-009")
            t.eq(opts.get("sshAliases", {}).get("default"), "", "the option sshAliases default is empty", reqs="RV-009")
            t.eq(m.get("id"), "review", "the Feature id is review (workspace/review)", reqs="RV-002")
            t.eq(m.get("version"), feat["featureVersion"], "the Feature version", reqs="RV-002")
            after = m.get("installsAfter", [])
            t.check(any(a.endswith("workspace/runtime") for a in after), "installsAfter names workspace/runtime", reqs="RV-002", actual=after)
            install = (base / "install.sh").read_text() if (base / "install.sh").exists() else ""
            for path in feat["installs"]:
                if path != "/etc/gitconfig":
                    t.check(path in install or Path(path).name in install, f"install.sh installs {path}", reqs=["RV-002", "RV-003"])
            t.check("AIBOX_FEATURE_VERIFICATION_FAILED" in install or "VERIFICATION_FAILED" in install, "install.sh fails with AIBOX_FEATURE_VERIFICATION_FAILED", reqs="RV-003")
            t.check(re.search(r"git config --system .*--add .*include\.path", install) is not None and "~/.config/aibox/review/current/gitconfig" in install,
                    "install.sh adds the one include.path with git config --system --add", reqs="RV-082")
            t.check(re.search(r"(--get-all|--get |grep -q|--fixed-value)", install) is not None, "the include is added only where it is absent (idempotent)", reqs="RV-082")
            t.check("/usr/local/lib/aibox/review/gh-dash" in install, "gh-dash is installed to /usr/local/lib/aibox/review/gh-dash, not on PATH", reqs="RV-003")
            allfiles = "\n".join(p.read_text(errors="replace") for p in feature_files(repo) if p.suffix in (".sh", ".json", ".md", "") or True and p.stat().st_size < 400000)
            t.check(re.search(r"(export\s+BROWSER|BROWSER=|ln\s+-s\S*\s+\S+\s+\S*xdg-open|cat\s*>\s*\S*xdg-open)", allfiles) is None, "no BROWSER variable and no xdg-open shim", reqs=["RV-063", "RV-057"])
            t.check(not PRODUCT_WORDS.search(allfiles), "no product-specific code or text for a content product or harness", reqs="RV-008", actual=PRODUCT_WORDS.findall(allfiles)[:3])
            t.check("GITHUBHOSTS" not in install.upper(), "install.sh reads no githubHosts option", reqs="RV-009")
            hooks = [p for p in feature_files(repo) if p.name == "aibox-review.sh"]
            t.check(bool(hooks), "the profile hook aibox-review.sh is part of the Feature", reqs="RV-087")
            if hooks:
                text = hooks[0].read_text()
                t.check("render --if-stale" in text and "LG_CONFIG_FILE" in text, "the hook runs render --if-stale and exports LG_CONFIG_FILE", reqs="RV-087")
                code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))  # RV-R18: a comment sets nothing
                t.check(re.search(r"\bBROWSER\b", code) is None, "the hook sets no BROWSER", reqs=["RV-063", "RV-087"])
    with t.case("static: pins"):
        if (base / "pins.json").exists():
            pins = json.loads((base / "pins.json").read_text())
            t.eq(c.validate("pins", pins), [], "pins.json is valid against pins.schema.json", reqs="RV-003")
            t.check(all(i["status"] == "verified" for i in pins["items"]), "the shipped pins are verified (integration owner, from the evidence of J-RV-19)", reqs="RV-003")
        for p in sorted((c.spec / "fixtures/delivery/invalid").glob("*.json")):
            t.check(bool(c.validate("pins", json.loads(p.read_text()))), f"{p.name} is rejected by pins.schema.json", reqs="RV-003")
    with t.case("the frozen Features are unchanged"):
        ref = base_ref(t)
        if not ref:
            t.missing("main", "a branch to compare the frozen Features with", reqs="RV-002")
        else:
            for f in FROZEN_FEATURES:
                r = sh(t, ["git", "diff", "--stat", ref, "--", f])
                t.check(r.exit == 0 and r.out.strip() == "", f"{f} is byte-equal to its frozen version at {ref}", reqs="RV-002", result=r)
    with t.case("install with a copy of the real pins file that has an unverified entry"):
        pkg = base
        if not (pkg / "install.sh").exists():
            t.missing(f"{FEATURE}/install.sh", reqs="RV-003")
        else:
            for arch, name in (("amd64", "delta"), ("amd64", "gh-dash"), ("arm64", "delta"), ("arm64", "gh-dash")):
                root = t.tmp(f"root-{arch}-{name}")
                state = t.tmp("state")
                # a package as the publisher stages it: the source folder holds no executables and no SHA256SUMS, without which
                # install.sh stops before it reads pins.json
                copy = t.tmp(f"package-{arch}-{name}") / "review"
                shutil.copytree(base, copy)
                for a in ("amd64", "arm64"):
                    write(copy / "bin" / f"aibox-review-linux-{a}", "#!/bin/sh\n")
                doc = json.loads((copy / "pins.json").read_text())
                for i in doc["items"]:
                    if i["name"] == name:
                        i["status"] = "unverified"
                write(copy / "pins.json", json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
                write(copy / "SHA256SUMS", "".join(f"{sha256_file(copy / f)}  {f}\n" for f in
                                                   ("bin/aibox-review-linux-amd64", "bin/aibox-review-linux-arm64", "pins.json", "profile.d/aibox-review.sh")))
                write(root / "etc" / "os-release", 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n')
                write(state / "arch", arch + "\n")
                before = sorted(str(p.relative_to(root)) for p in root.rglob("*"))
                fakes = repo / "features/test/fakes"
                r = run([str(copy / "install.sh")], env={"PATH": f"{fakes}:/usr/bin:/bin", "HOME": str(state), "TMPDIR": str(state), "AIBOX_FEATURE_ROOT": str(root), "FAKE_STATE": str(state)},
                        cwd=copy, timeout=120)
                t.check(r.exit != 0 and re.search(rf"AIBOX_FEATURE_VERIFICATION_FAILED .*item={name} reason=status-is-not-verified", r.out + r.err) is not None, f"{arch}: an unverified {name} is refused with AIBOX_FEATURE_VERIFICATION_FAILED", reqs=["RV-003", "RV-004"], result=r)
                t.eq(sorted(str(p.relative_to(root)) for p in root.rglob("*")), before, f"{arch}: no file was installed before the refusal of {name}", reqs="RV-003")
            for label, opt in (("nine pairs", ",".join(f"a{i}=h{i}.example.org" for i in range(9))), ("a bad alias", "bad alias=github.com"), ("a bad host", "ok=Not_A_Host"),
                               ("no equals", "justalias"), ("an alias of 65 characters", "a" * 65 + "=github.com")):
                root = t.tmp("root-opt")
                state = t.tmp("state-opt")
                write(root / "etc" / "os-release", 'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n')
                write(state / "arch", "amd64\n")
                r = run([str(pkg / "install.sh")], env={"PATH": f"{repo / 'features/test/fakes'}:/usr/bin:/bin", "HOME": str(state), "TMPDIR": str(state), "AIBOX_FEATURE_ROOT": str(root),
                                                       "FAKE_STATE": str(state), "SSHALIASES": opt}, cwd=pkg, timeout=120)
                t.check(r.exit != 0 and re.search(r"sshAliases", r.out + r.err, re.I) is not None, f"{label}: an invalid sshAliases fails the install with a message that names the option", reqs="RV-009", result=r)
    with t.case("absence"):
        absent = deliv["feature"]["absence"]
        root = Rv(t, label="j15a", delta=False, gh=False, gh_dash=False, lazygit=False, tmux=False, vim=False, less=False, git_real=False)
        for rel in ("usr/local/bin/aibox-review", "usr/local/bin/delta", "usr/local/lib/aibox/review/gh-dash", "usr/local/share/aibox/review/pins.json_absent"):
            t.check(not (root.root / rel).exists(), f"{rel} does not exist in a root without the Feature", reqs="RV-002")
        t.check(not (root.home / ".config/aibox/review").exists(), "no review directory without the Feature", reqs="RV-002")
        t.check(not (root.root / "etc/profile.d/aibox-review.sh").exists(), "no profile hook without the Feature", reqs="RV-002")
        t.check(isinstance(absent, str) and "no include in /etc/gitconfig" in absent, "delivery.feature.absence names the items", reqs="RV-002")
    with t.case("the seams exist only in the rvtest build"):
        rel_bin = t.tools.aibox_review_release
        rvt = t.tools.aibox_review
        data_rel, data_rvt = Path(rel_bin).read_bytes(), Path(rvt).read_bytes()
        for needle in (b"AIBOX_TEST_RV_ROOT", b"AIBOX_TEST_RV_ANSWER_FILE", b"AIBOX_TEST_RV_"):
            t.check(needle not in data_rel, f"the release binary does not contain {needle.decode()}", reqs="RV-123")
        t.check(b"AIBOX_TEST_RV_ROOT" in data_rvt and b"AIBOX_TEST_RV_ANSWER_FILE" in data_rvt, "the rvtest binary contains both seams (the right build is under test)", reqs="RV-123")
        w = Rv(t, delta=True, label="j15s")
        repo_ = w.repo("basic")
        with system_paths_exclusive():   # J-RV-09 puts a fake gh-dash at the real path for a while (RV-R23); wait for it to leave
            res = w.run(["doctor", "--format", "json"], cwd=repo_, exe=rel_bin)
            real_dash = Path("/usr/local/lib/aibox/review/gh-dash").exists()
        doc = json_out(t, res, "RV-123")
        if doc and not real_dash:
            tools = {x["name"]: x for x in doc["tools"]}
            t.eq(tools["gh-dash"]["status"], "absent", "the release binary ignores AIBOX_TEST_RV_ROOT: the fake gh-dash in the test root is not found", reqs="RV-123")
            t.eq(tools["delta"]["status"], "absent", "the release binary ignores AIBOX_TEST_RV_ROOT: the fake delta in the test root is not found", reqs="RV-123") if not Path("/usr/local/bin/delta").exists() else None
        doc2 = json_out(t, w.run(["doctor", "--format", "json"], cwd=repo_), "RV-123")
        if doc2:
            tools2 = {x["name"]: x for x in doc2["tools"]}
            t.eq((tools2["delta"]["status"], tools2["gh-dash"]["status"]), ("present", "present"), "the rvtest binary finds the tools of the test root", reqs="RV-123")
    with t.case("two builds of one commit"):
        go = t.tools.go
        if not go:
            t.missing("go", "the reproducible-build check needs the Go toolchain of the gate image", reqs="RV-002")
        elif not (repo / "cmd" / "aibox").is_dir():
            t.missing("cmd/aibox", reqs="RV-002")
        else:
            env = {"PATH": f"{Path(go).parent}:/usr/bin:/bin", "HOME": str(t.tmp("gohome")), "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": "amd64", "GOFLAGS": "-mod=readonly",
                   "GOTOOLCHAIN": "local"}
            for k in ("GOCACHE", "GOMODCACHE", "GOPATH"):
                if os.environ.get(k):
                    env[k] = os.environ[k]
            sums = []
            for i in (1, 2):
                out = t.tmp(f"build{i}") / "aibox-review"
                r = run([go, "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), "./cmd/aibox"], env=env, cwd=repo, timeout=900)
                t.check(r.exit == 0, f"build {i} succeeds", reqs="RV-002", result=r)
                if r.exit == 0:
                    sums.append(sha256_file(out))
            if len(sums) == 2:
                t.eq(sums[0], sums[1], "two builds of one commit give one SHA-256", reqs="RV-002")
    with t.case("examples/customized"):
        dj = repo / "examples" / "customized" / ".devcontainer" / "devcontainer.json"
        if not dj.is_file():
            t.missing("examples/customized/.devcontainer/devcontainer.json", reqs="RV-095")
        else:
            raw = dj.read_text()
            doc = jsonc.loads(raw)
            feats = " ".join(doc.get("features", {}))
            for f in ("workspace/review", "git-ui/lazygit"):
                t.check(f in feats, f"the example selects {f}", reqs="RV-095")
            # tool-catalog@v1: git-ui/gh is owned upstream, so the example selects the pinned upstream reference
            catalog = json.loads((repo / "docs/specs/tool-catalog/v1/catalog/v1-05-features.json").read_text())
            gh = next(f for f in catalog["features"] if f["id"] == "git-ui/gh")["upstream"]
            t.eq((doc.get("features") or {}).get(gh["ref"]), gh["options"], "the example selects git-ui/gh as the upstream Feature of the catalog", reqs="RV-095")
            aibox = (doc.get("customizations") or {}).get("aibox") or {}
            rev = ((aibox.get("workspace") or {}).get("review")) or {}
            t.eq(rev, {"enabled": True, "githubTui": "gh-dash"}, "customizations.aibox.workspace.review is enabled true and githubTui gh-dash", reqs="RV-095")
            # RV-R22: "a comment" is any comment of the definition; the example carries it in its header, 400 lines above the key
            near = "\n".join(ln.strip() for ln in raw.splitlines() if ln.lstrip().startswith("//") and ("review" in ln.lower()))
            t.check("docs/workspace/review/" in near and re.search(r"inert", near, re.I) is not None, "a comment names the page docs/workspace/review/ and says that the keys are inert in this version", reqs="RV-095", actual=near[-400:])
            from tw11 import schema as jschema
            cz = json.loads((repo / "docs/specs/workspace-customization/v1/schemas/customization.schema.json").read_text())
            t.eq(jschema.validate(aibox, cz, repo)[:5], [], "customizations.aibox validates against workspace-customization@v1", reqs="RV-095")
            t.note("the plan of the example, the outcomes of TW-277 and of the host journeys of workspace-theme before and after the change need the aibox executable and Docker: J-RV-18")
    with t.case("a user setting overrides the generated one; less without delta"):
        w = Rv(t, delta=False, label="j15g")
        w.write_selection()
        res = w.run(["render"])
        gen = w.current() / "gitconfig"
        if gen.exists():
            cp = subprocess.run(["git", "config", "--file", str(gen), "core.pager"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "HOME": "/"})
            t.eq(cp.stdout.strip(), "less -FRX", "with delta absent core.pager of the generated file is less -FRX", reqs=["RV-013", "RV-082"])
            sysfile = w.base / "system.gitconfig"
            write(sysfile, f"[include]\n\tpath = {gen}\n")
            write(w.home / ".gitconfig", "[core]\n\tpager = user-pager\n")
            e = {"PATH": "/usr/bin:/bin", "HOME": str(w.home), "GIT_CONFIG_SYSTEM": str(sysfile), "GIT_CONFIG_NOSYSTEM": "0"}
            e.pop("GIT_CONFIG_NOSYSTEM")
            cp = subprocess.run(["git", "config", "core.pager"], capture_output=True, text=True, env=e)
            t.eq(cp.stdout.strip(), "user-pager", "a setting of ~/.gitconfig overrides the generated one (the system include has the lowest precedence)", reqs="RV-082")
            os.remove(gen)
            cp = subprocess.run(["git", "config", "--get-all", "alias.st"], capture_output=True, text=True, env=e)
            t.check(cp.returncode in (0, 1), "a missing generated file changes no git behaviour (git ignores the missing include)", reqs="RV-082")
        else:
            t.check(False, "render produced the gitconfig", reqs="RV-082", result=res)
    with t.case("tasks that need an absent tool"):
        w = Rv(t, delta=False, gh=False, gh_dash=False, lazygit=False, label="j15t")
        repo_ = w.repo("basic")
        res = w.run(["diff", "--format", "json"], cwd=repo_)
        t.eq(res.exit, 0, "diff works without delta, gh, gh-dash and lazygit", reqs=["RV-005", "RV-079"], result=res)
        res = w.run(["lazygit"], cwd=repo_)
        t.eq(res.exit, 4, "lazygit without lazygit is tool_missing (exit 4)", reqs="RV-005", result=res)
        d = json_out(t, w.run(["doctor", "--format", "json"], cwd=repo_), "RV-005")
        if d:
            codes = [f["code"] for f in d["findings"]]
            t.check({"delta_absent", "gh_absent", "gh_dash_absent", "lazygit_absent"} <= set(codes), "doctor reports the absent tools", reqs="RV-005", actual=codes)
            t.eq((d["localDiff"]["ready"], d["prReview"]["optional"], d["prReview"]["ready"]), (True, True, False), "local diff works, PR review is optional and not ready", reqs=["RV-005", "RV-079"])
        w2 = Rv(t, git_real=False, delta=False, label="j15n")
        res = w2.run(["diff", "--format", "json"], cwd=w2.work)
        t.check(res.exit == 4, "diff without git is tool_missing (exit 4)", reqs="RV-005", result=res)
    with t.case("targets"):
        t.eq(deliv["feature"]["targets"], ["debian-13-amd64", "debian-13-arm64"], "the Feature is offered for amd64 and arm64", reqs="RV-004")
        t.eq(deliv["qualification"]["targets"]["qualified"], ["linux/amd64+docker"], "only amd64 with Docker is qualified", reqs="RV-004")


# --------------------------------------------------------------------------------------------------------------- J-RV-16

def prefix_keys_of_tw(t: T) -> dict[str, set[str]]:
    """Keys of the prefix table by source file of terminal-workspace (v3 is read where the contract names v2)."""
    out: dict[str, set[str]] = {}
    fx = t.tools.repo / "docs/specs/terminal-workspace/v3/fixtures"
    def rows(name, doc):
        keys = set()
        if isinstance(doc, list):
            for r in doc:
                if "bindings" in r:
                    keys |= {b["key"] for b in r["bindings"] if b.get("table") == "prefix"}
                elif r.get("table") == "prefix":
                    keys.add(r["key"])
        elif isinstance(doc, dict):
            for p in doc.get("plugins", []):
                keys |= {b[1] for b in p.get("bindings", []) if b[0] == "prefix"}
                keys |= {b[1] for b in p.get("collides", []) if b[0] == "prefix"}
        out[name] = keys
    for name in ("default", "variants", "plugin-owned", "theme"):
        p = fx / "keymap" / f"{name}.json"
        if not p.exists():
            raise MissingInput(f"docs/specs/terminal-workspace/v3/fixtures/keymap/{name}.json")
        rows(name, json.loads(p.read_text()))
    p = fx / "render" / "tmux-default-bindings.json"
    if not p.exists():
        raise MissingInput("docs/specs/terminal-workspace/v3/fixtures/render/tmux-default-bindings.json")
    keys = set()
    for line in json.loads(p.read_text())["lines"]:
        m = re.match(r"bind-key\s+(?:-r\s+)?-T prefix\s+(\S+)", line)
        if m:
            keys.add(m.group(1).replace("\\", ""))
    out["tmux-default-prefix"] = keys
    out["layout-chooser"] = {"L"}
    return out


@journey("J-RV-16", "offline", ["RV-030", "RV-031", "RV-032", "RV-033", "RV-055"])
def j16(t: T) -> None:
    c = rc(t)
    sug = c.fixture("keys/suggested.json")
    with t.case("suggested keys do not collide"):
        taken = prefix_keys_of_tw(t)
        for snip in sug["snippets"]:
            for name, keys in taken.items():
                t.check(snip["key"] not in keys, f"the suggested key {snip['key']} ({snip['id']}) is not bound in {name}", reqs=["RV-032"], actual=sorted(keys))
            t.check(snip["key"] not in sug["tmuxDefaultPrefixLetters"], f"{snip['key']} is not a tmux default prefix letter of the fixture", reqs="RV-032")
            t.check(snip["command"].startswith("display-popup -E"), f"the snippet {snip['id']} is a display-popup -E binding", reqs="RV-032")
        t.eq(sug["themeRowOfDraftV2"], {"table": "prefix", "key": "T"}, "the theme row is T", reqs="RV-032")
        t.check(all(s["key"] != sug["themeRowOfDraftV2"]["key"] for s in sug["snippets"]), "no suggested key is the theme key", reqs="RV-032")
        t.eq(sorted(s["key"] for s in sug["snippets"]), ["B", "V", "W"], "the suggested keys are V, W and B", reqs="RV-032")
        t.eq(c.interfaces["keys"]["aiboxBindings"], [], "aibox binds no key", reqs="RV-030")
        t.eq(c.interfaces["keys"]["toolBindingsWritten"], [], "aibox writes no tool binding", reqs="RV-033")
    with t.case("the existing key g"):
        rows = json.loads((t.tools.repo / "docs/specs/terminal-workspace/v3/fixtures/keymap/default.json").read_text())
        g = [r for r in rows if r["table"] == "prefix" and r["key"] == "g"]
        t.check(len(g) == 1 and "lazygit" in g[0]["command"], "the key g of terminal-workspace finds the lazygit window (TW-075)", reqs="RV-031", actual=g)
    with t.case("collisions in the tools are unverified with a check step"):
        for col in sug["collisionsInTools"]:
            t.eq(col["status"], "unverified", f"collision {col['id']} is unverified", reqs="RV-033")
            t.check(bool(col.get("check")), f"collision {col['id']} has a check step", reqs="RV-033")
            t.check(bool(col.get("mitigation")), f"collision {col['id']} says what to do and that aibox rebinds nothing", reqs="RV-033")
    with t.case("the generated tool files hold no key binding"):
        from .j_render import forbidden_hits
        for sel in ({"theme_id": "gruvbox-dark", "family": "gruvbox"}, None):
            w = Rv(t, delta=True, label="j16g")
            if sel:
                w.write_selection(**sel)
            w.run(["render"])
            hits = forbidden_hits(t, w.current())
            t.check(not hits, "no keybinding, keybindings or custom command in the generated files", reqs="RV-033", actual=hits)
            text = "".join(p.read_text() for p in w.current().iterdir() if p.is_file()) if w.current().is_dir() else ""
            t.check(re.search(r"keybinding|customCommands", text) is None, "the words keybinding and customCommands do not occur", reqs="RV-033")
    with t.case("the tmux generation is not written"):
        w = Rv(t, delta=True, label="j16t")
        w.write_selection()
        before_tmux = w.hash_tree(w.home / ".config" / "tmux", w.config / "aibox" / "generated")
        for args in (["render"], ["render", "--if-stale"], ["doctor"], ["diff"], ["status"]):
            w.run(args, cwd=w.repo("basic", dest="k" + "".join(args)[:6]) if args[0] in ("diff", "status") else None)
        after = w.hash_tree(w.home / ".config" / "tmux", w.config / "aibox" / "generated")
        t.eq(after, before_tmux, "aibox-review writes nothing below $XDG_CONFIG_HOME/aibox/generated or ~/.config/tmux", reqs="RV-030")
        t.check(not [x for x in w.calls("tmux") if "show-options" not in x["argv"]], "aibox-review runs tmux only to read the host option", reqs="RV-030", actual=[x["argv"] for x in w.calls("tmux")])
        t.note("the byte-equality of the managed tmux generation with and without the Feature, the plan of a definition with git-ui/lazygit and the inheritance of LG_CONFIG_FILE by the panes need `aibox refresh` and tmux: J-RV-19 and the host evidence")
    with t.case("the documentation snippets use exactly the suggested keys"):
        pages = [t.tools.repo / "docs-site/content/docs/workspace/review" / n for n in ("_index.md", "local-diff.md", "pr-review.md", "network-writes.md", "web-fallback.md")]
        text = "\n".join(p.read_text() for p in pages if p.exists())
        if not text:
            t.missing("docs-site/content/docs/workspace/review/", reqs="RV-032")
        else:
            for s in sug["snippets"]:
                t.check(s["command"] in text, f"the page holds the snippet {s['id']} verbatim", reqs="RV-032")
                t.check(re.search(r"bind-key\s+(-T prefix\s+)?%s\b|bind\s+%s\b" % (re.escape(s["key"]), re.escape(s["key"])), text) is not None or s["key"] in text, f"the page binds the key {s['key']}", reqs="RV-032")
            bound = set(re.findall(r"^\s*bind(?:-key)?\s+(?:-[a-zA-Z]+\s+(?:\w+\s+)?)*(\S+)\s+display-popup", text, re.M))
            t.check(bound <= {s["key"] for s in sug["snippets"]}, "the pages bind no key other than the suggested ones", reqs="RV-032", actual=sorted(bound))
