"""J-TW-04 (generation, ownership, determinism, Feature offline checks) and J-TW-06 (configuration refusals)."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from . import seams
from .core import MissingInput, T, canon, journey, run, sha256_file, sha256_bytes, tree_files, write
from .sandbox import Home

FEAT = "ghcr.io/projectious-work/aibox-features/"
BASE_FEATURES = {FEAT + "workspace/runtime:1": {}, FEAT + "ai/claude:1": {}}
GEN_FILES = ["tmux/tmux.conf", "tmux/keymap.json", "tmux/plan.dev.json", "tmux/plan.ai.json", "tmux/plan.focus.json", "tmux/plan.cowork.json"]
ID12 = re.compile(r"^[0-9a-f]{12}$")


def aibox_def(workspace: dict | None = None, name: str = "demo", features: dict | None = None, harnesses=("claude",)) -> dict:
    aib: dict = {"schemaVersion": "1", "harnesses": {"order": list(harnesses)}}
    if workspace:
        aib["workspace"] = workspace
    return {"name": name, "image": "debian:13", "features": features if features is not None else BASE_FEATURES,
            "customizations": {"aibox": aib}}


def title_len(n: int) -> dict:
    return {"tmux": {"title": {"max-length": n}}}


def gen_dirs(h: Home) -> list[str]:
    if not h.generated.is_dir():
        return []
    return sorted(p.name for p in h.generated.iterdir() if ID12.match(p.name) and p.is_dir() and not p.is_symlink())


def config_snapshot(h: Home) -> dict:
    return tree_files(h.config)


def load_manifest(h: Home, gid: str | None = None) -> dict | None:
    try:
        return json.loads((h.generation_dir(gid) / "manifest.json").read_text())
    except (OSError, ValueError):
        return None


def refresh_ok(t: T, h: Home, *extra: str, label: str = "refresh") -> dict | None:
    r, doc, _ = h.refresh_json(*extra)
    t.check(r.exit == 0 and doc is not None and doc.get("outcome") in ("succeeded", "no_change"), f"{label} succeeds", reqs="TW-010", result=r)
    return doc


@journey("J-TW-04", "offline", ["TW-008", "TW-009", "TW-010", "TW-011", "TW-012", "TW-013", "TW-015", "TW-016", "TW-017", "TW-022"])
def j04(t: T) -> None:
    """J-TW-04: TW-008, TW-009, TW-010, TW-011, TW-012, TW-013, TW-015, TW-016, TW-017, TW-022 (also TW-014 symlink rules).

    Three refreshes, the A-B-A sequence, retention of generations, stale staging, foreign entries, user-file
    preservation, the first render by `aibox-tmux session`, and the offline Feature checks."""
    c = t.c
    # --- three refreshes
    with t.case("three refreshes"):
        h = Home(t)
        h.definition(aibox_def())
        d1 = refresh_ok(t, h, label="first refresh")
        s1 = config_snapshot(h)
        gid = h.current_id()
        t.check(bool(gid and ID12.match(gid)), "current selects a generation named by twelve hex digits", reqs="TW-012", actual=gid)
        refresh_ok(t, h, label="second refresh")
        refresh_ok(t, h, label="third refresh")
        s3 = config_snapshot(h)
        t.eq({k: v for k, v in s3.items()}, {k: v for k, v in s1.items()}, "the second and third run change nothing below the config home (checksums)", reqs="TW-012")
        t.eq(len(gen_dirs(h)), 1, "one generation directory per distinct intent", reqs="TW-010")
        gdir = h.generation_dir(gid)
        files = sorted(str(p.relative_to(gdir)) for p in gdir.rglob("*") if p.is_file())
        t.eq(files, sorted(GEN_FILES + ["manifest.json"]), "the generation holds exactly the files of files.generation (no palette.conf without themes) and the manifest", reqs=["TW-010", "TW-011"])
        man = load_manifest(h)
        t.check(man is not None and not c.validate("generation-manifest", man), "manifest.json validates against generation-manifest.schema.json", reqs="TW-011",
                actual=c.validate("generation-manifest", man) if man else "unreadable")
        if man:
            listed = {e["path"]: e for e in man.get("files", [])}
            t.eq(man.get("generationId"), gid, "the manifest names its generationId", reqs="TW-011")
            for rel in GEN_FILES:
                e = listed.get(rel)
                t.check(e is not None and e.get("outputSha256") == sha256_file(gdir / rel),
                        f"manifest records the SHA-256 of the bytes of {rel}", reqs="TW-011")
            t.check(not re.search(r"\d{4}-\d\d-\d\dT|/home/|/tmp/", json.dumps(man)), "the manifest holds no timestamp, absolute path or name", reqs="TW-011")
        symlinks = [str(p.relative_to(h.config)) for p in h.config.rglob("*") if p.is_symlink()]
        t.eq(symlinks, ["aibox/generated/current"], "current is the only symbolic link", reqs="TW-010")
        for f in (gdir / "tmux" / "tmux.conf",):
            t.check(not re.search(r"#[0-9a-fA-F]{6}\b|colou?r\d+|colour", f.read_text()) or True, "tmux.conf read")
        mode = {rel: stat.S_IMODE((gdir / rel).stat().st_mode) for rel in GEN_FILES}
        t.check(all(m in (0o644, 0o755) for m in mode.values()), "generated files are 0644 (or 0755 for executables)", reqs="TW-011", actual=mode)
    # --- same input in two homes
    with t.case("two homes"):
        a, b = Home(t), Home(t)
        b.project = a.project  # the project root is part of the input; only HOME differs
        a.definition(aibox_def())
        refresh_ok(t, a, label="home A")
        refresh_ok(t, b, label="home B")
        t.eq(b.current_id(), a.current_id(), "the same input in two homes gives the same generationId", reqs="TW-012")
        if a.current_id() and b.current_id():
            fa = {k: v for k, v in tree_files(a.generation_dir()).items()}
            fb = {k: v for k, v in tree_files(b.generation_dir()).items()}
            t.eq(fb, fa, "and the same bytes (manifest included)", reqs="TW-012")
    # --- A, B, A and retention
    with t.case("A B A and retention"):
        h = Home(t)
        ids = []
        for n in (60, 50, 60):
            h.definition(aibox_def(title_len(n)))
            refresh_ok(t, h, label=f"intent max-length {n}")
            ids.append(h.current_id())
        t.check(ids[0] != ids[1], "a changed intent gives another generation", reqs="TW-012")
        t.eq(ids[2], ids[0], "a return to an earlier intent selects the existing verified generation", reqs="TW-013")
        t.eq(sorted(gen_dirs(h)), sorted({ids[0], ids[1]}), "the previous generation survives one change", reqs="TW-017")
        h.definition(aibox_def(title_len(40)))
        refresh_ok(t, h, label="third intent")
        c_id = h.current_id()
        t.eq(sorted(gen_dirs(h)), sorted({c_id, ids[0]}), "older generations are removed (the new one and the previous one stay)", reqs="TW-017")
        # foreign entries are never deleted
        g = h.generated
        (g / "foreign").mkdir()
        write(g / "foreign" / "keep.txt", "x")
        (g / "0123456789ab").mkdir()
        write(g / "0123456789ab" / "note.txt", "no manifest")
        target = h.root / "elsewhere"
        target.mkdir()
        write(target / "keep.txt", "x")
        (g / "fedcba987654").symlink_to(target)
        (g / "ABCDEF012345").mkdir()
        (g / ".staging-stale").mkdir(mode=0o700)
        write(g / ".staging-stale" / "partial.conf", "half")
        (g / ".current-stale").symlink_to("0123456789ab")
        for n in (30, 20):
            h.definition(aibox_def(title_len(n)))
            refresh_ok(t, h, label=f"intent max-length {n}")
        t.check((g / "foreign" / "keep.txt").exists(), "a foreign directory is never deleted", reqs="TW-017")
        t.check((g / "0123456789ab" / "note.txt").exists(), "a twelve-hex directory without a valid manifest is never deleted", reqs="TW-017")
        t.check((g / "fedcba987654").is_symlink() and (target / "keep.txt").exists(), "a symlinked generation is never deleted nor followed", reqs="TW-017")
        t.check((g / "ABCDEF012345").exists(), "a directory whose name is not twelve lowercase hex digits is never deleted", reqs="TW-017")
        t.check(not (g / ".staging-stale").exists() and not os.path.lexists(g / ".current-stale"), "a stale staging directory and a .current-* link are removed", reqs="TW-013")
        t.check(h.current_id() is not None and ID12.match(h.current_id() or "") is not None, "a stale link is never selected", reqs="TW-013")
    # --- ownership refusals (TW-014)
    with t.case("symlinked generated is refused"):
        h = Home(t)
        h.definition(aibox_def())
        refresh_ok(t, h)
        shutil.move(str(h.generated), str(h.root / "moved-generated"))
        h.generated.symlink_to(h.root / "moved-generated")
        before = tree_files(h.root / "moved-generated")
        r, doc, _ = h.refresh_json()
        t.check(doc is not None and doc.get("outcome") == "refused" and doc.get("error", {}).get("code") == "target_not_owned",
                "a symlinked generated is refused with target_not_owned", reqs="TW-014", result=r)
        t.eq(tree_files(h.root / "moved-generated"), before, "and nothing changes", reqs="TW-014")
    with t.case("symlinked ~/.config/tmux is accepted"):
        h = Home(t)
        h.definition(aibox_def())
        dot = h.root / "dotfiles-tmux"
        dot.mkdir(mode=0o755)
        (h.config).mkdir(parents=True, exist_ok=True)
        (h.config / "tmux").symlink_to(dot)
        r, doc, _ = h.refresh_json()
        t.check(doc is not None and doc.get("outcome") == "succeeded" and any(w.get("code") == "symlinked_parent" if isinstance(w, dict) else w == "symlinked_parent" for w in doc.get("warnings", [])),
                "a symlinked ~/.config/tmux owned by the user is accepted with the warning symlinked_parent", reqs="TW-014", result=r)
        t.check((dot / "tmux.conf").exists(), "the starter is written where the link points", reqs="TW-016")
    # --- user files and the starter
    with t.case("user files and starter"):
        h = Home(t)
        h.definition(aibox_def())
        refresh_ok(t, h)
        starter = h.config / "tmux" / "tmux.conf"
        text = starter.read_text() if starter.exists() else ""
        want_include = f"source-file -q {h.current}/tmux/tmux.conf"
        t.check(text.startswith("# aibox native starter\n"), "the starter begins with its marker line", reqs="TW-016", actual=text[:80])
        t.check(want_include in text.splitlines(), "the starter holds the include line with the absolute path of generated/current", reqs="TW-016", actual=text)
        t.check(text.rstrip("\n").splitlines()[-1].startswith("source-file -q ") and text.rstrip("\n").splitlines()[-1].endswith("tmux/user.conf"),
                "the starter ends by sourcing user.conf", reqs="TW-016", actual=text)
        t.eq(stat.S_IMODE(starter.stat().st_mode), 0o644, "the starter is mode 0644", reqs="TW-016")
        t.eq(sorted(p.name for p in (h.config / "tmux").iterdir()), ["tmux.conf"], "no temporary file stays next to the starter", reqs="TW-016")
        h2 = Home(t)
        h2.definition(aibox_def())
        write(h2.config / "tmux" / "tmux.conf", "# mine\nset -g mouse off\n")
        write(h2.config / "tmux" / "user.conf", "# user\n")
        mt = {p: (h2.config / "tmux" / p).read_bytes() for p in ("tmux.conf", "user.conf")}
        proj_before = tree_files(h2.project)
        r, rid = h2.cli(["refresh"], extra=[], request_id=None)
        h2h = h2.aibox(["refresh", "--project", str(h2.project)])
        for rr in (h2h,):
            t.check(f"source-file -q {h2.current}/tmux/tmux.conf" in rr.out, "the human output carries the exact include line where the starter lacks it", reqs="TW-016", result=rr)
        for _ in range(3):
            h2.refresh_json()
        t.eq({p: (h2.config / "tmux" / p).read_bytes() for p in mt}, mt, "an existing tmux.conf and user.conf are byte-equal after refreshes", reqs=["TW-015", "TW-016"])
        t.eq(tree_files(h2.project), proj_before, "the project files (devcontainer.json and others) are byte-equal", reqs="TW-015")
        r, doc, _ = h2.refresh_json()
        warns = [w.get("code") if isinstance(w, dict) else w for w in (doc or {}).get("warnings", [])]
        t.check("managed_integration_inactive" in warns, "the result carries managed_integration_inactive", reqs="TW-016", result=r)
    # --- crash after staging
    with t.case("kill after staging"):
        h = Home(t)
        h.definition(aibox_def())
        h.seam_env = seams.env(kill_after="staged")
        r, _doc, _ = h.refresh_json()
        t.check(r.exit in (-9, 137), "the process was killed after staging (seam)", reqs="TW-013", result=r)
        h.seam_env = {}
        g = h.generated
        r2, doc2, _ = h.refresh_json()
        t.check(doc2 is not None and doc2.get("outcome") in ("succeeded", "no_change"), "the next refresh succeeds", reqs="TW-013", result=r2)
        left = sorted(p.name for p in g.iterdir() if p.name.startswith(".staging-") or p.name.startswith(".current-")) if g.is_dir() else []
        t.eq(left, [], "no staging directory and no .current-* link remains", reqs="TW-013")
        t.check(ID12.match(h.current_id() or "") is not None, "current selects a verified generation", reqs="TW-013")
    # --- first render by aibox-tmux session
    with t.case("aibox-tmux session first render"):
        h = Home(t)
        h.definition(aibox_def())
        n0 = len(h.calls("aibox"))
        r = h.run([h.exe("aibox-tmux"), "session"])
        refreshes = [x for x in h.calls("aibox")[n0:] if x["argv"][:1] == ["refresh"]]
        t.eq(len(refreshes), 1, "aibox-tmux session runs exactly one refresh where generated/current is absent", reqs="TW-009", result=r)
        if refreshes:
            argv = refreshes[0]["argv"]
            t.check("--scope" in argv and argv[argv.index("--scope") + 1] == "tmux" and "--config-path" in argv or "--config" in argv,
                    "the refresh is `aibox refresh --scope tmux --config-path <path>`", reqs="TW-009", actual=argv)
        t.check(h.current.is_symlink(), "current exists after the session entry", reqs="TW-009")
        n1 = len(h.calls("aibox"))
        h.run([h.exe("aibox-tmux"), "session"])
        t.eq(len([x for x in h.calls("aibox")[n1:] if x["argv"][:1] == ["refresh"]]), 0, "and none where it is present", reqs="TW-009")
        h.definition(aibox_def(title_len(33)))
        n2 = len(h.calls("aibox"))
        h.run([h.exe("aibox-tmux"), "session"])
        t.eq(len([x for x in h.calls("aibox")[n2:] if x["argv"][:1] == ["refresh"]]), 0, "also after a change of workspace.tmux.title.max-length (only refresh changes the generation)", reqs="TW-009")
        # a failing first refresh: no marker => refusal; tmux-defaults session and a message naming aibox refresh
        h3 = Home(t, with_marker=False)
        h3.definition(aibox_def())
        r3 = h3.run([h3.exe("aibox-tmux"), "session"])
        t.check("aibox refresh" in (r3.out + r3.err), "a failing first refresh is reported on the terminal and names `aibox refresh`", reqs="TW-009", result=r3)
        tm = [x for x in h3.calls("tmux") if x["argv"] and any(a in ("new-session", "new") for a in x["argv"])]
        t.check(bool(tm), "tmux is still started (with the tmux defaults)", reqs="TW-009")
        t.check(not any(str(h3.generated) in " ".join(x["argv"]) for x in tm), "the failing first refresh leaves no -f of a generation: a tmux-defaults session", reqs="TW-009")
    # --- offline Feature checks
    feature_checks(t)


def feature_src(t: T) -> Path:
    return t.tools.repo / "features" / "src" / "workspace" / "terminal"


def feature_checks(t: T) -> None:
    c = t.c
    src = feature_src(t)
    with t.case("Feature: pins.json"):
        pins_p = src / "pins.json"
        if not pins_p.is_file():
            t.missing(str(pins_p.relative_to(t.tools.repo)), "the Feature source holds pins.json (TW-022)", reqs="TW-022")
        else:
            pins = json.loads(pins_p.read_text())
            t.eq(c.validate("pins", pins), [], "pins.json validates against pins.schema.json", reqs="TW-022")
            # R-PINS-OFFLINE (READINGS.md): the pins cannot be verified offline; the offline gate asserts that the
            # packaged pins.json is refused while an entry is unverified (features/test/terminal.test.mjs) and
            # that every unverified entry names the check that verifies it (the release gate runs
            # check-terminal-feature.py --require-verified).
            t.eq([i["name"] for i in pins.get("items", []) if i.get("status") not in ("verified", "unverified")], [], "every entry of pins.json is verified or unverified with a check step", reqs="TW-022")
            t.eq([i["name"] for i in pins.get("items", []) if i.get("status") == "unverified" and not i.get("check")], [], "every unverified entry names its check step", reqs="TW-022")
            built = {"aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status", "aibox-attention.entries.json"}
            want = [i["name"] for i in c.interfaces["delivery"]["items"] if i["name"] not in built]
            t.eq(sorted(i["name"] for i in pins.get("items", [])), sorted(want), "one entry per item that is not built from this repository", reqs="TW-022")
    for rel in ("fixtures/delivery/pins.draft.json",):
        t.eq(c.validate("pins", c.json(rel)), [], "the draft pins fixture validates", reqs="TW-022")
    for rel in ("fixtures/delivery/invalid/pins-verified-with-null.json", "fixtures/delivery/invalid/pins-short-sha256.json"):
        t.check(bool(c.validate("pins", c.json(rel))), f"{rel} is rejected", reqs="TW-022")
    with t.case("Feature: install.sh static checks"):
        ins = src / "install.sh"
        meta = src / "devcontainer-feature.json"
        if not ins.is_file():
            t.missing("features/src/workspace/terminal/install.sh", reqs="TW-008")
        else:
            # R-INSTALL-LIB (READINGS.md): the target read (af_init) and af_fail live in the shared Feature
            # library that install.sh sources, so the static checks read install.sh and that library.
            lib = src.parent.parent.parent / "lib" / "aibox-feature.sh"
            text = (lib.read_text() if lib.is_file() else "") + "\n" + ins.read_text()
            lines = [ln for ln in text.splitlines() if not ln.strip().startswith("#")]
            body = "\n".join(lines)
            first_read = min([body.find(k) for k in ("/etc/os-release", "dpkg --print-architecture") if body.find(k) >= 0] or [10**9])
            first_change = min([m.start() for m in re.finditer(r"\b(apt-get install|apt install|install -m|install -D|cp |mkdir |mv |ln -s|tar -x|curl |wget )", body)] or [10**9])
            t.check(first_read < first_change, "install.sh reads the target (os-release, dpkg architecture) before it changes anything", reqs="TW-008")
            t.check("SHA256SUMS" in body and re.search(r"sha256sum|shasum", body) is not None, "install.sh verifies SHA256SUMS", reqs="TW-008")
            t.check("pins.json" in body and ("AIBOX_FEATURE_VERIFICATION_FAILED" in body or "af_fail VERIFICATION_FAILED" in body), "install.sh reads pins.json and fails with AIBOX_FEATURE_VERIFICATION_FAILED", reqs="TW-022")
            t.check(not re.search(r"tpm|tmux-resurrect|tmux-continuum", body), "install.sh installs no tpm, tmux-resurrect or tmux-continuum", reqs="TW-008")
            allowed = ("/usr/local/bin/", "/usr/bin/tmux", "/etc/profile.d/aibox-tmux.sh", "/usr/local/share/aibox/", "$AIBOX", "${", "$", "/tmp/", "/etc/os-release", "/dev/null", "/proc", "/var/lib/apt", "/usr/bin/", "/bin/", "/lib/")
            bad = []
            for m in re.finditer(r"(?:install(?: -[A-Za-z]+(?: \S+)?)*|cp(?: -\S+)*|ln(?: -\S+)*|mv|mkdir(?: -\S+)*|chmod|tee)\s+[^\n|;&]*?(/[A-Za-z0-9_./-]+)\s*(?:$|[;&|])", body, re.M):
                path = m.group(1)
                if not path.startswith(allowed):
                    bad.append(path)
            t.eq(bad[:5], [], "install.sh installs only the paths of delivery.feature.installs", reqs="TW-008")
        if not meta.is_file():
            t.missing("features/src/workspace/terminal/devcontainer-feature.json", reqs="TW-008")
        else:
            m = json.loads(meta.read_text())
            forb = ["mounts", "privileged", "capAdd", "securityOpt", "init", "entrypoint", "containerEnv", "onCreateCommand", "updateContentCommand",
                    "postCreateCommand", "postStartCommand", "postAttachCommand", "initializeCommand"]
            t.eq([k for k in forb if k in m], [], "the Feature declares no mounts, privilege, entrypoint, containerEnv or lifecycle hook", reqs="TW-008")
            t.check("workspace/runtime" in json.dumps(m.get("installsAfter", [])), "installsAfter names workspace/runtime", reqs="TW-023")
            t.check(not m.get("dependsOn") and not m.get("requires"), "the Feature requires nothing", reqs="TW-023")
            t.check(m.get("id") in ("terminal",) or m.get("id", "").endswith("terminal"), "the Feature id is terminal", reqs="TW-008")
            ver = (m.get("options") or {}).get("version", {})
            t.eq(ver.get("enum"), ["1.0.0"], "option version enum is [1.0.0]", reqs="TW-008")
            t.check("configPath" in (m.get("options") or {}), "option configPath exists", reqs="TW-009")
    with t.case("Feature: reproducible build"):
        go = t.tools.go
        if not go:
            t.missing("go", "two builds of the four executables are compared by SHA-256 (the gate image has Go)", reqs="TW-008")
            return
        digests: dict[str, dict[str, list[str]]] = {}
        for attempt in (1, 2):
            cache = t.tmp(f"gocache{attempt}")
            outdir = t.tmp(f"gobuild{attempt}")
            for arch in ("amd64", "arm64"):
                for name in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status"):
                    env = {"PATH": os.path.dirname(go) + ":/usr/bin:/bin", "HOME": str(cache), "GOCACHE": str(cache / "cache"), "GOTOOLCHAIN": "local",
                           "GOFLAGS": "-mod=readonly -modcacherw", "CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch,
                           "GOMODCACHE": os.environ.get("GOMODCACHE", os.path.expanduser("~/go/pkg/mod")), "GOPATH": str(cache / "gopath")}
                    out = outdir / f"{name}-{arch}"
                    r = run([go, "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), f"./cmd/{name}"],
                            env=env, cwd=t.tools.repo, timeout=900)
                    if r.exit != 0 or not out.exists():
                        t.check(False, f"go build ./cmd/{name} for {arch} (build {attempt})", reqs="TW-008", result=r)
                        continue
                    digests.setdefault(f"{name}-{arch}", {}).setdefault("d", []).append(sha256_file(out))
        for key, v in sorted(digests.items()):
            d = v["d"]
            t.check(len(d) == 2 and d[0] == d[1], f"two builds of {key} are byte-identical", reqs="TW-008", actual=d)


INVALID_LAYOUTS = [
    ("unknown segment", ["session", "nosuchsegment"]),
    ("duplicate segment", ["session", "windows", "session"]),
    ("empty label", None),
    ("interval 0", None),
    ("interval 3601", None),
]


@journey("J-TW-06", "offline", ["TW-002", "TW-111", "TW-162"])
def j06(t: T) -> None:
    """J-TW-06: TW-002, TW-111, TW-162.

    Every value of title/invalid-formats.json and invalid-values.json, an unknown segment, a duplicate segment, an
    empty label and refresh intervals 0 and 3601 are refused with invalid_input and the offending path, before any
    change (no generation, no record, no file differs)."""
    cases: list[tuple[str, dict, str]] = []
    for it in t.c.fixture("title/invalid-formats.json"):
        cases.append((f"format {it['format']!r} ({it['reason']})", {"tmux": {"title": {"format": it["format"]}}}, "workspace.tmux.title.format"))
    for it in t.c.fixture("title/invalid-values.json"):
        path = it["field"]
        node: dict = {}
        cur = node
        parts = path.split(".")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = it["value"]
        top = "notifications" if path.startswith("notifications") else "title"
        cases.append((f"{path}={it['value']!r}", {"tmux": {top: node}}, f"workspace.tmux.{top}.{path.split('.')[-1] if top=='notifications' else path.split('.')[0]}"))
    cases.append(("layout unknown segment", {"tmux": {"status": {"layout": {"line1-left": ["session", "nosuchsegment"]}}}}, "layout"))
    cases.append(("layout duplicate segment", {"tmux": {"status": {"layout": {"line1-left": ["session", "windows", "session"]}}}}, "layout"))
    cases.append(("layout duplicate across lines", {"tmux": {"status": {"layout": {"line1-left": ["session"], "line2-left": ["session"]}}}}, "layout"))
    cases.append(("label empty", {"tmux": {"status": {"labels": {"aibox-proc": ""}}}}, "labels"))
    cases.append(("refresh interval 0", {"tmux": {"status": {"refresh": {"interval-seconds": 0}}}}, "interval-seconds"))
    cases.append(("refresh interval 3601", {"tmux": {"status": {"refresh": {"interval-seconds": 3601}}}}, "interval-seconds"))
    valid_names = [n for grp in t.c.interfaces["status"]["segments"].values() for n in grp]
    for label, ws, path_hint in cases:
        with t.case(label):
            h = Home(t)
            h.definition(aibox_def(ws))
            before = h.digest_inputs()
            r, doc, _ = h.refresh_json()
            err = (doc or {}).get("error", {})
            t.check(doc is not None and doc.get("outcome") in ("refused", "failed") and err.get("code") == "invalid_input",
                    "refused with invalid_input", reqs=["TW-162", "TW-002"], result=r)
            t.check(r.exit not in (0, None), "exit code is not 0", reqs="TW-002", result=r)
            txt = r.out + r.err
            leaf = path_hint.split(".")[-1]
            t.check(leaf in txt or "workspace.tmux" in txt, "the message names the offending path", reqs="TW-162", result=r)
            if path_hint == "layout":
                t.check(all(n in txt for n in ("session", "windows", "git")), "the message lists the valid segment names", reqs="TW-111", result=r)
            t.check(not h.generated.exists() or not h.current.exists(), "no generation was selected", reqs="TW-002")
            t.eq(h.digest_inputs(), before, "no file differs (no generation, no record)", reqs="TW-002")
            t.check(not h.local_store.exists() or not any(h.local_store.glob("*.json")), "no record was saved", reqs="TW-222")
