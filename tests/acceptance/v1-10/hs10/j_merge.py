"""J-HS-05 (merge goldens, ownership, preservation) and J-HS-06 (refusals, paths, limits, permission steps)."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import tomllib
from pathlib import Path

from . import schema as js
from .core import (T, age, file_state, journey, load_json_strict, sha256_file, tree_digest, write)
from .merge_model import (assemble_result, cases, expected_file_action, file_list, installed_definition,
                          native_rel, put_definition, source_doc, targets)

PERMISSION_KEY = re.compile(r"^(allow|deny|ask|permissions?|approvals?|approvalPolicy|sandbox|trust|network|"
                            r"allowed[A-Za-z]*|denied[A-Za-z]*|autoApprove|alwaysAllow|bypass[A-Za-z]*)$", re.I)
FENCE = re.compile(r"^# aibox-managed:begin .*\n.*?^# aibox-managed:end\n", re.M | re.S)
OLD = 1000000000


# ------------------------------------------------------------------ helpers over the contract

def case_files(c, case: dict, which: str) -> dict[str, bytes]:
    """project-relative path -> content of the `before` or `after` files of a case."""
    out = {}
    for f in file_list(case.get(which)):
        p = c.path(f"fixtures/merge/{f}")
        out[native_rel(c, case, p.name)] = p.read_bytes()
    return out


def setup_case(t: T, case: dict, label: str) -> tuple[Path, Path]:
    """A temp project with the harness selected and the `before` files in place (old mtimes)."""
    proj, home = t.tmp(label), t.tmp(label + "-home")
    put_definition(proj, installed_definition(case["harness"]))
    for rel, data in case_files(t.c, case, "before").items():
        age(write(proj / rel, data), OLD)
    return proj, home


def project_files(proj: Path) -> dict[str, tuple]:
    """Every entry of the project except the definition, with its file state."""
    out = {}
    for dirpath, dirs, files in os.walk(proj):
        for name in dirs + files:
            p = Path(dirpath) / name
            rel = str(p.relative_to(proj))
            if rel in (".devcontainer", ".devcontainer/devcontainer.json"):
                continue
            out[rel] = ("dir",) if p.is_dir() and not p.is_symlink() else file_state(p)
    return out


def merge_args(proj: Path, sources: list[Path], harness: list[str] | None, kind: str | None, extra=()) -> list[str]:
    a = ["merge", "--project", str(proj), "--format", "json"]
    for s in sources:
        a += ["--source", str(s)]
    for h in harness or []:
        a += ["--harness", h]
    if kind:
        a += ["--kind", kind]
    return [*a, *extra]


def result_doc(res):
    try:
        d = res.json()
        return d if isinstance(d, dict) else None
    except ValueError:
        return None


def find_file(doc: dict, harness: str, kind: str) -> dict | None:
    for f in (doc or {}).get("files", []):
        if f.get("harness") == harness and f.get("kind") == kind:
            return f
    return None


def entry_pairs(f: dict | None) -> list[dict]:
    return [{"name": e.get("name"), "action": e.get("action"), "reason": e.get("reason")} for e in (f or {}).get("entries", [])]


def outside_fences(text: str) -> str:
    return FENCE.sub("", text).strip("\n")


def squash(text: str) -> str:
    """Blank-line runs collapse: the number of blank lines that a removal leaves is not specified."""
    return re.sub(r"\n{2,}", "\n\n", text)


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
            b = before[i] if isinstance(before, list) and i < len(before) else None
            out += added_permission_keys(b, v, f"{path}/{i}")
    return out


FLAT_MARK = re.compile(r" # aibox-managed owner=(\S+) name=(\S+) sha256=[0-9a-f]{64}$")


def marker_of(entry):
    """The ownership marker of a JSON entry: a member, or the Cursor command suffix."""
    mk = entry.get("_aibox_managed") if isinstance(entry, dict) else None
    if isinstance(mk, dict):
        return mk
    cmd = entry.get("command") if isinstance(entry, dict) else None
    m = FLAT_MARK.search(cmd) if isinstance(cmd, str) else None
    return {"owner": m.group(1), "name": m.group(2)} if m else None


def preservation_problems(before: dict, after: dict, owner: str, container_keys=("mcpServers", "hooks")) -> list[str]:
    """Members that the merge does not own keep their parsed value and order."""
    probs = []
    bk = [k for k in before if k not in container_keys]
    ak = [k for k in after if k in bk]
    if bk != ak:
        probs.append(f"top-level order or presence changed: {bk} -> {ak}")
    for k in bk:
        if k in after and after[k] != before[k]:
            probs.append(f"member {k} changed")
    for ck in container_keys:
        b, a = before.get(ck), after.get(ck)
        if isinstance(b, dict) and isinstance(a, dict) and ck != "hooks":
            for name, e in b.items():
                mk = marker_of(e)
                mine = mk is not None and mk.get("owner") == owner and mk.get("name") == name
                if not mine and (name not in a or a[name] != e):
                    probs.append(f"{ck}.{name} (not owned) changed or vanished")
            order = [n for n in a if n in b and not (marker_of(b[n]) or {}).get("owner") == owner]
            if order != [n for n in b if n in order]:
                probs.append(f"{ck} order of preserved entries changed")
        elif ck != "hooks" and isinstance(b, dict) and isinstance(a, dict) is False and b:
            probs.append(f"{ck} vanished")
    # hook arrays: every array, empty ones included, keeps its non-owned items
    bh, ah = before.get("hooks"), after.get("hooks")
    if isinstance(bh, dict) and isinstance(ah, dict):
        for ev, arr in bh.items():
            if isinstance(arr, list):
                keep = [x for x in arr if (marker_of(x) or {}).get("owner") != owner]
                if arr == [] and ev not in ah:
                    probs.append(f"empty array {ev} was dropped")
                got = [x for x in ah.get(ev, []) if (marker_of(x) or {}).get("owner") != owner]
                if keep != got and not (ev not in ah and not keep):
                    probs.append(f"hook array {ev}: user items changed")
    return probs


# ------------------------------------------------------------------ J-HS-05

@journey("J-HS-05", ["HS-122", "HS-030", "HS-032", "HS-033", "HS-040", "HS-042", "HS-044", "HS-045", "HS-046", "HS-047",
                     "HS-050", "HS-051", "HS-054", "HS-055", "HS-057", "HS-058", "HS-059", "HS-124", "HS-125", "HS-048"])
def j_hs_05(t: T) -> None:
    c = t.c
    opres_schema = c.schema("merge-result")
    tg = targets(c)
    chain: dict[str, Path] = {}
    for case in cases(c):
        if case.get("refused"):
            continue
        with t.case(case["id"]):
            for rel in [f for f in file_list(case.get("before")) + file_list(case.get("after"))]:
                c.path(f"fixtures/merge/{rel}")  # a missing fixture file fails the journey, named
            src = c.path(f"fixtures/merge/{case['source']}")
            proj, home = setup_case(t, case, case["id"])
            before_files = project_files(proj)
            file_modes = {}
            owner_uid = None
            if case["id"] == "mcp-claude-collision":
                f = proj / ".mcp.json"
                f.chmod(0o640)
                file_modes[".mcp.json"] = 0o640
                if os.geteuid() == 0:
                    os.chown(f, 4242, 4343)
                    owner_uid = (4242, 4343)
            res = t.harness(merge_args(proj, [src], [case["harness"]], case["kind"]), home=home)
            doc = result_doc(res)
            if not t.check(res.exit == 0 and doc is not None, "merge exits 0 and prints one JSON document", reqs=["HS-056", "HS-050"], result=res):
                continue
            t.eq(js.validate(doc, opres_schema)[:5], [], "the result validates against merge-result.schema.json", reqs="HS-050", result=res)
            f = find_file(doc, case["harness"], case["kind"])
            if not t.check(f is not None, "the result has a file element for the harness and kind", reqs="HS-050", result=res):
                continue
            t.eq(entry_pairs(f), case["results"], "entry results equal the case", reqs=["HS-044", "HS-045", "HS-050"], result=res)
            t.eq([e["name"] for e in f["entries"]], sorted(e["name"] for e in f["entries"]), "entries are in name order", reqs="HS-050")
            t.eq(f["action"], expected_file_action(case), "the file action", reqs=["HS-047", "HS-050"], result=res)
            t.eq(doc["owners"], [source_doc(c, case)["owner"]], "owners lists the source owner", reqs="HS-040")
            sums = {k: 0 for k in doc["counts"]}
            for el in doc["files"]:
                for e in el["entries"]:
                    sums[e["action"]] += 1
                if el["action"] == "refused":
                    sums["refused"] += 1
            t.eq(doc["counts"], sums, "counts equal the sum of the entry and file actions", reqs="HS-050")
            after_files = project_files(proj)
            want_after = case_files(c, case, "after")
            deleted = {d for d in case.get("deleted", [])}
            if case.get("after") is None and not deleted:
                t.eq(after_files, before_files, "nothing was written: same bytes, inode and mtime", reqs=["HS-047", "HS-046"], result=res)
            else:
                expected_paths = set(before_files) | set(want_after)
                for d in deleted:
                    expected_paths.discard(native_rel(c, case, d + ".json"))
                for p in {os.path.dirname(x) for x in want_after if os.path.dirname(x)}:
                    parts = p.split("/")
                    for i in range(1, len(parts) + 1):
                        expected_paths.add("/".join(parts[:i]))
                got_paths = set(after_files)
                t.eq(sorted(got_paths - expected_paths), [], "no file or directory beyond the expected ones (no temporary file left)", reqs=["HS-048", "HS-052"], result=res)
                t.eq(sorted(expected_paths - got_paths), [], "every expected file exists", reqs="HS-050", result=res)
                for rel, data in want_after.items():
                    p = proj / rel
                    t.check(p.is_file() and p.read_bytes() == data, f"{rel} equals the golden after, byte for byte", reqs=["HS-046", "HS-125"], result=res)
                    if case.get("before") is None and p.is_file():
                        t.eq(stat.S_IMODE(p.stat().st_mode), 0o644, f"{rel}: a new file has mode 0644", reqs="HS-048")
                for d in deleted:
                    t.check(not (proj / native_rel(c, case, d + ".json")).exists(), f"{d}.json was deleted (unedited, owner's, no longer wanted)", reqs="HS-058")
                # untouched siblings keep state
                for rel, st in before_files.items():
                    if rel not in want_after and rel in after_files and not any(rel == native_rel(c, case, d + ".json") for d in deleted):
                        t.eq(after_files[rel], st, f"{rel} (not owned) is untouched", reqs=["HS-033", "HS-051"], result=res)
                # preservation and permissions
                for rel, data in want_after.items():
                    p = proj / rel
                    if not p.is_file():
                        continue
                    old = case_files(c, case, "before").get(rel)
                    if rel.endswith(".json"):
                        try:
                            a = load_json_strict(p.read_text())
                            b = load_json_strict(old.decode()) if old else {}
                        except ValueError:
                            t.check(False, f"{rel} is strict JSON", reqs="HS-046")
                            continue
                        if isinstance(a, dict) and isinstance(b, dict):
                            t.eq(preservation_problems(b, a, source_doc(c, case)["owner"]), [], f"{rel}: members that the merge does not own keep their parsed value and order", reqs=["HS-033", "HS-046"])
                            t.eq(added_permission_keys(b, a), [], f"{rel}: no allow, deny, permission, sandbox or approval member was added", reqs=["HS-057"])
                    elif rel.endswith(".toml"):
                        try:
                            tomllib.loads(p.read_text())
                        except tomllib.TOMLDecodeError:
                            t.check(False, f"{rel} still parses as TOML", reqs="HS-124")
                        t.eq(squash(outside_fences(p.read_text())), squash(outside_fences((old or b"").decode())), f"{rel}: bytes outside the fences are unchanged", reqs=["HS-046", "HS-059"])
                if file_modes:
                    for rel, mode in file_modes.items():
                        st = (proj / rel).stat()
                        t.eq(stat.S_IMODE(st.st_mode), mode, f"{rel}: the mode of the replaced file is kept", reqs="HS-048")
                        if owner_uid:
                            t.eq((st.st_uid, st.st_gid), owner_uid, f"{rel}: owner and group of the replaced file are kept", reqs="HS-048")
            if case["id"] == "mcp-claude-operator-endpoint":
                a = load_json_strict((proj / ".mcp.json").read_text())
                cmds = [Path(s.get("command", "")).name for s in a.get("mcpServers", {}).values()]
                t.check("aibox" not in cmds, "no entry runs the aibox command", reqs=["HS-055"])
            if case["id"] == "mcp-continue":
                t.check(not (proj / ".continue/mcpServers/docs-search.json").exists(), "docs-search.json is not written (env_reference_unsupported)", reqs="HS-054")
            if case.get("after") is not None and not case.get("deleted") and case["kind"]:
                chain[case["id"]] = proj
    # a source of owner processkit over a file that holds aibox entries, then aibox again
    with t.case("owner processkit over aibox entries"):
        base = next((x for x in cases(c) if x["id"] == "mcp-claude-idempotent"), None)
        if base:
            proj, home = setup_case(t, base, "pk")
            before = json.loads((proj / ".mcp.json").read_text())
            pk = c.path("fixtures/merge/source-processkit.json")
            res = t.harness(merge_args(proj, [pk], ["claude"], "mcp"), home=home)
            doc = result_doc(res)
            if t.check(res.exit == 0 and doc is not None, "processkit merge exits 0", reqs="HS-051", result=res):
                f = find_file(doc, "claude", "mcp")
                t.eq(entry_pairs(f), [{"name": "pk-gateway", "action": "added", "reason": None}], "only the processkit entry is reported and added", reqs="HS-051", result=res)
                now = json.loads((proj / ".mcp.json").read_text())
                for name, e in before["mcpServers"].items():
                    t.eq(now["mcpServers"].get(name), e, f"the aibox entry {name} is untouched by a processkit run", reqs="HS-051")
                mk = (now["mcpServers"].get("pk-gateway") or {}).get("_aibox_managed", {})
                t.eq(mk.get("owner"), "processkit", "the new entry carries the processkit owner marker", reqs=["HS-032", "HS-051"])
                st = file_state(proj / ".mcp.json")
                src = c.path("fixtures/merge/source-aibox.json")
                res2 = t.harness(merge_args(proj, [src], ["claude"], "mcp"), home=home)
                d2 = result_doc(res2)
                if t.check(res2.exit == 0 and d2 is not None, "the following aibox run exits 0", reqs="HS-051", result=res2):
                    t.eq(entry_pairs(find_file(d2, "claude", "mcp")), [{"name": "docs-search", "action": "unchanged", "reason": None}, {"name": "local-notes", "action": "unchanged", "reason": None}],
                         "the aibox run leaves the processkit entry alone", reqs="HS-051", result=res2)
                    t.eq(file_state(proj / ".mcp.json"), st, "no write: the file keeps its bytes, inode and mtime", reqs=["HS-047", "HS-051"])
