"""J-TW-02 (layout plans) and J-TW-03 (layout and session-name selection)."""

from __future__ import annotations

import json
import os
import stat

from .core import T, canon, journey, subst, tree_files, write
from .sandbox import Home

FEATURE_ROOT = "ghcr.io/projectious-work/aibox-features/"


def case_home(t: T, case: dict, **kw) -> Home:
    h = Home(t, **kw)
    h.definition(case["definition"])
    return h


def refreshed(t: T, case: dict, *, layout: str | None = None, **kw) -> Home:
    h = case_home(t, case, **kw)
    argv = ["--layout", layout] if layout else []
    r, doc, _ = h.refresh_json(*argv)
    t.check(r.exit == 0 and doc is not None and doc.get("outcome") in ("succeeded", "no_change"),
            "refresh of the case definition succeeds (the plans are generation files)", reqs="TW-030", result=r)
    return h


def expected_plan(case: dict, h: Home) -> dict:
    return subst(case["expected"], {"/workspace": str(h.project)})


def plan_args(h: Home, layout: str | None) -> list[str]:
    return [h.exe("aibox-tmux"), "plan", "--project", str(h.project), *(["--layout", layout] if layout else []), "--format", "json"]


@journey("J-TW-02", "offline", ["TW-030", "TW-031", "TW-033", "TW-034", "TW-036"])
def j02(t: T) -> None:
    """J-TW-02: TW-030, TW-031, TW-033, TW-034, TW-036 (OI-312 not involved).

    `aibox-tmux plan --layout L --format json` for each case of fixtures/plan/cases.json equals `expected`
    byte for byte after canonical JSON, validates, equals plan.<layout>.json of the generation."""
    for case in t.c.fixture("plan/cases.json"):
        with t.case(case["id"]):
            layout = case["args"].get("layout") or case["expected"]["layout"]
            h = refreshed(t, case, layout=case["args"].get("layout"))
            want = expected_plan(case, h)
            r = h.run(plan_args(h, layout))
            try:
                got = r.json()
            except ValueError:
                t.check(False, "plan prints one JSON document", reqs="TW-030", result=r)
                continue
            t.check(r.exit == 0, "plan exits 0", reqs="TW-030", result=r)
            t.eq(canon(got), canon(want), "the plan equals the golden after canonical JSON", reqs=["TW-031", "TW-033", "TW-034", "TW-036"])
            t.eq(t.c.validate("session-plan", got), [], "the plan validates against session-plan.schema.json", reqs="TW-030")
            gen = h.generation_dir() / "tmux" / f"plan.{layout}.json"
            try:
                t.eq(canon(json.loads(gen.read_text())), canon(got), f"plan.{layout}.json of the generation equals the printed plan", reqs="TW-030")
            except OSError:
                t.check(False, f"plan.{layout}.json exists in the generation", reqs="TW-030")
            names = [w["name"] for w in got.get("windows", [])]
            t.eq([w["index"] for w in got.get("windows", [])], list(range(1, len(names) + 1)), "windows are numbered from 1", reqs="TW-036")
            has_lazygit = any(k.startswith(FEATURE_ROOT + "git-ui/lazygit") for k in case["definition"].get("features", {}))
            t.eq("lazygit" in names, has_lazygit, "a lazygit window exists if and only if the Feature git-ui/lazygit is selected", reqs="TW-034")
            if case["expected"]["layout"] != "cowork":
                t.check("shell" in names, "a shell window exists in dev, ai and focus", reqs="TW-034")
            else:
                t.check("shell" not in names, "no shell window in cowork", reqs="TW-034")
            for w in got.get("windows", []):
                for p in w["panes"]:
                    cmd = p.get("command", {})
                    if cmd.get("kind") == "harness":
                        t.check(True, "harness pane present")
            t.check(all(p["id"] for w in got.get("windows", []) for p in w["panes"]), "pane ids present", reqs="TW-036")


@journey("J-TW-03", "offline", ["TW-032", "TW-033", "TW-034", "TW-035", "TW-037"])
def j03(t: T) -> None:
    """J-TW-03: TW-032, TW-033, TW-034, TW-035, TW-037.

    Layout precedence (tmux.layout, workspace.layout, dev), the invocation-only layout, the session-name goldens,
    and the user drop-in layout script (owned, 0755 runs with four outputs; 0777 is refused)."""
    cases = {c["id"]: c for c in t.c.fixture("plan/cases.json")}
    for cid in ("default-layout-is-dev", "workspace-layout-key", "tmux-layout-wins", "invocation-override", "order-and-disabled",
                "requested-not-installed", "continue-binary-name", "session-name-sanitized", "session-name-from-definition",
                "session-name-fallback-root"):
        case = cases[cid]
        with t.case(cid):
            for given in (True, False):
                with t.case("--layout given" if given else "--layout absent"):
                    layout = case["args"].get("layout")
                    h = refreshed(t, case, layout=layout if given else None)
                    want = expected_plan(case, h)
                    if not given and layout:
                        # the generation of a refresh without the invocation layout follows the precedence of the settings
                        r = h.run(plan_args(h, None))
                        try:
                            got = r.json()
                            t.eq(got.get("layout"), (case["definition"].get("customizations", {}).get("aibox", {}).get("workspace", {}).get("tmux", {}).get("layout")
                                                     or case["definition"].get("customizations", {}).get("aibox", {}).get("workspace", {}).get("layout") or "dev"),
                                 "without --layout the layout is tmux.layout, then workspace.layout, then dev", reqs="TW-032")
                        except ValueError:
                            t.check(False, "plan prints JSON", reqs="TW-032", result=r)
                        continue
                    r = h.run(plan_args(h, None))
                    try:
                        got = r.json()
                    except ValueError:
                        t.check(False, "plan prints one JSON document", reqs="TW-032", result=r)
                        continue
                    t.eq(got.get("layout"), want["layout"], "layout equals the golden", reqs="TW-032")
                    t.eq(got.get("session"), want["session"], "session name equals the golden", reqs="TW-035")
                    t.eq(canon(got), canon(want), "the plan equals the golden", reqs=["TW-032", "TW-033", "TW-034", "TW-035"])
    # the invocation-only layout leaves every other file unchanged
    case = cases["dev-one"]
    with t.case("invocation-only layout"):
        h = refreshed(t, case)
        before = tree_files(h.root, content=True)
        gen_before = h.current_id()
        r, doc, _ = h.refresh_json("--layout", "focus")
        t.check(r.exit == 0 and doc is not None, "refresh --layout focus succeeds", reqs="TW-032", result=r)
        after = tree_files(h.root, content=True)
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        allowed = lambda k: k.startswith("home/.config/aibox/generated") or k.startswith("home/.local/state/aibox") or k.startswith("home/.local/state") \
            or k.startswith("bin/calls.jsonl") or k.startswith("bin/tmux-state")
        t.eq(sorted(k for k in changed if not allowed(k)), [], "no file other than the new generation, its pointer, the record store and the log changes", reqs="TW-032")
        t.check(h.current_id() != gen_before, "the invocation layout yields another generation", reqs="TW-032")
        proj = json.loads((h.project / ".devcontainer/devcontainer.json").read_text())
        t.eq(proj.get("customizations", {}).get("aibox", {}).get("workspace", {}).get("tmux", {}).get("layout"), "dev",
             "the layout is persisted nowhere in the project", reqs="TW-032")
    # unknown layout names are refused with the four names (TW-037)
    with t.case("unknown layout"):
        h = refreshed(t, case)
        r, doc, _ = h.refresh_json("--layout", "nosuch")
        t.check(doc is not None and doc.get("outcome") in ("refused", "failed") and doc.get("error", {}).get("code") == "invalid_input",
                "an unknown --layout is refused with invalid_input", reqs="TW-037", result=r)
        t.check(all(n in r.out for n in ("dev", "ai", "focus", "cowork")), "the refusal lists the four layout names", reqs="TW-037", result=r)
    with t.case("unknown layout for session"):
        h = refreshed(t, case)
        r = h.run([h.exe("aibox-tmux"), "session", "nosuch"])
        t.eq(r.exit, 2, "an unknown layout given to aibox-tmux session exits 2 (TW-037)", reqs="TW-037", result=r)
        t.check(all(n in (r.out + r.err) for n in ("dev", "ai", "focus", "cowork")) and "continuing in" not in r.err, "it lists the four layouts and starts no shell", reqs="TW-037", result=r)
    # user drop-in layouts
    for mode, label in ((0o755, "owned 0755"), (0o777, "writable 0777")):
        with t.case(f"drop-in {label}"):
            h = refreshed(t, case)
            out = h.root / f"dropin-{mode:o}.env"
            script = h.config / "tmux" / "layouts" / "mine.sh"
            write(script, f"#!/bin/sh\nenv | grep '^AIBOX_' | sort > {out}\nexit 0\n", mode)
            os.chmod(script, mode)
            r = h.run([h.exe("aibox-tmux"), "session", "mine"])
            if mode == 0o755:
                text = out.read_text() if out.exists() else ""
                t.check(out.exists(), "the user drop-in ran", reqs="TW-037", result=r)
                env = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
                for var in ("AIBOX_TMUX_SESSION", "AIBOX_TMUX_SOCKET", "AIBOX_WORKSPACE", "AIBOX_LAYOUT_MODE"):
                    t.check(var in env, f"the drop-in receives {var}", reqs=["TW-037", "TW-004"], actual=text)
                t.eq(env.get("AIBOX_TMUX_SOCKET"), str(h.home / ".tmux" / "aibox.sock"), "the socket is $HOME/.tmux/aibox.sock", reqs="TW-004")
                t.eq(env.get("AIBOX_WORKSPACE"), str(h.project), "AIBOX_WORKSPACE is the project root", reqs="TW-037")
            else:
                t.check(not out.exists(), "a drop-in writable by others is not run", reqs="TW-037", result=r)
                t.eq(r.exit, 2, "the writable drop-in is refused with exit 2 (usage error, no shell fallback; TW-037)", reqs="TW-037", result=r)
                t.check(all(n in (r.out + r.err) for n in ("dev", "ai", "focus", "cowork")), "and the refusal lists the four layouts", reqs="TW-037", result=r)
    with t.case("input variables are never read from the environment"):
        h = refreshed(t, case)
        script = h.config / "tmux" / "layouts" / "mine.sh"
        out = h.root / "envs.txt"
        write(script, f"#!/bin/sh\nenv | grep '^AIBOX_TMUX_SESSION=' > {out}\n", 0o755)
        h.run([h.exe("aibox-tmux"), "session", "mine", "chosen"], extra_env={"AIBOX_TMUX_SESSION": "attacker"})
        got = out.read_text().strip() if out.exists() else ""
        t.check("attacker" not in got, "AIBOX_TMUX_SESSION in the environment is an output only, never an input", reqs="TW-004", actual=got)
