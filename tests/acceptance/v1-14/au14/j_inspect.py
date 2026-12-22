"""J-AU-02, J-AU-04 and J-AU-11: inspection of the declaration, off by default, authority and absence."""

from __future__ import annotations

import copy
import getpass
import json
import os
import re
import shutil
from pathlib import Path

from . import core, rig as R, schema as js
from .core import Ctx, canon, journey, json_diff, run, schema_errors
from .j_repo import read_jsonc
from .mcpc import MCPError, Session, structured

INSPECT = ["inspect", "--context", "local", "--format", "json"]
KEY = "devcontainer.audio"


def clean_env(ctx: Ctx, home: Path, extra: dict | None = None) -> dict:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".state"),
           "XDG_CACHE_HOME": str(home / ".cache"), "LANG": "C", "V114_DECOY": ctx.tools.decoy}
    env.update(extra or {})
    return env


def entry_of(doc: dict):
    return [e for e in (doc.get("data") or {}).get("configuration", []) if e.get("key") == KEY]


def norm(doc):
    """Drop what may differ between two calls: observedAt, request IDs and initiators."""
    if isinstance(doc, dict):
        return {k: norm(v) for k, v in doc.items() if k not in ("observedAt", "requestId", "initiator", "startedAt", "finishedAt", "durationMs")}
    if isinstance(doc, list):
        return [norm(x) for x in doc]
    return doc


def project_from(ctx: Ctx, text: str | None = None, src: Path | None = None, label: str = "p") -> Path:
    p = ctx.tmp(label) / "P"
    if src is not None:
        shutil.copytree(src, p, symlinks=False)
    else:
        (p / ".devcontainer").mkdir(parents=True)
        (p / ".devcontainer/devcontainer.json").write_text(text)
    return Path(os.path.realpath(p))


def cli_inspect(ctx: Ctx, proj: Path, home: Path, wrapper: list[str] | None = None, env_extra: dict | None = None) -> core.Result:
    argv = (wrapper or []) + [ctx.aibox(), *INSPECT, "--project", str(proj), "--request-id", "j-au-cli"]
    return run(argv, env=clean_env(ctx, home, env_extra), cwd=proj.parent, timeout=120)


def mcp_inspect(ctx: Ctx, proj: Path, home: Path, wrapper: list[str] | None = None, env_extra: dict | None = None):
    argv = (wrapper or []) + [ctx.aibox(), "mcp", "serve", "--context", "local"]
    s = Session(argv, clean_env(ctx, home, env_extra), str(proj.parent))
    doc = None
    try:
        s.initialize()
        doc = structured(s.call("inspect_workspace", {"requestId": "j-au-mcp", "projectRoot": str(proj)}))
    except MCPError as exc:
        doc = {"_error": str(exc)}
    return doc, s.close()


def parse(res: core.Result):
    try:
        return res.json()
    except ValueError:
        return None


# ---- J-AU-02
def signals_in(text: str, c) -> list[str]:
    iface = c.interfaces
    hits = []
    for pat in (iface["feature"]["refPattern"], iface["ownedFeature"]["refPattern"]):
        if re.search(pat.strip("^").replace("(?:[:@].+)?$", ""), text):
            hits.append(pat)
    if re.search(r"aibox-features/audio/", text):
        hits.append("audio Feature reference")
    if "PULSE_SERVER" in text:
        hits.append("PULSE_SERVER")
    if re.search(r"target=[^,\"]*(/pulse(/native)?)(,|\")", text):
        hits.append("pulse mount")
    if "target=/etc/asound.conf" in text:
        hits.append("asound.conf mount")
    return hits


def strip_signals(d: dict) -> dict:
    d = copy.deepcopy(d)
    f = d.get("features", {})
    for k in list(f):
        if "aibox-features/audio/" in k:
            del f[k]
    if not f:
        d.pop("features", None)
    env = d.get("containerEnv", {})
    for k in ("PULSE_SERVER", "AUDIODRIVER"):
        env.pop(k, None)
    if not env:
        d.pop("containerEnv", None)
    d["mounts"] = [m for m in d.get("mounts", []) if not re.search(r"target=(/etc/asound\.conf|[^,]*/pulse(/native)?)(,|$)", m)]
    if not d["mounts"]:
        d.pop("mounts")
    d.pop("portsAttributes", None)
    if not d.get("runArgs"):
        d.pop("runArgs", None)
    return d


@journey("J-AU-02")
def j02(ctx: Ctx):
    """Off by default and clean disable.

    Checks AU-001 (no audio entry and no signal outside examples/audio) and AU-003 (dropping the Features and
    every bridge signal leaves no audio member and no entry)."""
    c, repo = ctx.c, ctx.tools.repo
    home = ctx.tmp("home")
    projects: dict[str, Path] = {}
    ex = repo / "examples"
    if not ex.is_dir():
        ctx.missing("examples", "the example projects")
        return
    for d in sorted(ex.iterdir()):
        if d.is_dir() and d.name != "audio" and (d / ".devcontainer").is_dir():
            projects[f"examples/{d.name}"] = d
    tpl = repo / "templates/src"
    for d in sorted(tpl.iterdir()) if tpl.is_dir() else []:
        if d.is_dir():
            projects[f"templates/{d.name}"] = d
    ctx.check("examples/minimal" in projects, "examples/minimal exists")
    ctx.check(len([k for k in projects if k.startswith("templates/")]) >= 1, "at least one starter template exists")
    firsts = {}
    for label, src in projects.items():
        proj = project_from(ctx, src=src, label=label.replace("/", "-"))
        r = cli_inspect(ctx, proj, home)
        doc = parse(r)
        if not ctx.check(r.exit == 0 and doc is not None, f"{label}: inspect succeeds", r.describe()):
            continue
        ctx.check(not entry_of(doc), f"{label}: the result holds no devcontainer.audio (AU-001)", entry_of(doc))
        r2 = cli_inspect(ctx, proj, home)
        ctx.check(norm(parse(r2)) == norm(doc), f"{label}: a second run gives the same result (determinism)", json_diff(norm(parse(r2)), norm(doc)))
        firsts[label] = doc
        files = [p for p in proj.rglob("*") if p.is_file()]
        hits = [f"{p.relative_to(proj)}: {h}" for p in files for h in signals_in(p.read_text(errors="replace"), c)]
        ctx.check(not hits, f"{label}: no file holds a bridge signal (AU-001)", hits[:4])
    for p in (ex).rglob("*"):
        if p.is_file() and "audio" not in p.relative_to(ex).parts[:1] and p.stat().st_size < 1_000_000:
            h = signals_in(p.read_text(errors="replace"), c) if p.suffix in (".json", ".md", ".sh", ".toml", ".yaml", ".yml", ".conf", "") else []
            if h:
                ctx.check(False, f"examples/{p.relative_to(ex)} holds no bridge signal (AU-001)", h)
    # (c) the example without the Features and the signals
    dj = ex / "audio/.devcontainer/devcontainer.json"
    if not dj.is_file():
        ctx.missing("examples/audio/.devcontainer/devcontainer.json", "the example of AU-017")
        return
    full = read_jsonc(dj.read_text())
    stripped = strip_signals(full)
    text = json.dumps(stripped)
    ctx.check(not signals_in(text, c) and "pulse" not in text.lower() and "asound" not in text.lower(), "no audio member remains in the stripped definition (AU-003)", signals_in(text, c))
    proj = project_from(ctx, text=json.dumps(stripped), label="stripped")
    r = cli_inspect(ctx, proj, home)
    doc = parse(r)
    ctx.check(r.exit == 0 and doc is not None and not entry_of(doc), "the stripped example has no devcontainer.audio entry (AU-003)", r.describe())
    proj = project_from(ctx, src=ex / "audio", label="full")
    r = cli_inspect(ctx, proj, home)
    doc = parse(r)
    ctx.check(r.exit == 0 and doc is not None and len(entry_of(doc)) == 1, "the unstripped example has exactly one devcontainer.audio entry", r.describe())


# ---- J-AU-04
def spy(ctx: Ctx, proj: Path, work: Path) -> list[str]:
    """argv prefix that records file, process and network syscalls."""
    return [ctx.tool("strace", "strace", "J-AU-04 records process, network and file access of inspect"), "-f", "-qq",
            "-e", "trace=%file,%process,connect", "-o", str(work)]


def trace_problems(log: Path, proj: Path) -> list[str]:
    """Access outside .devcontainer/devcontainer.json: opens or stats of other project paths, execve beyond the first, inet connects."""
    bad, execs = [], 0
    if not log.exists():
        return ["the recorder wrote no log"]
    root = str(proj)
    allowed = {root, f"{root}/.devcontainer", f"{root}/.devcontainer/devcontainer.json", str(proj.parent)}
    for ln in log.read_text(errors="replace").splitlines():
        ln = re.sub(r"^\d+\s+", "", ln)
        m = re.match(r"(\w+)\((.*)", ln)
        if not m:
            continue
        name, rest = m.group(1), m.group(2)
        if name in ("execve", "execveat"):
            execs += 1
            if execs > 1:
                bad.append(ln[:160])
            continue
        if name == "connect":
            if re.search(r"sa_family=AF_INET6?", ln):
                bad.append(ln[:160])
            continue
        for path in re.findall(r'"(/[^"]*)"', rest)[:2]:
            if path.startswith(root + "/") or path == root:
                p = path.rstrip("/")
                if p not in allowed and not p.startswith(f"{root}/.devcontainer/devcontainer.json"):
                    bad.append(f"{name} {path}")
            if re.search(r"/dev/snd|/pulse|asound|\.config/pulse", path):
                bad.append(f"{name} {path}")
    return bad


@journey("J-AU-04")
def j04(ctx: Ctx):
    """Inspection of the declaration.

    Checks AU-001, AU-002 (native members only), AU-017 (the example), AU-030 (the entry), AU-031 (the route),
    AU-032 (the server forms), AU-033 (the findings), AU-034 (the entry is absent when audio is off), AU-035
    (identifiers only, no process, no connection, no file beyond the definition), AU-036 (golden equality) and
    AU-051 (diagnostics_helper_absent)."""
    c, repo = ctx.c, ctx.tools.repo
    schema = c.schema("audio-inspection")
    ctx.aibox()
    strace = ctx.tool("strace", "strace", "the recorder that fails on any child, connection or file access")
    home = ctx.tmp("home")
    decls = sorted((c.spec / "fixtures/declarations").glob("d[0-9][0-9]-*.devcontainer.json"))
    ctx.eq(len(decls), 14, "fourteen declarations d01 to d14 exist")
    canary = core.new_canary()
    for f in decls:
        did = f.name.split(".")[0]
        want = c.fixture(f"declarations/{did}.expected.json")["entry"]
        proj = project_from(ctx, text=f.read_text(), label=did)
        log = ctx.tmp("trace") / "cli.log"
        r = cli_inspect(ctx, proj, home, wrapper=[strace, "-f", "-qq", "-e", "trace=%file,%process,connect", "-o", str(log), "--"], env_extra={"PULSE_SERVER": f"tcp:{canary}:1"})
        doc = parse(r)
        if not ctx.check(r.exit == 0 and doc is not None, f"{did}: inspect succeeds", r.describe()):
            continue
        got = entry_of(doc)
        ents = [e for e in (doc["data"]["configuration"])]
        if want is None:
            ctx.check(not got, f"{did}: the entry is absent", got)
        else:
            if ctx.check(len(got) == 1, f"{did}: exactly one devcontainer.audio entry", got):
                e = got[0]
                ctx.check(e.get("layer") == "project" and e.get("domain") == "native" and e.get("redacted") is False and e.get("invocationOnly") is False,
                          f"{did}: layer project, domain native, not redacted, not invocation-only", e)
                ctx.check(str(e.get("source", "")).endswith(".devcontainer/devcontainer.json"), f"{did}: source is the definition", e.get("source"))
                ctx.check(not schema_errors(e["value"], schema), f"{did}: the value validates against audio-inspection.schema.json", schema_errors(e["value"], schema))
                ctx.check(canon(e["value"]) == canon(want), f"{did}: the entry equals the golden", json_diff(e["value"], want))
                keys = [x["key"] for x in ents]
                i = keys.index(KEY)
                prev = [k for k in keys if k in ("devcontainer.features", "devcontainer.config")]
                after = "devcontainer.features" if "devcontainer.features" in keys else "devcontainer.config"
                ctx.check(i == keys.index(after) + 1, f"{did}: the entry follows {after}", keys)
                blob = json.dumps(e)
                srcs = re.findall(r"source=([^,]+)", f.read_text())
                ctx.check(not any(s in blob for s in srcs) and canary not in blob and ctx.tools.decoy not in blob,
                          f"{did}: no mount source and no environment value appears in the entry", [s for s in srcs if s in blob])
                ctx.check(all(re.fullmatch(r"[a-z][a-z0-9-]*", p) for p in e["value"]["prerequisites"]), f"{did}: prerequisites are identifiers only")
        ctx.check(canary not in r.out + r.err and ctx.tools.decoy not in r.out + r.err, f"{did}: the caller's PULSE_SERVER and decoy do not reach the output")
        bad = trace_problems(log, proj)
        ctx.check(not bad, f"{did}: no child, no connection and no file access beyond the definition (AU-035)", bad[:4])
        mlog = ctx.tmp("trace") / "mcp.log"
        mdoc, mres = mcp_inspect(ctx, proj, home, wrapper=[strace, "-f", "-qq", "-e", "trace=%file,%process,connect", "-o", str(mlog), "--"], env_extra={"PULSE_SERVER": f"tcp:{canary}:1"})
        if ctx.check(isinstance(mdoc, dict) and "_error" not in mdoc, f"{did}: MCP inspect_workspace answers", mdoc if mdoc else mres.describe()):
            ctx.check(canon(norm(mdoc)) == canon(norm(doc)), f"{did}: the CLI and the MCP tool return equal results apart from observedAt, request ID and initiator",
                      json_diff(norm(mdoc), norm(doc)))
            ctx.check(canary not in json.dumps(mdoc), f"{did}: the MCP result holds no caller environment value")
            bad = [b for b in trace_problems(mlog, proj) if "execve" not in b]
            ctx.check(not bad, f"{did}: the MCP call touches no connection and no file beyond the definition", bad[:4])
        if did in ("d02-client-only", "d12-no-helper"):
            ctx.check(want and "diagnostics_helper_absent" in want["findings"], f"{did}: diagnostics_helper_absent is reported (AU-051)")
        if did == "d03-tcp-host-docker" and want:
            ctx.eq(want["findings"], ["bridge_exposes_input", "host_alias_needs_add_host"], f"{did}: golden findings are as the journey states")
    # the example
    ex = repo / "examples/audio"
    if not ex.is_dir():
        ctx.missing("examples/audio", "the example of AU-017")
        return
    proj = project_from(ctx, src=ex, label="example")
    r = cli_inspect(ctx, proj, home)
    doc = parse(r)
    if ctx.check(r.exit == 0 and doc is not None, "examples/audio: inspect succeeds", r.describe()):
        got = entry_of(doc)
        if ctx.check(len(got) == 1, "examples/audio: one entry"):
            v = got[0]["value"]
            ctx.check(v["bridge"]["route"] == "tcp", "examples/audio: route tcp (AU-017)", v["bridge"])
            ctx.check(v["client"]["feature"] and v["client"]["helperFeature"], "examples/audio: both Features are reported")
            ctx.check(not [x for x in v["findings"] if x not in ("bridge_exposes_input", "host_alias_needs_add_host")]
                      and "bridge_exposes_input" in v["findings"], "examples/audio: the single finding bridge_exposes_input, nothing of severity warning", v["findings"])
            ctx.eq(v["prerequisites"], c.interfaces["inspection"]["prerequisites"]["tcp"], "examples/audio: the TCP prerequisites")
    # a declaration that holds a secret in an unrecognized place never leaks (AU-035)
    leak = {"image": "x", "features": {"ghcr.io/projectious-work/aibox-features/audio/voice:1": {}},
            "containerEnv": {"PULSE_SERVER": "tcp:host.docker.internal:4714", "SECRET_TOKEN": canary},
            "mounts": [f"source=/home/{canary}/cookie,target=/root/.config/pulse/cookie,type=bind"]}
    proj = project_from(ctx, text=json.dumps(leak), label="leak")
    r = cli_inspect(ctx, proj, home)
    got = entry_of(parse(r) or {})
    ctx.check(r.exit == 0 and got and canary not in json.dumps(got), "a mount source and an unrelated environment value never reach the entry (AU-035)", r.describe())


# ---- J-AU-11
def registry_view(resp_tools: dict) -> list[dict]:
    out = []
    for t in resp_tools.get("result", {}).get("tools", []):
        sch = t.get("inputSchema") or {}
        req = sorted(sch.get("required", []))
        opt = sorted(k for k in (sch.get("properties") or {}) if k not in req)
        out.append({"name": t["name"], "description": t.get("description"), "annotations": t.get("annotations"),
                    "input": {"required": req, "optional": opt}})
    return sorted(out, key=lambda x: x["name"])


GUIDE_URI = "aibox://guides/v1/audio"


def audio_mentions(tools: dict, res: dict, tpl: dict) -> list[tuple[str, dict]]:
    """Every entry of the three listings of a registry that mentions audio: (kind, entry)."""
    out = []
    for kind, resp, key in (("tool", tools, "tools"), ("resource", res, "resources"), ("template", tpl, "resourceTemplates")):
        for e in (resp.get("result") or {}).get(key, []):
            # the registry is what the goldens hold: names, titles, descriptions, annotations, input members, URIs and templates. The result schema of
            # a tool (outputSchema) is a result contract: that of check_workspace lists the closed finding codes of doctor@v3, among them audio.delegated
            visible = {k: v for k, v in e.items() if k != "outputSchema"}
            if "audio" in json.dumps(visible).lower().replace("audiodriver", ""):
                out.append((kind, e))
    return out


def audio_mention_problems(mentions: list[tuple[str, dict]], guide: dict) -> list[str]:
    """AU-084 (audio-bridge@v2): the only mention of audio is the read-only guide entry, with its URI, name, title and description.
    `guide` holds the expected members. Anything else, and any difference in those four members, is a problem."""
    problems = []
    entries = [e for k, e in mentions if k == "resource" and e.get("uri") == GUIDE_URI]
    for kind, e in mentions:
        if not (kind == "resource" and e.get("uri") == GUIDE_URI):
            problems.append(f"{kind} {e.get('name') or e.get('uriTemplate') or e.get('uri')} ({e.get('uri') or e.get('uriTemplate') or '-'}) mentions audio")
    if len(entries) != 1:
        problems.append(f"the guide entry {GUIDE_URI} occurs {len(entries)} times, once is required")
    for e in entries:
        for k in ("uri", "name", "title", "description"):
            if e.get(k) != guide[k]:
                problems.append(f"the guide entry differs in {k}: {e.get(k)!r}")
    return problems


def expected_guide(repo: Path) -> dict:
    """The guide entry of audio as guidance@v2 (the catalog) gives it to the listing."""
    cat = json.loads((repo / "docs/specs/guidance/v2/interfaces.json").read_text())["catalog"]["guides"]
    g = next(x for x in cat if x["id"] == "audio")
    return {"uri": GUIDE_URI, "name": "guide-audio", "title": g["title"], "description": g["summary"]}


def freeze_ok(c, rel: str) -> list[str]:
    base = c.repo / "docs/specs" / rel
    bad = []
    for ln in (base / "FREEZE.sha256").read_text().splitlines():
        if ln.strip():
            dg, name = ln.split(None, 1)
            p = base / name.strip().lstrip("*")
            if not p.is_file() or core.sha256_file(p) != dg:
                bad.append(f"docs/specs/{rel}/{name.strip()}")
    return bad


@journey("J-AU-11")
def j11(ctx: Ctx):
    """Authority and absence.

    Checks AU-002 (no audio key, option or MCP input), AU-016 and AU-091 (no cookie or credential),
    AU-035 (inspect_workspace starts no process), AU-063 (aibox-audio has no listener and no dial),
    AU-084 (no audio command, tool or resource; registries, policy and error codes unchanged) and AU-090
    (no host-writing call)."""
    c, repo = ctx.c, ctx.tools.repo
    aibox = ctx.aibox()
    home = ctx.tmp("home")
    work = ctx.tmp("w")
    # the registries of the latest frozen version: later phases add tools, audio adds none
    oi = repo / "docs/specs/operator-interface/v4"
    # (a) registries
    for context in ("knowledge", "local"):
        want = json.loads((oi / f"fixtures/registry/{context}.json").read_text())
        s = Session([aibox, "mcp", "serve", "--context", context], clean_env(ctx, home), str(work))
        try:
            s.initialize()
            tools = s.request("tools/list", {})
            res = s.request("resources/list", {})
            tpl = s.request("resources/templates/list", {})
        except MCPError as exc:
            ctx.check(False, f"{context}: the registry can be listed", str(exc))
            s.close()
            continue
        s.close()
        got = registry_view(tools)
        ctx.check([t["name"] for t in got] == [t["name"] for t in want["tools"]], f"{context}: the tool names equal the registry golden (AU-084)", [t["name"] for t in got])
        for g, w in zip(got, want["tools"]):
            wi = {"required": sorted(w["input"]["required"]), "optional": sorted(w["input"]["optional"])}
            ctx.check(g["description"] == w["description"] and g["annotations"] == w["annotations"] and g["input"] == wi,
                      f"{context}: {w['name']} equals its golden description, annotations and members", json_diff(g, w))
        # guidance@v3 ships the guide `migration`; the registry goldens of operator-interface do not list it
        wr = sorted({r["uri"] for r in want["resources"]} | {"aibox://guides/v1/migration"})
        gr = [r.get("uri") for r in res.get("result", {}).get("resources", [])]
        ctx.check(sorted(gr) == sorted(wr), f"{context}: the resource URIs equal the registry golden (AU-084)", sorted(set(gr) ^ set(wr))[:6])
        gt = sorted(t.get("uriTemplate") for t in tpl.get("result", {}).get("resourceTemplates", []))
        ctx.check(gt == sorted(t["uriTemplate"] for t in want["resourceTemplates"]), f"{context}: the resource templates equal the registry golden (AU-084)", gt)
        # audio-bridge@v2 AU-084: the one mention of audio is the read-only guide entry
        problems = audio_mention_problems(audio_mentions(tools, res, tpl), expected_guide(repo))
        ctx.check(not problems, f"{context}: the only mention of audio is the guide entry {GUIDE_URI} with its URI, name, title and description (AU-084)", problems)
    pol = oi / "fixtures/policy/operator-policy.logs.json"
    if pol.is_file():
        p = json.loads(pol.read_text())
        p["principal"] = getpass.getuser()
        p["allowedRoots"] = [str(ctx.tools.work)]
        t_exe = shutil.which("true") or "/bin/true"
        p["executables"] = {"devcontainer": t_exe, "runtime": t_exe}
        pp = work / "policy.json"
        core.write(pp, json.dumps(p), 0o600)
        s = Session([aibox, "mcp", "serve", "--context", "operator", "--policy", str(pp), "--runtime-context", "fake"], clean_env(ctx, home), str(work))
        try:
            s.initialize()
            tools = s.request("tools/list", {})
            names = [t["name"] for t in registry_view(tools)]
            want = [t["name"] for t in json.loads((oi / "fixtures/registry/operator.json").read_text())["tools"]]
            ctx.check(names == want and not any("audio" in n for n in names), "operator: the tool names equal the registry golden (AU-084)", names)
        except MCPError as exc:
            ctx.note("operatorRegistry", f"the operator context could not be started with the stand-in policy: {exc} (R-O1)")
        s.close()
    # (a2) reading the guide starts no process and writes no file (AU-084): a server that only starts and a server that also reads the guide
    # leave the same journal of process starts and of written files
    strace = ctx.tools.strace
    if not strace:
        ctx.missing("strace", "the recorder of process starts and written files while the audio guide is read (J-AU-11 a)")
    else:
        from .j_diag import WRITE_TRACE, parse_writes
        journals = {}
        for label, read in (("start", False), ("read", True)):
            log = work / f"guide-{label}.log"
            s = Session([strace, "-f", "-qq", "-e", WRITE_TRACE, "-o", str(log), "--", aibox, "mcp", "serve", "--context", "knowledge"], clean_env(ctx, home), str(work))
            try:
                s.initialize()
                if read:
                    got = s.request("resources/read", {"uri": GUIDE_URI})
                    text = "".join(x.get("text", "") for x in (got.get("result") or {}).get("contents", []))
                    ctx.check(bool(text.strip()), "the audio guide can be read through the resource (AU-084)", str(got)[:200])
            except MCPError as exc:
                ctx.check(False, f"the server can be started and the guide read ({label})", str(exc))
            s.close()
            text = log.read_text(errors="replace") if log.exists() else ""
            journals[label] = ([ln.split("execve(", 1)[1].split(",")[0] for ln in text.splitlines() if " execve(" in ln and re.search(r"\)\s+= 0$", ln)],
                               parse_writes(text, (), ignore=(str(log),)))
        ctx.check(len(journals["read"][0]) == len(journals["start"][0]) and len(journals["read"][0]) >= 1,
                  "reading the audio guide starts no process (AU-084)", journals["read"][0])
        ctx.check(journals["read"][1] == journals["start"][1], "reading the audio guide writes no file beyond what starting the server writes (AU-084)",
                  sorted(set(journals["read"][1]) ^ set(journals["start"][1]))[:5])
    # (b) help
    for args in (["--help"], ["help"], ["inspect", "--help"], ["mcp", "serve", "--help"], ["version"]):
        r = run([aibox, *args], env=clean_env(ctx, home), cwd=work, timeout=30)
        ctx.check("audio" not in (r.out + r.err).lower(), f"`aibox {' '.join(args)}` mentions no audio (AU-084)", r.describe(300))
    # (c) the absent commands are usage errors
    for args in (["apply", "audio"], ["doctor", "audio"], ["audio"], ["audio", "check"]):
        r = run([aibox, *args], env=clean_env(ctx, home), cwd=work, timeout=30)
        ctx.check(r.exit == 2 and r.out.strip() == "" or r.exit == 2, f"`aibox {' '.join(args)}` is a usage error, exit 2 (AU-084)", r.describe(300))
    # (d) static checks: no listener, no dial, no process start by the inspection code
    gofiles = [p for p in (repo / "cmd/aibox-audio").rglob("*.go")] if (repo / "cmd/aibox-audio").is_dir() else []
    if not gofiles:
        ctx.missing("cmd/aibox-audio", "the helper source (AU-063)")
    else:
        audio_dirs = {p.parent for p in gofiles}
        pkgs = [p for p in (repo / "internal").rglob("*.go") if "audio" in str(p.parent.relative_to(repo)) and not p.name.endswith("_test.go")] if (repo / "internal").is_dir() else []
        src = "\n".join(p.read_text(errors="replace") for p in gofiles + pkgs if not p.name.endswith("_test.go"))
        for pat, what in ((r"net\.Listen|net\.ListenPacket|ListenAndServe|net/http", "a listener or an HTTP server"), (r"net\.Dial|DialContext|http\.Get|http\.Client|net\.LookupHost|net\.LookupIP", "a dial or a lookup"),
                          (r'"sh"|"bash"|/bin/sh|\bsh -c\b', "a shell")):
            ctx.check(re.search(pat, src) is None, f"the helper source has no {what} (AU-063)", re.findall(pat, src)[:3])
    insp = []
    for p in (repo / "internal").rglob("*.go") if (repo / "internal").is_dir() else []:
        if p.name.endswith("_test.go"):
            continue
        t = p.read_text(errors="replace")
        if "devcontainer.audio" in t or "audio-inspection" in t:
            insp.append(p)
    if not insp:
        ctx.missing("internal: the code that produces devcontainer.audio", "no non-test Go file mentions the entry (AU-035)")
    for p in insp:
        t = p.read_text(errors="replace")
        ctx.check(not re.search(r'"os/exec"|"net"|"net/http"|exec\.Command', t), f"{p.relative_to(repo)}: the inspection code starts no process and dials nothing (AU-035)")
    # (e) policy and error codes unchanged
    for rel in ("operation-core/v1", "operator-interface/v1"):
        bad = freeze_ok(c, rel)
        ctx.check(not bad, f"{rel}: the frozen operator policy, error codes and schemas are unchanged (AU-084)", bad)
    oc = c.repo / "docs/specs/operation-core/v1/schemas/operator-policy.schema.json"
    ctx.check("audio" not in oc.read_text().lower(), "the operator policy schema has no audio member")
    for p in sorted((repo / "docs/specs/operation-core/v1/schemas").glob("*.json")):
        ctx.check("audio" not in p.read_text().lower(), f"{p.name} holds no audio member (AU-084)")
    # (f) aibox-audio runs under a recorder of host-writing calls
    strace = ctx.tool("strace", "strace", "the recorder of host-writing system calls (J-AU-11 f)")
    from .j_diag import WRITE_TRACE, parse_strace, parse_writes
    names = ["c01-ready", "c13-input-signal", "c11-play-ok"] + ["h01-ready-linux", "h13-macos-ready", "h16-socket-ready"]
    for sid in names:
        scenario = c.scenario(sid)
        rig = R.make_rig(ctx, scenario, label=f"rec-{sid}")
        log = rig.dir / "w.log"
        res = R.invoke(ctx, rig, wrapper=[strace, "-f", "-qq", "-e", WRITE_TRACE, "-o", str(log), "--"])
        text = log.read_text(errors="replace") if log.exists() else ""
        writes = parse_writes(text, (str(rig.tmp), str(rig.rundir)), ignore=(str(rig.dir / "w.log"),))
        ctx.check(not writes, f"{sid}: no file is created or changed outside the temporary tree (AU-090)", writes[:5])
        calls = {x["name"] for x in rig.calls()}
        bad = [x["argv"] for x in rig.calls() if x["name"] in ("launchctl",) and x["argv"][1:] != ["list"]]
        ctx.check(not (calls & {"systemctl", "brew"}) and not bad, f"{sid}: no launchctl change, systemctl or brew is run (AU-090)", bad)
    ctx.note("recorder", "strace -f -e trace=%file,%process,connect: every file-changing call, legacy and *at forms")
