"""Offline journeys J-OI-01, 03, 25 of operator-interface@v3: contract coherence, one core with two adapters,
documentation."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

from . import contract as C
from . import schema as SCH
from . import surface_lib as L
from .framework import Ctx, cut, journey

REPO = C.REPO
DOCS = REPO / "docs-site" / "content" / "docs"


def sh(argv: list[str], timeout: float = 600, cwd=REPO, env=None):
    """Run a tool; (exit, output) or (None, reason) where it cannot start or times out. Own process group."""
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env, start_new_session=True)
    except FileNotFoundError:
        return None, f"{argv[0]} is not installed"
    except subprocess.TimeoutExpired:
        return None, f"{argv[0]} timed out after {timeout}s"
    return p.returncode, (p.stdout + p.stderr)


def tail(text: str, n: int = 800) -> str:
    return text[-n:]


# -- J-OI-01 ------------------------------------------------------------------
@journey("J-OI-01")
def j01(ctx: Ctx):
    # the registered checks of this version, run as the repository runs them
    for label, argv in (("validate-contracts.py", ["uv", "run", "--script", "scripts/spec/validate-contracts.py"]),
                        ("validate.mjs", ["node", "scripts/spec/validate.mjs"])):
        code, out = sh(argv)
        ctx.check(code == 0, f"{label} passes", f"exit {code}: {tail(out)}")
    have_base = sh(["git", "rev-parse", "--verify", "origin/main"])[0] == 0
    ctx.check(have_base, "the base ref origin/main exists (check-specs --base origin/main needs it)", "origin/main is not a ref of this clone")
    if have_base:
        code, out = sh(["python3", ".standards/standards.py", "check-specs", "--base", "origin/main"])
        mine = [l for l in out.splitlines() if "docs/specs/operator-interface/" in l and re.search(r"error", l, re.I)]
        ctx.check(code is not None and not mine, "check-specs reports no error for a path under docs/specs/operator-interface/", mine[:5] or f"exit {code}: {tail(out)}")
    # schemas and fixtures, with this suite's own validator
    idx = C.INDEX["valid"]
    for p in sorted(C.SCHEMAS.glob("*.schema.json")):
        d = C.load(p)
        ctx.eq(d.get("$id"), f"https://github.com/projectious-work/aibox/blob/main/spec/operator-interface/v3/schemas/{p.name}", f"{p.name}: $id")
        ctx.eq(d.get("$schema"), "https://json-schema.org/draft/2020-12/schema", f"{p.name}: Draft 2020-12")
    groups = [("operation-result", "results", True), ("operation-result", "invalidResults", False), ("registry", "registry", True),
              ("knowledge-result", "knowledgeResults", True), ("knowledge-result", "invalidKnowledgeResults", False),
              ("protocol-transcript", "transcripts", True), ("host-evidence", "evidence", True), ("host-evidence", "invalidEvidence", False),
              ("guide-index", "guideIndex", True), ("template-index", "templateIndex", True), ("product-resource", "product", True),
              ("store-source", "storeSource", True), ("oi-scenario", "scenarios", True)]
    for name, key, valid in groups:
        for rel in idx[key]:
            errs = SCH.errors(name, C.load(C.SPEC / rel))
            ctx.check(bool(errs) != valid, f"{rel} is {'valid' if valid else 'rejected'} against {name}", errs[:3])
    for rel in idx["cliCases"]:
        for case in C.load(C.SPEC / rel):
            ctx.check(not SCH.errors("cli-case", case), f"{case['id']} is valid against cli-case")
    for case in C.parity_cases():
        ctx.check(not SCH.errors("parity-case", case), f"{case['id']} is valid against parity-case")
    # error codes equal the enum of the result schema, with the category, retryable flag and next action of its rules
    enum = C.schema("operation-result.schema.json")["properties"]["error"]["properties"]["code"]["enum"]
    codes = C.INTERFACES["errors"]["codes"]
    ctx.eq(sorted(codes), sorted(enum), "the error codes of interfaces.json equal the enum of the result schema")
    lcc = C.LC_INTERFACES["errors"]["codes"]
    for c, d in C.INTERFACES["errors"]["differsFromLifecycle"].items():
        l = lcc[c]
        same = (l["category"], l["retryable"], l["nextAction"]) == (codes[c]["category"], codes[c]["retryable"], codes[c]["nextAction"]) and set(l["outcomes"]) == set(codes[c]["outcomes"])
        ctx.check(not same, f"{c} differs from environment-lifecycle@v2 as errors.differsFromLifecycle lists")
    # traceability
    reqs = set(C.requirement_ids())
    cited = C.journey_requirements()
    ctx.check(all(set(v) <= reqs for v in cited.values()), "every journey cites existing requirements")
    text = (C.SPEC / "requirements.md").read_text()
    verified = set()
    for m in re.finditer(r"^\| (OI-\d{3}) \|.*\| ([^|]*) \|\s*$", text, re.M):
        js = set(re.findall(r"J-OI-\d\d", m.group(2)))
        ctx.check(js and js <= {j for j, _ in C.journeys()}, f"{m.group(1)}: cites existing journeys", sorted(js))
        verified |= js
    ctx.eq(sorted(verified), sorted(j for j, _ in C.journeys()), "every journey is cited by a requirement")
    # tracked files equal files on disk, nothing ignored
    code, tracked = sh(["git", "ls-files", "docs/specs/operator-interface/v3"])
    on_disk = sorted(os.path.relpath(os.path.join(dp, f), REPO) for dp, _d, fn in os.walk(C.SPEC) for f in fn)
    ctx.eq(sorted(tracked.split()), on_disk, "tracked files equal the files on disk")
    code, ign = sh(["git", "check-ignore", *on_disk[:200]])
    ctx.check(code == 1, "no file of the specification is ignored", ign[:200])
    listed = sorted("docs/specs/operator-interface/v3/" + f for f in C.INDEX["files"])
    ctx.check(set(listed) <= set(on_disk), "every file of fixtures/INDEX.json exists", sorted(set(listed) - set(on_disk))[:5])
    code, out = sh(["sha256sum", "--quiet", "-c", "FREEZE.sha256"], cwd=C.SPEC)
    ctx.check(code == 0, "the freeze checksums hold", tail(out))


# -- J-OI-03 ------------------------------------------------------------------
def go_packages() -> tuple[dict | None, str]:
    code, out = sh(["go", "list", "-json", "./..."], timeout=300)
    if code != 0:
        return None, out if code is not None else out
    pkgs, dec, i = {}, json.JSONDecoder(), 0
    while i < len(out):
        while i < len(out) and out[i].isspace():
            i += 1
        if i >= len(out):
            break
        d, i = dec.raw_decode(out, i)
        pkgs[d["ImportPath"]] = {"imports": d.get("Imports", []), "deps": d.get("Deps", [])}
    return pkgs, ""


def go_sources(rel: str, tests: bool | None = None) -> dict:
    out = {}
    for dp, _d, fn in os.walk(REPO / rel):
        for f in fn:
            if f.endswith(".go") and (tests is None or f.endswith("_test.go") == tests):
                out[os.path.relpath(os.path.join(dp, f), REPO)] = open(os.path.join(dp, f), encoding="utf-8", errors="replace").read()
    return out


def adapter_sources() -> tuple[dict, dict]:
    mcp = {k: v for k, v in go_sources("internal", False).items() if "/mcpserver" in k}
    cli = {**{k: v for k, v in go_sources("internal", False).items() if re.search(r"internal/(cli|cmd)", k)}, **go_sources("cmd", False)}
    return mcp, cli


def exec_of_self(sources: dict) -> list[str]:
    """Sources that run another aibox binary: exec.Command on os.Args[0] / os.Executable()."""
    bad = []
    for k, v in sources.items():
        if re.search(r"exec\.Command(Context)?\([^)]*(os\.Args\[0\]|os\.Executable\(\)|\"aibox\")", v):
            bad.append(k)
        elif "os.Executable()" in v and "exec.Command" in v:
            bad.append(k)
    return bad


@journey("J-OI-03")
def j03(ctx: Ctx):
    pkgs, why = go_packages()
    ctx.check(pkgs is not None, "go list -json ./... lists the packages (Go is required)", cut(why, 400))
    if pkgs:
        mod = "github.com/projectious-work/aibox"
        prob = L.architecture_problems(pkgs, mod)
        for rule in ("A1", "A2", "A3"):
            mine = [p for p in prob if p.startswith(rule)]
            ctx.check(not mine, f"{rule} holds", mine[:5])
    mcp, cli = adapter_sources()
    tests = "\n".join(go_sources("internal", True).values()) + "\n".join(go_sources("cmd", True).values())
    cases = [(o["operation"], o["useCase"], True) for o in C.INTERFACES["operations"]] + \
            [(k["resource"], k["useCase"], False) for k in C.INTERFACES["knowledgeSurface"]]
    uc_src = "\n".join(v for k, v in go_sources("internal", False).items() if "/mcpserver" not in k and not re.search(r"internal/(cli|cmd)", k))
    for what, uc, cli_reads in cases:
        defined = re.search(rf"\b{re.escape(uc)}\b", uc_src) is not None
        ctx.check(defined, f"A4: {what}: the use case {uc} exists outside the adapters")
        ctx.check(any(re.search(rf"\b{uc}\b", v) for v in mcp.values()), f"A4: {what}: the MCP adapter calls {uc}")
        if cli_reads:      # D31: no CLI command reads a guide, template, schema or the product resource in V1-09, so the CLI half of A4 holds for `operations` only
            ctx.check(any(re.search(rf"\b{uc}\b", v) for v in cli.values()), f"A4: {what}: the CLI calls {uc}")
        ctx.check(re.search(rf"\b{uc}\b", tests) is not None, f"A4: {what}: a Go test (the table test) names {uc}")
    ctx.check(bool(mcp) and bool(cli), "the adapters are found in the sources", (sorted(mcp), sorted(cli)[:3]))
    bad = exec_of_self({**mcp, **cli})
    ctx.check(not bad and bool(mcp), "A5: no adapter runs another aibox binary", bad)


# -- J-OI-25 ------------------------------------------------------------------
def evidence_docs() -> list[dict]:
    out = []
    for dp, _d, fn in os.walk(REPO / "evidence"):
        for f in fn:
            if f.endswith(".json"):
                try:
                    d = json.load(open(os.path.join(dp, f)))
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get("schemaVersion") == "aibox.operator-interface-host-evidence/v1":
                    out.append(d)
    return out


@journey("J-OI-25")
def j25(ctx: Ctx):
    d = C.INTERFACES["docs"]
    texts = {}
    for page in d["pages"]:
        p = REPO / page
        ctx.check(p.is_file(), f"{page} exists")
        if not p.is_file():
            continue
        t = p.read_text()
        texts[page] = t
        prob = L.docs_page_problems(page, t)
        ctx.check(not prob, f"{page}: sections, commands and mentions", prob[:6])
        ctx.check(not L.source_link_problems(DOCS, page.split("docs/", 1)[1], t), f"{page}: local links resolve in the source", L.source_link_problems(DOCS, page.split("docs/", 1)[1], t)[:4])
    resp = texts.get("docs-site/content/docs/interfaces/responses.md")
    if resp is not None:
        for key, fixture in d["responseExamples"].items():
            anchor = key.split("#")[1]
            ex = L.response_example(resp, anchor)
            ctx.check(ex is not None, f"{key}: holds a JSON example")
            if ex is not None:
                ctx.check(L.drop_ids(ex) == L.drop_ids(C.load(C.SPEC / fixture.replace("fixtures/", "fixtures/", 1))), f"{key} equals {fixture} after normalization", cut(ex, 300))
    res = texts.get("docs-site/content/docs/interfaces/resources.md")
    if res is not None:
        shipped = C.INTERFACES["store"]["shipped"]
        for anchor, ids in (("guide-index", sorted(C.ALL_GUIDES)), ("template-index", sorted(shipped["templates"]))):
            tab = L.table_ids(L.section_text(res, anchor) or "")
            ctx.eq(sorted(tab), ids, f"resources.md {anchor}: the generated table lists exactly the shipped ids")
        for tab in ("guide-index", "template-index"):
            ctx.check("generated" in (L.section_text(res, tab) or "").lower(), f"resources.md {tab}: marked as generated")
    ops = texts.get("docs-site/content/docs/interfaces/operations.md", "")
    # v2 (C-1, OI-345, J-OI-26): refresh is registered in the local context and is no longer an absent command
    for term in ("doctor", "migrate", "completion", "search"):
        ctx.check(re.search(rf"{term}[^\n]*(not available|unavailable)|(not available|unavailable)[^\n]*{term}", ops, re.I) is not None,
                  f"operations.md: says that {term} is not available")
    ctx.check("logging.file" in ops, "operations.md: says that logging.file must be set for the aibox log source")
    auth = texts.get("docs-site/content/docs/interfaces/authorization.md", "")
    ctx.check(re.search(r"local[^\n]*not a security boundary|not a security boundary[^\n]*local", auth, re.I) is not None, "authorization.md: the local context is not a security boundary")
    ctx.check(all(t in auth for t in ("policy file", "grant", "--yes")), "authorization.md: policy file, grant and --yes are the approval paths")
    clients = texts.get("docs-site/content/docs/interfaces/clients.md", "")
    ctx.check(not L.version_claim_problems(clients), "clients.md: supported versions and the unsupported 2026-07-28", L.version_claim_problems(clients))
    cp = L.client_claim_problems(clients, L.client_names_allowed(evidence_docs()))
    ctx.check(not cp, "clients.md: no client is named as tested without evidence; the table equals the clients with passed true", cp)
    # the ADR and the applicability row
    adr = (REPO / "docs" / "adr" / "0005-cli-command-grammar.md")
    ctx.check(adr.is_file(), "docs/adrs/0005-cli-command-grammar.md exists")
    if adr.is_file():
        a = adr.read_text()
        ctx.check(re.search(r"git-style|subcommand", a, re.I) is not None and "Unix" in a, "the ADR records the style (Unix utility, Git-style subcommands)")
        ctx.check(re.search(r"^#+ .*(reason|why|context|decision)", a, re.I | re.M) is not None, "the ADR states its reason")
        ctx.check(all(c["name"] in a for c in C.INTERFACES["cli"]["commands"]), "the ADR holds the command table (every command of cli.commands)",
                  [c["name"] for c in C.INTERFACES["cli"]["commands"] if c["name"] not in a])
        ctx.check(all(re.search(k, a, re.I) for k in ("dry-run", "quiet", "completion", "one-letter|short option")), "the ADR lists the deviations (dry-run, quiet/verbose, one-letter options, completion)")
        ctx.check("-32602" in a and "2025-11-25" in a, "the ADR records the departure of OI-014 (-32602 against the 2025-11-25 recommendation)")
    app = (REPO / "docs" / "engineering" / "standards-applicability.md").read_text()
    ctx.check(re.search(r"CLI command style[^\n]*0005|0005[^\n]*CLI", app) is not None and "Not yet recorded" not in "".join(l for l in app.splitlines() if "CLI command style" in l),
              "standards-applicability.md records the CLI style decision (ADR 0005)")
    # the site builds with no broken link
    dest = os.path.join(ctx.work, "docs-site-build")
    code, out = sh(["./scripts/build-docs.sh", "--destination", dest], timeout=900)
    ctx.check(code == 0, "./scripts/build-docs.sh builds the site", f"exit {code}: {tail(out)}")
    if code == 0:
        bad = L.broken_links(dest)
        ctx.check(not bad, "the built site has no broken local link", bad[:6])
