"""J-AU-01, 03, 05, 13, 14: contract coherence, recipes and the example, the Features, documentation, v0 disposition."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from . import core, schema as js
from .core import Ctx, MissingInput, canon, journey, run, schema_errors

SCHEMA_ID = "https://github.com/projectious-work/aibox/blob/main/spec/audio-bridge/v1/schemas/{}"


# ---- JSON with comments (string-aware)
def read_jsonc(text: str):
    out, i, n, instr, esc = [], 0, len(text), False, False
    while i < n:
        ch = text[i]
        if instr:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                instr = False
            i += 1
            continue
        if ch == '"':
            instr = True
            out.append(ch)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(ch)
        i += 1
    s = re.sub(r",(\s*[}\]])", r"\1", "".join(out)) if True else ""
    return json.loads(s)


def need_file(ctx: Ctx, rel: str, why: str) -> Path | None:
    p = ctx.tools.repo / rel
    if not p.is_file():
        ctx.missing(rel, why)
        return None
    return p


def forbidden_hits(text: str, forbidden: list[str], *, docs: bool = False) -> list[str]:
    """Members of bridge.forbidden found in `text` (a JSON document or a plan)."""
    hits = []
    low = text.lower()
    for f in forbidden:
        if f in ("privileged", "capAdd", "securityOpt"):
            if re.search(rf'"{f}"\s*:', text):
                hits.append(f)
        elif f.startswith("--"):
            if f in text:
                hits.append(f)
        elif f == "a mount of /dev/snd":
            if "/dev/snd" in text:
                hits.append(f)
        elif f == "a cookie mount":
            if re.search(r"cookie", low):
                hits.append(f)
        elif f == "the Docker socket":
            if "docker.sock" in low:
                hits.append(f)
        elif f in text:
            hits.append(f)
    return hits


# ---- J-AU-01
@journey("J-AU-01")
def j01(ctx: Ctx):
    """Contract coherence.

    Checks AU-140 (the schemas, the fixtures, the goldens, the traceability and the freeze are coherent)."""
    c, repo = ctx.c, ctx.tools.repo
    uv = ctx.tool("uv", "uv", "scripts/spec/check-audio-fixtures.py runs through `uv run --script`")
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(ctx.tmp("home")), "LANG": "C"}
    for k in ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR", "UV_TOOL_DIR"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    r = run([uv, "run", "--script", "scripts/spec/check-audio-fixtures.py"], env=env, cwd=repo, timeout=600)
    ctx.check(r.exit == 0 and "ok" in r.out, "the fixture checker of the specification passes", r.describe())
    r = run(["python3", ".standards/standards.py", "check-specs", "--base", "origin/main"], env=env, cwd=repo, timeout=300)
    errs = [l for l in (r.out + r.err).splitlines() if "docs/specs/audio-bridge/" in l and l.startswith("error")]
    ctx.check(r.exit is not None and not errs, "check-specs reports no error for a path under docs/specs/audio-bridge/", errs[:5] or r.describe())
    # an independent re-check of the schemas and the fixtures with this suite's validator
    names = sorted(p.name for p in (c.spec / "schemas").glob("*.schema.json"))
    ctx.check(len(names) == 6, "six schemas exist", names)
    for n in names:
        s = c.json(f"schemas/{n}")
        ctx.check(s.get("$schema") == "https://json-schema.org/draft/2020-12/schema" and s.get("$id") == SCHEMA_ID.format(n),
                  f"{n}: Draft 2020-12 with the $id of this version", [s.get("$schema"), s.get("$id")])
        ctx.check(not js.compiles(s), f"{n}: every keyword is understood", js.compiles(s)[:3])
    index = c.fixture("INDEX.json")
    for grp in index["validate"]:
        s = c.schema(grp["schema"])
        for f in grp["valid"]:
            doc = c.fixture(f)
            doc = doc[grp["member"]] if "member" in grp else doc
            e = schema_errors(doc, s)
            ctx.check(not e, f"{f} validates against {grp['schema']}", e)
        for f in grp["invalid"]:
            ctx.check(bool(schema_errors(c.fixture(f), s)), f"{f} is rejected by {grp['schema']}")
    on_disk = sorted(str(p.relative_to(c.spec / "fixtures")) for p in (c.spec / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
    ctx.eq(sorted(index["files"]), on_disk, "INDEX.json lists exactly the files under fixtures/")
    # traceability
    reqs = re.findall(r"^\| (AU-\d{3}) \|.*\| ((?:J-AU-\d\d(?:, )?)+) \|\s*$", c.text("requirements.md"), re.M)
    rid = {r for r, _ in reqs}
    jt = c.journeys_table()
    jid = {j for j, _, _ in jt}
    cited = {x for _, v in reqs for x in re.findall(r"J-AU-\d\d", v)}
    ctx.check(cited <= jid and jid <= cited, "each requirement cites existing journeys and every journey is cited", sorted(cited ^ jid))
    for j, _, cov in jt:
        ctx.check(set(cov) <= rid and cov, f"{j}: covers existing requirements", sorted(set(cov) - rid))
    for it in c.interfaces["v0Disposition"]:
        ctx.check(it.get("reqs") and set(it["reqs"]) <= rid and it.get("disposition") in ("preserved", "changed", "dropped") and it.get("reason"),
                  f"v0Disposition {it['item'][:40]!r} cites existing requirements with a disposition and a reason", it.get("reqs"))
    fp = c.freeze_problems()
    ctx.check(not fp["missing"] and not fp["changed"], "FREEZE.sha256 matches the files (the contract is frozen)", fp)
    g = run(["git", "ls-files", "--", "docs/specs/audio-bridge"], env=env, cwd=repo)
    tracked = sorted(x[len("docs/specs/audio-bridge/v1/"):] for x in g.out.split() if x.startswith("docs/specs/audio-bridge/v1/"))
    disk = sorted(str(p.relative_to(c.spec)) for p in c.spec.rglob("*") if p.is_file())
    ctx.check(g.exit == 0 and tracked == disk, "tracked files equal files on disk", sorted(set(tracked) ^ set(disk))[:6])
    st = run(["git", "status", "--porcelain", "--ignored", "--", "docs/specs/audio-bridge"], env=env, cwd=repo)
    ctx.check(st.exit == 0 and st.out.strip() == "", "nothing under docs/specs/audio-bridge is ignored or untracked", st.out[:200])


# ---- J-AU-03
@journey("J-AU-03")
def j03(ctx: Ctx):
    """Recipes and the example.

    Checks AU-010 (recipes validate), AU-011 (PULSE_SERVER and AUDIODRIVER), AU-012 (port attribute), AU-013
    (add-host only for tcp-linux-engine), AU-014 (socket mount), AU-015 (asound.conf), AU-016 (no forbidden
    member), AU-017 (the example), AU-082 (plans hold no forbidden member) and AU-091 (no cookie)."""
    c = ctx.c
    iface = c.interfaces
    schema = c.schema("bridge-recipe")
    recipes = {}
    for rid, meta in iface["recipes"].items():
        d = c.fixture(meta["fixture"].replace("fixtures/", "", 1))
        recipes[rid] = d
        ctx.check(not schema_errors(d, schema), f"{rid} validates", schema_errors(d, schema))
    for f in sorted((c.spec / "fixtures/recipes/invalid").glob("r*.json")):
        ctx.check(bool(schema_errors(json.loads(f.read_text()), schema)), f"{f.name} is rejected")
    # recipe rules from the requirement texts
    for rid, d in recipes.items():
        dc = d["devcontainer"]
        route = iface["recipes"][rid]["route"]
        env = dc.get("containerEnv", {})
        if route == "tcp":
            m = re.fullmatch(r"tcp:([A-Za-z0-9.-]+):(\d+)", env.get("PULSE_SERVER", ""))
            ctx.check(m is not None, f"{rid}: PULSE_SERVER has the tcp form", env)
            if m:
                ctx.eq(dc.get("portsAttributes", {}).get(m.group(2)), {"onAutoForward": "ignore"}, f"{rid}: the port ignores auto-forward (AU-012)")
            ctx.eq(env.get("AUDIODRIVER"), "pulseaudio", f"{rid}: AUDIODRIVER is pulseaudio (AU-011)")
        else:
            ctx.check("portsAttributes" not in dc or not dc["portsAttributes"], f"{rid}: a socket recipe has no port attribute")
            ctx.check(any("/run/user/1000/pulse" in m and "readonly" in m for m in dc.get("mounts", [])), f"{rid}: the pulse directory is mounted read-only (AU-014)")
        add_host = [a for a in dc.get("runArgs", []) if a.startswith("--add-host")]
        ctx.check(bool(add_host) == (rid == "tcp-linux-engine"), f"{rid}: --add-host appears only for tcp-linux-engine (AU-013)", add_host)
        ctx.check(any(m.endswith("/etc/asound.conf,readonly") or "target=/etc/asound.conf" in m and "readonly" in m for m in dc.get("mounts", [])),
                  f"{rid}: /etc/asound.conf is mounted read-only (AU-015)")
        ctx.check(not forbidden_hits(json.dumps(d), iface["bridge"]["forbidden"]), f"{rid}: no forbidden member (AU-016)", forbidden_hits(json.dumps(d), iface["bridge"]["forbidden"]))
    ctx.eq(recipes["tcp-host-docker"]["devcontainer"]["containerEnv"]["PULSE_SERVER"], iface["bridge"]["defaultServer"], "the default server is tcp:host.docker.internal:4714 (AU-011)")
    # plans
    for p in sorted((c.spec / "fixtures/host-plan").glob("T*.json")):
        h = forbidden_hits(p.read_text(), iface["bridge"]["forbidden"])
        ctx.check(not h, f"{p.name}: no forbidden member (AU-082, AU-016)", h)
    # the example
    ex = iface["example"]
    base = ctx.tools.repo / ex["dir"]
    dj = need_file(ctx, f"{ex['dir']}/.devcontainer/devcontainer.json", "the example of AU-017")
    asound = need_file(ctx, f"{ex['dir']}/.devcontainer/audio/asound.conf", "the example's ALSA route (AU-015)")
    if dj:
        d = read_jsonc(dj.read_text())
        rec = recipes[ex["recipe"]]["devcontainer"]
        for k, v in rec.items():
            ctx.eq(d.get(k, [] if v == [] else None), v, f"the example's {k} equals the recipe {ex['recipe']} (AU-017)")
        feats = sorted(d.get("features", {}).keys())
        ctx.eq(feats, sorted(ex["features"]), "the example selects exactly the two Features at :1 (AU-017)")
        ctx.check(not [k for k in d if k.endswith("Command")], "the example holds no lifecycle command", [k for k in d if k.endswith("Command")])
        h = forbidden_hits(dj.read_text(), iface["bridge"]["forbidden"])
        ctx.check(not h, "the example holds no forbidden member (AU-016, AU-091)", h)
    if asound:
        ctx.check(asound.read_bytes() == c.path("fixtures/recipes/asound.conf").read_bytes(), "asound.conf is byte-equal to the fixture (AU-015)")
    ctx.check(set(os.listdir(base / ".devcontainer")) <= {"devcontainer.json", "audio", "Dockerfile", "install-tools.sh", ".gitignore"} if base.is_dir() else True, "the example holds no file beyond its two and the native starter files", None)


# ---- J-AU-05
FAKES = {
    "apt-get": """#!/bin/sh
printf '%s\\n' "$*" >> "$FAKE_STATE/apt.log"
touch "$FAKE_STATE/installed"
cmd=""
for a in "$@"; do case "$a" in -*) ;; *) cmd=$a; break ;; esac; done
case "$cmd" in
  update) mkdir -p "$AIBOX_FEATURE_ROOT/var/lib/apt/lists"; : > "$AIBOX_FEATURE_ROOT/var/lib/apt/lists/fake_Packages" ;;
  install) seen=0; for a in "$@"; do if [ $seen = 0 ]; then [ "$a" = install ] && seen=1; continue; fi
    case "$a" in -*) continue ;; esac; echo "${a%%=*}" >> "$FAKE_STATE/installed"; done; sort -u -o "$FAKE_STATE/installed" "$FAKE_STATE/installed" ;;
  purge|remove|clean) ;;
  *) echo "fake apt-get: unsupported: $*" >&2; exit 2 ;;
esac
""",
    "apt-cache": """#!/bin/sh
shift
for p in "$@"; do printf '%s:\\n  Installed: (none)\\n  Candidate: 1.0-1\\n  Version table:\\n     1.0-1 500\\n' "$p"; done
""",
    "dpkg": """#!/bin/sh
[ "$1" = --print-architecture ] && { cat "$FAKE_STATE/arch"; exit 0; }
echo "fake dpkg: unsupported: $*" >&2; exit 2
""",
    "dpkg-query": """#!/bin/sh
touch "$FAKE_STATE/installed"
shift
fmt='${Package}\\n'
case "$1" in --showformat=*) fmt=${1#--showformat=}; shift ;; esac
show() { printf '%s\\n' "$fmt" | sed -e "s/\\${Package}/$1/g" -e 's/\\${db:Status-Status}/installed/g' -e 's/\\\\n$//'; }
if [ $# -eq 0 ]; then for p in $(sort -u "$FAKE_STATE/installed"); do show "$p"; done; exit 0; fi
rc=0; for p in "$@"; do if grep -qx "$p" "$FAKE_STATE/installed"; then show "$p"; else rc=1; fi; done; exit $rc
""",
}

OS_RELEASE = 'NAME="Debian GNU/Linux"\nVERSION_ID="13"\nVERSION_CODENAME=trixie\nID=debian\n'


class Box:
    """A fake container root with fake package tools; runs an install.sh the way the Dev Container CLI does."""

    def __init__(self, ctx: Ctx, label: str, arch: str = "amd64"):
        self.base = ctx.tmp(label)
        self.root, self.state, self.bin = self.base / "root", self.base / "state", self.base / "bin"
        for d in (self.root / "etc", self.root / "var/lib/apt/lists", self.state, self.bin):
            d.mkdir(parents=True, exist_ok=True)
        (self.root / "etc/os-release").write_text(OS_RELEASE)
        (self.state / "arch").write_text(arch + "\n")
        (self.state / "installed").write_text("")
        for n, body in FAKES.items():
            core.write(self.bin / n, body, 0o755)

    def run(self, feature_dir: Path, options: dict | None = None) -> core.Result:
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.state), "TMPDIR": str(self.state), "AIBOX_FEATURE_ROOT": str(self.root),
               "FAKE_STATE": str(self.state)}
        env.update({k.upper(): str(v) for k, v in (options or {}).items()})
        return run(["/bin/sh", str(feature_dir / "install.sh")], env=env, cwd=feature_dir, timeout=120)

    def apt(self) -> list[str]:
        p = self.state / "apt.log"
        return p.read_text().splitlines() if p.exists() else []

    def files(self) -> list[str]:
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file() and "var/lib/apt/lists" not in str(p) and p.name != "os-release")


def copy_feature(ctx: Ctx, src: Path) -> Path:
    dst = ctx.tmp("feature") / src.name
    shutil.copytree(src, dst)
    return dst


def build_binaries(ctx: Ctx, out: Path, arch: str) -> Path | None:
    go = ctx.tools.go
    env = {"PATH": f"{os.path.dirname(go)}:/usr/bin:/bin", "HOME": str(ctx.tmp("gohome")), "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch,
           "GOFLAGS": "-mod=readonly", "GOCACHE": str(ctx.tmp("gocache")), "GOTOOLCHAIN": "local"}
    for k in ("GOMODCACHE", "GOPATH", "GOPROXY", "GOSUMDB"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    out.parent.mkdir(parents=True, exist_ok=True)
    r = run([go, "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), "./cmd/aibox-audio"],
            env=env, cwd=ctx.tools.repo, timeout=900)
    return out if r.exit == 0 and out.is_file() else None


@journey("J-AU-05")
def j05(ctx: Ctx):
    """The client Feature and the helper Feature.

    Checks AU-004 (audio/voice is the atomic Feature), AU-005 (no mustNotDeclare member), AU-006 (all four
    packages or none), AU-051 (the helper is not in audio/voice) and AU-059 (audio/diagnostics 1.0.0: the
    reproducible build, SHA256SUMS, verification, the version option, installs nothing else)."""
    c, repo = ctx.c, ctx.tools.repo
    iface = c.interfaces
    feat, owned = iface["feature"], iface["ownedFeature"]
    vdir = repo / "features/src/audio/voice"
    ddir = repo / "features/src/audio/diagnostics"
    mf = need_file(ctx, "features/src/audio/voice/devcontainer-feature.json", "the client Feature manifest")
    need_file(ctx, "features/src/audio/voice/install.sh", "the client Feature installer")
    if mf:
        m = json.loads(mf.read_text())
        ctx.check(m.get("options", {}) == {} and not [k for k in feat["mustNotDeclare"] if k in m], "audio/voice has no options and declares none of mustNotDeclare (AU-005)",
                  [k for k in feat["mustNotDeclare"] if k in m])
        text = "\n".join(p.read_text(errors="replace") for p in vdir.rglob("*") if p.is_file())
        ctx.check("aibox-audio" not in text, "aibox-audio is not in audio/voice (AU-051)")
        # the catalog row
        cat = json.loads((repo / "docs/specs/tool-catalog/v1/catalog/v1-05-features.json").read_text())
        rows = json.dumps(cat)
        ctx.check(all(p in rows for p in feat["packages"]), "the tool-catalog entry names the four packages (AU-004)")
        box = Box(ctx, "voice")
        (box.state / "installed").write_text("")
        r = box.run(vdir)
        inst = [l for l in box.apt() if re.search(r"(^|\s)install(\s|$)", l)]
        names = sorted(w for w in inst[0].split() if not w.startswith("-") and w != "install") if inst else []
        ctx.check(r.exit == 0 and len(inst) == 1 and names == sorted(feat["packages"]),
                  "the installer makes exactly one apt-get install naming exactly the four packages (AU-004, AU-006)", {"apt": box.apt(), "run": r.describe()})
        ctx.check(all(re.search(r"(^|\s)(install|update|clean)(\s|$)", l) for l in box.apt()), "no other apt-get verb than update, install and clean is used", box.apt())
        other = repo / "features/src/diagramming/graphviz"
        if other.is_dir():
            b2 = Box(ctx, "other")
            r2 = b2.run(other)
            ctx.check(not any(p in " ".join(b2.apt()) for p in feat["packages"]), "another Feature's installer never names the audio packages (AU-006)", b2.apt())
    # the helper Feature
    dm = need_file(ctx, "features/src/audio/diagnostics/devcontainer-feature.json", "the helper Feature manifest")
    need_file(ctx, "features/src/audio/diagnostics/install.sh", "the helper Feature installer")
    if not dm:
        return
    m = json.loads(dm.read_text())
    ctx.check(m.get("id") == owned["metadata"]["id"] and m.get("version") == "1.0.0", "audio/diagnostics has id diagnostics and version 1.0.0 (AU-059)", [m.get("id"), m.get("version")])
    ctx.check(not [k for k in owned["mustNotDeclare"] if k in m], "audio/diagnostics declares none of mustNotDeclare (AU-059)", [k for k in owned["mustNotDeclare"] if k in m])
    ctx.eq(m.get("options"), owned["metadata"]["options"], "its only option is version, enum [1.0.0], default 1.0.0")
    ctx.check(not m.get("dependsOn") and not m.get("installsAfter"), "it depends on no other Feature (AU-059)")
    go = ctx.tools.go
    if not go:
        ctx.missing("go", "J-AU-05 builds audio/diagnostics twice for both architectures")
        return
    shas = {}
    for arch in ("amd64", "arm64"):
        a = build_binaries(ctx, ctx.tmp(f"b1-{arch}") / f"aibox-audio-linux-{arch}", arch)
        b = build_binaries(ctx, ctx.tmp(f"b2-{arch}") / f"aibox-audio-linux-{arch}", arch)
        if not (a and b):
            ctx.check(False, f"cmd/aibox-audio builds for linux/{arch}", "go build failed or ./cmd/aibox-audio is missing")
            continue
        ctx.check(core.sha256_file(a) == core.sha256_file(b), f"two builds for {arch} give one SHA-256 (AU-059)", [core.sha256_file(a), core.sha256_file(b)])
        shas[arch] = a
    if len(shas) < 2:
        return
    # the package: bin/ and SHA256SUMS are made by the publish step; use them where the source tree holds them, otherwise stage the builds
    staged = copy_feature(ctx, ddir)
    (staged / "bin").mkdir(exist_ok=True)
    for arch, p in shas.items():
        shutil.copy2(p, staged / "bin" / f"aibox-audio-linux-{arch}")
        os.chmod(staged / "bin" / f"aibox-audio-linux-{arch}", 0o755)
    sums = "".join(f"{core.sha256_file(staged / 'bin' / f'aibox-audio-linux-{a}')}  bin/aibox-audio-linux-{a}\n" for a in ("amd64", "arm64"))
    core.write(staged / "SHA256SUMS", sums)
    ctx.note("packageStaging", "bin/ and SHA256SUMS were staged by the test (R-F3)")
    for arch in ("amd64", "arm64"):
        box = Box(ctx, f"diag-{arch}", arch)
        r = box.run(staged)
        exe = box.root / "usr/local/bin/aibox-audio"
        ctx.check(r.exit == 0 and exe.is_file(), f"the installer installs /usr/local/bin/aibox-audio for {arch}", r.describe())
        if exe.is_file():
            ctx.check(stat.S_IMODE(exe.stat().st_mode) == 0o755, f"the executable has mode 0755 ({arch})")
            ctx.check(core.sha256_file(exe) == core.sha256_file(shas[arch]), f"the installed file is the {arch} binary only")
            files = box.files()
            allowed = {"usr/local/bin/aibox-audio", "var/lib/aibox-features/diagnostics/version"}
            ctx.check(set(files) <= allowed or all(f in allowed or f.startswith("var/lib/aibox-features/") for f in files),
                      f"nothing is installed beyond the executable and the marker file ({arch})", files)
            if arch == "amd64" and os.uname().machine in ("x86_64", "AMD64"):
                v = run([str(exe), "--version"], env={"PATH": "/usr/bin:/bin"}, cwd=str(box.base))
                ctx.check(v.exit == 0 and v.out.strip() == "aibox-audio 1.0.0", "--version of the installed binary equals the Feature version", v.describe())
        ctx.check(not [l for l in box.apt() if "install" in l], f"the helper installs no package ({arch})", box.apt())
    # corruption and the version option
    bad = copy_feature(ctx, staged)
    with open(bad / "bin/aibox-audio-linux-amd64", "ab") as fh:
        fh.write(b"\0corrupt")
    box = Box(ctx, "diag-corrupt")
    r = box.run(bad)
    ctx.check(r.exit != 0 and "AIBOX_FEATURE_VERIFICATION_FAILED" in r.out + r.err and not (box.root / "usr/local/bin/aibox-audio").exists(),
              "a corrupted binary fails with AIBOX_FEATURE_VERIFICATION_FAILED and installs nothing (AU-059)", r.describe())
    box = Box(ctx, "diag-version")
    r = box.run(staged, {"version": "0.0.1"})
    ctx.check(r.exit != 0 and not (box.root / "usr/local/bin/aibox-audio").exists(), "the version option 0.0.1 is refused (AU-059)", r.describe())
    # installer selects by dpkg
    text = (ddir / "install.sh").read_text() + "".join(p.read_text(errors="replace") for p in (ddir / "lib").glob("*") if p.is_file()) if (ddir / "lib").is_dir() else (ddir / "install.sh").read_text()
    ctx.check("dpkg --print-architecture" in text, "the installer selects the binary by dpkg --print-architecture (AU-059)")


# ---- J-AU-13
def anchors_html(html: str) -> set[str]:
    return set(re.findall(r'<h2[^>]*\bid="([^"]+)"', html))


def anchors_md(md: str) -> set[str]:
    out = set()
    for h in re.findall(r"^## (.+)$", md, re.M):
        explicit = re.search(r"\{#([A-Za-z0-9_-]+)\}\s*$", h)  # a heading attribute names its anchor
        out.add(explicit.group(1) if explicit else re.sub(r"[^a-z0-9-]", "", re.sub(r"\s*\{[^}]*\}\s*$", "", h).strip().lower().replace("_", "-").replace(" ", "-")))
    return out


def _anchors_md_plain(md: str) -> set[str]:
    return {re.sub(r"[^a-z0-9-]", "", h.strip().lower().replace("_", "-").replace(" ", "-")) for h in re.findall(r"^## (.+)$", md, re.M)}


def norm(t: str) -> str:
    return re.sub(r"\s+", " ", t.replace("`", "").replace("*", "")).strip().lower()


@journey("J-AU-13")
def j13(ctx: Ctx):
    """Documentation.

    Checks AU-018 (snippets equal recipes), AU-083 (unverified plans are marked), AU-093 (privacy statements),
    AU-100 (pages, sections, the site builds without broken internal links), AU-101 (a row for each cell),
    AU-102 (a troubleshooting row for each class and cause; the privacy facts; no OAuth text)."""
    c, repo = ctx.c, ctx.tools.repo
    docs = c.interfaces["docs"]
    base = repo / docs["dir"]
    site = None
    if not (repo / "scripts/build-docs.sh").is_file():
        ctx.missing("scripts/build-docs.sh", "the v1 docs build")
    elif not ctx.tools.hugo:
        ctx.missing("hugo", "Hugo extended for scripts/build-docs.sh (the gate image)")
    else:
        dest = ctx.tmp("site")
        path = os.pathsep.join(dict.fromkeys([os.path.dirname(ctx.tools.hugo), os.path.dirname(ctx.tools.go or "/usr/bin/go"), "/usr/bin", "/bin"]))
        env = {"PATH": path, "HOME": str(ctx.tmp("hugo-home")), "LANG": "C", "HUGO_CACHEDIR": str(ctx.tmp("hugo-cache"))}
        for k in ("GOMODCACHE", "GOPATH", "GOPROXY", "GOFLAGS", "GOCACHE"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        r = run(["bash", "scripts/build-docs.sh", "--destination", str(dest / "public")], env=env, cwd=repo, timeout=1800)
        if ctx.check(r.exit == 0, "the v1 Hugo site builds", r.describe()):
            site = dest / "public"
    pages = {}
    for page, spec in docs["pages"].items():
        f = base / page
        if not f.is_file():
            ctx.missing(f"{docs['dir']}/{page}", "documentation page (AU-100)")
            continue
        md = f.read_text()
        pages[page] = md
        ctx.check(re.search(r"^title:\s*\S", md, re.M) is not None, f"{page}: front matter has a title")
        html = None
        if site:
            stem = page[:-3]
            cand = site / "docs/audio" / ("" if stem == "_index" else stem) / "index.html"
            html = cand.read_text() if cand.is_file() else None
            ctx.check(html is not None, f"{page}: the built site has the page", str(cand))
        have = anchors_md(md) | (anchors_html(html) if html else set())
        for sec in spec["sections"]:
            ctx.check(sec.replace("_", "-") in have, f"{page}: section {sec} with the anchor {sec.replace('_', '-')} (AU-100)")
        if html and site:
            bad = []
            for href in re.findall(r'href="([^"#]+)(?:#[^"]*)?"', html):
                if re.match(r"[a-z]+:", href) or href.startswith("//"):
                    continue
                m = re.match(r"/aibox/v1\.x/(.*)", href)
                rel = m.group(1) if m else (href.lstrip("/") if href.startswith("/") else None)
                if rel is None:
                    t = (cand.parent / href).resolve()
                    ok = t.exists() or (t / "index.html").exists()
                else:
                    t = site / rel
                    ok = t.is_file() or (t / "index.html").is_file()
                if not ok:
                    bad.append(href)
            ctx.check(not bad, f"{page}: no broken internal link (AU-100)", bad[:5])
    if not pages:
        return
    alltext = "\n".join(pages.values())
    nt = norm(alltext)
    # target cells (AU-101)
    hp = pages.get("host-prerequisites.md", "")
    for cell, meta in c.interfaces["targets"]["cells"].items():
        rows = [l for l in hp.splitlines() if l.lstrip().startswith("|") and l.strip().strip("|").split("|")[0].strip() == cell]
        ctx.check(bool(rows), f"{cell}: a row of the target table exists (AU-101)")
        if not rows:
            continue
        row = " ".join(rows)
        for what, val in (("recipe", meta["recipe"]), ("host", meta["host"].split()[0]), ("runtime", meta["runtime"].split(",")[0].split()[0])):
            ctx.check(norm(val) in norm(row), f"{cell}: the row names the {what} {val} (AU-101)", row[:200])
        qualified = cell in c.interfaces["targets"]["qualifiedCells"]
        ctx.check((bool(re.search(r"\bqualified\b|\byes\b", row.lower())) and "V1-22" not in row) if qualified else ("V1-22" in row and "unqualified" in row.lower() or "untested" in row.lower() or "not qualified" in row.lower()),
                  f"{cell}: the row says whether the cell is qualified, and unqualified cells name V1-22 (AU-101, AU-083)", row[:240])
        for need in meta["hostPrerequisites"]:
            ctx.check(need in alltext, f"{cell}: the prerequisite {need} is documented (AU-101)")
        plan = Path(meta["plan"]).stem
        ctx.check(plan in alltext or f"--target {cell}" in alltext, f"{cell}: the plan is named (AU-101)")
    # snippets (AU-018)
    snips = re.findall(r"<!-- recipe: ([a-z-]+) -->\s*```[a-z]*\n(.*?)```", alltext, re.S)
    seen = set()
    for rid, body in snips:
        seen.add(rid)
        rec = c.fixture(c.interfaces["recipes"][rid]["fixture"].replace("fixtures/", "", 1))["devcontainer"] if rid in c.interfaces["recipes"] else None
        try:
            got = read_jsonc("{" + body + "}") if not body.lstrip().startswith("{") else read_jsonc(body)
        except ValueError:
            ctx.check(False, f"the snippet of {rid} is JSON", body[:120])
            continue
        ctx.check(rec is not None and all(js.equal(got.get(k), v) for k, v in rec.items()), f"the snippet of {rid} equals the recipe members (AU-018)",
                  {k: [got.get(k), v] for k, v in (rec or {}).items() if not js.equal(got.get(k), v)})
    ctx.check(seen >= set(c.interfaces["recipes"]), "each recipe appears in a snippet (AU-018)", sorted(set(c.interfaces["recipes"]) - seen))
    # troubleshooting rows (AU-102)
    ts = pages.get("troubleshooting.md", "")
    rows = [l for l in ts.splitlines() if l.lstrip().startswith("|")]
    for cls in c.interfaces["diagnostics"]["classes"]:
        if cls != "none":
            ctx.check(any(f"`{cls}`" in r or cls in r for r in rows), f"troubleshooting: a row for the class {cls} (AU-102)")
    for cause, _ in c.interfaces["diagnostics"]["causes"]:
        ctx.check(any(cause in r for r in rows), f"troubleshooting: a row for the cause {cause} (AU-102)")
    for need in ("XDG_RUNTIME_DIR", "restart", "diagnostics_helper_absent"):
        ctx.check(any(need.lower() in r.lower() for r in rows), f"troubleshooting: a row for {need} (AU-102)")
    pv = norm(pages.get("privacy.md", ""))
    for fact in docs["privacyFacts"]:
        ctx.check(norm(fact) in pv or norm(fact) in nt, f"a documentation page states: {fact[:70]} (AU-093, AU-102)")
    ctx.check(not re.search(r"oauth", alltext, re.I), "no Claude Code OAuth text remains on an audio page (AU-100)")
    for need in ("unqualified", "V1-22"):
        ctx.check(need.lower() in nt, f"the documentation says {need} (AU-083)")


# ---- J-AU-14
V0_MAP = {  # v0 function -> a pattern that must match the text of at least one v0Disposition item (R-D1)
    "cmd_audio_check": r"^doctor audio", "cmd_audio_setup": r"^apply audio",
    "check_pulseaudio_installed": r"PulseAudio installed", "check_pulseaudio_running": r"daemon running", "check_tcp_module": r"TCP module",
    "check_tcp_persistence": r"persistence", "check_port_listening": r"listening", "check_macos_launchd": r"launchd", "check_connectivity": r"connectivity",
    "setup_launchd_plist": r"LaunchAgent",
}


@journey("J-AU-14")
def j14(ctx: Ctx):
    """v0 disposition and conversion data.

    Checks AU-110 (every v0 item has a disposition and a reason; ledger rows, command rows and v0 functions
    resolve) and AU-111 (the converter is total over enabled, install, pulse_server, backend and the legacy
    table)."""
    c, repo = ctx.c, ctx.tools.repo
    iface = c.interfaces
    items = iface["v0Disposition"]
    reqs = set(re.findall(r"^\| (AU-\d{3}) \|", c.text("requirements.md"), re.M))
    for it in items:
        ctx.check(it["disposition"] in ("preserved", "changed", "dropped") and it["reason"] and it["reqs"] and set(it["reqs"]) <= reqs,
                  f"{it['item'][:50]!r}: disposition, reason and existing requirements", it)
    led = (repo / "ledger/v0-parity/configuration.md")
    if not led.is_file():
        ctx.missing("ledger/v0-parity/configuration.md", "the configuration ledger")
    else:
        keys = re.findall(r"\|\s*\[`((?:container\.)?audio\.[a-z_]+)`\]", led.read_text())
        ctx.check(len(keys) >= 8, "the ledger holds the audio.* and container.audio.* rows", keys)
        for k in keys:
            member = k.split(".")[-1]
            if k.startswith("container."):
                ok = any(i["item"].startswith("[container.audio]") for i in items)
            else:
                ok = any(i["item"].startswith(f"[audio].{member}") for i in items)
            ctx.check(ok, f"the ledger row {k} resolves to an item of v0Disposition (AU-110)")
    cd = repo / "docs/product/v1/command-disposition.md"
    if not cd.is_file():
        ctx.missing("docs/product/v1/command-disposition.md", "the command disposition")
    else:
        for cmd in ("apply audio", "doctor audio"):
            ctx.check(re.search(rf"^\| `{cmd}` \|", cd.read_text(), re.M) is not None, f"the command disposition has the row `{cmd}`")
            ctx.check(any(i["item"].startswith(cmd) for i in items), f"`{cmd}` resolves to an item of v0Disposition (AU-110)")
    g = run(["git", "show", "7d5b9310d4448785498742d53f30759afda61573:cli/src/audio.rs"], env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(ctx.tmp("h"))}, cwd=repo)
    if g.exit != 0:
        ctx.missing("origin/lts/v0:cli/src/audio.rs", "the v0 source, read with git show; fetch origin lts/v0")
    else:
        fns = re.findall(r"^(?:pub )?fn ((?:cmd_audio_|check_|setup_)\w+)", g.out, re.M)
        ctx.check(len(fns) >= 10, "the v0 file has its audio functions", fns)
        for fn in fns:
            pat = V0_MAP.get(fn)
            ctx.check(pat is not None and any(re.search(pat, i["item"]) for i in items), f"the v0 function {fn} resolves to an item of v0Disposition (AU-110)")
    cv = iface["converter"]
    text = json.dumps(cv)
    for m in ("enabled", "install", "pulse_server", "backend", "[audio]", "[container.audio]"):
        ctx.check(m in text or m.lower() in text.lower(), f"the converter covers {m} (AU-111)")
    ctx.check(set(cv["rules"]) >= {"enabled=false", "enabled=true, install=true", "enabled=true, install=false", "pulse_server", "backend"}, "the converter has a rule for each v0 member (AU-111)", list(cv["rules"]))
    ctx.check("tcp-host-docker" in cv["recipe"] and "whole" in cv["precedence"] or "replaces the whole" in cv["precedence"], "the converter names the recipe and the whole-table precedence (AU-111)")
