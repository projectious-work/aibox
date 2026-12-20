"""J-TW-01 (contract coherence) and J-TW-23 (documentation)."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from . import schema as jschema
from .core import MissingInput, T, canon, journey, jeq, run
from .sandbox import Home

SCHEMA_OF = {"results": "local-operation-result", "invalidResults": "local-operation-result", "records": "local-operation-record",
             "invalidRecords": "local-operation-record", "tombstones": "local-tombstone", "invalidTombstones": "local-tombstone",
             "manifests": "generation-manifest", "invalidManifests": "generation-manifest", "pins": "pins",
             "invalidPins": "pins", "evidence": "host-evidence", "invalidEvidence": "host-evidence", "keymaps": "keymap"}
ID_BASE = "https://github.com/projectious-work/aibox/blob/main/spec/terminal-workspace/v3/schemas/"
CLEAN_ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C"}


def requirement_rows(text: str) -> dict[str, list[str]]:
    rows = {}
    for m in re.finditer(r"^\| (TW-\d+) \|.*\| ([^|]*) \|$", text, re.M):
        rows[m.group(1)] = re.findall(r"J-TW-\d\d", m.group(2))
    return rows


def journey_covers(text: str) -> dict[str, tuple[str, list[str]]]:
    out = {}
    for m in re.finditer(r"^### (J-TW-\d\d): .*?\n\n- \*\*Kind:\*\* ([a-z-]+)\.\n- \*\*Covers:\*\* ([^\n]*)", text, re.M):
        out[m.group(1)] = (m.group(2), re.findall(r"TW-\d+", m.group(3)))
    return out


@journey("J-TW-01", "offline", ["TW-001", "TW-005", "TW-139"])
def j01(t: T) -> None:
    """J-TW-01: TW-001, TW-005, TW-139 (and the traceability rule of the requirements).

    Schemas, fixtures (valid and invalid), goldens, v0Mapping inventory, hookWiring against harness-state@v2,
    requirement and journey cross references, then the repository's own contract checks."""
    c = t.c
    repo = t.tools.repo
    sdir = c.spec / "schemas"
    for p in sorted(sdir.glob("*.schema.json")):
        s = json.loads(p.read_text())
        t.eq(s.get("$id"), ID_BASE + p.name, f"{p.name}: $id is the repository URL of the file", reqs="TW-001")
        t.eq(s.get("$schema"), "https://json-schema.org/draft/2020-12/schema", f"{p.name}: Draft 2020-12", reqs="TW-001")
        try:
            jschema.validate({}, s, repo)  # every keyword known, every $ref resolvable
            t.check(True, f"{p.name}: compiles")
        except jschema.UnsupportedKeyword as exc:
            t.check(False, f"{p.name}: compiles ({exc})", reqs="TW-001")
    idx = c.fixture("INDEX.json")
    listed = set(idx["files"])
    actual = {str(p.relative_to(c.spec)) for p in (c.spec / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json"}
    t.eq(sorted(listed - actual), [], "every file of INDEX.json exists", reqs="TW-001")
    t.eq(sorted(actual - listed), [], "every fixture file is listed in INDEX.json", reqs="TW-001")
    for key, sname in SCHEMA_OF.items():
        for rel in idx["valid"].get(key, []):
            errs = jschema.validate(json.loads((c.spec / rel).read_text()), c.schema(sname), repo)
            want_valid = not key.startswith("invalid")
            t.check(bool(errs) != want_valid, f"{rel}: {'valid' if want_valid else 'rejected'} by {sname}", reqs="TW-001",
                    actual=errs[:3])
    for case in c.fixture("plan/cases.json"):
        t.eq(c.validate("session-plan", case["expected"]), [], f"plan case {case['id']} validates", reqs="TW-001")
    for case in c.fixture("title/cases.json"):
        t.eq(c.validate("title-case", case), [], f"title case {case['id']} validates", reqs="TW-001")
    for case in c.fixture("attention/cases.json"):
        t.eq(c.validate("attention-case", case), [], f"attention case {case['id']} validates", reqs="TW-001")
    for case in c.fixture("keymap/variants.json"):
        t.eq(c.validate("keymap", case["bindings"]), [], f"keymap variant {case['id']} validates", reqs="TW-070")
    for rel in idx["valid"].get("managedEntries", []):
        hs = repo / "docs/specs/harness-state/v2/schemas/managed-entries.schema.json"
        if hs.exists():
            errs = jschema.validate(json.loads((c.spec / rel).read_text()), json.loads(hs.read_text()), repo)
            t.eq(errs[:3], [], f"{rel} validates against harness-state@v2 managed-entries", reqs="TW-138")
    # v0Mapping inventory (TW-005)
    inv = c.interfaces["v0Mapping"]["inventory"]
    for row in inv:
        t.check(row.get("disposition") in ("preserved", "changed", "dropped") and
                (row["disposition"] == "preserved" or bool(row.get("reason", "").strip())) and bool(row.get("source")),
                f"v0Mapping {row.get('id')}: disposition and reason", reqs="TW-005")
    ids = [r["id"] for r in inv]
    t.eq(len(ids), len(set(ids)), "v0Mapping inventory ids are unique", reqs="TW-005")
    srcs = " ".join(r["source"] for r in inv)
    for s in c.interfaces["v0Mapping"]["sources"]:
        t.check(os.path.basename(s) in srcs or s in srcs, f"v0Mapping source {s} appears in the inventory", reqs="TW-005")
    # hookWiring = document minus harness-state@v2 supported events (TW-139)
    hs_if = c.json("docs/specs/harness-state/v2/interfaces.json", base="repo")
    supported = {h: set(v["events"]) for h, v in hs_if["hooks"]["supported"].items()}
    doc = c.fixture("managed/aibox-attention.entries.json")
    events: dict[str, set] = {}
    for h in doc["hooks"]:
        for harness in h["harnesses"]:
            events.setdefault(harness, set()).add(h["event"])
    computed = {h: sorted(ev - supported.get(h, set())) for h, ev in events.items() if ev - supported.get(h, set())}
    stated = {h: sorted(v) for h, v in c.interfaces["attention"]["hookWiring"]["unsupportedByHarnessState"].items()}
    t.eq(computed, stated, "attention.hookWiring.unsupportedByHarnessState equals the document minus harness-state@v2 hooks.supported", reqs="TW-139")
    for h in doc["hooks"]:
        t.check("\n" not in h["command"] and h["command"].startswith("sh -c 'command -v aibox-agent-signal >/dev/null 2>&1 || exit 0; exec aibox-agent-signal "),
                f"hook {h['name']}: guarded single-line command", reqs="TW-138")
    # requirement <-> journey cross references
    reqs = requirement_rows(c.text("requirements.md"))
    jcov = journey_covers(c.text("journeys.md"))
    cited = set()
    for rid, js in reqs.items():
        t.check(bool(js) and all(j in jcov for j in js), f"{rid} cites existing journeys", reqs="TW-001", actual=js)
        cited |= set(js)
        for j in js:
            if j in jcov:
                t.check(rid in jcov[j][1], f"{rid} is in the Covers of {j}", reqs="TW-001")
    t.eq(sorted(set(jcov) - cited), [], "every journey is cited by a requirement", reqs="TW-001")
    # the repository checks
    uv = t.tools.uv
    if not uv:
        t.missing("uv", "J-TW-01 runs `uv run --script scripts/spec/validate-contracts.py`", reqs="TW-001")
    else:
        r = run([uv, "run", "--script", "scripts/spec/validate-contracts.py"], env=CLEAN_ENV | {"HOME": os.environ.get("HOME", "/tmp"), "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", os.path.expanduser("~/.cache/uv"))},
                cwd=repo, timeout=600)
        t.check(r.exit == 0, "validate-contracts.py with the checks of this version passes", reqs="TW-001", result=r)
    py = shutil.which("python3")
    if not (repo / ".standards/standards.py").exists():
        t.missing(".standards/standards.py", reqs="TW-001")
    else:
        r = run([py, ".standards/standards.py", "check-specs", "--base", "origin/main"], env=CLEAN_ENV | {"HOME": os.environ.get("HOME", "/tmp")},
                cwd=repo, timeout=300)
        if r.exit is None or (r.exit != 0 and "origin/main" in r.err and "unknown revision" in r.err):
            t.missing("origin/main", "check-specs needs the base ref; fetch origin", reqs="TW-001")
        else:
            bad = [ln for ln in (r.out + r.err).splitlines() if "docs/specs/terminal-workspace/" in ln and re.search(r"error", ln, re.I)]
            t.eq(bad[:5], [], "check-specs reports no error under docs/specs/terminal-workspace/ (the 91 errors of two other specs are upstream)", reqs="TW-001", result=r)


DOC_ROOT = "docs-site"


def code_blocks(text: str) -> list[str]:
    return re.findall(r"```[a-z]*\n(.*?)```", text, re.S)


@journey("J-TW-23", "offline", ["TW-023", "TW-137", "TW-164", "TW-274", "TW-302"])
def j23(t: T) -> None:
    """J-TW-23: TW-023, TW-137, TW-164, TW-274.

    Hugo build in the gate image, pages and sections, each docs.examples command run as written, each
    docs.responseExamples block equal to its fixture, and the statements TW-274 lists."""
    c = t.c
    repo = t.tools.repo
    docs = c.interfaces["docs"]
    texts: dict[str, str] = {}
    for rel in docs["pages"]:
        p = repo / rel
        if not p.is_file():
            t.check(False, f"page {rel} exists", reqs="TW-274")
        else:
            texts[rel] = p.read_text(encoding="utf-8")
            t.check(True, f"page {rel} exists")
    hugo = t.tools.hugo
    if not hugo:
        t.missing("hugo", "the documentation is built with Hugo in the gate image", reqs="TW-274")
    else:
        out = t.tmp("hugo")
        # R-DOCS-BUILD (READINGS.md): the site needs Go (Hugo modules) and the Tailwind CLI of docs-site/node_modules, which
        # the project's own scripts/build-docs.sh provides; that script is the documented build, so it is run when present.
        builder = repo / "scripts" / "build-docs.sh"
        if builder.is_file():
            r = run(["bash", str(builder), "--destination", str(out / "public")], env=dict(os.environ), cwd=repo, timeout=900)
        else:
            r = run([hugo, "--source", str(repo / DOC_ROOT), "--destination", str(out / "public"), "--quiet"],
                    env=CLEAN_ENV | {"HOME": str(out)}, cwd=repo, timeout=600)
        t.check(r.exit == 0, "the documentation builds with Hugo", reqs="TW-274", result=r)
    blob = "\n".join(texts.values()).lower()
    for word, why in (("live", "live effect"), ("new session", "new-session effect"), ("rebuild", "rebuild effect")):
        t.check(word in blob, f"the pages state the effect '{word}' per setting", reqs="TW-274")
    for h in ("claude", "codex", "gemini", "cursor"):
        t.check(re.search(rf"{h}[^\n]{{0,80}}partial|partial[^\n]{{0,80}}{h}", blob) is not None,
                f"the pages state the integration level 'partial' of {h}", reqs="TW-137")
    t.check("manual" in blob and "native" in blob, "the pages name the levels native and manual", reqs="TW-137")
    t.check(not re.search(r"all (supported )?harnesses (are )?(fully |natively )?(covered|supported)|uniform", blob) or "no uniform" in blob or "not uniform" in blob,
            "no uniform coverage claim", reqs="TW-137")
    t.check("directory_path" in blob and ("task" in blob and "message" in blob), "the pages say what the optional title placeholders show", reqs="TW-164")
    t.check("ghostty" in blob or "disable title" in blob or "disables title" in blob, "the pages name the terminals that disable title changes", reqs="TW-274")
    t.check("project" in blob and "hook" in blob and re.search(r"project[- ]scope|project files?", blob) is not None,
            "the pages say that the attention hooks live in project files", reqs="TW-274")
    t.check("enable_runtime" in blob or "workspace/runtime" in blob, "the pages say that harness panes need the Feature workspace/runtime", reqs="TW-023")
    # TW-302: the statements about background work
    bg = [m for m in re.split(r"\n\s*\n", blob) if "background" in m]
    bgtext = "\n".join(bg)
    t.check(bool(re.search(r"stays? `?working`?|remains? `?working`?|keeps? .{0,30}`?working`?", bgtext)) and all(w in bgtext for w in ("shell", "subagent", "workflow")),
            "the pages say that a Claude pane stays working while a background shell, subagent or workflow runs", reqs="TW-302", actual=bgtext[:200])
    t.check("monitor" in bgtext and re.search(r"monitors? (do(es)? not|don't|are not|is not) count|not count", bgtext) is not None, "the pages say that monitors do not count", reqs="TW-302")
    t.check(re.search(r"development server|dev server|never ends", bgtext) is not None and "idle reminder" in bgtext, "the pages say that a shell that never ends keeps the pane working and suppresses the idle reminder", reqs="TW-302")
    t.check("no signal" in bgtext and "aibox-agent-signal clear" in bgtext and "next prompt" in bgtext, "the pages say that stopping the last task by hand sends no signal (until the next prompt, the end of the pane or `aibox-agent-signal clear`)", reqs="TW-302")
    t.check(re.search(r"(other|codex|gemini)[^\n]{0,80}(no|not)[^\n]{0,40}background", bgtext) is not None, "the pages say that the other harnesses report no background work", reqs="TW-302")
    # response examples
    for anchor, fixture in docs["responseExamples"].items():
        page, _, frag = anchor.partition("#")
        rel = next((r for r in texts if r.endswith("/" + page)), None)
        if rel is None:
            t.check(False, f"response example {anchor}: page present", reqs="TW-274")
            continue
        sec = re.split(r"^#{1,6} ", texts[rel], flags=re.M)
        want = c.json(fixture)
        found = False
        for part in sec:
            title = part.split("\n", 1)[0].strip().lower().replace(" ", "-")
            if frag in title or frag.replace("-", " ") in part.split("\n", 1)[0].lower():
                for b in code_blocks(part):
                    try:
                        if jeq(json.loads(b), want):
                            found = True
                    except ValueError:
                        pass
        # also accept an explicit anchor id in the page
        if not found:
            for b in code_blocks(texts[rel]):
                try:
                    if jeq(json.loads(b), want) and (frag in texts[rel]):
                        found = True
                except ValueError:
                    pass
        t.check(found, f"response example {anchor} equals {fixture}", reqs="TW-274")
    # examples run as written
    home = Home(t, with_marker=True)
    home.copy_example("customized")
    home.use_fake_tmux()
    opid = None
    for ex in docs["examples"]:
        with t.case(ex[:60]):
            argv = ex.split()
            if argv[0] == "aibox-harness":
                if not t.tools.aibox_harness:
                    t.missing("--aibox-harness", "the merge example runs the shipped aibox-harness", reqs="TW-274")
                    continue
                src = repo / "docs/specs/terminal-workspace/v3/fixtures/managed/aibox-attention.entries.json"
                argv = [home.exe("aibox-harness"), *argv[1:]]
                argv = [src.as_posix() if a.startswith("/usr/local/share/aibox/") else a for a in argv]
                argv = [a.replace("<featureVersion>", home.exe_version()) for a in argv]
                r = home.run(argv, cwd=home.project)
                t.check(r.exit == 0, "the merge example runs as written", reqs="TW-274", result=r)
                continue
            argv = [a.replace("examples/customized", str(home.project)).replace("OPERATION_ID", opid or "missing-id") for a in argv]
            if "--request-id" not in argv and argv[1] == "refresh":
                opid = home.rid("doc")
                argv += ["--request-id", opid]
            r = home.run([home.exe("aibox"), *argv[1:]], cwd=home.project)
            t.check(r.exit == 0 or r.exit == 4 and "logs" in ex, "the example runs as written", reqs="TW-274", result=r)
            if "logs" in ex and r.exit == 4:
                t.check("source_unavailable" in r.out, "without a session.log the logs example reports source_unavailable (the documented outcome)", reqs="TW-274", result=r)
