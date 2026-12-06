"""Pure helpers of the surface journeys (J-OI-02, 08, 14, 23, 26 and 01, 03, 25), unit-tested in
unit/test_surface.py. Nothing here starts the binary."""

from __future__ import annotations

import json
import re

from . import contract as C

BOOTSTRAP_RE = re.compile(C.SL_INTERFACES["output"]["bootstrapDiagnostic"])
ENVELOPE_SCHEMA = "aibox.operation-result/v1"


# -- CLI streams -------------------------------------------------------------
def bootstrap_reason(line: str | None) -> str | None:
    """The rejection reason of a bootstrap diagnostic line, else None."""
    if line is None or not BOOTSTRAP_RE.match(line):
        return None
    return line.split(": ", 3)[2]


def stderr_lines(err: str) -> list[str]:
    return [l for l in err.splitlines() if l.strip()]


def parse_envelope(out: str):
    """The one result envelope on standard output, or None (zero lines, several lines, not an object)."""
    lines = [l for l in out.splitlines() if l.strip()]
    if len(lines) != 1 or not out.endswith("\n"):
        return None
    try:
        d = json.loads(lines[0])
    except ValueError:
        return None
    return d if isinstance(d, dict) and d.get("schemaVersion") == ENVELOPE_SCHEMA else None


def json_events(err: str) -> list[dict] | None:
    """Every non-blank stderr line as an event object; None when a line is not one."""
    out = []
    for l in stderr_lines(err):
        try:
            d = json.loads(l)
        except ValueError:
            return None
        if not (isinstance(d, dict) and "event" in d):
            return None
        out.append(d)
    return out


PLAIN_EVENT_RE = re.compile(C.SL_INTERFACES["logging"]["plainLine"])


def event_lines_ok(err: str) -> bool:
    """Every non-blank stderr line is a JSON Lines event or a plain event line (the grammar cases pass no --log-format)."""
    lines = stderr_lines(err)
    if not lines:
        return False
    for l in lines:
        try:
            d = json.loads(l)
            if not (isinstance(d, dict) and "event" in d):
                return False
        except ValueError:
            if not PLAIN_EVENT_RE.match(l):
                return False
    return True


def evaluate_grammar(case: dict, exit_code, out: str, err: str) -> list[str]:
    """Differences between a run of a fixtures/cli/grammar.json case and its `expect`; empty when it holds."""
    ex, p = case["expect"], []
    if exit_code != ex["exit"]:
        p.append(f"exit {exit_code!r}, expected {ex['exit']}")
    so = ex["stdout"]
    env = parse_envelope(out)
    if so == "empty" and out != "":
        p.append("standard output is not empty")
    elif so == "envelope" and env is None:
        p.append("standard output is not exactly one result envelope")
    elif so == "text" and (not out.strip() or env is not None):
        p.append("standard output is not plain text")
    se = ex["stderr"]
    lines = stderr_lines(err)
    if se == "empty" and err != "":
        p.append("standard error is not empty")
    elif se == "bootstrap":
        last = lines[-1] if lines else None
        got = bootstrap_reason(last)
        if got is None:
            p.append(f"the last standard error line is not a bootstrap diagnostic: {last!r}")
        elif "reason" in ex and got != ex["reason"]:
            p.append(f"bootstrap reason {got!r}, expected {ex['reason']!r}")
    elif se == "events" and not event_lines_ok(err):
        p.append("standard error is not event lines")
    elif se == "text" and not lines:
        p.append("standard error is empty, text expected")
    if "operation" in ex and (env or {}).get("operation") != ex["operation"]:
        p.append(f"operation {(env or {}).get('operation')!r}, expected {ex['operation']!r}")
    if "errorCode" in ex and ((env or {}).get("error") or {}).get("code") != ex["errorCode"]:
        p.append(f"error.code {((env or {}).get('error') or {}).get('code')!r}, expected {ex['errorCode']!r}")
    for s in ex.get("stdoutContains", []):
        if s not in out:
            p.append(f"standard output lacks {s!r}")
    for s in ex.get("stdoutAbsent", []):
        if s in out:
            p.append(f"standard output holds {s!r}")
    return p


def help_command_names() -> set[str]:
    return {c["name"] for c in C.INTERFACES["cli"]["commands"]}


def help_problems(text: str) -> list[str]:
    """Help opens with examples and names only commands of cli.commands."""
    p = []
    first = [l for l in text.splitlines() if l.strip()][:6]
    if not any(re.search(r"example", l, re.I) or re.match(r"\s*(\$ )?aibox ", l) for l in first):
        p.append("help does not open with examples")
    known = help_command_names()
    for m in re.finditer(r"^\s*(?:\$ )?aibox ([a-z][a-z-]*)(?=\s|$)(?: (serve|status))?", text, re.M):
        name = m.group(1)
        two = f"{name} {m.group(2)}" if m.group(2) else None
        if name not in known and two not in known:
            p.append(f"help names the unknown command {name!r}")
    for a in C.INTERFACES["registry"]["absent"] + ["doctor", "refresh", "migrate", "completion", "config"]:
        if re.search(rf"\baibox {re.escape(a)}\b", text):
            p.append(f"help names the absent command {a!r}")
    return p


# -- registry ----------------------------------------------------------------
ANNOT = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")


def normalize_registry(context: str, tools: list[dict], resources: list[dict], templates: list[dict]) -> dict:
    """tools/list, resources/list and resources/templates/list in the form of schemas/registry.schema.json.
    Member lists are sorted (a JSON Schema `required` is a set), tools by name, resources by URI."""
    out_t = []
    for t in sorted(tools, key=lambda x: x["name"]):
        sch = t.get("inputSchema") or {}
        props = sorted(sch.get("properties", {}))
        req = sorted(sch.get("required", []))
        ann = t.get("annotations") or {}
        out_t.append({"name": t["name"], "description": t.get("description", ""),
                      "annotations": {k: ann.get(k) for k in ANNOT},
                      "input": {"required": req, "optional": [p for p in props if p not in req]}})
    return {"schemaVersion": "aibox.registry-golden/v1", "context": context, "tools": out_t,
            "resources": sorted(({"uri": r["uri"], "mimeType": r.get("mimeType")} for r in resources), key=lambda r: r["uri"]),
            "resourceTemplates": [{"uriTemplate": t["uriTemplate"], "mimeType": t.get("mimeType")} for t in templates],
            "absent": sorted(C.INTERFACES["registry"]["absent"])}


def golden_sorted(g: dict) -> dict:
    """The golden with the member lists sorted the same way normalize_registry sorts them."""
    d = json.loads(json.dumps(g))
    for t in d["tools"]:
        t["input"]["required"] = sorted(t["input"]["required"])
        t["input"]["optional"] = sorted(t["input"]["optional"])
    d["tools"].sort(key=lambda t: t["name"])
    d["resources"].sort(key=lambda r: r["uri"])
    d["absent"] = sorted(d["absent"])
    return d


def registry_diff(got: dict, want: dict) -> list[str]:
    out = []
    gt, wt = {t["name"]: t for t in got["tools"]}, {t["name"]: t for t in want["tools"]}
    for n in sorted(set(gt) ^ set(wt)):
        out.append(f"tool {n}: {'unexpected' if n in gt else 'missing'}")
    for n in sorted(set(gt) & set(wt)):
        for k in ("description", "annotations", "input"):
            if gt[n][k] != wt[n][k]:
                out.append(f"tool {n}.{k}: {json.dumps(gt[n][k])[:200]} != {json.dumps(wt[n][k])[:200]}")
    for k in ("resources", "resourceTemplates"):
        if got[k] != want[k]:
            out.append(f"{k}: {json.dumps(got[k])[:300]} != {json.dumps(want[k])[:300]}")
    return out


FORBIDDEN_MEMBERS = ("policy", "requester", "settings", "actor", "executable", "grant", "environment", "env")


def forbidden_inputs(tools: list[dict]) -> list[str]:
    """Tool input members that carry a policy, requester, settings, actor, executable, grant or environment value (OI-039, OI-031)."""
    out = []
    for t in tools:
        for p in (t.get("inputSchema") or {}).get("properties", {}):
            if p.lower() in FORBIDDEN_MEMBERS or p.lower().startswith(("policy", "requester", "settings", "executable")):
                out.append(f"{t['name']}.{p}")
    return out


# -- canary ------------------------------------------------------------------
def canary_variants(canary: str = C.CANARY) -> list[bytes]:
    return [canary.encode(), json.dumps(canary).strip('"').encode()]


def scan_canary(blobs: dict, canary: str = C.CANARY) -> list[str]:
    """Names of the blobs (bytes or str) that hold the canary, or ghp_ followed by four or more A characters (what a cut or a split leaves)."""
    hits = []
    prefix = canary[:4].encode()
    for name, b in blobs.items():
        b = b.encode() if isinstance(b, str) else b
        if any(v in b for v in canary_variants(canary)) or re.search(re.escape(prefix) + rb"A{4,}", b):
            hits.append(name)
    return hits


# -- events ------------------------------------------------------------------
def allowed_events() -> set[str]:
    lg = C.INTERFACES["logging"]
    names = {e["event"] for e in lg["events"]}
    names |= set(re.findall(r"[a-z]+(?:\.[a-z_]+)+", lg["reused"]))
    names |= {e["event"] for e in C.SL_INTERFACES["logging"]["events"]}
    return names


# -- docs --------------------------------------------------------------------
def slug(heading: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", heading.lower())).strip("-")


def strip_front_matter(text: str) -> str:
    m = re.match(r"(---|\+\+\+)\n.*?\n\1\n", text, re.S)
    return text[m.end():] if m else text


def h2_anchors(text: str) -> list[str]:
    """Anchors of the level-2 headings: an explicit `{#id}` wins, else the slug of the text."""
    out = []
    for m in re.finditer(r"^## (.+?)\s*$", strip_front_matter(text), re.M):
        h = m.group(1)
        e = re.search(r"\{#([a-z0-9-]+)\}\s*$", h)
        out.append(e.group(1) if e else slug(h))
    return out


def section_text(text: str, anchor: str) -> str | None:
    body = strip_front_matter(text)
    parts = list(re.finditer(r"^## (.+?)\s*$", body, re.M))
    for i, m in enumerate(parts):
        h = m.group(1)
        e = re.search(r"\{#([a-z0-9-]+)\}\s*$", h)
        if (e.group(1) if e else slug(h)) == anchor:
            return body[m.end(): parts[i + 1].start() if i + 1 < len(parts) else len(body)]
    return None


def code_blocks(text: str, lang: str | None = None) -> list[str]:
    return [m.group(2) for m in re.finditer(r"^```([a-z]*)\n(.*?)^```", text, re.M | re.S) if lang is None or m.group(1) == lang]


def doc_commands(text: str) -> list[str]:
    """Every line that starts with `aibox ` in a fenced block (a leading `$ ` is dropped)."""
    out = []
    for b in code_blocks(strip_front_matter(text)):
        for l in b.splitlines():
            l = l.strip()
            if l.startswith("$ "):
                l = l[2:]
            if l.startswith("aibox "):
                out.append(l)
    return out


def docs_page_problems(rel: str, text: str) -> list[str]:
    """Sections, commands and mentions of one page of docs.pages."""
    d = C.INTERFACES["docs"]
    key = rel.split("docs/", 1)[1].replace("interfaces/", "") if "interfaces/" in rel else rel.split("docs/", 1)[1]
    p = []
    want = d["sections"].get(key)
    if want is not None:
        got = h2_anchors(text)
        for a in want:
            if a not in got:
                p.append(f"{key}: section {a} is missing")
        if key.startswith("guides/") and got != want:
            p.append(f"{key}: sections {got} differ from {want} (store.guideSections, in order, once each)")
    for c in doc_commands(text):
        if c not in d["examples"]:
            p.append(f"{key}: command not in docs.examples: {c}")
    low = strip_front_matter(text)
    for term in d["mustMention"].get(key, []):
        if term not in low:
            p.append(f"{key}: must mention {term!r}")
    return p


def response_example(text: str, anchor: str):
    """The first JSON fenced block of a section, parsed, or None."""
    sec = section_text(text, anchor)
    if sec is None:
        return None
    for b in code_blocks(sec, "json"):
        try:
            return json.loads(b)
        except ValueError:
            return None
    return None


def drop_ids(doc):
    d = json.loads(json.dumps(doc))
    if isinstance(d, dict):
        d.pop("requestId", None)
    return d


def table_ids(section: str) -> list[str]:
    """First-column ids of a markdown table (backticks dropped), header and rule rows skipped."""
    ids = []
    for l in section.splitlines():
        if l.startswith("|") and not re.match(r"^\|[\s:-]+\|", l):
            c = l.strip("|").split("|")[0].strip().strip("`")
            if c and c.lower() not in ("topic", "id", "template", "guide", "name", "uri", "resource"):
                ids.append(c.rsplit("/", 1)[-1] if c.startswith("aibox://") else c)      # D24: a URI cell names the id after its last `/`
    return ids


def broken_links(site_dir, base: str = "/aibox/v1.x/") -> list[str]:
    """Local links of the built pages that resolve to no file or directory index."""
    import os
    bad = []
    for dp, _d, fn in os.walk(site_dir):
        for f in fn:
            if not f.endswith(".html"):
                continue
            path = os.path.join(dp, f)
            html = open(path, encoding="utf-8", errors="replace").read()
            for m in re.finditer(r'(?:href|src)="([^"#?]+)', html):
                u = m.group(1)
                if re.match(r"^[a-z][a-z0-9+.-]*:", u) or u.startswith("//"):
                    continue
                if u.startswith("/"):
                    if not u.startswith(base):
                        continue
                    target = os.path.join(site_dir, u[len(base):])
                else:
                    target = os.path.normpath(os.path.join(dp, u))
                if not (os.path.isfile(target) or os.path.isfile(os.path.join(target, "index.html"))):
                    bad.append(f"{os.path.relpath(path, site_dir)} -> {u}")
    return bad


# -- architecture --------------------------------------------------------------
SDK = "github.com/modelcontextprotocol/go-sdk"


def architecture_problems(pkgs: dict, module: str) -> list[str]:
    """A1 to A3 over `go list` data: {import path: {"imports": [...], "deps": [...]}}.
    The MCP adapter is internal/mcpserver*; the CLI adapter is any internal/cli* or internal/cmd* package
    (cmd/aibox, the main package, is the composition root); use-case packages are internal/usecase,
    internal/lifecycle, internal/knowledge* and internal/inspection."""
    pkgs = {p: v for p, v in pkgs.items() if not p.startswith(f"{module}/tests/")}      # the suite's own Go programs (sdkclient) are not product
    mcp = [p for p in pkgs if p.startswith(f"{module}/internal/mcpserver")]
    main_pkg = f"{module}/cmd/aibox"
    cli = [p for p in pkgs if re.match(rf"{re.escape(module)}/internal/(cli|cmd)", p)]
    if not cli and main_pkg in pkgs:
        cli = [main_pkg]      # D29: cmd/aibox is the CLI adapter and the composition root (architecture.note names it as a package path)
    use = [p for p in pkgs if re.match(rf"{re.escape(module)}/internal/(usecase|lifecycle|knowledge|inspection)", p)]
    out = []
    for p, v in pkgs.items():
        if any(i.startswith(SDK) for i in v["imports"]) and p not in mcp:
            out.append(f"A1: {p} imports the MCP SDK")
    if not mcp:
        out.append("A1: no MCP adapter package internal/mcpserver exists")
    if not cli:
        out.append("A2: no CLI adapter package (internal/cli* or cmd/aibox) exists")
    for a in mcp:
        for d in pkgs[a]["deps"]:
            if d in cli or d == f"{module}/internal/output":
                out.append(f"A2: MCP adapter {a} depends on {d}")
    for a in cli:
        if any(i.startswith(SDK) for i in pkgs[a]["imports"]):
            out.append(f"A2: CLI adapter {a} imports the MCP SDK")
        if a == main_pkg:
            continue          # the composition root wires mcpserver.Serve; its transitive dependencies are the adapter's own (D29)
        for d in pkgs[a]["deps"]:
            if d in mcp or d.startswith(SDK):
                out.append(f"A2: CLI adapter {a} depends on {d}")
    for u in use:
        for d in pkgs[u]["deps"]:
            if d in mcp or d in cli or d.startswith(SDK):
                out.append(f"A3: use-case package {u} depends on {d}")
    return out


# -- docs: the pieces that need more than a page ------------------------------------------------
def source_link_problems(content_root, page_rel: str, text: str) -> list[str]:
    """Local markdown links of a source page that resolve to no page (absolute /docs/... or relative)."""
    import os
    bad = []
    here = os.path.dirname(os.path.join(content_root, page_rel))
    for m in re.finditer(r"\]\(([^)\s]+)\)", strip_front_matter(text)):
        u = m.group(1).split("#")[0]
        if not u or re.match(r"^[a-z][a-z0-9+.-]*:", u) or u.startswith("//"):
            continue
        if u.startswith("/"):
            base = os.path.join(content_root, u.strip("/"))
        else:
            base = os.path.normpath(os.path.join(here, u))
        stem = base[:-3] if base.endswith(".md") else base.rstrip("/")
        if not any(os.path.isfile(x) for x in (stem + ".md", os.path.join(stem, "_index.md"), base)):
            bad.append(f"{page_rel}: {m.group(1)}")
    return bad


def client_names_allowed(evidence_docs: list[dict]) -> set[str]:
    """Clients with passed true in host-evidence documents (compatibility.claimRule)."""
    out = set()
    for d in evidence_docs:
        for c in d.get("clients", []):
            if c.get("passed") is True:
                out.add(c["name"])
    return out


def client_claim_problems(clients_page: str, allowed: set[str]) -> list[str]:
    """The page names no client as tested without evidence; its client table lists exactly the allowed clients."""
    p = []
    sec = section_text(clients_page, "tested-clients") or ""
    mentioned = {n for n in ("codex", "claude") if re.search(rf"\b{n}\b", sec, re.I)}
    rows = {m.group(1).lower() for m in re.finditer(r"^\|\s*`?(codex|claude)`?\s*\|", sec, re.M | re.I)}
    if rows != allowed:
        p.append(f"the client table lists {sorted(rows)}, the clients with passed true are {sorted(allowed)}")
    for n in mentioned - allowed - rows:
        if not re.search(rf"not tested[^.\n]*{n}|{n}[^.\n]*not tested", sec, re.I):
            p.append(f"tested-clients names {n} without evidence")
    if section_text(clients_page, "not-tested") is None:
        p.append("clients.md has no not-tested section")
    return p


def version_claim_problems(clients_page: str) -> list[str]:
    p = []
    low = strip_front_matter(clients_page)
    for v in C.CLAIMED:
        if not re.search(rf"{v}[^\n]*(supported|claimed)", low, re.I):
            p.append(f"clients.md does not say that {v} is supported")
    if not re.search(r"2026-07-28[^\n]*not (supported|claimed)|not (supported|claimed)[^\n]*2026-07-28", low, re.I):
        p.append("clients.md does not say that 2026-07-28 is not supported")
    return p
