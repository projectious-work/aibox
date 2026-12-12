"""J-PK-04: the merge guarantees of harness-state@v2 with the third-party owner pkfix."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from . import fx
from .core import T, journey, sha256_bytes, write

NATIVE_WRITTEN = {".mcp.json", ".claude/settings.json", ".codex/config.toml", ".codex/hooks.json"}
UNTOUCHED = ["AGENTS.md", "context/NOTES.md", ".cursor/mcp.json"]
PERMISSION_KEY = re.compile(r"^(allow|deny|ask|permissions?|approvals?|approvalPolicy|sandbox|trust|network|allowed[A-Za-z]*|denied[A-Za-z]*|"
                            r"autoApprove|alwaysAllow|bypass[A-Za-z]*)$", re.I)
OWNERS = ["acme-docs", "x", "a" + "b" * 31, "pk-9"]  # PK-166: any name of the pattern ^[a-z][a-z0-9-]{0,31}$
HARNESS_ONLY_ACTIONS = {"unsupported", "not_selected"}


def added_permission_keys(before, after, path="") -> list[str]:
    """Permission-like members that `after` holds and `before` did not."""
    out = []
    if isinstance(after, dict):
        for k, v in after.items():
            inb = isinstance(before, dict) and k in before
            if PERMISSION_KEY.match(k) and not inb:
                out.append(f"{path}/{k}")
            out += added_permission_keys(before.get(k) if inb else None, v, f"{path}/{k}")
    elif isinstance(after, list):
        for i, v in enumerate(after):
            out += added_permission_keys(before[i] if isinstance(before, list) and i < len(before) else None, v, f"{path}/{i}")
    return out


def parse(path: str, text: str):
    if path.endswith(".json"):
        return json.loads(text)
    if path.endswith(".toml"):
        return tomllib.loads(text)
    return None


def markers(path: str, text: str, owner: str) -> list[str]:
    """Names of the entries and hooks of `owner` in a native file (JSON `_aibox_managed` members, TOML fences)."""
    found: list[str] = []
    if path.endswith(".toml"):
        for m in re.finditer(r"^# aibox-managed:begin .*$", text, re.M):
            if f"owner={owner} " in m.group(0):
                nm = re.search(r"name=(\S+)", m.group(0))
                found.append(nm.group(1) if nm else "?")
        return found

    def walk(n):
        if isinstance(n, dict):
            mk = n.get("_aibox_managed")
            if isinstance(mk, dict) and mk.get("owner") == owner:
                found.append(str(mk.get("name")))
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    try:
        walk(json.loads(text))
    except ValueError:
        pass
    return found


def row_key(r: dict) -> tuple:
    return (r["harness"], r["kind"])


def compare_rows(t: T, actual: list[dict], golden: list[dict], included: list[str], label: str, *, strict_path: bool) -> None:
    """Per file the action and per entry the action and reason."""
    am = {row_key(r): r for r in actual}
    t.eq(len(am), len(actual), f"{label}: no file row occurs twice", reqs="PK-153")
    for g in golden:
        a = am.get(row_key(g))
        if not t.check(a is not None, f"{label}: a row for {g['harness']} {g['kind']}", reqs=["PK-153", "PK-172"], actual=sorted(am)):
            continue
        t.eq(a.get("action"), g["action"], f"{label}: {g['harness']} {g['kind']} file action", reqs=["PK-153", "PK-159", "PK-172"])
        if g["action"] != "unsupported":
            t.eq(a.get("reason"), g["reason"], f"{label}: {g['harness']} {g['kind']} file reason", reqs="PK-153")
        if strict_path and g["action"] != "unsupported":
            t.eq(a.get("path"), g["path"], f"{label}: {g['harness']} {g['kind']} path", reqs="PK-153")
        got = {e["name"]: (e.get("action"), e.get("reason")) for e in a.get("entries", [])}
        want = {e["name"]: (e["action"], e["reason"]) for e in g["entries"]}
        t.eq(got, want, f"{label}: {g['harness']} {g['kind']} entries (action and reason)", reqs=["PK-163", "PK-164", "PK-159"])
    extra = [r for r in actual if row_key(r) not in {row_key(g) for g in golden}]
    t.eq([f"{r['harness']} {r['kind']} {r.get('action')}" for r in extra if not (r["harness"] not in included and r.get("action") in HARNESS_ONLY_ACTIONS)], [],
         f"{label}: rows beyond the golden are only unsupported or not_selected rows of harnesses that the definition does not include", reqs="PK-172")


def guarantees(t: T, label: str, start: dict[str, str], op: str, before: dict[str, str], after: dict[str, str], harnesses: list[str], scenario: str, step_no: int) -> None:
    """The statements of the journey, checked on the tree before and after one step (any driver)."""
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    t.eq(sorted(changed - NATIVE_WRITTEN), [], f"{label}: no file other than the native harness files changed or was created", reqs="PK-153")
    for p in UNTOUCHED:
        t.check(after.get(p) == start.get(p) and p in after, f"{label}: {p} keeps its bytes", reqs="PK-153")
    if "codex" not in harnesses:
        t.check(".codex/hooks.json" not in after and after.get(".codex/config.toml") == start.get(".codex/config.toml"),
                f"{label}: no .codex file is created or changed when codex is not included", reqs="PK-172")
    if op == "status":
        t.eq(sorted(changed), [], f"{label}: status writes nothing", reqs="PK-162")
    if scenario == "register-and-rerun" and step_no == 2:
        t.eq(sorted(changed), [], f"{label}: the second registration changes no file, byte for byte", reqs="PK-159")
    for p, text in after.items():
        if p.endswith((".json", ".toml")) and p in start:
            try:
                s, a = parse(p, start[p]), parse(p, text)
            except (ValueError, tomllib.TOMLDecodeError):
                t.check(False, f"{label}: {p} still parses", reqs="PK-153")
                continue
            t.eq(added_permission_keys(s, a), [], f"{label}: {p} has no new permission, allow, deny, ask, approval, sandbox, trust or network member", reqs="PK-165")
    # personal state survives every step
    try:
        mcp = json.loads(after[".mcp.json"])
        servers = mcp.get("mcpServers", {})
        t.eq(servers.get("mine"), {"command": "/usr/bin/mine"}, f"{label}: the personal entry `mine` is unchanged", reqs=["PK-163", "PK-164"])
        t.eq(servers.get("pkfix-alpha"), {"command": "/usr/bin/personal-alpha"}, f"{label}: the personal pkfix-alpha is unchanged and has no marker", reqs=["PK-163", "PK-164"])
        gamma = servers.get("pkfix-gamma") or {}
        t.eq((gamma.get("command"), (gamma.get("_aibox_managed") or {}).get("owner")), ("/usr/bin/aibox-gamma", "aibox"),
             f"{label}: pkfix-gamma of owner aibox is unchanged (never replaced, never removed)", reqs=["PK-163", "PK-164"])
        settings = json.loads(after[".claude/settings.json"])
        t.eq(settings.get("permissions"), {"allow": ["Bash(ls)"]}, f"{label}: the permissions member is unchanged", reqs=["PK-164", "PK-165"])
        ss = json.dumps(settings.get("hooks", {}).get("SessionStart", []))
        t.check("/usr/bin/personal-hook" in ss, f"{label}: the personal hook is kept", reqs="PK-164")
        t.check("mine" in after[".codex/config.toml"] and "model = \"personal\"" in after[".codex/config.toml"], f"{label}: the personal codex settings are kept", reqs="PK-164")
    except (KeyError, ValueError) as exc:
        t.check(False, f"{label}: the native files are readable: {exc!r}", reqs="PK-164")
    # ownership by the end state
    owned_mcp = markers(".mcp.json", after.get(".mcp.json", ""), "pkfix")
    owned_hook = markers(".claude/settings.json", after.get(".claude/settings.json", ""), "pkfix")
    if op == "register":
        t.eq(sorted(owned_mcp), ["pkfix-beta"], f"{label}: .mcp.json holds pkfix-beta with the marker of owner pkfix and no other entry of pkfix", reqs=["PK-163", "PK-166"])
        t.eq(owned_hook, ["pkfix-gate"], f"{label}: the hook carries the marker of owner pkfix", reqs="PK-166")
        if "codex" in harnesses:
            t.eq(sorted(markers(".codex/config.toml", after.get(".codex/config.toml", ""), "pkfix")), ["pkfix-alpha", "pkfix-beta", "pkfix-gamma"],
                 f"{label}: codex holds the three entries with the marker of owner pkfix", reqs="PK-166")
    if op == "detach":
        edited = scenario == "detach-keeps-edited"
        t.eq(sorted(owned_mcp), ["pkfix-beta"] if edited else [], f"{label}: detach removes the unedited entries of pkfix and keeps an edited one", reqs=["PK-160", "PK-164"])
        t.eq(owned_hook, [], f"{label}: detach removes the hook", reqs="PK-164")
        if "codex" in harnesses:
            t.eq(markers(".codex/config.toml", after.get(".codex/config.toml", ""), "pkfix"), [], f"{label}: detach removes the codex entries of pkfix", reqs="PK-164")
    if scenario in ("edited-entry-kept", "detach-keeps-edited") and op != "edit" and step_no >= 2:
        beta = json.loads(after[".mcp.json"])["mcpServers"].get("pkfix-beta", {})
        t.eq(beta.get("args"), ["--stdio", "--edited-by-user"], f"{label}: the user's edit of pkfix-beta is kept", reqs="PK-163")
    secret = fx.TOKEN_VALUE
    t.check(not any(secret in text for text in after.values()), f"{label}: no value of an environment variable is written", reqs="PK-165")


@journey("J-PK-04", ["PK-153", "PK-156", "PK-158", "PK-159", "PK-160", "PK-162", "PK-163", "PK-164", "PK-165", "PK-166", "PK-172"])
def j_pk_04(t: T) -> None:
    c = t.c
    H = fx.reference(c)
    cases = {x["id"]: x for x in c.json("fixtures/merge/cases.json")}
    full_src, empty_src = fx.pk_path(c, "managed-entries.json"), fx.pk_path(c, "empty-entries.json")
    for cid, steps, harnesses in fx.SCENARIOS:
        golden = cases.get(cid)
        if golden is None:
            t.missing(f"scenario {cid} in fixtures/merge/cases.json", reqs="PK-153")
            continue
        ops = [s["op"] for s in golden["steps"]]
        t.eq(ops, [("edit" if s == "edit-beta" else s) for s in steps], f"{cid}: the steps of the golden", reqs="PK-153")
        # ---- driver 1: the reference model
        with t.case(f"{cid} / reference model"):
            start, out = fx.run_scenario_model(c, H, steps, harnesses)
            t.eq(fx.digests(start), golden["treeBefore"], "the starting tree equals the golden", reqs="PK-153")
            prev = dict(start)
            for n, ((op, files, rows), g) in enumerate(zip(out, golden["steps"]), 1):
                label = f"step {n} {op}"
                t.eq(fx.digests(files), g["treeAfter"] if "treeAfter" in g else fx.digests(files), f"{label}: the digest of every file equals the golden", reqs="PK-153")
                if rows is not None:
                    compare_rows(t, rows, g["files"], harnesses, label, strict_path=True)
                guarantees(t, label, start, op, prev, files, harnesses, cid, n)
                prev = files
        # ---- driver 2: the real aibox-harness
        with t.case(f"{cid} / aibox-harness"):
            if not t.tools.aibox_harness:
                t.missing("--aibox-harness", "the executable of harness-state@v2 (the merge of the guarantees)", reqs=["PK-163", "PK-164"])
                continue
            project, home = t.tmp(cid), t.tmp(cid + "-home")
            start = fx.project_files(c, H)
            fx.write_project(project, start, harnesses)
            files = dict(start)
            model_files = dict(start)
            for n, (st, (op, mfiles, _rows), g) in enumerate(zip(steps, out, golden["steps"]), 1):
                label = f"step {n} {op}"
                if st == "edit-beta":
                    files = fx.edit_beta(files, H)
                    write(project / ".mcp.json", files[".mcp.json"])
                    model_files = mfiles
                    continue
                before = fx.read_project(project)
                res = fx.real_merge(t, project, home, full_src if st in ("register", "status") else empty_src, dry_run=(st == "status"))
                try:
                    doc = res.json()
                except ValueError:
                    doc = None
                if not t.check(res.exit == 0 and isinstance(doc, dict) and "files" in doc, f"{label}: aibox-harness merge exits 0 with a result document", reqs="PK-172", result=res):
                    break
                compare_rows(t, doc["files"], g["files"], harnesses, label, strict_path=False)
                t.eq(doc.get("dryRun"), st == "status", f"{label}: dryRun is reported", reqs="PK-162")
                after = fx.read_project(project)
                files = after
                guarantees(t, label, fx.project_files(c, H), op, before, after, harnesses, cid, n)
                # the same meaning as the reference model, file by file; files that the step does not target keep the golden digest
                for p in sorted(set(after) | set(mfiles)):
                    if p in NATIVE_WRITTEN:
                        t.eq(fx.semantic(p, after.get(p, "")), fx.semantic(p, mfiles.get(p, "")) if p in mfiles else fx.semantic(p, ""),
                             f"{label}: {p} has the content of the reference model", reqs=["PK-153", "PK-163", "PK-164"])
                    else:
                        t.eq(sha256_bytes(after[p].encode()) if p in after else None, g["treeAfter"].get(p), f"{label}: {p} keeps the digest of the golden", reqs="PK-153")
                model_files = mfiles
            # the second run of register changes no file (PK-159) is covered by the golden rows `unchanged`
    # ---- PK-166: any owner name of the pattern works without a change to aibox-harness
    for owner in OWNERS:
        with t.case(f"owner {owner}"):
            doc = dict(fx.source_doc(c))
            doc["owner"] = owner
            t.check(re.match(r"^[a-z][a-z0-9-]{0,31}$", owner) is not None, "the owner matches the pattern of CF-1", reqs="PK-154")
            files = fx.project_files(c, H)
            m_after, rows = fx.model_merge(H, files, doc, fx.CLAUDE_CODEX)
            t.eq(sorted(markers(".mcp.json", m_after[".mcp.json"], owner)), ["pkfix-beta"], "the reference model marks the entries with the owner", reqs="PK-166")
            if not t.tools.aibox_harness:
                t.missing("--aibox-harness", "the executable of harness-state@v2", reqs="PK-166")
                continue
            project, home = t.tmp("owner"), t.tmp("owner-home")
            fx.write_project(project, files, fx.CLAUDE_CODEX)
            src = write(t.tmp("owner-src") / "entries.json", json.dumps(doc))
            res = fx.real_merge(t, project, home, src)
            t.check(res.exit == 0, "the merge accepts the owner", reqs="PK-166", result=res)
            after = fx.read_project(project)
            t.eq(sorted(markers(".mcp.json", after.get(".mcp.json", ""), owner)), ["pkfix-beta"], "the entries carry the marker of that owner", reqs="PK-166")
            t.eq(markers(".mcp.json", after.get(".mcp.json", ""), "pkfix"), [], "no entry carries another owner's marker", reqs="PK-166")
            empty = dict(fx.source_doc(c, "empty-entries.json"), owner=owner)
            res = fx.real_merge(t, project, home, write(t.tmp("owner-src") / "empty.json", json.dumps(empty)))
            after = fx.read_project(project)
            t.check(res.exit == 0 and markers(".mcp.json", after.get(".mcp.json", ""), owner) == [], "an empty source of that owner removes its entries", reqs=["PK-164", "PK-166"], result=res)
