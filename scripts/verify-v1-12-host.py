#!/usr/bin/env python3
"""V1-12 host gate: journeys J-TH-30 to J-TH-36 of workspace-theme@v1 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-12-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-TH-31 ...] [--allow-root] [--registry-image IMAGE] [--human-evidence FILE]
    python3 scripts/verify-v1-12-host.py --selftest

It reuses the plumbing of scripts/verify-v1-11-host.py (recorded docker calls, ledger and ownership-proved cleanup, the
test registry, the Dev Container CLI, the driver tmux server) and adds the theme journeys. Rules that carry over:
  * everything it creates is in a ledger; cleanup removes only what the ledger names and proves it owns; no forced or pruning call;
  * out/<journey>.json is one evidence document per journey, validated against docs/specs/workspace-theme/v1/schemas/host-evidence.schema.json
    (booleans, counts and digests only) and scanned for canaries; host-run.json lists every journey with its checks;
  * a check that did not run is a failed check, never a pass; a journey without a single check is a failure ("noCheckRan");
  * on a failed check the diagnostics (the command, its exit status and the first 2000 characters of its output) go to
    OUT/diagnostics/<journey>.txt, never into the evidence;
  * J-TH-33 and J-TH-34 need a human at a real terminal and a real font: without --human-evidence FILE they fail with "needs human".
    The file is {"terminals": [{"id": "ghostty"|"xterm", "version": "..."}], "results": {name: bool}}.

  * the shell checks run on a pty (`script -qec`): the theme init acts only in an interactive shell with a terminal, so a probe
    without one would pass or fail for the wrong reason;
  * a step of a journey that this run does not make is a named gap in host-run.json (`missingInputs`, "gap:J-TH-nn:..."), never a pass:
    J-TH-31: that lnav loads the generated theme and the precedence of a user ui.theme (premise U2), that Yazi reads the generated directory
    and ignores a yazi.toml of ~/.config/yazi (premise U1), that a Yazi and an lnav started after the change show the new colours; J-TH-36: the
    host `aibox attach` itself (it needs a V1-08 policy file); the delegated `docker exec -it CONTAINER bash` of LC-147 is run.
    A journey whose checks all pass but that has a gap is `incomplete` in host-run.json (its evidence document carries `journeyComplete: false`)
    and the run exits 1: a host run cannot exit 0 until those steps are made;
  * the facts are named after what they check (`yaziConfigHomeExportedToGenerated` reads the variable with printenv; `lnavFunctionAndThemeFilePresent`
    looks at a function and a file only; `openShellFollowsAtNextPrompt` reads AIBOX_THEME_ID in one shell that stays open across the change);
  * --selftest runs every journey against a stand-in for a correct product (it must pass) and against 21 variants with one defect each
    (the check that belongs to the defect must fail). The stand-in models the real server (a call is cut short when the input ends early) and
    root-owned markers. It claims nothing about a product: scripts/verify-v1-12-host-rig.py runs the same journey methods against the real
    release binaries in a Podman container, and no run on a Docker host has been made.

Exit status: 0 every selected journey passed; 1 a journey failed or is incomplete; 2 usage, refusal or infrastructure error.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

_here = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_v1_11_host", _here / "verify-v1-11-host.py")
v11 = importlib.util.module_from_spec(_spec)
sys.modules["verify_v1_11_host"] = v11
_spec.loader.exec_module(v11)

REPO = v11.REPO
SPEC = REPO / "docs/specs/workspace-theme/v1"
TW_SPEC = REPO / "docs/specs/terminal-workspace/v3"
ALL_JOURNEYS = ["J-TH-30", "J-TH-31", "J-TH-32", "J-TH-33", "J-TH-34", "J-TH-35", "J-TH-36"]
FEATURE_IDS = ["workspace/runtime", "workspace/terminal", "workspace/theme", "ai/claude", "node/node", "ai/codex", "git-ui/lazygit"]
HUMAN_REQUIRED = {"J-TH-33": ["legibleStatusLine", "legibleSelection", "legibleGitStates", "legiblePrompt", "legibleFileTypes", "distinguishableByDecoration"],
                  "J-TH-34": ["shapeAsDocumented", "legibleWithoutNerdFont"]}
DOCUMENTED = {"theme": "projectious", "mode": "dark", "variant": "deep", "prompt": "powerline-pastel"}
FEATURES = {"workspace/runtime": {}, "workspace/terminal": {}, "workspace/theme": {}, "ai/claude": {}, "node/node": {}, "ai/codex": {}, "git-ui/lazygit": {}}


def load_human(path: str | None, jid: str) -> tuple[dict | None, list[str]]:
    if not path:
        return None, ["no --human-evidence"]
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        return None, [f"unreadable human evidence: {exc}"]
    if not isinstance(doc, dict) or set(doc) - {"terminals", "results"}:
        return None, ["human evidence holds members other than terminals and results"]
    res = doc.get("results", {})
    probs = [f"{k} is not true" for k in HUMAN_REQUIRED[jid] if res.get(k) is not True]
    allowed = {n for names in HUMAN_REQUIRED.values() for n in names}
    probs += [f"unexpected result {k}" for k, v in res.items() if k not in allowed or not isinstance(v, bool)]
    if jid == "J-TH-33" and not [t for t in doc.get("terminals", []) if t.get("id") in ("ghostty", "xterm")]:
        probs.append("no terminal (ghostty or xterm) is named")
    return doc, probs


def evidence_document(ev, jid: str, commit: str, tmux_version: str | None, human: dict | None) -> dict:
    j = ev.journeys.get(jid, {"checks": []})
    results = {c["id"]: c["ok"] for c in j["checks"]} or {"noCheckRan": False}
    if j.get("result") == "incomplete":  # an open gap is not a pass: the evidence says so in a result that is false
        results["journeyComplete"] = False
    if human:
        mine = set(HUMAN_REQUIRED.get(jid, []))
        results.update({k: v for k, v in human.get("results", {}).items() if k in mine and k not in results})
    doc = {"schemaVersion": "aibox.workspace-theme-evidence/v1", "journey": jid, "commit": commit,
           "host": {"os": "linux", "arch": "amd64", "engine": "docker", "tmuxVersion": tmux_version or "0.0", "disposable": True}, "results": results}
    terms = [t for t in (human or {}).get("terminals", []) if t.get("id") in ("ghostty", "xterm")]
    if terms and jid in HUMAN_REQUIRED and jid == "J-TH-33":
        doc["terminal"] = {"id": terms[0]["id"], "version": str(terms[0].get("version", ""))[:32]}
    if ev.counts.get(jid):
        doc["counts"] = ev.counts[jid]
    return doc


def schema_errors(doc: dict) -> list[str]:
    return v11.schema_errors(doc, json.loads((SPEC / "schemas/host-evidence.schema.json").read_text()))


def run_document(ev, commit: str, selected: list[str]) -> dict:
    journeys = []
    for jid in ALL_JOURNEYS:
        journeys.append(ev.journeys[jid] if jid in ev.journeys else {"id": jid, "result": "not_run" if jid not in selected else "fail", "checks": []})
    return {"schemaVersion": "aibox.workspace-theme-host-run/v1", "commit": commit, "journeys": journeys, "missingInputs": sorted(ev.missing), "cleanup": ev.cleanup}


def _tw11_schema():
    """The validator of the V1-11 suite: oneOf, propertyNames and a $ref to another file by $id (the V1-10 one of the V1-11 host script has none)."""
    if str(REPO / "tests/acceptance/v1-11") not in sys.path:
        sys.path.insert(0, str(REPO / "tests/acceptance/v1-11"))
    from tw11 import schema as jschema  # noqa: PLC0415
    return jschema


def result_errors(doc: dict) -> list[str]:
    """A refresh result against local-operation-result.schema.json, which applies operation-core@v1 operation-result.schema.json."""
    return _tw11_schema().validate(doc, json.loads((TW_SPEC / "schemas/local-operation-result.schema.json").read_text()), REPO)


def status_errors(doc: dict) -> list[str]:
    return _tw11_schema().validate(doc, json.loads((SPEC / "schemas/theme-status.schema.json").read_text()), REPO)


class ThemeHost(v11.Host):
    """The theme journeys on the container of the V1-11 host (an example project with the three workspace Features)."""

    diag_dir: Path | None = None

    # -- plumbing
    def diag(self, jid: str, text: str) -> None:
        if self.diag_dir:
            self.diag_dir.mkdir(parents=True, exist_ok=True)
            with open(self.diag_dir / f"{jid}.txt", "a") as fh:
                fh.write(text[:2000] + "\n---\n")

    def check(self, jid: str, cid: str, ok: bool, why: str = "", **counts) -> bool:
        self.ev.check(jid, cid, ok, **counts)
        if not ok:
            self.diag(jid, f"FAILED {cid}: {why}")
        return ok

    def sh(self, jid: str, name: str, cmd: str, **kw) -> tuple[int, str]:
        cp = self.probe(name, cmd, **kw)
        out = cp.stdout.decode(errors="replace")
        self.diag_last = (name, cp.returncode, out)
        return cp.returncode, out.strip()

    def runtime_bins(self) -> Path:
        """As V1-11, plus aibox-theme (the Feature workspace/theme installs it)."""
        d = super().runtime_bins()
        if "AIBOX_FAKE_STATE" not in self.rec.fixed_env:
            for arch in ("amd64", "arm64"):
                out = d / f"aibox-theme-linux-{arch}"
                if not out.exists():
                    cp = self.rec.run(["go", "build", "-trimpath", "-buildvcs=false", "-ldflags", "-s -w -buildid=", "-o", str(out), "./cmd/aibox-theme"],
                                      cwd=REPO, timeout=900, extra_env={"CGO_ENABLED": "0", "GOOS": "linux", "GOARCH": arch})
                    if cp.returncode != 0:
                        raise v11.Infrastructure(f"building aibox-theme for linux/{arch} failed")
        return d

    def ensure_publish(self) -> bool:
        if self.published:
            return True
        if not self.terminal_present:
            return False
        self.start_registry()
        self.published = bool(self.publisher(self.registry, FEATURE_IDS))
        return self.published

    def theme_container(self, workspace: dict | None = None, features: dict | None = None) -> bool:
        if self.cid and workspace is None and features is None:
            return True
        if not self.ensure_publish():
            return False
        p = self.project_dir("theme", features or FEATURES, {"harnesses": {"order": ["claude", "codex"]}, "workspace": {**(workspace or DOCUMENTED), "tmux": {"layout": "dev"}}})
        return self.up(p)

    def theme_status(self, jid: str, label: str) -> dict | None:
        rc, out = self.sh(jid, f"status_{label}", "aibox-theme status --format json")
        try:
            return json.loads(out)
        except ValueError:
            self.diag(jid, f"status {label}: not JSON (exit {rc}): {out}")
            return None

    def normal(self, doc: dict | None) -> dict | None:
        """TW-200: equal in every member except actors.initiator, requestId and evidence."""
        if not doc:
            return None
        d = json.loads(json.dumps(doc))
        d.pop("requestId", None)
        d.pop("evidence", None)
        (d.get("actors") or {}).pop("initiator", None)
        d.get("target", {}).pop("workspaceRoot", None)
        return d

    def project_colours(self, vid: str) -> set[str]:
        v = next(x for x in json.loads((SPEC / "catalog/themes.json").read_text())["variants"] if x["id"] == vid)
        return {c for c in {**v["palette"], **v["chrome"]}.values() if isinstance(c, str) and c.startswith("#")}

    # -- shells on a terminal and the recovery entry
    # init.sh acts only in an interactive shell with a terminal on standard input and output, so a probe of the shell runs in a pty
    # (`script -qec`, the V1-11 attach probe does the same). AIBOX_TMUX_AUTOSTART=0 keeps the login hook from starting a tmux session
    # in the probe; the export of YAZI_CONFIG_HOME (TW-291) happens before that opt-out matters.
    def pty_cmd(self, inner: str, env: str = "AIBOX_TMUX_AUTOSTART=0") -> str:
        return f"script -qec {shlex.quote(f'env {env} {inner}')} /dev/null"

    def pty(self, jid: str, name: str, inner: str, env: str = "AIBOX_TMUX_AUTOSTART=0", **kw) -> tuple[int, str]:
        rc, out = self.sh(jid, name, self.pty_cmd(inner, env), **kw)
        return rc, out.replace("\r", "")

    @staticmethod
    def marked(text: str) -> str | None:
        m = re.search(r"<<(.*?)>>", text, re.S)
        return m.group(1) if m else None

    def as_root(self, jid: str, name: str, cmd: str) -> tuple[int, str]:
        """The markers of the Features belong to root and the example image installs no sudo: a step on them runs as the container's root
        (`docker exec --user root`), never as the user with a fallback that would silently change nothing."""
        cp = self.probe(name, cmd, user="root")
        out = cp.stdout.decode(errors="replace")
        self.diag_last = (name, cp.returncode, out)
        return cp.returncode, out.strip()

    def gap(self, jid: str, what: str) -> None:
        """A step of the journey that this run does not make: named in host-run.json and on stderr. A journey with an open gap is `incomplete`
        (never `pass`) and the run does not exit 0 (F2 of the round 2 verification); a gap is closed only by making the step."""
        item = f"gap:{jid}:{what}"
        if item not in self.ev.missing:
            self.ev.missing.append(item)
        self.gaps.setdefault(jid, [])
        if what not in self.gaps[jid]:
            self.gaps[jid].append(what)
        print(f"{jid}: not checked: {what}", file=sys.stderr)

    gaps: dict = {}

    def pane_ids(self) -> list[str]:
        """Pane id and process id of every pane of the server: a killed and recreated pane has another pair."""
        return sorted(self.inner("pane_ids", "list-panes -a -F '#{pane_id}|#{pane_pid}'").splitlines())

    def digest(self, jid: str) -> str | None:
        try:
            return json.loads(self.out("inspect", f"aibox inspect --project {shlex.quote(self.wd)} --format json")).get("inputDigest")
        except ValueError:
            self.diag(jid, "inspect: not JSON")
            return None

    def open_shell(self, name: str) -> str | None:
        """An interactive bash in a window of the inner tmux server (a pane of the workspace: TMUX is set, so the bashrc block sources the init).
        Returns the pane id."""
        pid = self.inner(f"open_start_{name}", f"new-window -d -P -F '#{{pane_id}}' -n {name} bash")
        v11.pause(2)
        return pid if re.fullmatch(r"%\d+", pid or "") else None

    def open_shell_id(self, label: str, pane: str, fresh_prompt: bool) -> str | None:
        """AIBOX_THEME_ID as the open shell itself reports it. The init re-reads the generation at each prompt, so a shell that was open during a change
        shows the new value after its next prompt: with `fresh_prompt` an empty line is entered first."""
        typed = shlex.quote("echo ID=[$AIBOX_THEME_ID]")
        pre = f"tmux -S {v11.SOCK} send-keys -t {pane} Enter; sleep 1; " if fresh_prompt else ""
        text = self.out(f"open_read_{label}", f"{pre}tmux -S {v11.SOCK} send-keys -t {pane} {typed} Enter; sleep 1; tmux -S {v11.SOCK} capture-pane -p -t {pane}")
        found = re.findall(r"ID=\[([^\]$]*)\]", text)  # the echoed command holds a literal $, the output does not
        return found[-1] if found else None

    def attach(self, jid: str, label: str, script: str) -> str:
        """The recovery entry as LC-147 defines it: the delegated `docker exec -it CONTAINER bash`, on a pty, with `script` typed into it.
        The host `aibox attach` itself needs a policy file and the labels of an aibox-managed container (V1-08); this run starts the
        container with the Dev Container CLI, so it runs the command that `aibox attach` delegates to and records the gap."""
        if self.rec.inproc:
            cp = self.docker("exec", "-it", self.cid, "bash", stdin=(f": attach_{label}\n" + script).encode(), timeout=90)
            return cp.stdout.decode(errors="replace").replace("\r", "")
        cp = self.rec.run(["script", "-qec", f"docker exec -it {self.cid} bash", "/dev/null"], stdin=script.encode(), timeout=120)
        return cp.stdout.decode(errors="replace").replace("\r", "")

    def mcp_refresh(self, jid: str, label: str, digest: str | None = "sha256:" + "0" * 64, scope: str = "tmux") -> dict | None:
        """refresh_workspace needs the digest of an inspection (TW-191); without it the server answers -32602 and nothing is compared."""
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "aibox-v112-host", "version": "1"}}}
        args = {"requestId": f"host-{label}", "projectRoot": self.wd, "scope": scope}
        if digest:
            args["expectedInputDigest"] = digest
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "refresh_workspace", "arguments": args}}
        payload = "\n".join([json.dumps(init), json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}), json.dumps(call)]) + "\n"
        # The server ends a call that is still running when its input ends (-32603 "the server is shutting down", 18 of 20 calls in the round 2
        # check): the input stays open until the reply with id 2 has arrived (or 30 seconds have passed), and only then ends.
        keep_open = ('payload=$(cat); out=$(mktemp); { printf "%s\\n" "$payload"; n=0; '
                     'until grep -Eq \'"id": ?2[,}]\' "$out" 2>/dev/null || [ "$n" -ge 300 ]; do sleep 0.1; n=$((n+1)); done; } '
                     '| aibox mcp serve --context local > "$out"; cat "$out"; rm -f "$out"')
        rc, out = self.sh(jid, f"mcp_{label}", keep_open, stdin=payload.encode(), timeout=180)
        for ln in out.splitlines():
            try:
                msg = json.loads(ln)
            except ValueError:
                continue
            if msg.get("id") == 2:
                return msg
        self.diag(jid, f"mcp {label}: no reply (exit {rc}): {out}")
        return None

    @staticmethod
    def structured(msg: dict | None) -> dict | None:
        return ((msg or {}).get("result") or {}).get("structuredContent")

    SURFACES_LIVE = None

    def live_states(self) -> dict:
        return {k: v["state"] for k, v in json.loads((SPEC / "fixtures/status/live.json").read_text())["surfaces"].items()}

    # -- J-TH-30
    def j30(self):
        J = "J-TH-30"
        if not self.theme_container():
            self.ev.need(J, "a built container with the three workspace Features", "containerUp")
            return
        r1 = self.refresh()
        self.check(J, "refreshSucceeds", bool(r1) and r1.get("outcome") in ("succeeded", "no_change"), json.dumps(r1)[:500])
        self.check(J, "refreshResultValidates", bool(r1) and not result_errors(r1), json.dumps(result_errors(r1) if r1 else None)[:500])
        dig = self.digest(J)
        m = self.mcp_refresh(J, "twin", dig)
        sr = self.structured(m)
        r2 = self.refresh("--scope", "tmux", "--expected-input-digest", dig or "")
        self.check(J, "cliMcpEqual", bool(sr) and bool(r2) and self.normal(sr) == self.normal(r2), f"{self.normal(sr)} != {self.normal(r2)}")
        # the running workspace: attach through the driver terminal, then read the effective options and the status
        self.kill_driver()
        started = self.drive("theme", "aibox-tmux session", cols=140, rows=40) and self.wait_inner()
        self.check(J, "workspaceStarted", started)
        st = self.theme_status(J, "after")
        self.check(J, "statusValidates", bool(st) and not status_errors(st), json.dumps(status_errors(st) if st else None)[:500])
        self.check(J, "rebuildTruthful", bool(st) and bool(r1) and st["rebuildRequired"] is False and (r1.get("data") or {}).get("rebuildRequired") is False, json.dumps(st)[:300])
        want = self.live_states()
        self.check(J, "statusSurfacesAsDocumented", bool(st) and {k: v["state"] for k, v in st["surfaces"].items()} == want, f"{(st or {}).get('surfaces')} vs {want}")
        self.check(J, "selectionIsDocumentedChoice", bool(st) and (st.get("selection") or {}).get("id") == "projectious-deep", json.dumps((st or {}).get("selection")))
        colours = {c.upper() for c in self.project_colours("projectious-deep")}
        opts = self.inner("style_of_status", "show-options -gv status-style")
        live = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", opts)}
        self.check(J, "paletteVisible", bool(live) and live <= colours, f"status-style {opts!r} not within the colours of projectious-deep")
        pane_style = self.inner("pane_border", "show-options -gv pane-active-border-style")
        pl = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", pane_style)}
        self.check(J, "paneColoursFromPalette", bool(pl) and pl <= colours, pane_style)
        rc, out = self.pty(J, "starship_cfg", "bash -lic 'printf \"<<%s>>\" \"$STARSHIP_CONFIG\"'")
        sc = self.marked(out) or ""
        self.check(J, "starshipConfigIsGenerated", sc.endswith("/generated/current/theme/starship.toml"), out[-300:])
        rc, themed = self.pty(J, "prompt_themed", f"bash -c 'cd {shlex.quote(self.wd)} && STARSHIP_CONFIG={shlex.quote(sc or '/nonexistent')} starship prompt --terminal-width 120 2>&1'")
        rc, plain = self.pty(J, "prompt_plain", f"bash -c 'cd {shlex.quote(self.wd)} && STARSHIP_CONFIG=/nonexistent starship prompt --terminal-width 120 2>&1'")
        self.check(J, "promptChanged", bool(sc) and bool(themed) and themed != plain and "\ue0b0" in themed, f"themed={themed!r}")
        rc, envs = self.pty(J, "env_sh", "bash -lic 'printf \"<<%s>>\" \"${FZF_DEFAULT_OPTS:+fzf}${EZA_COLORS:+eza}\"'")
        self.check(J, "fzfEzaColoured", self.marked(envs) == "fzfeza", envs[-200:])
        self.check(J, "keymapHasChooser", "aibox-theme menu" in self.inner("keys_theme", "list-keys -T prefix"))
        self.kill_driver()

    # -- J-TH-31
    def j31(self):
        J = "J-TH-31"
        if not self.theme_container():
            self.ev.need(J, "a built container", "containerUp")
            return
        self.refresh()
        self.kill_driver()
        self.drive("theme31", "aibox-tmux session", cols=140, rows=40)
        self.wait_inner()
        old = self.inner("old_status_style", "show-options -gv status-style")
        rc, p_old = self.pty(J, "prompt_before", f"bash -lic 'cd {shlex.quote(self.wd)} && starship prompt --terminal-width 120 2>&1'")
        # a running Yazi and lnav
        self.probe("start_tools", f"tmux -S {v11.SOCK} new-window -d -n yz 'yazi' ; tmux -S {v11.SOCK} new-window -d -n ln 'lnav /dev/null'")
        v11.pause(2)
        shell_pane = self.open_shell("open31")
        id_before = self.open_shell_id("before", shell_pane, False) if shell_pane else None
        panes_before = self.pane_ids()
        self.set_settings(self.project, {"harnesses": {"order": ["claude", "codex"]}, "workspace": {"theme": "gruvbox", "mode": "dark", "prompt": "minimal", "tmux": {"layout": "dev"}}})
        r = self.refresh()
        self.check(J, "refreshSucceeds", bool(r) and r.get("outcome") == "succeeded", json.dumps(r)[:400])
        self.check(J, "rebuildNotRequired", bool(r) and (r.get("data") or {}).get("rebuildRequired") is False)
        new = self.inner("new_status_style", "show-options -gv status-style")
        self.check(J, "tmuxRecolouredAtOnce", bool(new) and new != old, f"{old!r} -> {new!r}")
        panes_after = self.pane_ids()
        self.check(J, "noPaneKilled", bool(panes_before) and panes_after == panes_before, f"{panes_before} -> {panes_after}", panes=len(panes_before))
        st = self.theme_status(J, "after")
        self.check(J, "statusReportedLiveAndNextPrompt", bool(st) and st["surfaces"]["tmux"]["state"] == "live" and st["surfaces"]["shell"]["state"] == "next_prompt", json.dumps(st)[:300] if st else "")
        rc, p_new = self.pty(J, "prompt_after", f"bash -lic 'cd {shlex.quote(self.wd)} && starship prompt --terminal-width 120 2>&1'")
        self.check(J, "newLoginShellPromptDiffers", bool(p_old) and bool(p_new) and p_old != p_new, f"{p_old!r} -> {p_new!r}")
        # the shell that was open during the change (J-TH-31 asks for it): it follows at its next prompt, without a restart
        id_after = self.open_shell_id("after", shell_pane, True) if shell_pane else None
        self.check(J, "openShellFollowsAtNextPrompt", bool(id_before) and bool(id_after) and id_before != id_after and id_after.startswith("gruvbox"), f"{id_before!r} -> {id_after!r}")
        # printenv shows only an exported variable: a variable that is set but not exported is not seen by Yazi
        rc, out = self.pty(J, "premise_u1", "bash -lic 'printf \"<<%s>>\" \"$(printenv YAZI_CONFIG_HOME)\"'")
        yc = self.marked(out) or ""
        self.check(J, "yaziConfigHomeExportedToGenerated", yc.endswith("/generated/current/yazi"), out[-200:])
        rc, out = self.pty(J, "premise_u2", "bash -lic 'printf \"<<%s>>\" \"$(type -t lnav)$(test -f \"$AIBOX_THEME_LNAV/configs/aibox/theme.json\" && echo +cfg)\"'")
        self.check(J, "lnavFunctionAndThemeFilePresent", self.marked(out) == "function+cfg", out[-200:])
        self.gap(J, "premise U2: that lnav loads the generated theme and the precedence of a user ui.theme need the pinned lnav on a terminal and a human; only the function and the file were looked at")
        self.gap(J, "premise U1: that Yazi reads the generated directory and ignores a yazi.toml of ~/.config/yazi needs the pinned Yazi; only the exported variable was read")
        self.gap(J, "a Yazi and an lnav started after the change show the new colours: needs the pinned Yazi and lnav on a terminal and a human")
        # the marker of an incompatible version: every surface reports rebuild
        marker = "/usr/local/share/aibox/theme/feature.json"
        self.as_root(J, "marker_incompatible", f"cp {marker} {marker}.bak && sed -i 's/\"featureVersion\": *\"[^\"]*\"/\"featureVersion\":\"2.0.0\"/' {marker}")
        st_i = self.theme_status(J, "incompatible")
        self.as_root(J, "marker_restore", f"mv {marker}.bak {marker}")
        self.check(J, "incompatibleMarkerEverySurfaceRebuild", bool(st_i) and st_i.get("rebuildRequired") is True and {v["state"] for v in st_i["surfaces"].values()} == {"rebuild"}, json.dumps(st_i)[:300] if st_i else "")
        # deselect the Feature in the definition and add it back, no rebuild
        p = self.project
        dj = p / ".devcontainer" / "devcontainer.json"
        full = dj.read_text()
        doc = json.loads(full)
        doc["features"] = {k: v for k, v in doc["features"].items() if "workspace/theme" not in k}
        dj.write_text(json.dumps(doc, indent=2) + "\n")
        r = self.refresh()
        self.check(J, "removedFeatureRefreshWorks", bool(r) and r.get("outcome") in ("succeeded", "no_change"), json.dumps(r)[:300])
        self.check(J, "paletteResetAfterRemoval", self.inner("reset_style", "show-options -gv status-style") != new)
        dj.write_text(full)
        r = self.refresh()
        self.check(J, "featureBackWithoutRebuild", bool(r) and r.get("outcome") in ("succeeded", "no_change") and (r.get("data") or {}).get("rebuildRequired") is False, json.dumps(r)[:300])
        self.gap(J, "the rebuild with the dev container CLI and the refresh after it are made once per run, by J-TH-32")
        self.kill_driver()

    # -- J-TH-32
    def j32(self):
        try:
            self._j32()
        finally:
            self._j32_reset()

    def _j32_reset(self):
        """The choice and the native files live in the home volume and outlast the journey: a later journey must start from the documented state."""
        J = "J-TH-32"
        if not self.cid:
            return
        self.sh(J, "choose_clear", "aibox-theme choose --clear")
        self.sh(J, "remove_native", "rm -f $HOME/.config/starship.toml $HOME/.config/tmux/user.conf")
        self.refresh()

    def _j32(self):
        J = "J-TH-32"
        if not self.theme_container():
            self.ev.need(J, "a built container", "containerUp")
            return
        self.sh(J, "native_files", "mkdir -p $HOME/.config/tmux && printf '# mine\\n' > $HOME/.config/starship.toml && printf 'set -g @mine 1\\n' > $HOME/.config/tmux/user.conf")
        rc, out = self.sh(J, "choose", "aibox-theme choose --theme dracula")
        self.check(J, "chooseSucceeds", rc == 0, out)
        h0 = self.out("hash_before", "sha256sum $HOME/.config/starship.toml $HOME/.config/tmux/user.conf")
        for i in range(3):
            self.refresh()
        h1 = self.out("hash_after", "sha256sum $HOME/.config/starship.toml $HOME/.config/tmux/user.conf")
        self.check(J, "hashesEqualAfterRefreshes", bool(h0) and h0 == h1, f"{h0}\n{h1}")
        self.kill_driver()
        started = self.drive("theme32", "aibox-tmux session", cols=140, rows=40) and self.wait_inner()
        self.check(J, "workspaceStarted", started)
        self.check(J, "userConfAppliedAfterPalette", self.inner("user_opt", "show-options -gv @mine") == "1")
        st = self.theme_status(J, "native")
        surf = (st or {}).get("surfaces", {})
        # the contract: a native starship.toml replaces the generated file (state native_override, source native); tmux stays live
        self.check(J, "statusNativeOverride", bool(st) and surf["starship"]["state"] == "native_override" and surf["starship"]["source"] == "native" and surf["tmux"]["state"] == "live", json.dumps(st)[:300] if st else "")
        self.check(J, "selectionFromChoice", bool(st) and (st.get("selection") or {}).get("from") == "choice" and st["selection"]["id"].startswith("dracula"), json.dumps((st or {}).get("selection")))
        rc, out = self.pty(J, "native_prompt", "bash -lic 'printf \"<<%s>>\" \"${STARSHIP_CONFIG-UNSET}\"'")
        self.check(J, "promptIsTheUsersOwnConfiguration", self.marked(out) == "UNSET", out[-200:])
        self.kill_driver()
        # rebuild with the dev container CLI: the home volume (named or bind) must survive
        cp = self.build(self.project, "aibox-verify-theme32:latest")
        self.check(J, "rebuildSucceeds", cp.returncode == 0, cp.stdout.decode(errors="replace")[-400:])
        self.cid = None
        up = self.up(self.project)
        self.check(J, "containerUpAfterRebuild", up)
        if up:
            r = self.refresh()
            self.check(J, "themeAppliesAfterRebuild", bool(r) and r.get("outcome") in ("succeeded", "no_change") and (r.get("data") or {}).get("rebuildRequired") is False, json.dumps(r)[:300])
            h2 = self.out("hash_rebuilt", "sha256sum $HOME/.config/starship.toml $HOME/.config/tmux/user.conf 2>&1")
            persistent = h2 == h0
            gone = "No such file" in h2
            self.check(J, "overridesEqualOrGoneAsDocumented", persistent or gone, h2)
            self.check(J, "documentationNamesPersistentHome", self.docs_say("persistent"), "docs-site native-overrides page lacks the persistent-home statement")
            if persistent:
                st2 = self.theme_status(J, "rebuilt")
                self.check(J, "choiceSurvivesRebuild", bool(st2) and (st2.get("selection") or {}).get("from") == "choice")

    def docs_say(self, word: str) -> bool:
        p = REPO / "docs-site/content/docs/workspace/native-overrides.md"
        return p.is_file() and word in p.read_text().lower()

    # -- J-TH-33 and J-TH-34 (a human)
    def human(self, jid: str):
        doc, probs = load_human(self.args.human_evidence, jid)
        self.human_docs[jid] = doc if not probs else None
        for k in HUMAN_REQUIRED[jid]:
            self.check(jid, k, not probs and doc["results"].get(k) is True, "; ".join(probs))
        if probs:
            print(f"{jid}: needs human: {'; '.join(probs)}", file=sys.stderr)
            if "needs-human:" + jid not in self.ev.missing:
                self.ev.missing.append("needs-human:" + jid)

    def j33(self):
        self.human("J-TH-33")

    def j34(self):
        self.human("J-TH-34")

    # -- J-TH-35
    def j35(self):
        J = "J-TH-35"
        if not self.theme_container():
            self.ev.need(J, "a built container", "containerUp")
            return
        dig = self.digest(J)
        cli = self.refresh("--scope", "tmux", "--expected-input-digest", dig or "")
        mcp = self.mcp_refresh(J, "same", dig)
        sc = self.structured(mcp)
        self.check(J, "sameRequestEqual", bool(sc) and bool(cli) and self.normal(sc) == self.normal(self.refresh("--scope", "tmux", "--expected-input-digest", dig or "")), json.dumps(sc)[:300] if sc else "no reply")
        self.set_settings(self.project, {"harnesses": {"order": ["claude", "codex"]}, "workspace": {"theme": "nord", "mode": "dark", "prompt": "plain", "tmux": {"layout": "dev"}}})
        dig2 = self.digest(J)
        m2 = self.mcp_refresh(J, "changed", dig2)
        sc2 = self.structured(m2)
        c2 = self.refresh("--scope", "tmux", "--expected-input-digest", dig2 or "")
        self.check(J, "changedThemeApplied", bool(sc2) and sc2.get("outcome") == "succeeded" and bool(c2) and c2.get("outcome") in ("no_change", "succeeded"), json.dumps(sc2)[:300] if sc2 else "")
        rc, st = self.sh(J, "status_changed", "aibox-theme status --format json")
        try:
            sel = (json.loads(st).get("selection") or {}).get("id")
        except ValueError:
            sel = None
        self.check(J, "changedThemeIsTheLiveSelection", sel == "nord", st[:200])
        # the marker removed: the definition keeps the Feature, the marker of the container is moved away and put back
        marker = "/usr/local/share/aibox/theme/feature.json"
        self.as_root(J, "hide_marker", f"mv {marker} {marker}.off")
        # What the selected generation holds (TW-281: the theme part is written only where the theme marker is present). The correct product selects
        # a new generation with the tmux part only, so the pointer does move; the criterion is the absence of the `theme` directory.
        has_theme = 'c=$HOME/.config/aibox/generated/current; if [ ! -d "$c" ]; then echo nolink; elif [ -d "$c/theme" ]; then echo theme; else echo none; fi'
        theme_before = self.out("generation_has_theme_before", has_theme)
        dig3 = self.digest(J)
        m3 = self.mcp_refresh(J, "nomarker", dig3)
        sc3 = self.structured(m3)
        theme_after = self.out("generation_has_theme_after", has_theme)
        self.as_root(J, "restore_marker", f"mv {marker}.off {marker}")
        self.check(J, "missingMarkerRebuildRequired", bool(sc3) and (sc3.get("data") or {}).get("rebuildRequired") is True, json.dumps(sc3)[:300] if sc3 else "")
        self.check(J, "missingMarkerWritesNoTheme", theme_before == "theme" and theme_after == "none", f"theme part before: {theme_before}, in the selected generation after: {theme_after}")
        # the refusal of scope theme is proved against a positive control: the same call with scope tmux is accepted
        dig4 = self.digest(J)
        ok = self.mcp_refresh(J, "scope_ok", dig4)
        m4 = self.mcp_refresh(J, "scope", dig4, scope="theme")
        code = ((m4 or {}).get("error") or {}).get("code")
        self.check(J, "scopeTmuxAccepted", self.structured(ok) is not None and (ok or {}).get("error") is None, json.dumps(ok)[:200] if ok else "no reply")
        self.check(J, "scopeThemeRefused32602", code == -32602 and self.structured(m4) is None, json.dumps(m4)[:300] if m4 else "no reply")

    # -- J-TH-36
    def j36(self):
        J = "J-TH-36"
        if not self.theme_container():
            self.ev.need(J, "a built container", "containerUp")
            return
        self.refresh()
        gen = "$HOME/.config/aibox/generated"
        quiet = "echo SC=${STARSHIP_CONFIG-UNSET}; echo SK=${STARSHIP_SESSION_KEY-UNSET}; echo TMUXVAR=${TMUX-none}; exit\n"
        # TH-103: the recovery shell sets nothing of the theme and starts nothing, with a healthy generation first (the init would set
        # STARSHIP_CONFIG there if the bashrc block lost its TMUX guard; with a broken generation it sets nothing anyway), then with two damaged ones.
        for label, prep in (("healthy", None),
                            ("dangling", f"ln -sfn {gen}/does-not-exist {gen}/current"),
                            ("brokenEnv", f"mkdir -p {gen}/broken/theme && printf 'echo THEME-NOISE; false <<<(\\n' > {gen}/broken/theme/env.sh && ln -sfn {gen}/broken {gen}/current")):
            if prep:
                self.sh(J, f"prep_{label}", prep)
            else:
                rc, link = self.sh(J, "healthy_link", f"test -f {gen}/current/theme/env.sh && echo themed || echo bare")
                self.check(J, "healthyGenerationHasTheme", link == "themed", link)
            text = self.attach(J, label, quiet)
            self.check(J, f"recoveryShellQuiet{label.capitalize()}", "SC=UNSET" in text and "THEME-NOISE" not in text and "TMUXVAR=none" in text and "SK=UNSET" in text, text[:300])
            if prep:
                rc, out = self.pty(J, f"login_{label}", "bash -lic 'echo SC=${STARSHIP_CONFIG-UNSET}; exit'", timeout=60)
                self.check(J, f"loginShellQuiet{label.capitalize()}", "THEME-NOISE" not in out and "SC=UNSET" in out, out[:300])
            rc, ps = self.sh(J, f"no_starship_{label}", "pgrep -x starship >/dev/null && echo running || echo none")
            self.check(J, f"noStarshipRunning{label.capitalize()}", ps.strip() == "none", ps)
            rc, ses = self.sh(J, f"no_tmux_{label}", f"tmux -S {v11.SOCK} list-sessions 2>&1 || echo no-server")
            self.check(J, f"attachStartedNoTmux{label.capitalize()}", "no-server" in ses or "no server" in ses, ses)
        self.gap(J, "`aibox attach` and `aibox attach --harness NAME` themselves: they need a V1-08 policy file and an aibox-labelled container; the delegated `docker exec -it CONTAINER bash` of LC-147 is run instead")
        # The repair of TW-013 acts on a link that points to nothing or to a generation that refresh owns. A link to a directory that is a real
        # generation with a changed env.sh (brokenEnv) is refused as target_not_owned: spec defect, J-TH-36 expects a repair there and TW-013 forbids it
        # (docs/dev-notes/V1-12-themes-prompts.md). The repair is therefore shown on a dangling link with the name of a generation.
        self.sh(J, "prep_repair", f"rm -rf {gen}/broken; ln -sfn {gen}/0123456789ab {gen}/current")
        r = self.refresh()
        self.check(J, "refreshRepairs", bool(r) and r.get("outcome") in ("succeeded", "no_change"), json.dumps(r)[:300])
        rc, sc = self.sh(J, "repaired", "readlink $HOME/.config/aibox/generated/current")
        self.check(J, "currentIsAGenerationAgain", bool(re.fullmatch(r"(.*/)?[0-9a-f]{12}", sc.strip())) and not sc.strip().endswith("0123456789ab"), sc)
        rc, out = self.pty(J, "login_repaired", "bash -lic 'printf \"<<%s>>\" \"$STARSHIP_CONFIG\"'")
        self.check(J, "themeInitWorksAgain", (self.marked(out) or "").endswith("/starship.toml"), out[-200:])

    human_docs: dict = {}


JOURNEY_METHODS = {"J-TH-30": "j30", "J-TH-31": "j31", "J-TH-32": "j32", "J-TH-33": "j33", "J-TH-34": "j34", "J-TH-35": "j35", "J-TH-36": "j36"}


def run_all(rec, args, selected: list[str], out: Path, aibox: Path, *, publisher=None, prepare=True):
    ev = v11.Evidence()
    ledger = v11.Ledger(rec.work / "ledger.json", rec.run_id)
    host = ThemeHost(rec, ledger, ev, aibox, args, publisher)
    host.human_docs = {}
    host.gaps = {}
    code = 1
    try:
        info = json.loads(rec.run(["docker", "info", "--format", "{{json .}}"], timeout=60, check=True).stdout)
        if info.get("OSType") != "linux" or info.get("Architecture") not in ("x86_64", "amd64"):
            raise v11.Refusal("the Docker server is not linux/amd64")
        host.before = host.inventory()
        if prepare:
            v11.prepare_cli(rec)
        diag = rec.work / "diagnostics"
        host.diag_dir = diag
        for jid in ALL_JOURNEYS:
            if jid not in selected:
                continue
            try:
                getattr(host, JOURNEY_METHODS[jid])()
            except (v11.Infrastructure, v11.MissingInput) as exc:
                print(f"{jid}: {exc}", file=sys.stderr)
                host.diag(jid, f"EXCEPTION {exc}")
                ev.fail(jid)
            except Exception as exc:  # noqa: BLE001
                print(f"{jid}: {type(exc).__name__}: {exc}", file=sys.stderr)
                host.diag(jid, f"EXCEPTION {type(exc).__name__}: {exc}")
                ev.fail(jid)
            if jid in selected and not ev.journeys.get(jid, {}).get("checks"):
                ev.check(jid, "noCheckRan", False)
            if host.gaps.get(jid) and ev.journeys.get(jid, {}).get("result") == "pass":
                ev.journeys[jid]["result"] = "incomplete"  # every check passed, but a step of the journey was not made
        code = 0 if all(ev.journeys.get(j, {}).get("result") == "pass" for j in selected) else 1
    except (v11.Infrastructure, v11.Refusal) as exc:
        print(f"verify-v1-12-host: {exc}", file=sys.stderr)
        code = 2
    except KeyboardInterrupt:
        print("verify-v1-12-host: interrupted; cleaning up", file=sys.stderr)
        code = 2
    finally:
        try:
            host.cleanup()
        except Exception as exc:  # noqa: BLE001
            print(f"cleanup: {exc}", file=sys.stderr)
            ev.cleanup["leftover"] += 1
        if ev.cleanup["leftover"]:
            code = max(code, 1)
        if v11.call_problems(rec.calls()):
            print("verify-v1-12-host: the call log holds forbidden calls", file=sys.stderr)
            code = 2
        try:
            out.mkdir(parents=True, mode=0o700)
            for jid in selected:
                doc = evidence_document(ev, jid, host.commit, ev.tmux_version, (host.human_docs or {}).get(jid))
                errs = schema_errors(doc)
                if errs:
                    raise v11.Infrastructure(f"the evidence does not validate: {errs[:3]}")
                data = (json.dumps(doc, indent=2) + "\n").encode()
                if v11.scan_bytes(data, host.canaries):
                    raise v11.Infrastructure("the evidence holds a canary; it is not written")
                (out / f"{jid}.json").write_bytes(data)
            (out / "host-run.json").write_bytes((json.dumps(run_document(ev, host.commit, selected), indent=2) + "\n").encode())
            if host.diag_dir and host.diag_dir.is_dir():
                shutil.copytree(host.diag_dir, out / "diagnostics")
            print(f"evidence: {out / 'host-run.json'}")
        except Exception as exc:  # noqa: BLE001
            print(f"verify-v1-12-host: evidence not written: {exc}", file=sys.stderr)
            code = 2
    return code, ev


# --------------------------------------------------------------------------- the fake engine (selftest)
# A stand-in for a container with the three Features. It models what the journeys observe: the generated state (generation, link,
# marker, native files), the tmux server (style, panes), the shell init (only on a pty) and the refresh and status results of the
# spec fixtures. Scenario "good" is a correct product; every other scenario is that product with ONE named defect, and the self-test
# requires the check that belongs to the defect to fail (and fails if a mutant passes).
import hashlib as _hl


def _th(st: dict) -> dict:
    return st.setdefault("th", {"gen": 0, "applied": None, "chosen": None, "marker": "ok", "link": "ok", "native": False, "user_conf": False, "hash_n": 0, "theme_dir": True, "shell_id": "", "shell_seen": "",
                                "panes": [["%1", 1000], ["%2", 1001], ["%3", 1002]], "pane_n": 3, "style": "", "srv_style": ""})


def _definition(a: list, st: dict) -> tuple[dict, str]:
    wd = Path(a[a.index("-w") + 1]).name if "-w" in a else "theme"
    hosts = json.loads((Path(os.environ["AIBOX_FAKE_STATE"]).parent / "ws_hosts.json").read_text())
    text = (Path(hosts[wd]) / ".devcontainer/devcontainer.json").read_text()
    return json.loads(text), text


def _selection_id(ws: dict) -> str:
    theme, variant, mode = ws.get("theme", "projectious"), ws.get("variant"), ws.get("mode", "dark")
    if theme == "gruvbox":
        return "gruvbox-light" if mode == "light" else "gruvbox-dark"
    return f"{theme}-{variant}" if variant else theme


def _style(sel: str) -> str:
    v = next(x for x in json.loads((SPEC / "catalog/themes.json").read_text())["variants"] if x["id"] == sel)
    cols = [c for c in {**v["palette"], **v["chrome"]}.values() if isinstance(c, str) and c.startswith("#")]
    return f"bg={cols[0]},fg={cols[1]}"


def _effective(dj: dict, th: dict) -> tuple[str, str, bool]:
    ws = dj.get("customizations", {}).get("aibox", {}).get("workspace", {})
    feats = any("workspace/theme" in k for k in dj.get("features", {}))
    return (th["chosen"] or _selection_id(ws)), ws.get("prompt", "plain"), feats


def _result(name: str, outcome_fixture: str, digest: str, initiator: str) -> dict:
    doc = json.loads((TW_SPEC / "fixtures/results" / f"{outcome_fixture}.json").read_text())
    doc["inputDigest"] = digest
    doc["actors"]["initiator"] = initiator
    return doc


def _fake_refresh(a, st, mut, dj, text, scope, initiator, expected) -> tuple[dict, int]:
    th = _th(st)
    digest = "sha256:" + _hl.sha256(text.encode()).hexdigest()
    if expected and expected != digest:
        return _result("x", "refresh-input-changed", digest, initiator), 1
    sel, prompt, feats = _effective(dj, th)
    if scope == "theme":
        return _result("x", "refresh-input-changed", digest, initiator), 1
    if th["link"] == "unowned":  # TW-013: a link to a generation that refresh does not own is refused, never repaired
        return _result("x", "refresh-target-not-owned", digest, initiator), 1
    marker_ok = th["marker"] == "ok" or "marker-not-rebuild" in mut
    if feats and not marker_ok:
        # TW-281: without the theme marker the tmux part is rendered (a new generation) and the theme part is not
        th["gen"] += 1
        th["applied"] = None
        th["theme_dir"] = "marker-writes-theme" in mut
        return _result("x", "refresh-theme-rebuild-required", digest, initiator), 0
    key = [sel, prompt, feats]
    changed = th["applied"] != key or (th["link"] != "ok" and "refresh-no-repair" not in mut)
    if changed:
        th["gen"] += 1
        th["theme_dir"] = True
        th["applied"] = key
        if th["link"] != "ok" and "refresh-no-repair" not in mut:
            th["link"] = "ok"
        th["style"] = _style(sel) if feats else "bg=default,fg=default"
        if st.get("inner") and "tmux-not-recoloured" not in mut:
            th["srv_style"] = th["style"]
        if st.get("inner") and "pane-replaced" in mut:
            th["pane_n"] += 3
            th["panes"] = [[f"%{th['pane_n'] + i}", 2000 + th["pane_n"] + i] for i in range(3)]
    if "override-lost" in mut:
        th["hash_n"] += 1
    doc = _result("x", "refresh-theme-succeeded" if changed else "refresh-theme-no-change", digest, initiator)
    if "rebuild-flag" in mut:
        doc["data"]["rebuildRequired"] = True
    if "mcp-differs" in mut and initiator == "mcp":
        doc["warnings"] = ["differs"]
    return doc, 0


def _fake_status(st, mut, dj) -> dict:
    th = _th(st)
    base = "marker-incompatible" if th["marker"] == "incompat" and "incompat-live" not in mut else "live"
    doc = json.loads((SPEC / "fixtures/status" / f"{base}.json").read_text())
    sel, prompt, feats = _effective(dj, th)
    doc["generation"] = f"{th['gen']:012x}"
    if doc.get("selection"):
        doc["selection"].update({"id": sel, "prompt": prompt, "from": "choice" if th["chosen"] else "settings"})
    if base == "live":
        doc["surfaces"]["tmux"]["state"] = "live" if st.get("inner") else "next_session"
        if "status-tmux-wrong" in mut:
            doc["surfaces"]["tmux"]["state"] = "next_start"
        if th["native"] and "native-live" not in mut:
            doc["surfaces"]["starship"].update({"state": "native_override", "source": "native", "rule": "replaces"})
    return doc


def _mcp_reply(stdin: str, a, st, mut, dj, text, cmd: str = "") -> str:
    """The real server ends a call that is still running when its input ends (-32603 "the server is shutting down"): the stand-in does the same
    unless the command keeps the input open until the reply has arrived (round 2, F1 cause 1)."""
    out = []
    keeps_open = "until grep" in cmd
    for ln in stdin.splitlines():
        try:
            msg = json.loads(ln)
        except ValueError:
            continue
        if msg.get("method") == "initialize":
            out.append(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "aibox", "version": "1"}}}))
        elif msg.get("method") == "tools/call":
            args = msg["params"]["arguments"]
            if not keeps_open:
                out.append(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": "the server is shutting down"}}))
                continue
            if (args.get("scope") == "theme" and "scope-theme-accepted" not in mut) or not args.get("expectedInputDigest"):
                out.append(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32602, "message": "invalid params"}}))
                continue
            doc, rc = _fake_refresh(a, st, mut, dj, text, args.get("scope", "all") if args.get("scope") != "theme" else "all", "mcp", args["expectedInputDigest"])
            out.append(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"structuredContent": doc, "isError": rc != 0, "content": []}}))
    return "\n".join(out)


def fake_exec12(a, st, mut, out) -> int:
    th = _th(st)
    inn = st.get("inner")
    if a[-1] == "bash":  # the delegated exec of `aibox attach` (LC-147): a recovery shell, no profile.d, no theme init, no tmux
        text = sys.stdin.read()
        # the bashrc block without its TMUX guard runs the init in the recovery shell: with a healthy generation it sets STARSHIP_CONFIG (TH-103)
        sc = "SC=/home/aibox/.config/aibox/generated/current/theme/starship.toml" if "attach-guard-missing" in mut and th["link"] == "ok" else "SC=UNSET"
        lines = [sc, "SK=UNSET", "TMUXVAR=" + ("/tmp/tmux-0/default,1,0" if "attach-tmux" in mut else "none")]
        return out(("THEME-NOISE\n" if "attach-noisy" in mut else "") + "\n".join(lines))
    m = re.match(r": (\w+)((?: [\w.=/-]+)*);", a[-1]) if "sh" in a else None
    if not m:
        return v11.fake_exec_orig(a, st, mut, out)
    name, cmd = m.group(1), a[-1]
    pty = "script -qec" in cmd
    dj, text = _definition(a, st) if name not in ("drv_kill", "drv_start", "wait_inner") else ({}, "")
    sel, prompt, feats = _effective(dj, th) if dj else ("", "", False)
    ok_init = pty and feats and th["link"] == "ok" and th["marker"] != "off"
    home = "/home/aibox"
    if name == "drv_start":
        th["srv_style"] = th["style"]  # before the call: out() saves the state
        return v11.fake_exec_orig(a, st, mut, out)
    if name in ("drv_kill", "wait_inner"):
        return v11.fake_exec_orig(a, st, mut, out)
    if name == "inspect":
        return out(json.dumps({"inputDigest": "sha256:" + _hl.sha256(text.encode()).hexdigest()}))
    if name == "refresh":
        scope = (re.search(r"--scope (\w+)", cmd) or [None, "all"])[1]
        exp = (re.search(r"--expected-input-digest (sha256:\w+)", cmd) or [None, None])[1]
        doc, rc = _fake_refresh(a, st, mut, dj, text, scope, "cli", exp)
        return out(json.dumps(doc), rc)
    if name.startswith("mcp_"):
        return out(_mcp_reply(sys.stdin.read(), a, st, mut, dj, text, cmd))
    if name.startswith("status_"):
        return out(json.dumps(_fake_status(st, mut, dj)))
    if name == "choose":
        th["chosen"] = "dracula"
        th["gen"] += 1
        th["applied"] = [th["chosen"], prompt, feats]
        th["style"] = _style("dracula")
        if inn:
            th["srv_style"] = th["style"]
        return out("chosen dracula")
    if name == "choose_clear":
        th["chosen"] = None
        return out("")
    if name == "remove_native":
        th["native"] = th["user_conf"] = False
        return out("")
    if name == "native_files":
        th["native"] = th["user_conf"] = True
        return out("")
    if name.startswith("hash_"):
        return out(f"{_hl.sha256(str(th['hash_n']).encode()).hexdigest()}  {home}/.config/starship.toml\n{'c' * 64}  {home}/.config/tmux/user.conf")
    if name == "user_opt":
        return out("1" if inn and th["user_conf"] and "user-conf-ignored" not in mut else "")
    if name in ("marker_incompatible", "hide_marker", "marker_restore", "restore_marker"):
        # the marker belongs to root and the image has no sudo: a step that is not made as root changes nothing
        if not ("--user" in a and a[a.index("--user") + 1] == "root"):
            return out("mv: Permission denied", 1)
        th["marker"] = "incompat" if name == "marker_incompatible" else "off" if name == "hide_marker" else "ok"
        return out("")
    if name in ("generation_has_theme_before", "generation_has_theme_after"):
        return out("theme" if th["theme_dir"] else "none")
    if name == "repaired":
        return out(f"{home}/.config/aibox/generated/" + (f"{th['gen']:012x}" if th["link"] == "ok" else "does-not-exist"))
    if name == "healthy_link":
        return out("themed" if th["link"] == "ok" and th["theme_dir"] else "bare")
    if name.startswith("prep_"):
        th["link"] = {"prep_brokenEnv": "unowned"}.get(name, "dangling")
        return out("")
    if name == "open_start_open31":
        th["shell_id"] = "" if not inn else th["shell_id"]
        th["shell_seen"] = th["applied"][0] if th["applied"] else ""
        return out("%9" if inn else "")
    if name.startswith("open_read_"):
        # the init re-reads the generation at a prompt; label "after" types an empty line first. `shell-stuck` is the defect: no re-read.
        if name == "open_read_after" and "shell-stuck" not in mut and th["applied"]:
            th["shell_seen"] = th["applied"][0]
        return out(f"echo ID=[$AIBOX_THEME_ID]\nID=[{th['shell_seen']}]")
    if name in ("style_of_status", "old_status_style", "new_status_style", "reset_style"):
        return out(th["srv_style"] if inn else "")
    if name == "pane_border":
        return out(th["srv_style"].replace("bg=", "fg=") if inn else "")
    if name == "keys_theme":
        return out('bind-key -T prefix T run-shell "aibox-theme menu"' if inn else "")
    if name == "pane_ids":
        return out("\n".join(f"{i}|{p}" for i, p in th["panes"]) if inn else "")
    if name == "start_tools":
        return out("")
    if name == "starship_cfg":
        return out(f"<<{home}/.config/aibox/generated/current/theme/starship.toml>>" if ok_init and not th["native"] else "<<>>")
    if name == "native_prompt":
        return out("<<UNSET>>" if not (ok_init and not th["native"]) else f"<<{home}/.config/aibox/generated/current/theme/starship.toml>>")
    if name in ("prompt_themed", "prompt_before", "prompt_after"):
        if "prompt-same" in mut or not ok_init:
            return out("$ ")
        return out(f"{sel} {prompt} " + ("\ue0b0" if prompt == "powerline-pastel" else ">") + " ")
    if name == "prompt_plain":
        return out("$ ")
    if name == "env_sh":
        return out("<<fzfeza>>" if ok_init else "<<>>")
    if name == "premise_u1":
        return out(f"<<{home}/.config/aibox/generated/current/yazi>>" if pty and "yazi-unexported" not in mut and "printenv" in cmd else "<<>>")
    if name == "premise_u2":
        return out("<<function+cfg>>" if ok_init else "<<>>")
    if name.startswith("login_"):
        noisy = th["link"] != "ok" and "init-noisy" in mut
        body = ("SC=UNSET" if not ok_init else "SC=" + home + "/.config/aibox/generated/current/theme/starship.toml") if "echo SC" in cmd else f"<<{home}/.config/aibox/generated/current/theme/starship.toml>>" if ok_init else "<<>>"
        return out(("THEME-NOISE\n" if noisy else "") + body)
    if name.startswith("no_starship_"):
        return out("running" if "starship-runs" in mut else "none")
    if name.startswith("no_tmux_"):
        return out("main: 1 windows" if "attach-tmux" in mut else "no-server")
    return v11.fake_exec_orig(a, st, mut, out)


def fake_main12(role: str, argv: list[str]) -> int:
    return v11.fake_main(role, argv)


v11.fake_exec_orig = v11.fake_exec
v11.fake_exec = fake_exec12  # fake_main of V1-11 resolves it at call time

FAKE_MUTANTS = {  # scenario: (journey, the check that must fail)
    "prompt-same": ("J-TH-30", "promptChanged"), "status-tmux-wrong": ("J-TH-30", "statusSurfacesAsDocumented"), "mcp-differs": ("J-TH-30", "cliMcpEqual"),
    "rebuild-flag": ("J-TH-30", "rebuildTruthful"), "pane-replaced": ("J-TH-31", "noPaneKilled"), "tmux-not-recoloured": ("J-TH-31", "tmuxRecolouredAtOnce"),
    "incompat-live": ("J-TH-31", "incompatibleMarkerEverySurfaceRebuild"), "override-lost": ("J-TH-32", "hashesEqualAfterRefreshes"),
    "native-live": ("J-TH-32", "statusNativeOverride"), "user-conf-ignored": ("J-TH-32", "userConfAppliedAfterPalette"),
    "scope-theme-accepted": ("J-TH-35", "scopeThemeRefused32602"), "marker-not-rebuild": ("J-TH-35", "missingMarkerRebuildRequired"),
    "attach-noisy": ("J-TH-36", "recoveryShellQuietDangling"), "attach-tmux": ("J-TH-36", "recoveryShellQuietDangling"),
    "init-noisy": ("J-TH-36", "loginShellQuietDangling"), "refresh-no-repair": ("J-TH-36", "currentIsAGenerationAgain"), "starship-runs": ("J-TH-36", "noStarshipRunningDangling"),
    # round 2 (F1, F2): defects that the earlier checks could not see
    "attach-guard-missing": ("J-TH-36", "recoveryShellQuietHealthy"), "shell-stuck": ("J-TH-31", "openShellFollowsAtNextPrompt"),
    "yazi-unexported": ("J-TH-31", "yaziConfigHomeExportedToGenerated"), "marker-writes-theme": ("J-TH-35", "missingMarkerWritesNoTheme")}


def fake_shims(wd: Path) -> Path:
    d = wd / "fake"
    d.mkdir(exist_ok=True)
    for role in ("docker", "devcontainer"):
        s = d / role
        s.write_text(f'#!/bin/sh\nexec {sys.executable} -I {Path(__file__).resolve()} --fake-engine {role} "$@"\n')
        s.chmod(0o755)
    return d


def selftest_scenario(scenario: str, wd: Path) -> dict:
    import io
    import contextlib
    v11.PAUSE_SCALE = 0
    wd.mkdir(parents=True, exist_ok=True)
    fixed = {"AIBOX_FAKE_STATE": str(wd / "state.json"), "AIBOX_FAKE_MUT": "" if scenario in ("good", "human") else scenario}
    shims = fake_shims(wd)
    rec = v11.Recorder(wd / "run", "selftest" + re.sub("[^a-z]", "", scenario)[:6], None, real_docker=str(shims / "docker"), fixed_env=fixed)
    (rec.bin / "devcontainer").write_text((shims / "devcontainer").read_text())
    (rec.bin / "devcontainer").chmod(0o755)
    human = wd / "human.json"
    human.write_text(json.dumps({"terminals": [{"id": "xterm", "version": "1"}], "results": {k: True for names in HUMAN_REQUIRED.values() for k in names}}))
    args = argparse.Namespace(registry_image="fake-registry", human_evidence=str(human) if scenario == "human" else None)
    stand = wd / "features-src" / "workspace" / "terminal"
    stand.mkdir(parents=True)
    (stand / "install.sh").write_text("#!/bin/sh\n")
    (stand / "devcontainer-feature.json").write_text("{}")
    v11.FEATURE_SRC = stand
    ws_hosts = wd / "ws_hosts.json"
    orig_up = v11.Host.up

    def up(self, p):
        ok = orig_up(self, p)
        if ok:
            d = json.loads(ws_hosts.read_text()) if ws_hosts.exists() else {}
            d[p.name] = str(p)
            ws_hosts.write_text(json.dumps(d))
        return ok
    v11.Host.up = up
    out = wd / "out"
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(buf):
        code, ev = run_all(rec, args, list(ALL_JOURNEYS), out, Path("/bin/true"), publisher=lambda r, f, d=None: True, prepare=False)
    return {"scenario": scenario, "code": code, "journeys": {k: {"result": v["result"], "failed": [c["id"] for c in v["checks"] if not c["ok"]], "checks": [c["id"] for c in v["checks"]]} for k, v in ev.journeys.items()},
            "missing": ev.missing, "cleanup": ev.cleanup, "stderr": buf.getvalue()[-3000:], "calls": rec.calls(),
            "evidence": {j: json.loads((out / f"{j}.json").read_text()) for j in ALL_JOURNEYS if (out / f"{j}.json").exists()}}


OPEN_GAPS = ("J-TH-31", "J-TH-36")  # journeys with a step that this script does not make (see gap())


def selftest_units() -> list[str]:
    """Checks of this script itself, without a host: each check is shown able to fail."""
    problems: list[str] = []

    def expect(ok: bool, what: str):
        if not ok:
            problems.append(what)

    ev = v11.Evidence()
    expect(schema_errors(evidence_document(ev, "J-TH-30", "0" * 40, "3.5a", None)) == [], "an empty journey yields a valid document")
    expect(evidence_document(ev, "J-TH-30", "0" * 40, "3.5a", None)["results"] == {"noCheckRan": False}, "a journey without checks is a failure, not a pass")
    ev.check("J-TH-30", "paletteVisible", True)
    ev.check("J-TH-30", "promptChanged", False)
    expect(ev.journeys["J-TH-30"]["result"] == "fail", "one failed check fails the journey")
    bad = evidence_document(ev, "J-TH-30", "0" * 40, "3.5a", None)
    bad["results"]["free text"] = True
    expect(bool(schema_errors({**bad, "extra": 1})), "an extra member is refused by the schema")
    doc = json.loads((SPEC / "fixtures/evidence/host-evidence.example.json").read_text())
    expect(schema_errors(doc) == [], "the example evidence validates")
    for p in sorted((SPEC / "fixtures/evidence/invalid").glob("*.json")):
        expect(bool(schema_errors(json.loads(p.read_text()))), f"{p.name} is refused")
    expect(load_human(None, "J-TH-33")[1] != [], "J-TH-33 without human evidence needs a human")
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "h.json"
        f.write_text(json.dumps({"terminals": [{"id": "xterm", "version": "1"}], "results": {k: True for k in HUMAN_REQUIRED["J-TH-33"]}}))
        expect(load_human(str(f), "J-TH-33")[1] == [], "complete human evidence for J-TH-33 is accepted")
        f.write_text(json.dumps({"terminals": [{"id": "xterm", "version": "1"}], "results": {**{k: True for k in HUMAN_REQUIRED["J-TH-33"]}, "legiblePrompt": False}}))
        expect(load_human(str(f), "J-TH-33")[1] != [], "a false human result is a problem")
        f.write_text(json.dumps({"terminals": [], "results": {k: True for k in HUMAN_REQUIRED["J-TH-34"]}, "note": "x"}))
        expect(load_human(str(f), "J-TH-34")[1] != [], "an extra member of the human file is refused")
    h = ThemeHost.__new__(ThemeHost)
    a = {"requestId": "a", "actors": {"initiator": "cli", "executor": "aibox"}, "outcome": "succeeded", "evidence": ["x"], "target": {"scope": "local", "workspaceRoot": "/w"}}
    b = json.loads(json.dumps(a))
    b["actors"]["initiator"] = "mcp"
    b["requestId"] = "b"
    expect(h.normal(a) == h.normal(b), "results equal except initiator and requestId compare equal")
    b["outcome"] = "failed"
    expect(h.normal(a) != h.normal(b), "a different outcome compares different")
    seen: list = []

    class _Done:
        returncode, stdout = 0, b""
    h.probe = lambda name, cmd, **kw: (seen.append((name, cmd, kw)), _Done)[1]
    h.diag_dir, h.wd, h.diag_last = None, "/w", None
    h.as_root("J-TH-35", "hide_marker", "mv a b")
    expect(seen[-1][2].get("user") == "root", "a step on a marker runs as the container's root, not with sudo that the image lacks")
    h.mcp_refresh("J-TH-35", "x", "sha256:" + "0" * 64)
    expect("until grep" in seen[-1][1] and seen[-1][2].get("stdin"), "the MCP input stays open until the reply with id 2 has arrived")
    expect(len(h.project_colours("projectious-deep")) >= 10, "the colours of projectious-deep are read from the catalog")
    expect(set(JOURNEY_METHODS) == set(ALL_JOURNEYS), "every journey has a method")
    j = re.findall(r"^### (J-TH-\d\d): .*?\*\*Kind:\*\* (\w+)", (SPEC / "journeys.md").read_text(), re.M | re.S)
    expect(sorted(i for i, k in j if k == "host") == sorted(ALL_JOURNEYS), "the host journeys of journeys.md are exactly J-TH-30 to J-TH-36")
    expect(v11.forbidden_argv(["docker", "system", "prune"]), "the call filter of V1-11 refuses prune")
    return problems


def selftest() -> int:
    """The units, then every journey against a stand-in for a correct product and against the same product with one defect each."""
    problems = selftest_units()
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-12-selftest-")).resolve()
    try:
        names = ["good", "human", *FAKE_MUTANTS]
        procs = {n: subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "--selftest-scenario", n, str(work / n)], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for n in names}
        res = {}
        for n, pr in procs.items():
            o, e = pr.communicate(timeout=900)
            try:
                res[n] = json.loads(o)
            except ValueError:
                problems.append(f"{n}: the scenario run failed: {e.decode()[-400:]}")
        human_checks = {c for names_ in HUMAN_REQUIRED.values() for c in names_}
        g, h = res.get("good"), res.get("human")
        if g:
            for jid in ("J-TH-30", "J-TH-31", "J-TH-32", "J-TH-35", "J-TH-36"):
                j = g["journeys"].get(jid, {"result": "missing", "failed": [], "checks": []})
                want = "incomplete" if jid in OPEN_GAPS else "pass"  # every check passes; a journey with a named gap is incomplete, never pass
                if j["result"] != want or j["failed"] or not j["checks"]:
                    problems.append(f"good: {jid} must be {want} against a correct product, failed {j['failed']} {g['stderr'][-1200:]}")
            for jid in ("J-TH-33", "J-TH-34"):
                if set(g["journeys"][jid]["failed"]) != set(HUMAN_REQUIRED[jid]):
                    problems.append(f"good: {jid} fails exactly on its human checks, got {g['journeys'][jid]['failed']}")
            if g["code"] != 1 or "needs-human:J-TH-33" not in g["missing"]:
                problems.append(f"good: the run fails and names needs-human (exit {g['code']}, {g['missing']})")
            if not any(m.startswith("gap:J-TH-31:premise U2") for m in g["missing"]) or not any(m.startswith("gap:J-TH-36:") for m in g["missing"]):
                problems.append(f"good: the premise U2 and the attach gaps are named: {g['missing']}")
        if h:
            # with the human evidence the checks of J-TH-33 and J-TH-34 pass, but a journey with an open gap is incomplete and the run does not exit 0
            states = {k: v["result"] for k, v in h["journeys"].items()}
            if h["code"] == 0 or any(states[j] != ("incomplete" if j in OPEN_GAPS else "pass") for j in states):
                problems.append(f"human: the journeys with a gap are incomplete, the others pass, and the exit is not 0: exit {h['code']} {states} {h['stderr'][-800:]}")
            for jid in OPEN_GAPS:
                if h["evidence"].get(jid, {}).get("results", {}).get("journeyComplete") is not False:
                    problems.append(f"human: the evidence of {jid} must say journeyComplete false")
            for jid, doc in h["evidence"].items():
                if schema_errors(doc):
                    problems.append(f"human: the evidence of {jid} does not validate")
            if h["cleanup"]["leftover"] or h["cleanup"]["refusedForeign"]:
                problems.append(f"human: cleanup {h['cleanup']}")
        for scen, (jid, cid) in FAKE_MUTANTS.items():
            r = res.get(scen)
            if not r:
                continue
            j = r["journeys"].get(jid, {"failed": [], "checks": []})
            if cid not in j["checks"]:
                problems.append(f"mutant {scen}: the check {cid} did not run in {jid}")
            elif cid not in j["failed"]:
                problems.append(f"mutant {scen}: the defect passed; {cid} must fail in {jid}, failed: {j['failed']}")
            if r["code"] != 1:
                problems.append(f"mutant {scen}: the run must fail, exit {r['code']}")
        for scen, r in res.items():
            if v11.call_problems(r["calls"]):
                problems.append(f"{scen}: forbidden calls in the log")
        if os.environ.get("AIBOX_SELFTEST_VERBOSE"):
            for n, r in res.items():
                print(f"--- {n}: exit {r['code']} {json.dumps({k: v['failed'] for k, v in r['journeys'].items()})}\n{r['stderr']}", file=sys.stderr)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for p in problems:
        print(f"selftest FAILED: {p}", file=sys.stderr)
    print("selftest ok" if not problems else f"selftest: {len(problems)} problem(s)")
    return 1 if problems else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--fake-engine"]:
        return fake_main12(argv[1], argv[2:])
    if argv[:1] == ["--selftest-scenario"]:
        print(json.dumps(selftest_scenario(argv[1], Path(argv[2]))))
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--confirm-disposable", action="store_true")
    ap.add_argument("--allow-root", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--aibox")
    ap.add_argument("--output")
    ap.add_argument("--journey", action="append", default=[])
    ap.add_argument("--registry-image", default=v11.REGISTRY_IMAGE)
    ap.add_argument("--human-evidence")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    problems = v11.refusals(args)
    if not args.aibox:
        problems.append("--aibox is required")
    unknown = [j for j in args.journey if j not in ALL_JOURNEYS]
    if unknown:
        problems.append(f"unknown journeys {unknown}")
    if problems:
        for p in problems:
            print(f"verify-v1-12-host: {p}", file=sys.stderr)
        return 2
    selected = args.journey or ALL_JOURNEYS
    import signal
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    aibox = Path(args.aibox).resolve()
    if not os.access(aibox, os.X_OK):
        print("verify-v1-12-host: --aibox is not an executable file", file=sys.stderr)
        return 2
    if v11.scanner_self_test():
        print("verify-v1-12-host: the canary scanner self-test failed", file=sys.stderr)
        return 2
    work = Path(tempfile.mkdtemp(prefix="aibox-v1-12-host-")).resolve()
    rec = v11.Recorder(work, uuid.uuid4().hex[:12], os.environ.get("DOCKER_HOST"))
    code, ev = run_all(rec, args, selected, Path(args.output), aibox)
    if ev.cleanup["leftover"]:
        print(f"verify-v1-12-host: {ev.cleanup['leftover']} resource(s) left; ledger kept at {work / 'ledger.json'}", file=sys.stderr)
        return max(code, 1)
    shutil.rmtree(work, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
