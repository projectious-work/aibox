"""J-CT-01 and J-CT-02: the credential-free default and the credential examples."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from . import devcfg, docs
from .canary import SHAPE
from .contract import CONTRACT
from .evidence import ARMOUR
from .framework import T, journey

BROAD_SOURCES = {"/", "~", "/etc", "/var", "/var/run", "/run", "/root", "/home", "/Users",
                 "/proc", "/sys", "/dev"}
SOCKET_BASENAME = re.compile(r"(?i)^(docker|podman|containerd|buildkitd)(\.proxy)?\.sock(\.raw)?$")
HOME_REFS = {"HOME", "USERPROFILE", "SSH_AUTH_SOCK", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME"}
CRED_WORDS = re.compile(r"(?i)(\.ssh|\.gnupg|\.aws|\.netrc|\.git-credentials|id_(rsa|ed25519|ecdsa|dsa)|"
                        r"ssh_auth_sock|secret|token|passw|credential|api_?key|private_?key)")
HOOKS = ("initializeCommand", "onCreateCommand", "updateContentCommand", "postCreateCommand",
         "postStartCommand", "postAttachCommand")
# Cryptography as CT-005 reads it: ciphers, signatures, key types, TLS stacks. Hashes and
# a random source are not cryptography the feature implements (READINGS R-05).
CRYPTO_STDLIB = re.compile(r'^crypto/(aes|cipher|des|dsa|ecdh|ecdsa|ed25519|elliptic|rc4|rsa|tls|x509|'
                           r'mlkem|hpke|pbkdf2|hkdf|ecdsa|cipher)')
FORBIDDEN_MODULES = re.compile(r"(?i)(filippo\.io/age|getsops|mozilla\.org/sops|hashicorp/vault|openbao|"
                               r"golang\.org/x/crypto|aws-sdk|azure-sdk|cloud\.google\.com/go/secretmanager|"
                               r"secrets-store-csi|k8s\.io|kubernetes|go-keyring|keyring|gocloud\.dev|"
                               r"/age$|/sops)")


# doctor@v3 readOnly.probes.online.transport asks for a TLS 1.2 client with the system roots, and testSeams for a test certificate
# authority: the client configuration of these files is no cryptography of aibox (READINGS R-05). Every other file and package counts.
TLS_CLIENT = {f"internal/{f}: crypto/{p}" for p in ("tls", "x509")
              for f in ("doctorfacts/registry.go", "doctorfacts/registry_test.go", "doctorfacts/registry_v3_test.go",
                        "doctor/seam/seam_on.go", "doctor/seam/seam_off.go")}


def host_path_problem(source: str | None) -> str | None:
    """Why a mount source is a host path outside the project, or None."""
    if source is None:
        return None
    s = source.rstrip("/") or "/"
    refs = devcfg.references(source)
    if re.fullmatch(r"\$\{(localEnv|env):[A-Za-z_][A-Za-z0-9_]*\}", s):
        return f"host variable {refs[0]}" if refs[0] in HOME_REFS and refs[0] != "SSH_AUTH_SOCK" else None
    if SOCKET_BASENAME.match(s.rsplit("/", 1)[-1]):
        return "runtime socket"
    if any(r in HOME_REFS for r in refs):
        return f"host variable {sorted(set(refs) & HOME_REFS)[0]}"
    if s in BROAD_SOURCES or re.match(r"^/(home|Users)/[^/]+", s):
        return "broad or home path"
    if s.startswith("~"):
        return "home path"
    if s.startswith("/"):
        return "absolute host path"
    if s.startswith("${localWorkspaceFolder}"):
        sub = s[len("${localWorkspaceFolder}"):]
        if ".." in sub.split("/"):
            return "escapes the project"
        return None
    if CONTRACT.segment_pattern.match(s.rsplit("/", 1)[-1]):
        return "credential-named path"
    return None


def config_problems(cfg: dict, source_text: str) -> list[str]:
    """Members of a devcontainer.json that name a credential or a host path (CT-001)."""
    problems: list[str] = []
    for i, m in enumerate(cfg.get("mounts") or []):
        mount = devcfg.parse_mount(m)
        if mount is None:
            problems.append(f"mounts[{i}] is not a mount")
            continue
        if str(mount.get("type")) == "bind":
            why = host_path_problem(devcfg.mount_source(mount))
            if why:
                problems.append(f"mounts[{i}] source: {why}")
        target = devcfg.mount_target(mount) or ""
        if "/run/secrets" in target or CONTRACT.segment_pattern.match(target.rsplit("/", 1)[-1]):
            problems.append(f"mounts[{i}] target names a credential")
    wm = cfg.get("workspaceMount")
    if isinstance(wm, str):
        why = host_path_problem(devcfg.mount_source(devcfg.parse_mount(wm) or {}))
        if why:
            problems.append(f"workspaceMount source: {why}")
    for member in ("containerEnv", "remoteEnv"):
        for k, v in (cfg.get(member) or {}).items():
            if CONTRACT.name_pattern.search(k):
                problems.append(f"{member}.{k} is named like a credential")
            refs = devcfg.references(v)
            if any(CONTRACT.name_pattern.search(r) or r in HOME_REFS for r in refs):
                problems.append(f"{member}.{k} refers to a host credential variable")
    args = cfg.get("runArgs") or []
    for i, a in enumerate(args):
        if isinstance(a, str) and re.match(r"^(--env-file|--env|-e|--volume|-v|--mount|--privileged|--device|--secret)\b", a):
            problems.append(f"runArgs[{i}] is {a.split('=')[0]}")
        if isinstance(a, str) and CRED_WORDS.search(a) and a.startswith("-"):
            problems.append(f"runArgs[{i}] names a credential")
    if cfg.get("secrets"):
        problems.append("secrets member present")
    if "dockerComposeFile" in cfg:
        problems.append("dockerComposeFile present (a Compose env_file cannot be ruled out)")
    for hook in HOOKS:
        if hook in cfg and CRED_WORDS.search(json.dumps(cfg[hook])):
            problems.append(f"{hook} names a credential")
    for fid, opts in (cfg.get("features") or {}).items():
        if isinstance(opts, dict):
            for k, v in opts.items():
                if CONTRACT.name_pattern.search(k) or devcfg.references(v):
                    problems.append(f"feature option {k} names a credential")
    if (cfg.get("build") or {}).get("options"):
        problems.append("build.options present")
    for k, v in ((cfg.get("build") or {}).get("args") or {}).items():
        if CONTRACT.name_pattern.search(k) or devcfg.references(v):
            problems.append(f"build.args.{k} names a credential")
    return problems


def direct_modules(go_mod: str) -> list[str]:
    mods = []
    in_block = False
    for line in go_mod.splitlines():
        s = line.strip()
        if s.startswith("require ("):
            in_block = True
            continue
        if in_block and s == ")":
            in_block = False
            continue
        if in_block or s.startswith("require "):
            body = s[len("require "):] if s.startswith("require ") else s
            if body and not body.startswith("//") and "// indirect" not in body:
                mods.append(body.split()[0])
    return mods


def go_imports(text: str) -> list[str]:
    out = []
    for block in re.findall(r"import\s*\(([^)]*)\)", text, re.S):
        out += re.findall(r'"([^"]+)"', block)
    out += re.findall(r'^import\s+(?:\w+\s+)?"([^"]+)"', text, re.M)
    return out


@journey("J-CT-01", CONTRACT.covers("J-CT-01"))
def j_ct_01(t: T) -> None:
    repo = t.ctx.repo
    subjects: list[tuple[str, Path]] = []
    for name in ("minimal", "curated"):
        subjects.append((f"templates/src/{name}", repo / "templates" / "src" / name))
    for name in ("minimal", "customized", "custom-user", "bind-home"):
        subjects.append((f"examples/{name}", repo / "examples" / name))
    for label, root in subjects:
        with t.case(label):
            if not t.require_dir(root):
                continue
            dc = root / ".devcontainer" / "devcontainer.json"
            if not t.require_file(dc):
                continue
            try:
                cfg = devcfg.load(dc)
            except ValueError as exc:
                t.check(False, f"devcontainer.json parses ({type(exc).__name__})")
                continue
            t.eq(config_problems(cfg, dc.read_text()), [],
                 "no mount, env, runArgs, secrets, hook, env_file or Feature option names a credential "
                 "or a host path outside the project (CT-001, CT-003)")
            compose = [p for p in root.rglob("*") if p.is_file() and re.match(r"(?i)(docker-)?compose.*\.ya?ml$", p.name)]
            for p in compose:
                t.check("env_file" not in p.read_text(), f"{p.name} holds no env_file (CT-001)")
    with t.case("Go module list and imports (CT-005)"):
        gm = repo / "go.mod"
        if t.require_file(gm):
            bad = [m for m in direct_modules(gm.read_text()) if FORBIDDEN_MODULES.search(m)]
            t.eq(bad, [], "no cryptography, broker or secret-provider module is a direct dependency")
        bad_imports: list[str] = []
        for top in ("cmd", "internal"):
            for p in (repo / top).rglob("*.go") if (repo / top).is_dir() else []:
                for imp in go_imports(p.read_text(errors="replace")):
                    if CRYPTO_STDLIB.match(imp) or FORBIDDEN_MODULES.search(imp):
                        bad_imports.append(f"{p.relative_to(repo)}: {imp}")
        t.eq(sorted(set(bad_imports) - TLS_CLIENT), [], "no Go file imports a cryptography, broker or secret-provider package")


# --- J-CT-02 ----------------------------------------------------------------

def git_ls_files(repo: Path, root: str) -> list[str] | None:
    try:
        cp = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", root],
                            capture_output=True, timeout=30,
                            env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    if cp.returncode != 0:
        return None
    return [f for f in cp.stdout.decode(errors="replace").split("\0") if f]


def home_mounts(cfg: dict) -> list[dict]:
    user = cfg.get("containerUser")
    out = []
    for m in cfg.get("mounts") or []:
        mount = devcfg.parse_mount(m)
        if mount and devcfg.mount_target(mount) == f"/home/{user}":
            out.append(mount)
    return out


def sensitive_goldens(golden: list[dict]) -> list[dict]:
    return [e for e in golden if e.get("class") == "sensitive"]


def pointer_value(cfg: dict, pointer: str):
    node = cfg
    for tok in pointer.lstrip("/").split("/"):
        tok = tok.replace("~1", "/").replace("~0", "~")
        node = node[int(tok)] if isinstance(node, list) else node[tok]
    return node


def card_rows(page_text: str) -> dict[str, str]:
    """name -> value cell of the review card table of a recipe page."""
    page = docs.parse(page_text)
    return docs.card(page.section("review-card"))[1]


def normalise_access(text: str) -> str | None:
    s = text.lower().replace("`", "")
    if re.search(r"read[- ]?only|\bro\b|readonly", s):
        return "read_only"
    if re.search(r"read[- ]?(and[- ]|/)?write|\brw\b", s):
        return "read_write"
    return None


@journey("J-CT-02", CONTRACT.covers("J-CT-02"))
def j_ct_02(t: T) -> None:
    repo = t.ctx.repo
    ns = CONTRACT.ns_interfaces["examples"]
    for name, ex in CONTRACT.credential_examples.items():
        with t.case(name):
            root = repo / ex["root"]
            mode = ex["mode"]
            if not t.require_dir(root):
                continue
            dc_path = root / ".devcontainer" / "devcontainer.json"
            if not t.require_file(dc_path):
                continue
            text = dc_path.read_text()
            try:
                cfg = devcfg.load(dc_path)
            except ValueError as exc:
                t.check(False, f"devcontainer.json parses ({type(exc).__name__})")
                continue
            # NS-040 shape (CT-020)
            t.eq(cfg.get("build"), {"dockerfile": ns["build"]["dockerfile"], "context": ns["build"]["context"]},
                 "build is the Dockerfile and context of native-starters@v1 examples (CT-020)")
            t.require_file(root / ".devcontainer" / "Dockerfile")
            t.eq([m for m in ns["forbiddenMembers"] if m in cfg], [], "no forbidden member (image, dockerComposeFile, aibox)")
            user = cfg.get("containerUser")
            t.check(bool(user) and user == cfg.get("remoteUser"), "containerUser equals remoteUser, both explicit (CT-020)",
                    actual={"containerUser": user, "remoteUser": cfg.get("remoteUser")})
            hm = home_mounts(cfg)
            t.eq(len(hm), 1, "exactly one home mount (CT-020)")
            if hm:
                t.eq((hm[0].get("type"), str(hm[0].get("source", "")).startswith("aibox-home-")),
                     ("volume", True), "the home mount is the named volume of native-starters@v1")
            # markers (CT-012)
            t.check(devcfg.marker_region(text, mode) is not None,
                    f"exactly one ordered pair of // BEGIN recipe:{mode} and // END recipe:{mode} lines (CT-012)")
            other = sorted(set(re.findall(r"//\s*(?:BEGIN|END) recipe:([a-z-]+)", text)) - {mode})
            t.eq(other, [], "no marker of another mode: the example requests exactly one transfer mode (CT-021)")
            # reference request set (CT-021)
            ref_path = repo / "docs" / "specs" / "credential-transfer" / "v3" / ex["referenceRequests"]
            ref = devcfg.load(ref_path)
            mine = [(p, json.dumps(v, sort_keys=True)) for p, v in devcfg.scope_members(cfg)]
            want = [(p, json.dumps(v, sort_keys=True)) for p, v in devcfg.scope_members(ref)]
            t.eq(mine, want, "scope members equal the reference request set, member for member, no other (CT-021)")
            # .gitignore and tracked files (CT-023)
            ignore = devcfg.gitignore_entries(root / ".gitignore", root / ".devcontainer" / ".gitignore")
            t.eq(sorted(set(ex["ignore"]) - ignore), [], ".gitignore holds every `ignore` entry (CT-023)")
            tracked = git_ls_files(repo, ex["root"])
            if not t.check(tracked is not None, "git ls-files lists the example"):
                tracked = []
            t.check(bool(tracked), "the example has tracked files")
            prefix = ex["root"].rstrip("/") + "/"
            bad = [f for f in tracked if devcfg.matches_never_tracked(f[len(prefix):], ex["neverTracked"])]
            t.eq(bad, [], "no tracked file matches neverTracked (CT-023)")
            # no credential value (CT-021)
            leaks = []
            for p in root.rglob("*"):
                if p.is_file() and p.stat().st_size < 1 << 20:
                    body = p.read_text(errors="replace")
                    if SHAPE.search(body) or ARMOUR.search(body):
                        leaks.append(str(p.relative_to(root)))
            t.eq(leaks, [], "no file of the example holds a canary shape or private-key armour (CT-021)")
            # review card agreement (CT-021) and mode specifics
            page_path = repo / CONTRACT.modes[mode]["recipePath"]
            if t.require_file(page_path, f"recipe page {CONTRACT.modes[mode]['recipePath']}"):
                card = card_rows(page_path.read_text())
                t.check(bool(card), "the recipe page has a review card table")
                golden = json.loads((repo / "docs" / "specs" / "credential-transfer" / "v3" / ex["goldenRequests"]).read_text())
                for g in sensitive_goldens(golden):
                    member = pointer_value(cfg, g["input"])
                    blob = " ".join([card.get("hostSource", ""), card.get("devcontainerInput", ""),
                                     card.get("containerTarget", "")])
                    t.check(g["target"] in blob, f"card names the target {g['target']} of {g['input']}")
                    for ref_name in devcfg.references(member):
                        t.check(ref_name in blob or "${localEnv:" + ref_name + "}" in blob,
                                f"card names the source token {ref_name} of {g['input']}")
                    if g["access"] != "not_applicable":
                        t.eq(normalise_access(card.get("access", "")), g["access"],
                             f"card access agrees with the file for {g['input']}")
                t.check(bool(card.get("lifetime", "").strip("` ")), "card states a lifetime")
            check_mode_shape(t, name, mode, cfg, root)


def check_mode_shape(t: T, name: str, mode: str, cfg: dict, root: Path) -> None:
    mounts = [(m, devcfg.parse_mount(m)) for m in cfg.get("mounts") or []]
    binds = [(m, p) for m, p in mounts if p and str(p.get("type")) == "bind"]
    if mode in ("file-bind", "sops-age"):
        t.eq(len(binds), 1, "exactly one bind mount (CT-043)")
        for _, p in binds:
            t.check(devcfg.mount_readonly(p), "the bind mount is read-only (CT-043)")
            src = devcfg.mount_source(p) or ""
            t.check(host_path_problem(src) is None and not src.endswith("/"),
                    "the source is one named file, not a home, ~/.ssh, ~/.config or a parent (CT-045)", actual=src)
            t.check(re.fullmatch(r"\$\{localEnv:[A-Za-z_][A-Za-z0-9_]*\}", src) is not None
                    or src.startswith("${localWorkspaceFolder}/"),
                    "the source is a variable reference or a project file", actual=src)
            t.check(CONTRACT.segment_pattern.match(src.rsplit("/", 1)[-1]) is None or src.startswith("${localEnv:"),
                    "the source file name carries no home or credential directory name")
    if mode == "agent-socket":
        t.eq(len(binds), 1, "exactly one bind mount: the agent socket (CT-046)")
        for _, p in binds:
            t.eq(devcfg.mount_source(p), "${localEnv:SSH_AUTH_SOCK}", "the socket comes from ${localEnv:SSH_AUTH_SOCK} (CT-046)")
        env = {**(cfg.get("containerEnv") or {}), **(cfg.get("remoteEnv") or {})}
        t.eq(sorted(env), ["SSH_AUTH_SOCK"], "only SSH_AUTH_SOCK is set (CT-046)")
        t.check(not [m for _, m in mounts if m and SOCKET_BASENAME.match((devcfg.mount_source(m) or "").rsplit("/", 1)[-1])],
                "no runtime socket is mounted (CT-034)")
    if mode == "env-var":
        t.eq(len(binds), 0, "the env example mounts no host path")
        env = {**(cfg.get("containerEnv") or {}), **(cfg.get("remoteEnv") or {})}
        for k, v in env.items():
            t.check(re.fullmatch(r"\$\{localEnv:[A-Za-z_][A-Za-z0-9_]*\}", str(v)) is not None,
                    f"{k} is a ${{localEnv:NAME}} reference, never a literal (CT-048)")
    if mode == "sops-age":
        cipher = [p for p in root.rglob("*") if p.is_file() and re.search(r"(?i)(\.enc\b|\.sops\b|cipher)", p.name)]
        if t.check(bool(cipher), "the SOPS example holds a ciphertext placeholder (CT-050)"):
            for p in cipher:
                body = p.read_text(errors="replace")
                t.check("ENC[" in body or "sops" in body.lower() or "placeholder" in body.lower(),
                        f"{p.name} is marked as a ciphertext placeholder")
                t.check("AGE-SECRET-KEY" not in body, f"{p.name} holds no age secret key (CT-050)")
        t.eq([p.name for p in root.rglob("*") if p.is_file() and p.suffix in (".dec", ".agekey")], [],
             "no plaintext or age key file in the example (CT-050)")
