"""J-HS-06: refusals, paths, limits, exit codes, dry-run, selection, permission steps."""

from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

from . import schema as js
from .core import T, age, file_state, journey, sha256_file, tree_digest, write
from .j_merge import (OLD, case_files, entry_pairs, find_file, merge_args, project_files, result_doc, setup_case)
from .j_plan import INSPECT
from .merge_model import (cases, file_list, installed_definition, native_rel, put_definition, source_doc, targets)

REASONS_OK = {"native_file_unparseable", "native_shape_mismatch", "path_escape", "not_regular_file",
              "write_failed", "duplicate_marker"}


def merge_schema_errors(doc: dict, schema: dict) -> list[str]:
    """v2 (SD-1): every row, `unsupported` rows of all twelve identities included, validates as it is."""
    return js.validate(doc, schema)[:6]


def multi_definition(harnesses: list[str]) -> dict:
    doc = installed_definition("claude")
    doc["features"] = {}
    named = []
    for h in harnesses:
        if h == "cursor":
            named.append("cursor")
        else:
            doc["features"][f"ghcr.io/projectious-work/aibox-features/ai/{h}:1"] = {}
    if named:
        doc["customizations"] = {"aibox": {"schemaVersion": "1", "harnesses": {"order": named}}}
    return doc


def path_tree(base: Path, pc: dict) -> None:
    for d in pc["dirs"]:
        (base / d).mkdir(parents=True, exist_ok=True)
    for f in pc["files"]:
        write(base / f, '{"mcpServers": {}, "outside": true}\n')
    for ln in pc["links"]:
        link = base / ln["path"]
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(os.path.relpath(base / ln["to"], link.parent), link)


@journey("J-HS-06", ["HS-122", "HS-031", "HS-041", "HS-043", "HS-047", "HS-048", "HS-049", "HS-050", "HS-052", "HS-053",
                     "HS-056", "HS-097", "HS-105", "HS-120", "HS-124", "HS-125", "HS-126", "HS-127"])
def j_hs_06(t: T) -> None:
    c = t.c
    rs = c.schema("merge-result")
    tg = targets(c)
    src_mcp = c.path("fixtures/merge/source-aibox.json")
    src_hooks = c.path("fixtures/merge/source-hooks.json")

    # (a) no --source
    with t.case("(a) no --source"):
        proj, home = t.tmp("a"), t.tmp("a-home")
        put_definition(proj, installed_definition("claude"))
        write(proj / ".mcp.json", '{"mcpServers": {}}\n')
        age(proj / ".mcp.json", OLD)
        d0 = tree_digest(proj)
        res = t.harness(["merge", "--project", str(proj), "--format", "json"], home=home)
        t.eq(res.exit, 2, "exit 2", reqs=["HS-041", "HS-056"], result=res)
        t.eq(tree_digest(proj), d0, "nothing written", reqs="HS-041", result=res)

    # (b) refused cases, each with a second valid target in the same run
    for case in cases(c):
        if not case.get("refused"):
            continue
        with t.case(f"(b) {case['id']}"):
            for f in file_list(case.get("before")):
                c.path(f"fixtures/merge/{f}")
            h = case["harness"]
            hooks = case["kind"] == "hooks"
            if hooks:
                other = "codex" if h == "claude" else "claude"
            else:
                other = "codex" if tg[(h, case["kind"])].format != "toml" else "claude"
            proj, home = t.tmp(case["id"]), t.tmp(case["id"] + "-home")
            put_definition(proj, multi_definition([h, other]))
            files = case_files(c, case, "before")
            for rel, data in files.items():
                age(write(proj / rel, data), OLD)
            before = {rel: file_state(proj / rel) for rel in files}
            src = c.path(f"fixtures/merge/{case['source']}")
            kind = case["kind"]
            srcs = [src]
            if hooks and h == "cursor":
                # R25: the cursor source holds no event of claude; a second source with a distinct hook name gives the second target
                srcs.append(write(t.tmp(case["id"] + "-src") / "source-second.json", json.dumps({
                    "schemaVersion": "aibox.managed-entries/v1", "owner": "aibox",
                    "hooks": [{"name": "second", "event": "PreToolUse", "command": "echo second"}]})))
            res = t.harness(merge_args(proj, srcs, [h, other], kind), home=home)
            doc = result_doc(res)
            t.eq(res.exit, 3, "exit 3: a native file was refused", reqs=["HS-043", "HS-056"], result=res)
            if not t.check(doc is not None, "a JSON result is printed", reqs="HS-050", result=res):
                continue
            t.eq(merge_schema_errors(doc, rs), [], "the result validates", reqs="HS-050", result=res)
            f = find_file(doc, h, kind)
            t.check(f is not None and f["action"] == "refused" and f["reason"] == case["refused"], f"the file is refused with {case['refused']}", reqs=["HS-043", "HS-105", "HS-124", "HS-125"], result=res,
                    actual=(f or {}).get("reason"))
            for rel in files:
                t.eq(file_state(proj / rel), before[rel], f"{rel} is byte-identical and unmodified", reqs=["HS-043", "HS-124"], result=res)
            o = find_file(doc, other, kind)
            t.check(o is not None and o["action"] == "created", "the second valid target is merged in the same run", reqs="HS-043", result=res, actual=(o or {}).get("action"))
            t.check((proj / tg[(other, kind)].path).is_file(), "the second target file exists", reqs="HS-043")
            t.eq(doc["counts"]["refused"], 1, "counts.refused is 1", reqs="HS-050")

    # (c) path cases
    for pc in c.json("fixtures/merge/path-cases.json"):
        with t.case(f"(c) {pc['id']}"):
            base = t.tmp(pc["id"])
            path_tree(base, pc)
            target = next(v for v in tg.values() if v.path == pc["target"])
            home, proj = base / pc["home"], base / pc["project"]
            real_proj = Path(os.path.realpath(proj))
            put_definition(real_proj, installed_definition(target.harness))
            src = src_mcp if target.kind == "mcp" else src_hooks
            before = project_files(base)
            res = t.harness(merge_args(proj, [src], [target.harness], target.kind), home=home)
            doc = result_doc(res)
            f = find_file(doc or {}, target.harness, target.kind)
            if pc["refused"] is None:
                t.eq(res.exit, 0, "exit 0", reqs="HS-056", result=res)
                t.check(f is not None and f["action"] == "created", "the file is created", reqs="HS-053", result=res, actual=(f or {}).get("action"))
                t.check((real_proj / target.path).is_file(), "the target exists below the project", reqs="HS-053")
                continue
            t.eq(res.exit, 3, "exit 3", reqs=["HS-053", "HS-056", "HS-126"], result=res)
            t.check(f is not None and f["action"] == "refused" and f["reason"] == pc["refused"], f"refused with {pc['refused']}", reqs=["HS-053", "HS-126"], result=res,
                    actual=(f or {}).get("reason"))
            t.eq(project_files(base), before, "no file, link or directory anywhere in the tree was written or changed (outside file and links included)", reqs="HS-053", result=res)

    # (d) only claude installed: the default harness set, then --harness codex
    with t.case("(d) selection"):
        proj, home = t.tmp("d"), t.tmp("d-home")
        put_definition(proj, installed_definition("claude"))
        res = t.harness(merge_args(proj, [src_mcp], None, "mcp"), home=home)
        doc = result_doc(res)
        if t.check(res.exit == 0 and doc is not None, "exit 0", reqs=["HS-052", "HS-056"], result=res):
            t.eq(merge_schema_errors(doc, rs), [], "the result validates", reqs="HS-050", result=res)
            t.check((proj / ".mcp.json").is_file(), ".mcp.json is written", reqs="HS-052")
            for rel in (".codex", ".gemini", ".cursor", ".continue", ".pi"):
                t.check(not (proj / rel).exists(), f"{rel} does not exist", reqs="HS-052", result=res)
            cdx = find_file(doc, "codex", "mcp")
            t.check(cdx is not None and cdx["action"] == "not_selected", "codex is reported not_selected", reqs="HS-052", result=res, actual=(cdx or {}).get("action"))
        res = t.harness(merge_args(proj, [src_mcp], ["codex"], "mcp"), home=home)
        doc = result_doc(res)
        if t.check(res.exit == 0 and doc is not None, "with --harness codex: exit 0", reqs="HS-052", result=res):
            t.check((proj / ".codex/config.toml").is_file(), "with --harness codex the file is written", reqs="HS-052", result=res)

    # (e) --dry-run on every J-HS-05 case
    for case in cases(c):
        if case.get("refused"):
            continue
        with t.case(f"(e) dry-run {case['id']}"):
            src = c.path(f"fixtures/merge/{case['source']}")
            p1, h1 = setup_case(t, case, case["id"] + "-dry")
            p2, h2 = setup_case(t, case, case["id"] + "-real")
            before = (tree_digest(p1), project_files(p1))
            dry = t.harness(merge_args(p1, [src], [case["harness"]], case["kind"], ["--dry-run"]), home=h1)
            real = t.harness(merge_args(p2, [src], [case["harness"]], case["kind"]), home=h2)
            dd, rd = result_doc(dry), result_doc(real)
            if not t.check(dd is not None and rd is not None and dry.exit == 0, "both runs print a result", reqs="HS-049", result=dry):
                continue
            t.eq(dd.get("dryRun"), True, "dryRun is true", reqs="HS-049", result=dry)
            t.eq({**dd, "dryRun": False}, rd, "the result equals the real run's", reqs="HS-049", result=dry)
            t.eq((tree_digest(p1), project_files(p1)), before, "no file, no directory and no mtime changed", reqs="HS-049", result=dry)

    # (f) size limits
    with t.case("(f) a source of 300 KiB"):
        proj, home = t.tmp("f1"), t.tmp("f1-home")
        put_definition(proj, installed_definition("claude"))
        big = json.dumps(source_doc(c, cases(c)[0]), indent=1) + " " * (300 * 1024)
        bigsrc = write(t.tmp("f1src") / "big.json", big)
        d0 = tree_digest(proj)
        res = t.harness(merge_args(proj, [bigsrc], ["claude"], "mcp"), home=home)
        t.check(res.exit in (2, 3), "refused with exit 2 (or the file refused)", reqs="HS-097", result=res, actual=res.exit)
        t.check(res.exit == 2, "exit 2 for an oversize source", reqs="HS-097", result=res)
        t.eq(tree_digest(proj), d0, "no partial effect", reqs="HS-097", result=res)
    with t.case("(f) a native file of 5 MiB"):
        proj, home = t.tmp("f2"), t.tmp("f2-home")
        put_definition(proj, installed_definition("claude"))
        age(write(proj / ".mcp.json", '{"mcpServers": {}}' + " " * (5 * 1024 * 1024) + "\n"), OLD)
        d0 = tree_digest(proj)
        res = t.harness(merge_args(proj, [src_mcp], ["claude"], "mcp"), home=home)
        t.check(res.exit in (2, 3), "refused (exit 2 or the file refused with exit 3)", reqs="HS-097", result=res, actual=res.exit)
        t.eq(tree_digest(proj), d0, "no partial effect", reqs="HS-097", result=res)
    for label, size, accepted in (("3 MiB", 3 * 1024 * 1024, False), ("exactly 2 MiB", 2 * 1024 * 1024, True)):
        with t.case(f"(f) a definition of {label}"):
            proj, home = t.tmp("f3"), t.tmp("f3-home")
            doc = installed_definition("claude")
            doc["name"] = ""
            base = len(json.dumps(doc, indent=2).encode()) + 1
            doc["name"] = "x" * (size - base)
            text = json.dumps(doc, indent=2) + "\n"
            write(proj / ".devcontainer" / "devcontainer.json", text)
            t.eq(len(text.encode()), size, "the definition has exactly the intended size", reqs="HS-097")
            d0 = tree_digest(proj)
            ins = t.aibox([*INSPECT, "--project", str(proj)], home=home)
            pln = t.harness(["plan", "--project", str(proj), "--format", "json"], home=home)
            lch = t.harness(["launch", "claude", "--project", str(proj), "--dry-run", "--format", "json"], home=home)
            try:
                d = ins.json()
            except ValueError:
                d = {}
            if accepted:  # HS-097 (v2): the limit is 2 MiB, inclusive
                t.check(ins.exit == 0 and "harnessState" in (d.get("data") or {}), "aibox inspect accepts a definition of exactly 2 MiB", reqs="HS-097", result=ins)
                t.eq(pln.exit, 0, "aibox-harness plan accepts it", reqs="HS-097", result=pln)
                t.eq(lch.exit, 0, "aibox-harness launch --dry-run accepts it", reqs="HS-097", result=lch)
            else:
                t.check(ins.exit != 0 and b"invalid_input" in (ins.stdout + ins.stderr), "aibox inspect refuses it with invalid_input", reqs="HS-097", result=ins)
                t.eq(pln.exit, 2, "aibox-harness plan refuses it with exit 2", reqs=["HS-097", "HS-056"], result=pln)
                t.eq(lch.exit, 2, "aibox-harness launch --dry-run refuses it with exit 2", reqs=["HS-097", "HS-056"], result=lch)
            t.eq(tree_digest(proj), d0, "no partial effect", reqs="HS-097", result=ins)

    # (g) aider and pi
    with t.case("(g) aider selected"):
        proj, home = t.tmp("g"), t.tmp("g-home")
        put_definition(proj, multi_definition(["aider"]))
        d0 = tree_digest(proj)
        res = t.harness(merge_args(proj, [src_mcp, src_hooks], None, "all"), home=home)
        doc = result_doc(res)
        if t.check(res.exit == 0 and doc is not None, "exit 0 without --harness aider", reqs=["HS-031", "HS-056"], result=res):
            ai = [f for f in doc["files"] if f.get("harness") == "aider"]
            t.check(any(f["action"] == "unsupported" and f["reason"] == "no_native_target" for f in ai), "aider is reported unsupported with no_native_target", reqs="HS-031", result=res, actual=ai)
            t.eq(merge_schema_errors(doc, rs), [], "the result validates against merge-result.schema.json as it is (v2 lists all twelve harnesses)", reqs="HS-050", result=res)
        t.eq(project_files(proj), {}, "no file is created", reqs="HS-031", result=res)
        res = t.harness(merge_args(proj, [src_mcp], ["aider"], "mcp"), home=home)
        t.eq(res.exit, 2, "with --harness aider: exit 2", reqs=["HS-031", "HS-056"], result=res)
        t.eq(project_files(proj), {}, "still no file is created", reqs="HS-031", result=res)
    with t.case("(g) pi hooks and mcp"):
        proj, home = t.tmp("g2"), t.tmp("g2-home")
        put_definition(proj, multi_definition(["pi"]))
        res = t.harness(merge_args(proj, [src_hooks], ["pi"], "hooks"), home=home)
        doc = result_doc(res)
        pf = [f for f in (doc or {}).get("files", []) if f.get("harness") == "pi"]
        t.check(any(f["action"] == "unsupported" and f["reason"] == "no_native_target" for f in pf), "pi hooks are unsupported with no_native_target", reqs=["HS-122", "HS-031"], result=res, actual=pf)
        t.check(res.exit == 2, "pi named with --harness has no hook target: exit 2", reqs=["HS-031", "HS-122"], result=res, actual=res.exit)
        res = t.harness(merge_args(proj, [src_mcp], ["pi"], "mcp"), home=home)
        t.check(res.exit == 0 and (proj / ".pi/mcp.json").is_file(), "pi mcp writes .pi/mcp.json", reqs="HS-122", result=res)

    # (h) second runs do not write
    for case in cases(c):
        if case.get("refused") or case.get("after") is None or case.get("deleted"):
            continue
        with t.case(f"(h) second run {case['id']}"):
            src = c.path(f"fixtures/merge/{case['source']}")
            proj, home = setup_case(t, case, case["id"] + "-twice")
            r1 = t.harness(merge_args(proj, [src], [case["harness"]], case["kind"]), home=home)
            st = project_files(proj)
            r2 = t.harness(merge_args(proj, [src], [case["harness"]], case["kind"]), home=home)
            d2 = result_doc(r2)
            if t.check(r2.exit == 0 and d2 is not None, "the second run exits 0", reqs=["HS-047"], result=r2):
                f = find_file(d2, case["harness"], case["kind"])
                t.check(f is not None and f["action"] == "unchanged", "the file action is unchanged", reqs="HS-047", result=r2, actual=(f or {}).get("action"))
                t.check(all(e["action"] in ("unchanged", "skipped") for e in (f or {}).get("entries", [])), "no entry is added, updated or removed", reqs="HS-047", result=r2)
            t.eq(project_files(proj), st, "inode, mtime and bytes are equal before and after the second run", reqs="HS-047", result=r2)

    # (i) write_failed as uid 65534
    with t.case("(i) read-only directory as uid 65534"):
        t.tools.priv.ensure()
        proj, home = t.tmp("i"), t.tmp("i-home")
        put_definition(proj, installed_definition("claude"))
        write(proj / ".mcp.json", '{"mcpServers": {"mine": {"command": "x"}}}\n')
        age(proj / ".mcp.json", OLD)
        t.tools.priv.own(proj)
        t.tools.priv.own(home)
        os.chmod(proj, 0o555)
        d0 = tree_digest(proj)
        try:
            res = t.harness(merge_args(proj, [src_mcp], ["claude"], "mcp"), home=home, drop=True)
            doc = result_doc(res)
            f = find_file(doc or {}, "claude", "mcp")
            t.eq(res.exit, 3, "exit 3", reqs=["HS-048", "HS-056", "HS-127"], result=res)
            t.check(f is not None and f["action"] == "refused" and f["reason"] == "write_failed", "refused with write_failed", reqs=["HS-048", "HS-127"], result=res, actual=(f or {}).get("reason"))
            t.eq(tree_digest(proj), d0, "no partial file is left", reqs="HS-048", result=res)
        finally:
            os.chmod(proj, 0o755)

    # (j) the home and the project directory
    j_home_cases(t, rs, src_mcp, src_hooks)


def j_home_cases(t: T, rs: dict, src_mcp: Path, src_hooks: Path) -> None:
    layouts = {
        "--project $HOME": lambda b: (b / "home", b / "home"),
        "a project inside the home": lambda b: (b / "home", b / "home" / "work"),
        "a project that contains the home": lambda b: (b / "work" / "home", b / "work"),
        "a project that is a symbolic link to the home": lambda b: (b / "home", b / "proj"),
    }
    every = ["claude", "codex", "gemini", "cursor", "continue", "pi"]
    for label, layout in layouts.items():
        with t.case(f"(j) {label}"):
            base = t.tmp("j")
            home, proj = layout(base)
            home.mkdir(parents=True, exist_ok=True)
            proj_real = proj
            if label.startswith("a project that is a symbolic"):
                os.symlink(home, proj)
                proj_real = home
            else:
                proj.mkdir(parents=True, exist_ok=True)
            write(home / ".claude" / "settings.json", '{"permissions": {"allow": ["Read"]}, "personal": true}\n')
            age(home / ".claude" / "settings.json", OLD)
            put_definition(proj_real, multi_definition(every))
            before = tree_digest(home)
            settings = file_state(home / ".claude" / "settings.json")
            res = t.harness(merge_args(proj, [src_mcp, src_hooks], None, "all"), home=home)
            doc = result_doc(res)
            t.eq(res.exit, 3, "exit 3", reqs=["HS-126", "HS-056"], result=res)
            if t.check(doc is not None, "a result is printed", reqs="HS-126", result=res):
                real = [f for f in doc["files"] if f.get("action") not in ("not_selected", "unsupported")]
                t.check(bool(real) and all(f["action"] == "refused" and f["reason"] == "path_escape" for f in real), "every target is refused with path_escape", reqs=["HS-126", "HS-053"], result=res,
                        actual=[(f["harness"], f["kind"], f["action"], f["reason"]) for f in real])
            t.eq(tree_digest(home), before, "no file or directory is created or changed below the home", reqs=["HS-126", "HS-053"], result=res)
            t.eq(file_state(home / ".claude" / "settings.json"), settings, "~/.claude/settings.json is unchanged", reqs="HS-126")
    with t.case("(j) HOME unset and empty"):
        base = t.tmp("j2")
        proj = base / "work"
        put_definition(proj, installed_definition("claude"))
        for label, extra in (("unset", None), ("empty", "")):
            env = {"PATH": t.tools.path_env, "LANG": "C"}
            if extra is not None:
                env["HOME"] = extra
            from .core import run
            argv = [t.tools.harness_test, *merge_args(proj, [src_mcp], ["claude"], "mcp")]
            res = run(argv, env=env, cwd=str(base))
            doc = result_doc(res)
            t.eq(res.exit, 3, f"HOME {label}: exit 3", reqs=["HS-126"], result=res)
            f = find_file(doc or {}, "claude", "mcp")
            t.check(f is not None and f["action"] == "refused" and f["reason"] == "path_escape", f"HOME {label}: refused with path_escape", reqs="HS-126", result=res, actual=(f or {}).get("reason"))
            t.check(not (proj / ".mcp.json").exists(), f"HOME {label}: nothing written", reqs="HS-126")
