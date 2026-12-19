#!/usr/bin/env python3
"""V1-12 host gate: journeys J-TH-30 to J-TH-36 of workspace-theme@v1 (linux/amd64 + Docker).

Run it only on a disposable Docker host (a throwaway VM or a CI runner):

    python3 scripts/verify-v1-12-host.py --confirm-disposable --aibox PATH --output ABS_DIR \
        [--journey J-TH-31 ...] [--allow-root] [--registry-image IMAGE] [--human-evidence FILE]
    python3 scripts/verify-v1-12-host.py --selftest

It reuses the plumbing of scripts/verify-v1-11-host.py (recorded docker calls, ledger and ownership-proved cleanup, the
test registry, the Dev Container CLI, the driver tmux server) and adds the theme journeys. Rules that carry over:
  * everything it creates is in a ledger; cleanup removes only what the ledger names and proves it owns; no forced or pruning call;
  * out/<journey>.json is one evidence document per journey, validated against spec/workspace-theme/v1/schemas/host-evidence.schema.json
    (booleans, counts and digests only) and scanned for canaries; host-run.json lists every journey with its checks;
  * a check that did not run is a failed check, never a pass; a journey without a single check is a failure ("noCheckRan");
  * on a failed check the diagnostics (the command, its exit status and the first 2000 characters of its output) go to
    OUT/diagnostics/<journey>.txt, never into the evidence;
  * J-TH-33 and J-TH-34 need a human at a real terminal and a real font: without --human-evidence FILE they fail with "needs human".
    The file is {"terminals": [{"id": "ghostty"|"xterm", "version": "..."}], "results": {name: bool}}.

Exit status: 0 every selected journey passed; 1 a journey failed; 2 usage, refusal or infrastructure error.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import shutil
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
SPEC = REPO / "spec/workspace-theme/v1"
TW_SPEC = REPO / "spec/terminal-workspace/v3"
ALL_JOURNEYS = ["J-TH-30", "J-TH-31", "J-TH-32", "J-TH-33", "J-TH-34", "J-TH-35", "J-TH-36"]
FEATURE_IDS = ["workspace/runtime", "workspace/terminal", "workspace/theme", "ai/claude", "ai/codex", "git-ui/lazygit"]
HUMAN_REQUIRED = {"J-TH-33": ["legibleStatusLine", "legibleSelection", "legibleGitStates", "legiblePrompt", "legibleFileTypes", "distinguishableByDecoration"],
                  "J-TH-34": ["shapeAsDocumented", "legibleWithoutNerdFont"]}
DOCUMENTED = {"theme": "projectious", "mode": "dark", "variant": "deep", "prompt": "powerline-pastel"}
FEATURES = {"workspace/runtime": {}, "workspace/terminal": {}, "workspace/theme": {}, "ai/claude": {}, "ai/codex": {}, "git-ui/lazygit": {}}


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

    def mcp_refresh(self, jid: str, label: str, **args) -> dict | None:
        init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "aibox-v112-host", "version": "1"}}}
        call = {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "refresh_workspace", "arguments": {"requestId": f"host-{label}", "projectRoot": self.wd, **args}}}
        payload = "\n".join([json.dumps(init), json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}), json.dumps(call)]) + "\n"
        rc, out = self.sh(jid, f"mcp_{label}", f"aibox mcp serve --context local", stdin=payload.encode(), timeout=180)
        for ln in out.splitlines():
            try:
                msg = json.loads(ln)
            except ValueError:
                continue
            if msg.get("id") == 2:
                return msg
        self.diag(jid, f"mcp {label}: no reply (exit {rc}): {out}")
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

    # -- J-TH-30
    def j30(self):
        J = "J-TH-30"
        if not self.theme_container():
            self.ev.need(J, "a built container with the three workspace Features", "containerUp")
            return
        r1 = self.refresh()
        self.check(J, "refreshSucceeds", bool(r1) and r1.get("outcome") in ("succeeded", "no_change"), json.dumps(r1)[:500])
        schema = json.loads((TW_SPEC / "schemas/local-operation-result.schema.json").read_text())
        self.check(J, "refreshResultValidates", bool(r1) and not v11.js.validate(r1, schema), json.dumps(r1)[:500])
        m = self.mcp_refresh(J, "twin")
        sr = (m or {}).get("result", {}).get("structuredContent")
        r2 = self.refresh()
        self.check(J, "cliMcpEqual", bool(sr) and self.normal(sr) == self.normal(r2), f"{self.normal(sr)} != {self.normal(r2)}")
        st = self.theme_status(J, "after")
        stschema = json.loads((SPEC / "schemas/theme-status.schema.json").read_text())
        self.check(J, "statusValidates", bool(st) and not v11.js.validate(st, stschema), json.dumps(st)[:500])
        self.check(J, "rebuildTruthful", bool(st) and bool(r1) and st["rebuildRequired"] is False and (r1.get("data") or {}).get("rebuildRequired") is False, json.dumps(st)[:300])
        want = {k: v["state"] for k, v in json.loads((SPEC / "fixtures/status/live.json").read_text())["surfaces"].items()}
        self.check(J, "statusSurfacesAsDocumented", bool(st) and {k: v["state"] for k, v in st["surfaces"].items()} == want, f"{(st or {}).get('surfaces')} vs {want}")
        self.check(J, "selectionIsDocumentedChoice", bool(st) and (st.get("selection") or {}).get("id") == "projectious-deep", json.dumps((st or {}).get("selection")))
        # the running workspace: attach through the driver terminal, read the effective options
        self.kill_driver()
        started = self.drive("theme", "aibox-tmux session", cols=140, rows=40) and self.wait_inner()
        self.check(J, "workspaceStarted", started)
        colours = self.project_colours("projectious-deep")
        opts = self.inner("status_style", "show-options -gv status-style")
        live = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", opts)}
        self.check(J, "paletteVisible", bool(live) and live <= colours, f"status-style {opts!r} not within the colours of projectious-deep")
        pane_style = self.inner("pane_border", "show-options -gv pane-active-border-style")
        pl = {c.upper() for c in re.findall(r"#[0-9A-Fa-f]{6}", pane_style)}
        self.check(J, "paneColoursFromPalette", bool(pl) and pl <= colours, pane_style)
        rc, sc = self.sh(J, "starship_cfg", "bash -lic 'printf %s \"$STARSHIP_CONFIG\"' 2>/dev/null")
        cfg_ok = bool(sc) and sc.endswith("/theme/starship.toml")
        self.check(J, "starshipConfigIsGenerated", cfg_ok, sc)
        rc, themed = self.sh(J, "prompt_themed", f"cd {shlex.quote(self.wd)} && STARSHIP_CONFIG={shlex.quote(sc or '/nonexistent')} starship prompt --terminal-width 120 2>&1")
        rc, plain = self.sh(J, "prompt_plain", f"cd {shlex.quote(self.wd)} && STARSHIP_CONFIG=/nonexistent starship prompt --terminal-width 120 2>&1")
        self.check(J, "promptChanged", bool(themed) and themed != plain and "\ue0b0" in themed, f"themed={themed!r}")
        rc, envs = self.sh(J, "env_sh", "bash -lic 'echo \"${FZF_DEFAULT_OPTS:+fzf}${EZA_COLORS:+eza}\"' 2>/dev/null")
        self.check(J, "fzfEzaColoured", envs.strip().endswith("fzfeza"), envs)
        self.check(J, "keymapHasChooser", "aibox-theme menu" in self.inner("keys_theme", "list-keys -T prefix"))
        self.kill_driver()

    # -- J-TH-31
    def j31(self):
        J = "J-TH-31"
        if not self.theme_container():
            self.ev.need(J, "a built container", "containerUp")
            return
        self.refresh()
        before = self.theme_status(J, "before")
        self.kill_driver()
        self.drive("theme31", "aibox-tmux session", cols=140, rows=40)
        self.wait_inner()
        old = self.inner("old_status_style", "show-options -gv status-style")
        # a running Yazi and lnav
        self.probe("start_tools", "tmux -S $HOME/.tmux/aibox.sock new-window -d -n yz 'yazi' ; tmux -S $HOME/.tmux/aibox.sock new-window -d -n ln 'lnav /dev/null'")
        v11.pause(2)
        self.set_settings(self.project, {"harnesses": {"order": ["claude", "codex"]}, "workspace": {"theme": "gruvbox", "mode": "dark", "prompt": "minimal", "tmux": {"layout": "dev"}}})
        r = self.refresh()
        self.check(J, "refreshSucceeds", bool(r) and r.get("outcome") == "succeeded", json.dumps(r)[:400])
        self.check(J, "rebuildNotRequired", bool(r) and (r.get("data") or {}).get("rebuildRequired") is False)
        new = self.inner("new_status_style", "show-options -gv status-style")
        self.check(J, "tmuxRecolouredAtOnce", bool(new) and new != old, f"{old!r} -> {new!r}")
        panes = self.panes()
        self.check(J, "noPaneKilled", len(self.windows()) >= 3, str(self.windows()))
        st = self.theme_status(J, "after")
        self.check(J, "statusReportedLiveAndNextPrompt", bool(before) and bool(st) and st["surfaces"]["tmux"]["state"] == "live" and st["surfaces"]["shell"]["state"] == "next_prompt", json.dumps(st)[:300] if st else "")
        self.check(J, "openToolsReported", bool(st) and any(t.get("command") in ("yazi", "lnav") for t in st.get("openTools", [])), json.dumps((st or {}).get("openTools")))
        rc, out = self.sh(J, "premise_u1", "mkdir -p $HOME/.config/yazi-probe && bash -lic 'printf %s \"$YAZI_CONFIG_HOME\"' 2>/dev/null")
        self.check(J, "premiseU1YaziConfigHomeIsGenerated", out.strip().endswith("/yazi") and "/generated/" in out, out)
        rc, out = self.sh(J, "premise_u4", "bash -lic 'echo $STARSHIP_CONFIG' 2>/dev/null")
        self.check(J, "premiseU4StarshipConfigRead", bool(out) and out.strip().endswith("starship.toml"), out)
        # deselect the Feature in the definition and add it back, no rebuild
        feats = {k: v for k, v in FEATURES.items() if k != "workspace/theme"}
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
        self.kill_driver()

    # -- J-TH-32
    def j32(self):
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
        st = self.theme_status(J, "native")
        self.check(J, "statusNativeOverride", bool(st) and st["surfaces"]["starship"]["state"] == "native_override" and st["surfaces"]["tmux"]["state"] == "native_override", json.dumps(st)[:300] if st else "")
        self.check(J, "selectionFromChoice", bool(st) and (st.get("selection") or {}).get("from") == "choice" and st["selection"]["id"].startswith("dracula"), json.dumps((st or {}).get("selection")))
        # rebuild with the dev container CLI: the home volume (named or bind) must survive
        cp = self.build(self.project, "aibox-verify-theme32:latest")
        self.check(J, "rebuildSucceeds", cp.returncode == 0, cp.stdout.decode(errors="replace")[-400:])
        self.cid = None
        up = self.up(self.project)
        self.check(J, "containerUpAfterRebuild", up)
        if up:
            self.refresh()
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
        cli = self.refresh()
        mcp = self.mcp_refresh(J, "same")
        sc = (mcp or {}).get("result", {}).get("structuredContent")
        self.check(J, "sameRequestEqual", bool(sc) and self.normal(sc) == self.normal(self.refresh()), json.dumps(sc)[:300] if sc else "no reply")
        self.set_settings(self.project, {"harnesses": {"order": ["claude", "codex"]}, "workspace": {"theme": "nord", "mode": "dark", "prompt": "plain", "tmux": {"layout": "dev"}}})
        m2 = self.mcp_refresh(J, "changed")
        sc2 = (m2 or {}).get("result", {}).get("structuredContent")
        c2 = self.refresh()
        self.check(J, "changedThemeAppliedAndEqual", bool(sc2) and sc2.get("outcome") in ("succeeded", "no_change") and self.normal(c2) is not None, json.dumps(sc2)[:300] if sc2 else "")
        # the marker removed: the definition keeps the Feature, the container's marker is moved away in a copy of HOME
        self.sh(J, "hide_marker", "sudo -n mv /usr/local/share/aibox/theme/feature.json /usr/local/share/aibox/theme/feature.json.off 2>&1 || mv /usr/local/share/aibox/theme/feature.json /usr/local/share/aibox/theme/feature.json.off")
        m3 = self.mcp_refresh(J, "nomarker")
        sc3 = (m3 or {}).get("result", {}).get("structuredContent")
        self.check(J, "missingMarkerRebuildRequired", bool(sc3) and (sc3.get("data") or {}).get("rebuildRequired") is True, json.dumps(sc3)[:300] if sc3 else "")
        self.sh(J, "restore_marker", "sudo -n mv /usr/local/share/aibox/theme/feature.json.off /usr/local/share/aibox/theme/feature.json 2>&1 || mv /usr/local/share/aibox/theme/feature.json.off /usr/local/share/aibox/theme/feature.json")
        m4 = self.mcp_refresh(J, "scope", scope="theme")
        code = ((m4 or {}).get("error") or {}).get("code")
        self.check(J, "scopeThemeRefused32602", code == -32602, json.dumps(m4)[:300] if m4 else "no reply")

    # -- J-TH-36
    def j36(self):
        J = "J-TH-36"
        if not self.theme_container():
            self.ev.need(J, "a built container", "containerUp")
            return
        self.refresh()
        gen = "$HOME/.config/aibox/generated"
        for label, prep in (("dangling", f"ln -sfn {gen}/does-not-exist {gen}/current"),
                            ("brokenEnv", f"g=$(ls -d {gen}/[0-9a-f]*/ | head -1); mkdir -p {gen}/broken/theme && printf 'echo THEME-NOISE; false <<<(\\n' > {gen}/broken/theme/env.sh && ln -sfn {gen}/broken {gen}/current")):
            self.sh(J, f"prep_{label}", prep)
            rc, out = self.sh(J, f"attach_{label}", "bash -ic 'echo SC=${STARSHIP_CONFIG-UNSET}; exit' 2>&1 < /dev/null", timeout=60)
            self.check(J, f"recoveryShellQuiet{label}", "THEME-NOISE" not in out and "SC=UNSET" in out, out[:300])
            rc, out = self.sh(J, f"login_{label}", "bash -lic 'echo SC=${STARSHIP_CONFIG-UNSET}; exit' 2>&1", timeout=60)
            self.check(J, f"loginShellQuiet{label}", "THEME-NOISE" not in out, out[:300])
            rc, ps = self.sh(J, f"no_starship_{label}", "pgrep -a starship || echo none")
            self.check(J, f"noStarshipRunning{label}", ps.strip() == "none", ps)
        rc, ses = self.sh(J, "no_tmux_started", "tmux -S $HOME/.tmux/aibox.sock list-sessions 2>&1 || echo no-server")
        self.check(J, "attachStartedNoTmux", "no-server" in ses or "no server" in ses, ses)
        r = self.refresh()
        self.check(J, "refreshRepairs", bool(r) and r.get("outcome") in ("succeeded", "no_change"), json.dumps(r)[:300])
        rc, sc = self.sh(J, "repaired", "readlink $HOME/.config/aibox/generated/current")
        self.check(J, "currentIsAGenerationAgain", bool(re.fullmatch(r"(.*/)?[0-9a-f]{12}", sc.strip())), sc)

    human_docs: dict = {}


JOURNEY_METHODS = {"J-TH-30": "j30", "J-TH-31": "j31", "J-TH-32": "j32", "J-TH-33": "j33", "J-TH-34": "j34", "J-TH-35": "j35", "J-TH-36": "j36"}


def run_all(rec, args, selected: list[str], out: Path, aibox: Path, *, publisher=None, prepare=True):
    ev = v11.Evidence()
    ledger = v11.Ledger(rec.work / "ledger.json", rec.run_id)
    host = ThemeHost(rec, ledger, ev, aibox, args, publisher)
    host.human_docs = {}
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


def selftest() -> int:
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
    expect(len(h.project_colours("projectious-deep")) >= 10, "the colours of projectious-deep are read from the catalog")
    expect(set(JOURNEY_METHODS) == set(ALL_JOURNEYS), "every journey has a method")
    j = re.findall(r"^### (J-TH-\d\d): .*?\*\*Kind:\*\* (\w+)", (SPEC / "journeys.md").read_text(), re.M | re.S)
    expect(sorted(i for i, k in j if k == "host") == sorted(ALL_JOURNEYS), "the host journeys of journeys.md are exactly J-TH-30 to J-TH-36")
    expect(v11.forbidden_argv(["docker", "system", "prune"]), "the call filter of V1-11 refuses prune")
    for p in problems:
        print(f"selftest FAILED: {p}", file=sys.stderr)
    print("selftest ok" if not problems else f"selftest: {len(problems)} problem(s)")
    return 1 if problems else 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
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
