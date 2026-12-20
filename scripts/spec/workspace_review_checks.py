"""Contract checks of workspace-review@v1 and @v2 (V1-18): schemas, fixtures, goldens against the reference model, traceability, draft state.

Registered in validate-contracts.py. The checks need git 2.47 or newer for the diff and status goldens.
"""
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

import workspace_review_reference as ref
from spec_paths import REPO, SETTINGS_AND_LOGGING, TERMINAL_WORKSPACE_V2, WORKSPACE_THEME, WORKSPACE_REVIEW_V1 as ROOT_V1
SCHEMAS = {"review-status", "diff-summary", "repo-status", "web-result", "review-error", "generation-manifest", "pins", "host-evidence", "log-event"}


def load(p):
    return json.loads((p if isinstance(p, Path) else root / p).read_text())


def allowed_gitconfig_keys(text):
    keys, section = set(), None
    for line in text.splitlines():
        line = line.rstrip()
        m = re.match(r'^\[([A-Za-z0-9.-]+)(?: "([^"]+)")?\]$', line)
        if m:
            section = m.group(1) + ("." + m.group(2) if m.group(2) else "")
            continue
        m = re.match(r"^\t([A-Za-z0-9-]+) = ", line) or re.match(r"^\t([A-Za-z0-9-]+) =$", line)
        assert m and section, f"unparsed gitconfig line: {line!r}"
        keys.add(f"{section}.{m.group(1)}")
    return keys


def yaml_paths(text):
    """Key paths of the small YAML subset of the generated files (mappings, lists of mappings, scalar lists)."""
    paths, stack = set(), []
    key_re = re.compile(r"^([A-Za-z][A-Za-z0-9]*):(?: .*)?$")
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if body.startswith("- "):
            m = key_re.match(body[2:])
            if not m:
                continue  # a scalar list value
            while stack and stack[-1][0] >= indent:
                stack.pop()
            parent = stack[-1][1] if stack else ""
            marker = parent + "[]"
            stack.append((indent, marker))
            path = marker + "." + m.group(1)
            paths.add(path)
            stack.append((indent + 2, path))
            continue
        m = key_re.match(body)
        assert m, f"unparsed yaml line: {line!r}"
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1] if stack else ""
        path = (parent + "." if parent else "") + m.group(1)
        paths.add(path)
        stack.append((indent, path))
    return paths


def redacted_ok(ref):
    assert ref.redact_urls("fail https://u:p@github.com/o/r?access_token=x#f x") == "fail https://<redacted>@github.com/o/r?<redacted> x"
    assert not re.search(r"://(?!<redacted>@)[^/@\s]+@", ref.redact_urls("a ssh://git:pw@h/x b https://tok@h/y"))
    return True


def run(root_=ROOT_V1):
    global root
    root = root_
    ver = root.name
    BASE = f"https://github.com/projectious-work/aibox/blob/main/spec/workspace-review/{ver}/schemas/"
    iface = load("interfaces.json")
    idx = load("fixtures/INDEX.json")
    toml = (root / "SPEC.toml").read_text()
    if 'status = "frozen"' in toml:
        import hashlib
        _got = dict(reversed(l.split("  ", 1)) for l in (root / "FREEZE.sha256").read_text().splitlines())
        _files = sorted(str(x.relative_to(root)) for x in root.rglob("*") if x.is_file() and x.name != "FREEZE.sha256")
        assert sorted(_got) == _files and all(hashlib.sha256((root / f).read_bytes()).hexdigest() == h for f, h in _got.items()), "FREEZE.sha256 matches the frozen tree"
    else:
        assert 'status = "draft"' in toml and not (root / "FREEZE.sha256").exists(), "draft state"
    assert 'slug = "workspace-review"' in toml and 'roadmap = ["V1-18"]' in toml

    sch = {p.name[: -len(".schema.json")]: load(p) for p in (root / "schemas").glob("*.schema.json")}
    assert set(sch) == SCHEMAS, sorted(sch)
    resources = []
    log_base = load(SETTINGS_AND_LOGGING / "schemas/log-event.schema.json")
    resources.append((log_base["$id"], Resource.from_contents(log_base)))
    registry = Registry().with_resources(resources)
    val = {}
    for n, s in sch.items():
        Draft202012Validator.check_schema(s)
        assert s["$id"] == BASE + n + ".schema.json", n
        val[n] = Draft202012Validator(s, format_checker=FormatChecker(), registry=registry)
    cnt = 0

    def ok(name, doc, valid, what):
        nonlocal cnt
        errs = [e.message for e in val[name].iter_errors(doc)]
        assert bool(errs) != valid, (what, valid, errs[:2])
        cnt += 1

    files = sorted(str(p.relative_to(root / "fixtures")) for p in (root / "fixtures").rglob("*") if p.is_file() and p.name != "INDEX.json")
    assert idx["files"] == files, "fixtures/INDEX.json files differ from the tree"

    # classification
    for c in load("fixtures/classify/cases.json")["cases"]:
        got = ref.classify(c["tool"], c["argv"])
        assert got == {"class": c["class"], "reason": c["reason"]}, c["id"]
        cnt += 1
    # remotes and web urls
    for c in load("fixtures/web/remotes.json")["cases"]:
        res, err = ref.parse_remote(c["url"], c["githubHosts"], c["sshAliases"])
        assert (res if res else {"error": err}) == c["expect"], c["id"]
        cnt += 1
    for c in load("fixtures/web/urls.json")["cases"]:
        try:
            exp = {"url": ref.web_url(c["remote"], c["kind"], **c["args"])}
        except ValueError as e:
            exp = {"error": str(e)}
        assert exp == c["expect"], c["id"]
        if "url" in exp:
            ok("web-result", dict(load("fixtures/web/result.example.json"), url=exp["url"], kind=c["kind"]), True, c["id"])
        cnt += 1
    ok("web-result", load("fixtures/web/result.example.json"), True, "web example")
    for n in ("userinfo", "http", "query"):
        ok("web-result", load(f"fixtures/web/invalid/{n}.json"), False, n)
    assert ref.redact_urls("fail https://u:p@github.com/o/r x") == "fail https://<redacted>@github.com/o/r x"
    # credentials
    cred = load("fixtures/credentials/cases.json")
    for c in cred["cases"]:
        assert ref.credential_report(c["state"]) == c["expect"], c["id"]
        assert cred["canary"] not in json.dumps(c["expect"]), c["id"]
        cnt += 1
    # doctor
    st_enum = sch["review-status"]["properties"]["boundary"]["properties"]
    assert st_enum["enforced"]["items"]["enum"] == ref.BOUNDARY["enforced"]
    assert st_enum["reported"]["items"]["enum"] == ref.BOUNDARY["reported"]
    assert st_enum["notEnforced"]["items"]["enum"] == ref.BOUNDARY["notEnforced"]
    stm = iface["boundary"]["statements"]
    assert [s["id"] for s in stm] == ref.BOUNDARY["enforced"] + ref.BOUNDARY["reported"] + ref.BOUNDARY["notEnforced"]
    assert [s["kind"] for s in stm] == ["enforced"] * 4 + ["reported"] * 6 + ["notEnforced"] * 7
    for c in load("fixtures/doctor/cases.json")["cases"]:
        assert ref.doctor(c["state"]) == c["expect"], c["id"]
        ok("review-status", c["expect"], True, c["id"])
        assert [f["code"] for f in c["expect"]["findings"]] == sorted(f["code"] for f in c["expect"]["findings"])
        assert {f["code"] for f in c["expect"]["findings"]} <= set(iface["doctor"]["findingCodes"])
    bad = json.loads(json.dumps(load("fixtures/doctor/cases.json")["cases"][1]["expect"]))
    bad["boundary"]["scopeVerified"] = True
    ok("review-status", bad, False, "scope verified")
    bad = json.loads(json.dumps(load("fixtures/doctor/cases.json")["cases"][1]["expect"]))
    bad["boundary"]["credentials"][0]["value"] = "x"
    ok("review-status", bad, False, "credential value")
    # render goldens
    inputs = load("fixtures/theme/inputs.json")["cases"]
    ids = set()
    for c in inputs:
        d = root / "fixtures/render" / c["id"]
        files_ = ref.render(c["input"], 1 if ver == "v1" else 2)
        for name, text in files_.items():
            assert (d / name).read_text() == text, (c["id"], name)
        m = ref.manifest(c["input"], files_)
        assert load(d / "manifest.json") == m, c["id"]
        ok("generation-manifest", m, True, c["id"])
        ids.add(m["generationId"])
        assert ref.render(c["input"], 1 if ver == "v1" else 2) == files_, "determinism"
        # closed key sets (RV-047, RV-048, RV-049)
        gk = allowed_gitconfig_keys(files_["gitconfig"])
        assert gk <= set(iface["render"]["allowedKeys"]["gitconfig"]), (c["id"], sorted(gk - set(iface["render"]["allowedKeys"]["gitconfig"])))
        for fname, key in (("lazygit.yml", "lazygit"), ("gh-dash.yml", "gh-dash")):
            paths = yaml_paths(files_[fname])
            allowed = set(iface["render"]["allowedKeys"][key])
            assert paths <= allowed, (c["id"], fname, sorted(paths - allowed))
        for text in files_.values():
            low = text.lower()
            for forbidden in ("push.", "[push", "[credential", "[url", "[remote", "keybinding", "customcommands", "token", "confirmquit", "repopaths", "[include"):
                assert forbidden not in low, (c["id"], forbidden)
        assert "autoFetch: false" in files_["lazygit.yml"] and "update:\n  method: never\n" in files_["lazygit.yml"], c["id"]
        colour = re.compile(r"#[0-9A-Fa-f]{6}")
        theme, no_color = c["input"]["theme"], c["input"]["noColor"]
        if theme is None or no_color:
            assert not any(colour.search(t) for t in files_.values()), c["id"]
        if theme is None:
            assert not re.search(r"\b(dark|light|syntax-theme)\b", files_["gitconfig"].split("[delta]", 1)[1]), c["id"]
            assert "gui:" not in files_["lazygit.yml"], c["id"]
        if c["input"]["delta"]:
            assert "delta --paging=never" in files_["lazygit.yml"] and "pager = delta" in files_["gitconfig"]
            assert ("diffRenderers:" in files_["lazygit.yml"]) == (ver != "v1") and ("pagers:" in files_["lazygit.yml"]) == (ver == "v1"), c["id"]
        else:
            assert "less -FRX" in files_["gitconfig"] and "pagers:" not in files_["lazygit.yml"] and "diffRenderers:" not in files_["lazygit.yml"] and "delta" not in files_["gitconfig"]
        cnt += 1
    assert len(ids) == len(inputs), "distinct inputs give distinct generation ids"
    assert iface["theme"]["syntaxTable"] == [{"family": f, "mode": m, "syntaxTheme": s} for (f, m), s in sorted(ref.SYNTAX_FAMILY.items())]
    catalog = {v["id"]: v for v in load(WORKSPACE_THEME / "catalog/themes.json")["variants"]}
    roles = load(WORKSPACE_THEME / "fixtures/emphasis/cases.json")["roleAttributes"]
    for c in inputs:
        t = c["input"]["theme"]
        if t is None:
            continue
        v = catalog[t["id"]]
        assert t["family"] == v["family"] and t["effectiveMode"] == v["mode"], t["id"]
        for slot, value in t["colors"].items():
            assert value == (v["palette"].get(slot) or v["chrome"].get(slot)), (t["id"], slot)
        level = "none" if not any(t["bold"].values()) else "standard"
        for role, flag in t["bold"].items():
            assert flag == ("bold" in roles[level][role]), (t["id"], role)
    for c in load("fixtures/theme/invalid-inputs.json")["cases"]:
        try:
            ref.render(c["input"], 1 if ver == "v1" else 2)
        except ValueError as e:
            assert str(e).startswith("invalid_input"), c["id"]
        else:
            raise AssertionError("accepted " + c["id"])
        cnt += 1
    for rel in sorted((root / "fixtures/render/invalid").glob("*.json")):
        ok("generation-manifest", load(rel), False, rel.name)
    # pins, evidence, logs, errors
    ok("pins", load("fixtures/delivery/pins.draft.json"), True, "pins draft")
    assert all(i["status"] == "unverified" and i["version"] is None for i in load("fixtures/delivery/pins.draft.json")["items"])
    for rel in sorted((root / "fixtures/delivery/invalid").glob("*.json")):
        ok("pins", load(rel), False, rel.name)
    ok("host-evidence", load("fixtures/evidence/host-evidence.example.json"), True, "evidence")
    for rel in sorted((root / "fixtures/evidence/invalid").glob("*.json")):
        ok("host-evidence", load(rel), False, rel.name)
    for e in load("fixtures/logs/valid.json")["events"]:
        ok("log-event", e, True, e["event"])
        assert e["event"] in iface["logs"]["events"]
    for c in load("fixtures/logs/invalid.json")["events"]:
        ok("log-event", c["event"], False, c["id"])
    for e in load("fixtures/errors/valid.json")["errors"]:
        ok("review-error", e, True, e["error"])
        assert e["error"] in iface["errors"]["codes"] and iface["errors"]["codes"][e["error"]]["nextAction"] == e["nextAction"]
    ok("review-error", load("fixtures/errors/invalid-credential-in-message.json"), False, "credential in message")
    assert set(iface["errors"]["codes"]) == set(sch["review-error"]["properties"]["error"]["enum"])
    # diff and status goldens with real git
    repos = load("fixtures/diff/repos.json")["repos"]
    cases = load("fixtures/diff/cases.json")
    if shutil.which("git"):
        gitver = subprocess.run(["git", "--version"], capture_output=True, text=True).stdout
        tmp = Path(tempfile.mkdtemp())
        try:
            built = {}
            def get(name):
                if name not in built:
                    built[name] = ref.build_repo(tmp / name, repos[name])
                return built[name]
            for c in cases["diff"]:
                got = ref.diff_summary(get(c["repo"]), c["selector"])
                assert got == c["expect"], (c["id"], gitver)
                doc = dict(schemaVersion="aibox.review-diff/v1", selector=c["selector"], pager="delta", truncated=c.get("expectTruncated", False), **got)
                ok("diff-summary", doc, True, c["id"])
                if "maxBytes" in c:
                    size = len(ref._git(get(c["repo"]), "diff", "--no-ext-diff", c["selector"]["a"], c["selector"]["b"]).stdout)
                    assert size == c["rawDiffBytes"] and (size > c["maxBytes"]) == c["expectTruncated"], c["id"]
            for c in cases["status"]:
                got = ref.repo_status(get(c["repo"]))
                assert got == c["expect"], c["id"]
                ok("repo-status", dict(schemaVersion="aibox.review-repo-status/v1", **got), True, c["id"])
            # hostile entry builds and holds one marker per vector
            hostile = get("hostile")
            conf = (hostile / ".git/config").read_text()
            for key in ("pager", "external", "textconv", "fsmonitor", "hooksPath"):
                assert key.lower() in conf.lower() and "<MARKER>" in conf, key
            assert "<MARKER>" in (hostile / ".githooks/post-index-change").read_text()
            for name, repo_spec in repos.items():
                if name.startswith("hostile"):
                    assert repo_spec["markers"] and "<MARKER>" in json.dumps(repo_spec["ops"]), name
            # the repository denylist of pr fetch and the filter notice (RV-023, RV-024)
            for c in load("fixtures/diff/denylist.json")["cases"]:
                got = ref.repository_config_report(ref.repo_config_entries(get(c["repo"])))
                assert got == c["expect"], (c["id"], got)
                cnt += 1
            assert ref.repository_config_report([("global", "core.sshcommand", "ssh -i k"), ("local", "core.editor", "vim")]) == {"unsafeKeys": [], "filterDrivers": []}
            assert ref.repository_config_report([("worktree", "credential.helper", "!x")])["unsafeKeys"] == ["credential.helper"]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        raise AssertionError("git is required for the workspace-review diff goldens")
    # keys and collisions (RV-032)
    tw = TERMINAL_WORKSPACE_V2 / "fixtures"
    taken = {(b["table"], b["key"]) for b in load(tw / "keymap/default.json")}
    for v in load(tw / "keymap/variants.json"):
        taken |= {(b["table"], b["key"]) for b in v["bindings"]}
    for p in load(tw / "keymap/plugin-owned.json")["plugins"]:
        taken |= {tuple(b) for b in p["bindings"]}
    taken |= {(b["table"], b["key"]) for b in load(tw / "keymap/theme.json")}
    taken.add(("prefix", "L"))
    for line in load(tw / "render/tmux-default-bindings.json")["lines"]:
        p = line.split()
        if p[1] == "-T":
            taken.add((p[2], p[3].lstrip("\\")))
    keys = load("fixtures/keys/suggested.json")
    assert len({s["key"] for s in keys["snippets"]}) == len(keys["snippets"])
    for s in keys["snippets"]:
        assert (s["table"], s["key"]) not in taken, ("suggested key collides", s["key"])
        assert "display-popup -E" in s["command"] and s["command"].count("aibox-review") == 1
        cnt += 1
    for c in keys["collisionsInTools"]:
        assert c["status"] == "unverified" and c["check"] and c["mitigation"]
    assert iface["keys"]["aiboxBindings"] == [] and iface["keys"]["toolBindingsWritten"] == []
    # pr fetch uses the prefix of every git child (RV-012, RV-019); the profile hook sorts before the tmux one (RV-087); the pages agree
    gi = iface["tasks"]["gitInvocation"]
    pf = iface["tasks"]["prFetch"]["argv"]
    assert pf[: len(gi["argvPrefix"])] == gi["argvPrefix"] and pf[len(gi["argvPrefix"]): len(gi["argvPrefix"]) + len(gi["prFetchExtra"])] == gi["prFetchExtra"], "pr fetch argv"
    if ver != "v1":
        tail = pf[len(gi["argvPrefix"]) + len(gi["prFetchExtra"]):]
        assert tail[0] == "fetch" and tail[-1] == "+refs/pull/<N>/head:refs/aibox/review/pr/<N>" and tail[-2] == "<remote>" and tail[-3] == "--", "pr fetch tail"
        # B4, B5, m2: the flags that keep the fetch to one ref and no program
        for flag in ("--no-tags", "--no-recurse-submodules", "--no-write-fetch-head", "--no-auto-maintenance", "--no-write-commit-graph", "--no-prune", "--no-prune-tags", "--refmap="):
            assert flag in tail[:-3], flag
        for item in ("transfer.bundleURI=false", "fetch.bundleURI=", "remote.<remote>.followRemoteHEAD=never"):
            assert item in gi["prFetchExtra"], item
        assert "--submodule=short" in gi["diffFlags"] and gi["diffFlags"][-1] == "--end-of-options", "B2"
        assert "GIT_NO_LAZY_FETCH" in gi["environment"]["variables"], "B1"
        hz = load("fixtures/diff/hazards.json")["cases"]
        assert len({h["id"] for h in hz}) == len(hz), "unique hazard ids"
        for h in hz:
            assert h["negativeControl"] and h["protection"] and h["expect"] and set(h["requirements"]) and h["findings"], h["id"]
            if "error" in h["expect"]:
                assert h["expect"]["error"] in iface["errors"]["codes"], h["id"]
        assert {"B1", "B2", "B3", "B4", "B5", "M1", "M4", "M5", "m1", "m2", "m3", "m4", "m5", "m6", "m7"} <= {f for h in hz for f in h["findings"]}, "every finding has a hazard"
        assert {"R2-B1", "R2-B2", "R2-M2", "R2-M3", "R2-M4", "R2-M5", "R2-m2", "R2-m3", "R2-m4", "R2-m5", "R2-m6"} <= {f for h in hz for f in h["findings"]}, "every finding of round 2 has a hazard"
        assert "unsafe_ref_path" in iface["errors"]["codes"] and "--ignore-submodules=dirty" in gi["diffFlags"] and gi["statusFlags"] == ["--ignore-submodules=dirty"], "round 2"
        assert gi["argvPrefix"][-2:] == ["-c", "core.splitIndex=false"] and gi["environment"]["variables"]["GIT_NO_REPLACE_OBJECTS"], "round 2 prefix"
        for item in ("user.name=aibox-review", "user.email=aibox-review@localhost", "committer.name=aibox-review", "committer.email=aibox-review@localhost"):
            assert item in gi["prFetchExtra"], item
        assert iface["tasks"]["prFetch"]["order"][-1] == "git fetch" and "tasks.prFetch.pathChecks" in " ".join(iface["tasks"]["prFetch"]["order"]), "pr fetch order"
        cnt += len(hz)
    assert "GIT_SSH_COMMAND (decision D6)" in gi["environment"]["notPassed"]
    assert "/etc/profile.d/aibox-review.sh" < "/etc/profile.d/aibox-tmux.sh"
    assert iface["delivery"]["feature"]["profileHook"]["file"] == "/etc/profile.d/aibox-review.sh"
    assert load("fixtures/docs/required.json")["pages"] == iface["docs"]["pages"]
    assert not any("BROWSER" in x for x in iface["delivery"]["feature"]["profileHook"]["does"])
    assert "aibox-review open" not in " ".join(iface["executables"]["aibox-review"]["synopsis"])
    assert "busy" not in iface["errors"]["codes"] and iface["errors"]["codes"]["no_credential"]["nextAction"] == "use_web_fallback"
    assert redacted_ok(ref)
    # pins draft and delivery
    f = iface["delivery"]["feature"]
    assert f["id"] == "workspace/review" and f["dependsOn"] == [] and set(f["options"]) == {"version", "sshAliases"}
    assert "/etc/gitconfig" in f["installs"] and "/usr/local/lib/aibox/review/gh-dash" in f["installs"]
    # inventory
    inv = iface["v0Mapping"]["inventory"]
    ids_ = [r["id"] for r in inv]
    assert len(ids_) == len(set(ids_))
    req_text = (root / "requirements.md").read_text()
    req_ids = re.findall(r"^\| (RV-\d{3}) \|", req_text, re.M)
    assert len(req_ids) == len(set(req_ids)), "duplicate requirement"
    srcs = {s["path"]: s["blob"] for s in iface["v0Mapping"]["sources"]}
    for r in inv:
        assert r["disposition"] in ("preserved", "changed", "dropped", "new") and r["reason"].strip(), r["id"]
        assert set(r.get("requirements", [])) <= set(req_ids), r["id"]
        src = r["source"]
        if src.endswith("not present in v0"):
            assert r["disposition"] == "new", r["id"]
            continue
        assert src.startswith("origin/lts/v0:"), r["id"]
        for part in src[len("origin/lts/v0:"):].split("; "):
            path = part.split(":")[0]
            assert path in srcs, (r["id"], path)
            assert re.match(r"^[^:]+(:\d+(-\d+)?(,\d+(-\d+)?)*)?( \([A-Za-z_()\s]+\))?$", part), (r["id"], part)
    have = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--verify", "-q", "origin/lts/v0^{commit}"], capture_output=True, text=True)
    if have.returncode == 0:
        for path, blob in srcs.items():
            got = subprocess.run(["git", "-C", str(REPO), "rev-parse", f"origin/lts/v0:{path}"], capture_output=True, text=True).stdout.strip()
            assert got == blob, path
    # interfaces name only files that exist
    text = json.dumps(iface)
    for m in re.findall(r"(?:fixtures|schemas)/[A-Za-z0-9_./-]+\.(?:json|yml|schema\.json)", text):
        if "<" in m:
            continue
        assert (root / m).exists(), "interfaces.json names a missing file: " + m
    for m in re.findall(r"schemas/([a-z-]+)\.schema\.json", text):
        assert m in SCHEMAS, m
    # requirement and journey traceability
    jr = (root / "journeys.md").read_text()
    jr_ids = re.findall(r"^### (J-RV-\d{2}):", jr, re.M)
    kinds = dict(re.findall(r"^### (J-RV-\d{2}):.*\n\n- \*\*Kind:\*\* (\w+)\.", jr, re.M))
    assert len(jr_ids) == len(set(jr_ids)) and set(kinds) == set(jr_ids)
    cited = set()
    for line in req_text.splitlines():
        m = re.match(r"^\| (RV-\d{3}) \|", line)
        if m:
            refs = set(re.findall(r"J-RV-\d{2}", line.split("|")[-2]))
            assert refs and refs <= set(jr_ids), m.group(1)
            cited |= refs
    assert cited == set(jr_ids), sorted(set(jr_ids) - cited)
    for m in re.finditer(r"^### (J-RV-\d{2}):.*?\n- \*\*Covers:\*\* ([^\n]*)\.\n", jr, re.M | re.S):
        assert set(re.findall(r"RV-\d{3}", m.group(2))) <= set(req_ids), m.group(1)
    # every RV- or J-RV id mentioned anywhere exists
    for name in ("requirements.md", "overview.md", "journeys.md", "interfaces.json", "fixtures/delivery/pins.draft.json", "SPEC.toml") + (("fixtures/diff/hazards.json",) if ver != "v1" else ()):
        t = (root / name).read_text()
        for m in set(re.findall(r"\bRV-\d{3}\b", t)):
            assert m in req_ids, (name, m)
        for m in set(re.findall(r"J-RV-\d{2}", t)):
            assert m in jr_ids, (name, m)
    # the Q markers name questions that exist
    for m in set(re.findall(r"\(Q(\d+)[,)]|\bQ(\d+)\b", req_text)):
        n = int(m[0] or m[1])
        assert f"Q{n}" in iface["ownerQuestions"]["questions"], n
    offline = [k for k, v in kinds.items() if v == "offline"]
    host = [k for k, v in kinds.items() if v == "host"]
    print(f"Workspace-review@{ver} contracts passed: {len(req_ids)} requirements, {len(jr_ids)} journeys ({len(offline)} offline, {len(host)} host), {len(sch)} schemas, {cnt} fixture checks, {len(inv)} v0 inventory rows.")
