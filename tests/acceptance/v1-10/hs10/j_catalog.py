"""J-HS-01: catalog, pins, ledger mapping, owned Features and reproducible build."""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from .build import build, host_goarch
from .core import MissingInput, T, journey, sha256_file

IDS = ["claude", "codex", "gemini", "aider", "continue", "cursor", "copilot", "opencode", "hermes", "tau", "vibe", "pi"]
V0_VARIANTS = {"Claude": "claude", "Aider": "aider", "Gemini": "gemini", "Cursor": "cursor", "Continue": "continue",
               "Copilot": "copilot", "Codex": "codex", "OpenCode": "opencode", "Hermes": "hermes", "Mistral": "mistral"}
COVERED_PATTERNS = ["CFG:ai.harness*", "CFG:ai.providers", "CFG:ai.model_providers", "CFG:apply.*harness*",
                    "CFG:*mcp.servers[[]]*", "CFG:*execution*", "CFG:*mcp.permissions*"]
RUNTIME_FORBIDDEN_EXTRA = ["containerEnv"]


def semver_tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.match(r"^(\d+(?:\.\d+)*)", v).group(1).split("."))


def v0_variants(config_rs: str) -> list[str]:
    m = re.search(r"pub enum AiHarness \{(.*?)\n\}", config_rs, re.S)
    if not m:
        return []
    body = re.sub(r"///.*", "", m.group(1))
    body = re.sub(r"#\[[^\]]*\]", "", body)
    return [x.strip() for x in body.replace("\n", " ").split(",") if x.strip()]


def lockfile_problems(lock: dict, pin_integrity: str, package: str, version: str) -> list[str]:
    """HS-121: every package other than the root has resolved and a sha512
    integrity; no link, git or file dependency; the pi package integrity equals the pin."""
    problems = []
    pk = lock.get("packages")
    if lock.get("lockfileVersion") != 3 or not isinstance(pk, dict):
        return ["lockfileVersion is not 3 or packages is missing"]
    seen = False
    for name, p in pk.items():
        if name == "":
            for sect in ("dependencies", "devDependencies", "optionalDependencies"):
                for dep, spec in (p.get(sect) or {}).items():
                    if re.match(r"^(git|file|link|github|http)", str(spec)):
                        problems.append(f"root dependency {dep} is {spec!r}")
            continue
        if p.get("link"):
            problems.append(f"{name} is a link")
        res, integ = p.get("resolved"), p.get("integrity")
        if not isinstance(res, str) or not res.startswith("https://"):
            problems.append(f"{name} has no https resolved URL")
        elif re.match(r"^(git|file)", res) or "git+" in res:
            problems.append(f"{name} resolved is a git or file source")
        if not isinstance(integ, str) or not integ.startswith("sha512-"):
            problems.append(f"{name} has no sha512 integrity")
        for sect in ("dependencies", "optionalDependencies", "peerDependencies"):
            for dep, spec in (p.get(sect) or {}).items():
                if re.match(r"^(git\+|git:|file:|link:|github:|https?:)", str(spec)):
                    problems.append(f"{name} depends on {dep} through {spec!r}")
        if name.endswith("node_modules/" + package):
            seen = True
            if integ != pin_integrity:
                problems.append(f"{name} integrity differs from the pin")
            if p.get("version") != version:
                problems.append(f"{name} version {p.get('version')} is not {version}")
    if not seen:
        problems.append(f"{package} is not in the lockfile")
    return problems


def before_problems(install: str, lib: str | None) -> list[str]:
    """HS-121 (R23): the commands install.sh runs use no --before date. Comments are dead text;
    shared-library code counts only when install.sh calls a function whose body holds --before."""
    live = [ln for ln in install.splitlines() if not ln.lstrip().startswith("#")]
    probs = [f"install.sh: {ln.strip()[:80]}" for ln in live if "--before" in ln]
    if lib:
        for m in re.finditer(r"^(\w+)\(\)\s*\{(.*?)^\}", lib, re.M | re.S):
            if "--before" in m.group(2) and any(re.search(rf"\b{m.group(1)}\b", ln) for ln in live):
                probs.append(f"install.sh calls {m.group(1)}, whose body uses --before")
    return probs


def forbidden_present(meta: dict, forbidden: list[str]) -> list[str]:
    return [k for k in forbidden if k in meta]


@journey("J-HS-01", ["HS-001", "HS-002", "HS-003", "HS-004", "HS-005", "HS-006", "HS-100", "HS-121", "HS-118", "HS-007"])
def j_hs_01(t: T) -> None:
    c = t.c
    d = c.interfaces
    h = d["harnesses"]
    ids = [i["id"] for i in h["identities"]]
    t.eq(ids, IDS, "12 identities in the order of the contract", reqs="HS-001")
    t.eq(h["order"], IDS, "harnesses.order lists the twelve ids", reqs="HS-001")
    t.eq((h["count"], h["containerCount"], h["hostOnly"]), (12, 11, ["cursor"]), "counts and host-only set", reqs=["HS-001", "HS-003"])
    by = {i["id"]: i for i in h["identities"]}
    catalog = c.json("docs/specs/tool-catalog/v1/catalog/v1-05-features.json", base="repo")
    tc = c.json("docs/specs/tool-catalog/v1/interfaces.json", base="repo")
    forbidden = tc["forbiddenMetadata"]
    rows = {f["id"]: f for f in catalog["features"]}
    for hid in IDS:
        ident = by[hid]
        with t.case(hid):
            if hid == "cursor":
                t.check(ident["kind"] == "host_only" and ident["feature"] is None and ident["binary"] is None
                        and ident["pinnedVersion"] is None and ident["stateDirs"] == [], "cursor is host-only: no Feature, binary, pin or stateDirs", reqs=["HS-003", "HS-006"])
                t.check("ai/cursor" not in rows, "tool-catalog has no ai/cursor", reqs="HS-003")
                continue
            t.check(ident["kind"] == "container" and ident["stateDirs"], "container identity with stateDirs", reqs=["HS-001", "HS-006"])
            t.check(ident["binaryPath"] == "/usr/local/bin/" + ident["binary"], "binary path is binDir/<binary>", reqs="HS-070")
            if hid == "pi":
                continue
            row = rows.get(ident["feature"])
            if not t.check(row is not None, f"tool-catalog has the Feature {ident['feature']}", reqs="HS-001"):
                continue
            opt = row["options"]["version"]
            t.eq(opt["default"], ident["pinnedVersion"], "version default equals the pin", reqs=["HS-002", "HS-100"])
            t.eq(opt["enum"], [ident["pinnedVersion"]], "the pin is the only enum value", reqs=["HS-002", "HS-100"])
            cmds = {x for tool in row.get("tools", []) for x in tool.get("commands", [])}
            t.check(ident["binary"] in cmds, "Feature commands contain the binary", reqs="HS-001")
            t.eq(forbidden_present(row, forbidden), [], "Feature row has none of the forbidden metadata (no mounts)", reqs="HS-002")
            src = c.repo / "features" / "src" / "ai" / hid / "devcontainer-feature.json"
            if src.exists():
                meta = json.loads(src.read_text())
                t.eq(forbidden_present(meta, forbidden), [], "Feature package metadata has no mount or privilege", reqs="HS-002")
    # pi: owned Feature
    pi = d["ownedFeatures"]["ai/pi"]
    tool = pi["tool"]
    with t.case("pi"):
        t.check("ai/pi" not in rows, "tool-catalog@v1 has no ai/pi row", reqs="HS-121")
        t.eq((by["pi"]["pinnedVersion"], pi["options"]["version"]["default"], pi["options"]["version"]["enum"]),
             ("1.8.0", "1.8.0", ["1.8.0"]), "pi pin is 1.8.0 and the only enum value", reqs=["HS-002", "HS-121"])
        t.check(tool["integrity"].startswith("sha512-"), "pi pin integrity is sha512", reqs="HS-121")
        t.check("node/node" in pi["requires"], "ai/pi requires node/node", reqs="HS-121")
        t.eq(tool["package"], "@earendil-works/pi-coding-agent", "package is the earendil-works one, not the old one", reqs="HS-121")
        node = rows.get("node/node")
        if t.check(node is not None, "tool-catalog has node/node", reqs="HS-121"):
            bad = [v for v in node["options"]["version"]["enum"] if semver_tuple(v) < (22, 19, 0)]
            t.eq(bad, [], "every node/node version satisfies engines >=22.19.0", reqs="HS-121")
        # newest registered tool-catalog version has no ai/pi row
        versions = sorted((p for p in (c.repo / "docs" / "specs" / "tool-catalog").glob("v*") if p.is_dir()),
                          key=lambda p: int(p.name[1:]))
        if t.check(bool(versions), "a tool-catalog version is registered", reqs="HS-121"):
            newest = versions[-1]
            found = []
            for f in (newest / "catalog").glob("*.json"):
                doc = json.loads(f.read_text())
                if isinstance(doc, dict) and any(x.get("id") == "ai/pi" for x in doc.get("features", [])):
                    found.append(f.name)
            t.eq(found, [], f"the newest tool-catalog version ({newest.name}) has no ai/pi row", reqs="HS-121")
        lockrel = "features/src/ai/pi/package-lock.json"
        t.check(lockrel in pi["installation"]["lockfile"], "the contract names the lockfile path", reqs="HS-121")
        lock_path = c.repo / lockrel
        if not lock_path.is_file():
            t.missing(lockrel, "the committed lockfile of ai/pi", reqs="HS-121")
        else:
            lock = json.loads(lock_path.read_text())
            probs = lockfile_problems(lock, tool["integrity"], tool["package"], "1.8.0")
            t.eq(probs[:10], [], "lockfile: every package has resolved and sha512, no link/git/file, root integrity is the pin", reqs="HS-121")
        inst = c.repo / "features/src/ai/pi/install.sh"
        if not inst.is_file():
            t.missing("features/src/ai/pi/install.sh", "installer of ai/pi", reqs="HS-121")
        else:
            text = inst.read_text()
            lib = c.repo / "features/src/ai/pi/lib/aibox-feature.sh"
            t.eq(before_problems(text, lib.read_text() if lib.is_file() else None), [], "the install path of pi uses no --before date (dead text in the shared library is not a violation)", reqs="HS-121")
            t.check("npm ci" in text and "--ignore-scripts" in text, "pi installs with npm ci --ignore-scripts", reqs="HS-121")
            t.check("/usr/local/lib/aibox-pi" in text, "pi installs into the private tree /usr/local/lib/aibox-pi", reqs="HS-121")
            t.check("@mariozechner" not in text, "the old pi package is not used", reqs="HS-121")
        meta = c.repo / "features/src/ai/pi/devcontainer-feature.json"
        if not meta.is_file():
            t.missing("features/src/ai/pi/devcontainer-feature.json", "metadata of ai/pi", reqs="HS-121")
        else:
            m = json.loads(meta.read_text())
            t.eq(forbidden_present(m, forbidden), [], "ai/pi metadata has none of the forbidden metadata", reqs="HS-121")
    # (b) ledger mapping
    ledger = c.json("ledger/v0-parity/configuration.json", base="repo")
    ledger_ids = [r["id"] for r in ledger]
    groups = d["v0Mapping"]["rowGroups"]
    in_groups: dict[str, list[str]] = {}
    for g, v in groups.items():
        for r in v["rows"]:
            in_groups.setdefault(r, []).append(g)
        t.check(bool(v.get("ownedBy")), f"group {g} names the owning phase", reqs="HS-005")
    t.eq([r for r in in_groups if r not in ledger_ids], [], "every listed row exists in the ledger", reqs="HS-005")
    t.eq([r for r, g in in_groups.items() if len(g) != 1], [], "every row is in exactly one group", reqs="HS-005")
    uncovered = [i for i in ledger_ids if any(fnmatch.fnmatchcase(i, p) for p in COVERED_PATTERNS) and i not in in_groups]
    t.eq(uncovered, [], "every harness, provider, MCP-server, execution and MCP-permission row is in a group", reqs="HS-005")
    # (c) v0 variants
    cfg = c.path("cli/src/config.rs", base="repo").read_text()
    variants = v0_variants(cfg)
    t.eq(sorted(variants), sorted(V0_VARIANTS), "the v0 AiHarness variants are the ten known ones", reqs="HS-004")
    active = {V0_VARIANTS[v] for v in variants if v != "Mistral"}
    t.eq(sorted(active - set(ids)), [], "every active v0 variant is a v1 identity", reqs=["HS-001", "HS-004"])
    for hid in IDS:
        ident = by[hid]
        if ident["v0"]["newInV1"]:
            t.eq(ident["v0"]["enumVariant"], None, f"{hid} is new in v1 and has no v0 variant", reqs="HS-004")
        elif hid != "tau":
            t.check(hid in active, f"{hid} is a v0 AiHarness variant", reqs=["HS-001", "HS-004"])
    addons = json.dumps(c.json("ledger/v0-parity/addons.json", base="repo"))
    t.check("ai-tau" in addons, "tau is a v0 addon in the frozen ledger (it is no AiHarness variant)", reqs="HS-001")
    t.check("mistral" not in ids, "mistral is not a v1 identity", reqs="HS-004")
    al = d["v0Mapping"]["identityAliases"]
    t.eq(al["openai"], "codex", "openai maps to codex", reqs="HS-004")
    t.eq(al["mistral"]["disposition"], "manual", "mistral is mapped manual", reqs="HS-004")
    t.check("vibe" not in al.values() and "vibe" not in json.dumps(al["mistral"].get("target", "")), "no v0 value maps to vibe", reqs="HS-004")
    t.check(by["vibe"]["v0"]["newInV1"] and by["pi"]["v0"]["newInV1"], "vibe and pi are new in v1", reqs="HS-004")
    # (d) registered environment
    env = c.json("docs/specs/settings-and-logging/v1/fixtures/registered-environment.json", base="repo")
    names = env["names"]
    t.check("AIBOX_AGENT_HARNESS" in names, "AIBOX_AGENT_HARNESS is registered", reqs="HS-007")
    t.eq([n for n in names if n.startswith("AIBOX_HARNESS_")], [], "no AIBOX_HARNESS_* name is registered", reqs=["HS-007", "HS-123"])
    # workspace/runtime metadata
    rt = d["ownedFeatures"]["workspace/runtime"]
    rtmeta = c.repo / "features/src/workspace/runtime/devcontainer-feature.json"
    if not rtmeta.is_file():
        t.missing("features/src/workspace/runtime/devcontainer-feature.json", "metadata of workspace/runtime", reqs="HS-118")
    else:
        m = json.loads(rtmeta.read_text())
        t.eq(forbidden_present(m, forbidden + RUNTIME_FORBIDDEN_EXTRA), [], "workspace/runtime declares none of the forbidden metadata", reqs="HS-118")
        t.eq(m.get("options", {}).get("version", {}).get("default"), rt["options"]["version"]["default"], "workspace/runtime version default", reqs="HS-118")
    # (e) two reproducible builds per architecture
    cmd = rt["tool"]["build"]["command"]
    for flag in ("-trimpath", "-buildvcs=false", "-s -w -buildid=", "CGO_ENABLED=0", "./cmd/aibox-harness"):
        t.check(flag in cmd, f"the contract build command holds {flag}", reqs="HS-118")
    for arch in ("amd64", "arm64"):
        with t.case(f"build {arch}"):
            a, b = t.tmp(f"a-{arch}"), t.tmp(f"b-{arch}")
            ra, oa = build(t.tools.go, t.tools.repo, a, arch)
            if not t.check(ra.exit == 0 and oa.exists(), "first build succeeds", reqs="HS-118", result=ra):
                continue
            rb, ob = build(t.tools.go, t.tools.repo, b, arch)
            if not t.check(rb.exit == 0 and ob.exists(), "second build succeeds", reqs="HS-118", result=rb):
                continue
            da, db = sha256_file(oa), sha256_file(ob)
            t.eq(da, db, "two builds in two directories give one SHA-256", reqs="HS-118")
            t.note(f"{arch} sha256 {da}")
