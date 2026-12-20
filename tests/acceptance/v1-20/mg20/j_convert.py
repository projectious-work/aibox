"""J-MG-06 to J-MG-13 and J-MG-20 to J-MG-24: what a v0 project converts to (the written files, the findings, the home)."""

from __future__ import annotations

import hashlib
import json
import re

from . import checks as K
from . import model as M
from . import schema as jschema
from .core import journey
from .j_plan import expected_dockerfile
from .proj import case_box, mode_of


def applied(t, cid: str, name: str = None):
    """Preview (checked against the case's expectation), then apply; returns (box, preview, apply)."""
    box = case_box(t, cid, name)
    pv = box.preview()
    K.preview_matches_case(t, cid, pv)
    ap = box.apply() if pv.outcome == "succeeded" else None
    if ap is not None:
        t.check(ap.outcome == "succeeded" and ap.exit == 0, "%s: apply succeeds" % cid, reqs="MG-040", result=ap)
    return box, pv, ap


def definition(t, box, rel=".devcontainer/devcontainer.json") -> dict:
    return K.json_file(t, box, rel) or {}


def feature_ids(dev: dict) -> list:
    return sorted(k.split("aibox-features/")[-1].rsplit(":", 1)[0] for k in dev.get("features", {}))


def mounts(dev: dict) -> list:
    """[(source, target, type, readonly)] of the `mounts` strings."""
    out = []
    for m in dev.get("mounts", []):
        kv = {}
        ro = False
        for part in m.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k] = v
            elif part == "readonly":
                ro = True
        out.append((kv.get("source", ""), kv.get("target", ""), kv.get("type", ""), ro))
    return out


def home_entries(dev: dict, home_dir: str, user: str = "aibox") -> dict:
    """{entry: readonly} of the bind mounts that come from the retained home directory."""
    pre = "${localWorkspaceFolder}/%s/" % home_dir
    out = {}
    for s, tgt, typ, ro in mounts(dev):
        if s.startswith(pre) and typ == "bind":
            entry = s[len(pre):]
            out[entry] = ro
            if tgt != "/home/%s/%s" % (user, entry):
                out["!target:" + entry] = tgt
    return out


def run_cases(t, jid: str, skip=()) -> None:
    """Every case of fixtures/cases.json that names this journey: its preview against the reviewed result (summary.json)."""
    cases = t.c.json("cases.json")
    for cid, c in cases.items():
        if jid in c["journeys"] and cid not in skip:
            with t.case(cid):
                box = case_box(t, cid)
                mg = bool(box.fact_seams())
                if mg and not t.need_mgtest():
                    continue
                K.preview_matches_case(t, cid, box.preview())


@journey("J-MG-06", ["MG-049", "MG-054", "MG-061", "MG-062", "MG-063", "MG-131"], "Personal overrides stay personal and win as in v0")
def j06(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    C = t.c.cases_module()
    box = case_box(t, "c05-local-overrides")
    base = box.project_tree()
    pv = box.preview()
    K.preview_matches_case(t, "c05-local-overrides", pv, reqs="MG-061")
    ap = box.apply()
    t.eq(ap.outcome, "succeeded", "c05 applies", reqs="MG-061", result=ap)
    K.compare_golden_outputs(t, box, "c05-local-overrides", ["MG-049", "MG-054", "MG-061", "MG-063"])
    dev = definition(t, box)
    t.check("--env-file=${localWorkspaceFolder}/.aibox-local.env" in dev.get("runArgs", []), "the personal variables are the run argument --env-file=${localWorkspaceFolder}/.aibox-local.env", reqs="MG-061", actual=dev.get("runArgs"))
    t.check("PERSONAL_API_TOKEN" not in json.dumps(dev.get("containerEnv", {})), "no personal variable or value is copied into containerEnv", reqs="MG-061")
    priv = box.plan_dir() / "private"
    t.check((priv / "managed-entries.local.json").is_file() and (priv / "local-mounts.json").is_file(), "the personal MCP server and mount go to private/ of the migration state", reqs=["MG-049", "MG-063"])
    bad = []
    for p in [priv, *priv.rglob("*")]:
        want = 0o700 if p.is_dir() else 0o600
        if mode_of(p) != want:
            bad.append("%s %o" % (p.relative_to(box.state_root), mode_of(p)))
    t.check(not bad, "private directories are 0700 and files 0600", reqs="MG-063", actual=bad)
    t.check(not any("managed-entries.local" in r or "local-mounts" in r for r in box.project_tree()), "no private output lies in the project root", reqs="MG-063")
    ent = json.loads((priv / "managed-entries.local.json").read_text()) if (priv / "managed-entries.local.json").is_file() else {}
    t.check("gateway" not in json.dumps(ent) and "permissions" not in json.dumps(ent), "local.mcp.gateway and local.mcp.permissions are dropped", reqs="MG-049")
    K.canary_scan(t, box, base, [pv, ap], ["MG-062", "MG-131"])
    t.check(not [r for r in box.project_tree() if r.startswith(".aibox-local") and box.project_tree()[r] != base.get(r)], ".aibox-local.toml and .aibox-local.env are untouched", reqs="MG-028")
    # personal value wins
    box = case_box(t, "c22-personal-override-wins")
    pv = box.preview()
    K.preview_matches_case(t, "c22-personal-override-wins", pv, reqs="MG-054")
    t.check("local_env_not_ignored" not in pv.blockers, "a pattern such as *.env in .gitignore counts as ignoring the private file", reqs="MG-061", actual=sorted(pv.blockers))
    box.apply()
    K.compare_golden_outputs(t, box, "c22-personal-override-wins", ["MG-054"])
    dev = definition(t, box)
    t.check("APP_ENV" not in dev.get("containerEnv", {}) and dev.get("containerEnv", {}).get("LOG_LEVEL") == "info", "the team variable that a personal value replaces is not written; the others are", reqs="MG-054", actual=dev.get("containerEnv"))
    # an MCP value that refers to another variable
    box, pv, ap = applied(t, "c41-mcp-env-reference-to-another-variable")
    t.check("mcp_env_value_manual" in pv.acknowledges, "an MCP value that refers to another host variable is mcp_env_value_manual", reqs="MG-049", actual=pv.acknowledges)
    ent = json.loads((box.project / ".devcontainer/aibox-migration/managed-entries.json").read_text()) if (box.project / ".devcontainer/aibox-migration/managed-entries.json").is_file() else {}
    names = sorted(n for s in ent.get("mcpServers", []) for n in s.get("envPassthrough", []))
    t.check("SAME" in names and "literal-0028" not in json.dumps(ent) and "GH_PAT" not in json.dumps(ent), "only a reference to the variable of the same name is kept; a literal and a reference to another variable are not written", reqs="MG-049", actual=ent)
    # values of private files that look like nothing
    box = case_box(t, "c37-private-values-never-versioned")
    base = box.project_tree()
    pv = box.preview()
    K.preview_matches_case(t, "c37-private-values-never-versioned", pv, reqs="MG-060")
    ap = box.apply()
    vals = [C.CANARY_PLAIN, C.CANARY_PLAIN2, "private-dir-0012"]
    written = K.written_files(box, base)
    leaks = sorted({"%s holds %s" % (rel, v) for rel, text in written.items() for v in vals if v in text})
    t.check(not leaks, "values of private sources reach no versioned file, whatever they look like", reqs=["MG-060", "MG-131"], actual=leaks)
    K.canary_scan(t, box, base, [pv, ap], "MG-062", forbidden=vals)


@journey("J-MG-07", ["MG-026", "MG-027", "MG-028", "MG-030", "MG-043", "MG-083"], "Modified generated files, .gitignore and files that stay")
def j07(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    C = t.c.cases_module()
    box = case_box(t, "c06-modified-generated")
    base = box.project_tree()
    orig = {r: (box.project / r).read_bytes() for r in (".devcontainer/devcontainer.json", ".devcontainer/Dockerfile", ".gitignore")}
    keep = {r: (box.project / r).read_bytes() for r in (".devcontainer/docker-compose.yml", ".devcontainer/docker-compose.override.yml", ".devcontainer/Dockerfile.local", "aibox.toml", "aibox.lock", "AGENTS.md")}
    pv = box.preview()
    K.preview_matches_case(t, "c06-modified-generated", pv, reqs="MG-027")
    t.check({"generated_file_edited", "compose_override_manual", "gitignore_changed"} <= set(pv.acknowledges), "generated_file_edited, compose_override_manual and gitignore_changed are acknowledged", reqs=["MG-027", "MG-043", "MG-030"], actual=pv.acknowledges)
    ap = box.apply()
    t.eq(ap.outcome, "succeeded", "c06 applies", reqs="MG-026", result=ap)
    bk = {hashlib.sha256(d).hexdigest(): p for p, d in M.files_of(box.plan_dir() / "backup").items()}
    for rel, data in orig.items():
        t.check(hashlib.sha256(data).hexdigest() in bk, "the original %s is in backup/ with its bytes" % rel, reqs="MG-083", actual=sorted(bk.values()))
    recs, _prob = box.journal()
    t.reading("AM-07")
    t.check(recs and all(r.get("mode") == "0644" for r in recs if r["event"] == "backup") and any(r["event"] == "backup" for r in recs), "the journal records each backup with its digest and the permission bits of the original (0644)", reqs="MG-083", actual=[r for r in recs if r["event"] == "backup"][:3])
    t.eq((box.project / ".devcontainer/Dockerfile").read_text(), expected_dockerfile(t, "RUN echo local layer\n"), "Dockerfile.local is appended as root layers", reqs="MG-043")
    gi = [ln for ln in C.GITIGNORE.split("\n") if ln not in (".devcontainer/Dockerfile", ".devcontainer/devcontainer.json")]
    t.eq((box.project / ".gitignore").read_text(), "\n".join(gi), ".gitignore loses exactly v0's two lines and nothing else", reqs="MG-030")
    t.check(all((box.project / r).read_bytes() == d for r, d in keep.items()), "docker-compose.yml, the Compose override, Dockerfile.local, aibox.toml, aibox.lock and AGENTS.md stay", reqs="MG-028")
    dev = definition(t, box)
    t.check("forwardPorts" not in dev, "an edit of a generated file lives only in the backup (the new definition is the conversion)", reqs="MG-027")
    # generated MCP client files stay
    box = case_box(t, "c15-generated-clients")
    base = box.project_tree()
    pv = box.preview()
    K.preview_matches_case(t, "c15-generated-clients", pv, reqs="MG-028")
    box.apply()
    now = box.project_tree()
    stay = [r for r in (".mcp.json", ".cursor/mcp.json", ".gemini/settings.json", ".codex/config.toml", ".codex/hooks.json", ".continue/mcpServers/aibox.yaml", ".claude/settings.local.json", ".devcontainer/docker-compose.yml")]
    t.check(all(base[r] == now.get(r) for r in stay), "the MCP client files that v0 generated and docker-compose.yml stay", reqs="MG-028", actual=[r for r in stay if base[r] != now.get(r)])
    # negative: a definition without the v0 header is not replaced
    box = case_box(t, "b04-foreign-definition")
    snap = box.everything()
    pv = box.preview()
    K.preview_matches_case(t, "b04-foreign-definition", pv, reqs="MG-026")
    ap = box.apply()
    t.eq([ap.outcome, ap.code, ap.exit], ["refused", "migration_conflict", 6], "a definition without the v0 header is not replaced", reqs="MG-026", result=ap)
    K.tree_unchanged(t, box, snap, "after the refused apply", "MG-026")


@journey("J-MG-08", ["MG-042", "MG-052"], "Named environments with the same transforms")
def j08(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c07-named-environments")
    env0 = M.tree(box.project / ".aibox-env")
    pv = box.preview()
    K.preview_matches_case(t, "c07-named-environments", pv, reqs="MG-052")
    envs = [e for e in pv.evidence if e.startswith("environment ")]
    t.eq(sorted(envs), sorted(["environment Research_2 -> .devcontainer/environments/research-2/devcontainer.json", "environment work -> .devcontainer/environments/work/devcontainer.json"]), "the preview names both named environments and their definitions", reqs=["MG-052", "MG-015"])
    t.check("environment_stale" not in pv.codes, "the current snapshot equals the live files: no environment_stale", reqs="MG-052")
    ap = box.apply()
    t.eq(ap.outcome, "succeeded", "c07 applies", reqs="MG-052", result=ap)
    K.compare_golden_outputs(t, box, "c07-named-environments", ["MG-052"])
    t.check(M.tree(box.project / ".aibox-env") == env0, ".aibox-env/ is untouched", reqs=["MG-052", "MG-028"])
    # the same transforms as the default, a stale snapshot, secrets, root, MCP entries, audio
    box = case_box(t, "c25-environment-transforms")
    base = box.project_tree()
    pv = box.preview()
    K.preview_matches_case(t, "c25-environment-transforms", pv, reqs="MG-052")
    ap = box.apply()
    K.compare_golden_outputs(t, box, "c25-environment-transforms", ["MG-052", "MG-054", "MG-055"])
    ops = definition(t, box, ".devcontainer/environments/ops/devcontainer.json")
    t.eq((ops.get("build") or {}).get("context"), "../..", "a snapshot definition has the build context ../..", reqs="MG-052")
    t.check(M.tree(box.project / ".aibox-env") == M.tree(case_box(t, "c25-environment-transforms", "c25-twin").project / ".aibox-env"), "the snapshot is untouched", reqs="MG-052")
    K.canary_scan(t, box, base, [pv, ap], ["MG-052", "MG-062"])
    # an invalid value in a snapshot blocks the plan; the apply never fails midway
    for cid in ("b27-environment-invalid-theme", "b32-invalid-user-name-in-snapshot"):
        with t.case(cid):
            box = case_box(t, cid)
            snap = box.everything()
            pv = box.preview()
            K.preview_matches_case(t, cid, pv, reqs=["MG-052", "MG-042"])
            ap = box.apply()
            t.eq([ap.outcome, ap.code, ap.exit], ["refused", "migration_conflict", 6], "apply of a blocked plan is refused", reqs="MG-052", result=ap)
            K.tree_unchanged(t, box, snap, "after the refused apply", "MG-052")
            t.check(not box.migrations.exists(), "a blocked plan leaves no state", reqs="MG-052")


@journey("J-MG-09", ["MG-047", "MG-048"], "Audio and LaTeX")
def j09(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box, pv, ap = applied(t, "c08-audio-latex")
    dev = definition(t, box)
    fs = feature_ids(dev)
    blob = json.dumps(dev)
    t.check("audio/voice" in fs and "audio/diagnostics" in fs, "the Features audio/voice and audio/diagnostics", reqs="MG-047", actual=fs)
    t.check("PULSE_SERVER" in blob and "tcp:host.docker.internal:4714" in blob and "AUDIODRIVER" in blob and "asound.conf" in blob, "the recipe tcp-host-docker: PULSE_SERVER, AUDIODRIVER and the asound.conf mount", reqs="MG-047")
    ws = ((dev.get("customizations") or {}).get("aibox") or {})
    latex = json.dumps(ws.get("latex", ws))
    t.check("xelatex" in latex and "thesis/main.tex" in latex and "thesis/appendix.tex" in latex and "-shell-escape" in latex, "two latex documents, the engine and the options are written to customizations.aibox.latex", reqs="MG-048", actual=latex[:300])
    t.check("latex_preview_manual" in pv.acknowledges, "the preview service is latex_preview_manual", reqs="MG-048", actual=pv.acknowledges)
    t.check("8085" not in json.dumps(ws.get("latex", {})), "the preview port is not converted", reqs="MG-048")
    # negative: audio disabled writes nothing of audio
    box, pv, ap = applied(t, "c01-minimal", "c01-noaudio")
    dev = definition(t, box)
    t.check("audio" not in json.dumps(dev).lower() and "PULSE" not in json.dumps(dev), "[audio] absent or disabled writes nothing of audio", reqs="MG-047")
    t.check(not (box.project / ".devcontainer/audio").exists(), "no audio recipe file is written", reqs="MG-047")
    off = case_box(t, "c01-minimal", "audio-off")
    off.files = dict(off.files)
    off.files["aibox.toml"] = off.files["aibox.toml"] + "\n[audio]\nenabled = false\npulse_server = \"tcp:x:1\"\n"
    off.init()
    pv = off.preview()
    off.apply()
    t.check("PULSE" not in json.dumps(definition(t, off)) and not (off.project / ".devcontainer/audio").exists(), "[audio] enabled = false writes nothing of audio (AU-111)", reqs="MG-047", result=pv)


@journey("J-MG-10", ["MG-022", "MG-023", "MG-044", "MG-053"], "Deprecated spellings and the flat lock")
def j10(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box, pv, ap = applied(t, "c09-legacy-aliases")
    dev = definition(t, box)
    ws = json.dumps(((dev.get("customizations") or {}).get("aibox") or {}))
    t.check(dev.get("name") == "legacy", "metadata.name gives the project name", reqs="MG-022", actual=dev.get("name"))
    t.check("vs-code" in ws and '"vscode"' not in ws and "powerline-pastel" in ws and "pastel-powerline" not in ws, "appearance, vscode and pastel-powerline give the canonical spelling vs-code and powerline-pastel", reqs=["MG-022", "MG-044"], actual=ws[:300])
    t.check("ai/codex" in feature_ids(dev) and "openai" not in json.dumps(dev), "ai.providers and openai give codex", reqs="MG-022", actual=feature_ids(dev))
    t.check(not pv.blockers, "agreeing spellings do not block", reqs="MG-022", actual=sorted(pv.blockers))
    box, pv, ap = applied(t, "c16-legacy-flat-lock")
    man = box.manifest_doc() or {}
    t.eq((man.get("v0") or {}).get("pinnedVersion"), "0.35.2", "the flat v0.16 lock and .aibox-version give the pinned version 0.35.2", reqs="MG-023")
    # the pinned version is read from the lock, else from .aibox-version
    box = case_box(t, "c01-minimal", "c01-lockless")
    lock = box.files["aibox.lock"]
    box.files = dict(box.files)
    box.files["aibox.lock"] = re.sub(r'cli_version = "[^"]*"\n', "", lock)
    box.files[".aibox-version"] = "0.35.7\n"
    box.init()
    pv = box.preview()
    ap = box.apply()
    t.eq((box.manifest_doc() or {}).get("v0", {}).get("pinnedVersion"), "0.35.7", ".aibox-version names 0.35.7 where the lock has no version; 0.35.7 is in the line", reqs="MG-023", result=ap)
    t.check("v0_version_unknown" not in pv.codes, "a version from .aibox-version is a known version", reqs="MG-023")


@journey("J-MG-11", ["MG-022"], "Conflicting aliases")
def j11(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c10-conflicting-aliases")
    snap = box.everything()
    pv = box.preview()
    K.preview_matches_case(t, "c10-conflicting-aliases", pv, reqs="MG-022")
    cf = [c for c in pv.conflicts if c.get("code") == "conflicting_alias"]
    t.reading("AM-10")
    t.check(len(cf) >= 2, "conflicting spellings give conflicting_alias findings (journeys.md lists three settings, the reviewed result counts 2 blockers: AM-10)", reqs="MG-022", actual=len(cf))
    blob = json.dumps(cf)
    t.check("other-name" not in blob and "tcp:other:4714" not in blob, "a conflicting_alias names both source paths and no value", reqs="MG-022")
    t.check(all(len(re.findall(r"[A-Za-z_][\w.-]*", str(c.get("path", "")))) >= 2 for c in cf), "a conflicting_alias names both source paths", reqs="MG-022", actual=[c.get("path") for c in cf])
    ap = box.apply()
    t.eq([ap.outcome, ap.code, ap.exit], ["refused", "migration_conflict", 6], "apply with the digest of a blocked plan is refused", reqs="MG-080", result=ap)
    K.tree_unchanged(t, box, snap, "after the refused apply", "MG-080")


@journey("J-MG-12", ["MG-064", "MG-070", "MG-071", "MG-073", "MG-074"], "Home modes retain and new-home; the mounts are those of v0")
def j12(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c11-home-retain-shadow")
    home0 = M.tree(box.project / ".aibox-home")
    ssh_bytes = (box.project / ".aibox-home/.ssh/config").read_bytes()
    pv = box.preview()
    K.preview_matches_case(t, "c11-home-retain-shadow", pv, reqs="MG-074")
    t.check({"home_shadow", "home_credentials_retained"} <= set(pv.acknowledges), "home_shadow and home_credentials_retained in mode retain", reqs=["MG-071", "MG-064"], actual=pv.acknowledges)
    ap = box.apply()
    dev = definition(t, box)
    got = home_entries(dev, ".aibox-home")
    want = {".ssh": True, ".vim": False, ".config": False, ".cache": False, ".inputrc": False, ".local": False, ".tmux": False, ".claude": False, ".claude.json": False}
    t.eq(got, want, "mode retain mounts exactly what v0 mounted: .ssh read-only, the v0 directories, the selected harness (claude) and nothing more", reqs="MG-074")
    t.check(not any(".codex" in s or ".asoundrc" in s or ".cargo" in s for s, *_ in mounts(dev)), "unselected harness directories, .asoundrc (no audio) and cargo caches (no rust) are not mounted", reqs="MG-074")
    leak = [p for p, d in M.files_of(box.state_root).items() if d == ssh_bytes]
    t.check(not leak, "no file of the home is copied (backups, private outputs, state)", reqs="MG-064", actual=leak)
    rb = box.rollback()
    t.eq(rb.outcome, "succeeded", "rollback succeeds", reqs="MG-073", result=rb)
    t.check(M.tree(box.project / ".aibox-home") == home0, "the old home is unchanged by apply and rollback", reqs="MG-073")
    # new-home
    box = case_box(t, "c12-home-new")
    home0 = M.tree(box.project / ".aibox-home")
    pv = box.preview()
    K.preview_matches_case(t, "c12-home-new", pv, reqs="MG-070")
    t.check("home_credentials_retained" not in pv.codes and "home_shadow" not in pv.codes, "mode new-home: no credentials and no shadow finding", reqs=["MG-064", "MG-071"], actual=sorted(pv.codes))
    box.apply()
    dev = definition(t, box)
    ms = mounts(dev)
    vols = [m for m in ms if m[2] == "volume" and m[0] == "aibox-home-${devcontainerId}"]
    t.check(len(vols) == 1 and vols[0][1] == "/home/aibox" and not home_entries(dev, ".aibox-home"), "new-home mounts one new volume aibox-home-${devcontainerId}; the old home is not mounted", reqs="MG-070", actual=ms)
    t.check(M.tree(box.project / ".aibox-home") == home0, "the old home stays", reqs="MG-073")
    # an absent home, the legacy directory, a link
    for cid in ("c18-home-absent", "c40-retain-without-home"):
        with t.case(cid):
            box, pv, ap = applied(t, cid)
            t.check(not mounts(definition(t, box)) or not home_entries(definition(t, box), ".aibox-home"), "an absent home mounts nothing", reqs="MG-074")
            if cid == "c40-retain-without-home":
                t.check("home_not_found" in pv.acknowledges, "retain without a home adds home_not_found", reqs="MG-074", actual=pv.acknowledges)
    box, pv, ap = applied(t, "c27-legacy-home-directory")
    got = home_entries(definition(t, box), ".root")
    t.check(".ssh" in got and ".config" in got, "the legacy directory .root is used when .aibox-home does not exist", reqs="MG-074", actual=got)
    t.check(".aibox-home" not in json.dumps(definition(t, box)), "no .aibox-home mount when .root is used", reqs="MG-074")
    if t.need_mgtest():
        box = case_box(t, "b18-home-symlink")
        pv = box.preview()
        K.preview_matches_case(t, "b18-home-symlink", pv, reqs="MG-074")
        t.check("home_unsafe" in pv.blockers, "a home that is a link gives home_unsafe", reqs="MG-074")
    # there is no mode that copies a home
    box = case_box(t, "c12-home-new", "copy-mode")
    box.decisions = {"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "copy-with-consent"}}
    box.init()
    pv = box.preview()
    t.check("decisions_invalid" in pv.blockers, "there is no mode that copies a home: copy-with-consent is decisions_invalid", reqs="MG-070", result=pv)
    # a real symbolic link as the home
    box = case_box(t, "c01-minimal", "real-home-link")
    import os
    import shutil
    shutil.move(str(box.project / ".aibox-home"), str(box.base / "elsewhere"))
    os.symlink(str(box.base / "elsewhere"), str(box.project / ".aibox-home"))
    pv = box.preview()
    t.check("home_unsafe" in pv.blockers, "a real symbolic link as the home is home_unsafe (no seam)", reqs="MG-074", result=pv)


@journey("J-MG-13", ["MG-071", "MG-143"], "Real v0.35.7 projects and this repository's own")
def j13(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    for cid in ("c30-real-init-minimal", "c32-repo-aibox"):
        with t.case(cid):
            box, pv, ap = applied(t, cid)
            t.check(not pv.blockers, "the files of the real v0.35.7 / this repository convert without a blocker", reqs="MG-040", actual=sorted(pv.blockers))
    box, pv, ap = applied(t, "c31-real-init-rich")
    K.plan_equals_golden(t, box, "c31-real-init-rich", ["MG-011", "MG-143"])
    K.compare_golden_outputs(t, box, "c31-real-init-rich", ["MG-045", "MG-046", "MG-143"])
    box = case_box(t, "c32-repo-aibox")
    box.apply_ok()
    t.check("PULSE" in json.dumps(definition(t, box)) or "audio" in json.dumps(definition(t, box)).lower(), "the reduced aibox.toml of this repository keeps its audio setting as the recipe", reqs="MG-047", actual=sorted(definition(t, box)))


@journey("J-MG-20", ["MG-046"], "Versions that v1 does not offer map; atomic groups")
def j20(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box, pv, ap = applied(t, "c19-version-mapping")
    maps = [c for c in pv.conflicts if c.get("code") == "tool_version_mapped"]
    t.check(len(maps) >= 3, "python 2.7, latest, v22 and an unknown release each give tool_version_mapped", reqs="MG-046", actual=len(maps))
    t.check(all(c.get("severity") == "info" for c in maps), "tool_version_mapped is information and never blocks", reqs="MG-046")
    t.check(any("2.7" in c.get("message", "") for c in maps), "the information names the old value (python 2.7)", reqs="MG-046", actual=[c.get("message") for c in maps])
    dev = definition(t, box)
    opts = {k.split("aibox-features/")[-1].rsplit(":", 1)[0]: v for k, v in dev.get("features", {}).items()}
    t.check(opts.get("python/python", {}).get("version") not in (None, "2.7"), "python 2.7 maps to a v1 value", reqs="MG-046", actual=opts.get("python/python"))
    t.check(any(c.get("message", "").find(str(opts.get("python/python", {}).get("version"))) >= 0 for c in maps), "the information holds the new value that the definition uses", reqs="MG-046")
    box, pv, ap = applied(t, "c33-version-release-line")
    opts = {k.split("aibox-features/")[-1].rsplit(":", 1)[0]: v for k, v in definition(t, box).get("features", {}).items()}
    t.eq([opts.get("go/go", {}).get("version"), opts.get("rust/rustc", {}).get("version"), opts.get("python/python", {}).get("version")], ["1.26.6", "1.96.1", "3.13.15"],
         "go 1.26.3, rustc 1.96.0 and python 3.13.2 map to the highest release of the same major and minor number", reqs="MG-046")
    box = case_box(t, "c28-atomic-group-and-mistral")
    pv = box.preview()
    K.preview_matches_case(t, "c28-atomic-group-and-mistral", pv, reqs="MG-046")
    t.check("tool_group_atomic" in pv.acknowledges, "a per-tool switch inside an atomic group gives tool_group_atomic", reqs="MG-046", actual=pv.acknowledges)
    box = case_box(t, "c02-full")
    box.apply_ok()
    opts = {k.split("aibox-features/")[-1].rsplit(":", 1)[0]: v for k, v in definition(t, box).get("features", {}).items()}
    t.eq([opts.get("go/go", {}).get("version"), opts.get("node/node", {}).get("version"), opts.get("python/python", {}).get("version")], ["1.26.6", "22.23.4", "3.13.15"],
         "a line (3.13, 1.26, 22) selects the highest release of that line silently", reqs="MG-046")
    pvc = case_box(t, "c02-full", "c02-quiet").preview()
    t.check("tool_version_mapped" not in pvc.codes, "a version that a Feature version starts with is mapped without a finding", reqs="MG-046", actual=sorted(pvc.codes))


@journey("J-MG-21", ["MG-054", "MG-055"], "Volumes, variables, the root user and the Dockerfile layers")
def j21(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box, pv, ap = applied(t, "c21-volumes-and-variables")
    K.compare_golden_outputs(t, box, "c21-volumes-and-variables", "MG-054")
    t.check({"volume_manual", "env_interpolation_manual"} <= set(pv.acknowledges), "other interpolations are volume_manual / env_interpolation_manual and are not written", reqs="MG-054", actual=pv.acknowledges)
    box, pv, ap = applied(t, "c23-root-user-and-layers")
    K.compare_golden_outputs(t, box, "c23-root-user-and-layers", ["MG-055", "MG-043"])
    K.plan_equals_golden(t, box, "c23-root-user-and-layers", "MG-055")
    dev = definition(t, box)
    t.check("root_user_manual" in pv.acknowledges and dev.get("containerUser") == "aibox" and not home_entries(dev, ".aibox-home"), "container.user = root keeps the Template user, mounts no retained home and gives root_user_manual", reqs="MG-055")


@journey("J-MG-22", ["MG-065"], "The decisions file")
def j22(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "b17-bad-decisions")
    K.preview_matches_case(t, "b17-bad-decisions", box.preview(), reqs="MG-065")
    variants = {
        "a rollback member": {"schemaVersion": "aibox.migration-decisions/v1", "rollback": {"overwrite": ["x"]}},
        "an unknown member": {"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "retain"}, "color": "red"},
        "another schema version": {"schemaVersion": "aibox.migration-decisions/v2"},
        "a wrong home member": {"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "retain", "path": "/x"}},
        "an invalid reference": {"schemaVersion": "aibox.migration-decisions/v1", "processkitFeature": "UPPER CASE"},
    }
    for label, dec in variants.items():
        with t.case(label):
            b = case_box(t, "c01-minimal", "dec-" + label.split()[-1])
            b.decisions = dec
            b.init()
            pv = b.preview()
            t.check("decisions_invalid" in pv.blockers and pv.outcome == "refused" and pv.exit == 6, "%s is decisions_invalid" % label, reqs="MG-065", result=pv)
    with t.case("not JSON"):
        b = case_box(t, "c01-minimal", "dec-notjson")
        b.decisions = "{ not json"
        b.init()
        t.check("decisions_invalid" in b.preview().blockers, "a decisions file that is not JSON is decisions_invalid", reqs="MG-065")
    with t.case("too large"):
        b = case_box(t, "c01-minimal", "dec-big")
        b.decisions = json.dumps({"schemaVersion": "aibox.migration-decisions/v1", "pad": "x" * 70000})
        b.init()
        t.check("decisions_invalid" in b.preview().blockers, "a decisions file above 64 KiB is decisions_invalid", reqs="MG-065")
    with t.case("inside the project"):
        b = case_box(t, "c01-minimal", "dec-inside")
        b.decisions_path = b.project / "decisions.json"
        b.decisions = {"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "retain"}}
        b.init()
        pv = b.preview()
        t.check("decisions_invalid" in pv.blockers, "a decisions file inside the project root is decisions_invalid (it shall lie outside)", reqs="MG-065", result=pv)
    with t.case("valid"):
        a = case_box(t, "c01-minimal", "dec-default")
        b = case_box(t, "c01-minimal", "dec-newhome")
        b.decisions = {"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "new-home"}}
        b.init()
        pa, pb = a.preview(), b.preview()
        t.check(pa.outcome == "succeeded" and pb.outcome == "succeeded" and not pb.blockers, "a valid decisions file is accepted", reqs="MG-065", result=pb)
        t.check(pa.digest != pb.digest, "the digest of the decisions is part of the plan: another decisions file gives another digest", reqs="MG-065", actual=[pa.digest, pb.digest])
        c = case_box(t, "c01-minimal", "dec-same")
        c.decisions = {"schemaVersion": "aibox.migration-decisions/v1", "home": {"mode": "retain"}}
        c.init()
        pc = c.preview()
        t.check(pc.outcome == "succeeded" and "decisions_invalid" not in pc.codes, "an explicit retain mode is valid", reqs="MG-065")


@journey("J-MG-23", ["MG-020", "MG-040", "MG-044", "MG-049", "MG-050", "MG-140", "MG-143"], "The inventory is complete")
def j23(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box = case_box(t, "c14-sweep")
    pv = box.preview()
    K.preview_matches_case(t, "c14-sweep", pv, reqs="MG-020")
    t.check("unknown_key" not in pv.codes, "every configuration path of the v0 ledger, with a type-shaped value, is accepted: no unknown_key", reqs=["MG-020", "MG-140"], actual=sorted(pv.codes))
    t.check({"authority_request", "gateway_manual", "credential_helper_manual", "purge_not_carried"} <= set(pv.codes), "the authority, gateway, credential-helper and retention keys give acknowledgements", reqs="MG-050", actual=sorted(pv.codes))
    t.check(all(not (b.startswith("source_") or b == "unknown_key") for b in pv.blockers), "no blocker is about the form of the sweep", reqs="MG-020", actual=sorted(pv.blockers))
    cat = {r["id"]: r["disposition"] for r in t.c.json("catalog/v0-mapping.json", "spec")["rows"]}
    t.eq(len(cat), 537, "the catalogue has 537 rows", reqs="MG-140")
    t.reading("AM-06")
    for cid in ("c02-full", "c31-real-init-rich"):
        with t.case(cid):
            b, p, a = applied(t, cid)
            man = b.manifest_doc() or {}
            cov = man.get("coverage", {})
            rows = cov.get("rows", [])
            wrong = [r["id"] for r in rows if cat.get(r["id"]) != r["disposition"]]
            t.check(rows and not wrong, "every coverage row of the plan names a row of the catalogue with the disposition of the catalogue", reqs=["MG-040", "MG-140"], actual=wrong[:5])
            t.eq(cov.get("catalogRows"), 537, "the plan records the 537 catalogue rows", reqs="MG-140")
            t.eq(cov.get("presentRows"), len(rows), "presentRows equals the rows listed", reqs="MG-140")
            by = {}
            for r in rows:
                by[r["disposition"]] = by.get(r["disposition"], 0) + 1
            t.eq({k: by.get(k, 0) for k in ("converted", "kept", "manual", "dropped")}, cov.get("byDisposition"), "byDisposition counts the rows", reqs="MG-140")
    # themes
    for cid, check in (("c34-theme-family-keeps-mode", lambda ws: "tokyo-night" in ws and "light" in ws),
                       ("c34b-theme-family-no-legacy-variant", lambda ws: "projectious" in ws and "variant" not in ws),
                       ("c34c-theme-concrete-name", lambda ws: "gruvbox" in ws and "dark" in ws and "gruvbox-dark" not in ws)):
        with t.case(cid):
            b, p, a = applied(t, cid)
            ws = json.dumps(((definition(t, b).get("customizations") or {}).get("aibox") or {}).get("workspace", {}))
            t.check(check(ws), "theme conversion of %s" % cid, reqs="MG-044", actual=ws[:300])


@journey("J-MG-24", ["MG-046", "MG-140"], "All 98 tools")
def j24(t):
    if not (t.need_aibox() and t.need_mgtest()):
        return
    box, pv, ap = applied(t, "c17-all-tools")
    removed = [c for c in pv.conflicts if c.get("code") == "tool_removed"]
    t.eq(len(removed), 5, "5 tools are tool_removed", reqs="MG-046", result=pv)
    fs = feature_ids(definition(t, box))
    tools = [f for f in fs if not f.startswith("workspace/")]
    t.reading("AM-11")
    t.check(len(tools) >= 80 and len(tools) <= 93, "the 93 convertible tools become Features (some tools share one Feature, so the distinct count is at most 93: AM-11)", reqs=["MG-046", "MG-140"], actual=len(tools))
    t.check(not any(c.get("code") == "tool_unknown" for c in pv.conflicts), "no tool of v0 is unknown", reqs="MG-140")
