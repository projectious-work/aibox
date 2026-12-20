"""Shared plumbing of the V1-12 suite. The shared library of the V1-11 suite (`tw11`) is imported, not copied: contract access,
the journey framework (`T`, `Tools`, `run_journey`), the process runner, the schema validator, the per-home sandbox with its fake
tmux, the wrappers and the refresh helpers. This module adds the theme contract, the registry of this suite, the theme marker, the
recorded signals, the choice file and the settings layers (everything a journey needs to give `aibox refresh` a theme intent)."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

SUITE = Path(__file__).resolve().parent.parent
REPO = SUITE.parent.parent.parent
V111 = SUITE.parent / "v1-11"
if str(V111) not in sys.path:
    sys.path.insert(0, str(V111))

from tw11 import fakes, schema as jschema  # noqa: E402
from tw11.core import (ABSENT, InfrastructureError, Journey, MissingInput, Result, T, Tools, canon, jeq, run, run_journey,  # noqa: E402,F401
                       sha256_bytes, sha256_file, subst, tree_files, write)
from tw11.sandbox import Home  # noqa: E402
from tw11 import seams as twseams  # noqa: E402

SPEC_REL = "docs/specs/workspace-theme/v1"
SPEC_ID = "workspace-theme@v1"
TW_SPEC = "docs/specs/terminal-workspace/v3"
FEAT = "ghcr.io/projectious-work/aibox-features/"
TERMINAL = FEAT + "workspace/terminal:1"
THEME = FEAT + "workspace/theme:1"
RUNTIME = FEAT + "workspace/runtime:1"

# SPEC DEFECT TS-1 of this suite (READINGS.md TH-SEAM): interfaces.json `testSeams` names the build tag `thtest` and two things
# ("the marker root of both Features, as twtest", "the directory that holds the aibox and tmux binaries that aibox-theme runs")
# but no environment name. This suite follows terminal-workspace@v3 `delivery.feature.testSeams`: the marker root is the one
# AIBOX_TEST_TW_MARKER_ROOT (it holds terminal/feature.json and theme/feature.json); the binary directory is AIBOX_TEST_TH_BIN_DIR.
# Both are given only to the process under test and only to builds with the tags `twtest thtest`.
MARKER_ROOT = twseams.MARKER_ROOT
BIN_DIR = "AIBOX_TEST_TH_BIN_DIR"
BUILD_TAGS = "twtest thtest"


class ThemeContract:
    """Read access to docs/specs/workspace-theme/v1 (and to the files of terminal-workspace@v3 that the journeys name)."""

    def __init__(self, repo: Path):
        self.repo = Path(repo)
        self.spec = self.repo / SPEC_REL
        self._c: dict[str, Any] = {}

    def path(self, rel: str) -> Path:
        p = self.spec / rel
        if not p.exists():
            raise MissingInput(f"{SPEC_REL}/{rel}")
        return p

    def text(self, rel: str) -> str:
        return self.path(rel).read_text(encoding="utf-8")

    def bytes(self, rel: str) -> bytes:
        return self.path(rel).read_bytes()

    def json(self, rel: str) -> Any:
        if rel not in self._c:
            try:
                self._c[rel] = json.loads(self.text(rel))
            except ValueError as exc:
                raise MissingInput(f"{SPEC_REL}/{rel}", f"not valid JSON: {exc}") from exc
        return self._c[rel]

    @property
    def interfaces(self) -> dict:
        return self.json("interfaces.json")

    def fixture(self, rel: str) -> Any:
        return self.json("fixtures/" + rel)

    def schema(self, name: str) -> dict:
        return self.json(f"schemas/{name}.schema.json")

    def validate(self, name: str, instance: Any, limit: int = 6) -> list[str]:
        return jschema.validate(instance, self.schema(name), self.repo)[:limit]

    def tw(self, rel: str) -> Any:
        p = self.repo / TW_SPEC / rel
        if not p.exists():
            raise MissingInput(f"{TW_SPEC}/{rel}")
        return json.loads(p.read_text(encoding="utf-8"))

    def tw_validate(self, name: str, instance: Any, limit: int = 6) -> list[str]:
        return jschema.validate(instance, self.tw(f"schemas/{name}.schema.json"), self.repo)[:limit]

    # catalog ----------------------------------------------------------------------------------------------------
    @property
    def themes(self) -> dict:
        return self.json("catalog/themes.json")

    @property
    def variants(self) -> list[dict]:
        d = self.themes
        return d["variants"] if isinstance(d, dict) else d

    def variant(self, vid: str) -> dict:
        return next(v for v in self.variants if v["id"] == vid)


# ------------------------------------------------------------------------------------------------ registry

REGISTRY: dict[str, Journey] = {}


def journey(jid: str, kind: str, covers: list[str]):
    def wrap(func):
        if jid in REGISTRY:
            raise ValueError(f"duplicate journey {jid}")
        REGISTRY[jid] = Journey(jid, kind, list(covers), func)
        return func
    return wrap


@dataclass
class ThTools(Tools):
    """Tools of the V1-12 run: the V1-11 products, `aibox-theme` and the optional pinned third-party tools."""
    aibox_theme: str | None = None
    starship: str | None = None
    powerkit: str | None = None
    theme_contract: ThemeContract | None = None
    v0_ref: str = "7d5b9310d4448785498742d53f30759afda61573"    # the commit of workspace-theme@v1 sources.v0Commit; lts/v0 itself moves

    def __post_init__(self):
        super().__post_init__()
        if self.theme_contract is None:
            self.theme_contract = ThemeContract(self.repo)


def th(t: T) -> ThemeContract:
    return t.tools.theme_contract


# ------------------------------------------------------------------------------------------------ the home

def theme_def(intent: dict | None = None, *, features: dict | None = None, name: str = "demo", settings: dict | None = None) -> dict:
    """A definition that selects both Features. `intent` is the object `customizations.aibox.workspace` (theme, mode, variant, prompt,
    emphasis, emphasis_overrides, tmux.theme_switch); `settings` are further members of `customizations.aibox`."""
    aib: dict = {"schemaVersion": "1", "harnesses": {"order": ["claude"]}}
    if intent:
        aib["workspace"] = intent
    aib.update(settings or {})
    return {"name": name, "image": "debian:13", "features": features if features is not None else {RUNTIME: {}, TERMINAL: {}, THEME: {}},
            "customizations": {"aibox": aib}}


def intent_of(inp: dict, *, layer: str = "project") -> tuple[dict, dict]:
    """(definition workspace object, settings-layer object) of a render input of fixtures/render/*/input.json: `theme` and `mode`
    go to the layer named by `themeLayer` (default project, the definition); the other members are definition-only keys."""
    ws: dict = {}
    layered: dict = {}
    for k in ("theme", "mode"):
        if k in inp:
            (ws if layer == "project" else layered)[k] = inp[k]
    for src, dst in (("variant", "variant"), ("prompt", "prompt"), ("emphasis", "emphasis"), ("overrides", "emphasis_overrides")):
        if src in inp:
            ws[dst] = inp[src]
    if "themeSwitch" in inp:
        ws.setdefault("tmux", {})["theme_switch"] = inp["themeSwitch"]
    return ws, layered


class ThemeHome(Home):
    """A Home that also holds the marker of `workspace/theme`, `aibox-theme`, the recorded signals and the choice file."""

    def __init__(self, t: T, *, theme_marker: str = "compatible", **kw):
        super().__init__(t, **kw)
        tools: ThTools = t.tools
        if tools.aibox_theme:
            fakes.install(self.bin / "aibox-theme", fakes.WRAPPER)
            (self.bin / "real-aibox-theme").write_text(tools.aibox_theme)
        self.theme_bin = self.bin  # READINGS TH-R2: the seam of the binary directory is given to aibox-theme only
        self.theme_marker_state = theme_marker
        self.write_theme_marker(theme_marker)

    # -- markers -----------------------------------------------------------------------------------------------
    # -- state files -------------------------------------------------------------------------------------------
    @property
    def signals_path(self) -> Path:
        return self.state / "aibox" / "terminal-signals.json"

    def write_signals(self, colorfgbg: str | None = None, no_color: bool = False, italic: bool | None = None) -> None:
        write(self.signals_path, json.dumps({"colorfgbg": colorfgbg, "noColor": no_color, "italic": italic}), 0o600)

    @property
    def choice_path(self) -> Path:
        return self.state / "aibox" / "theme-choice.json"

    def write_choice(self, family: str, mode: str, variant: str | None) -> None:
        write(self.choice_path, json.dumps({"schemaVersion": "aibox.theme-choice/v1", "family": family, "mode": mode, "variant": variant}), 0o600)
        os.chmod(self.choice_path.parent, 0o700)

    @property
    def user_settings(self) -> Path:
        return self.config / "aibox" / "settings.json"

    def write_user_settings(self, workspace: dict) -> None:
        write(self.user_settings, json.dumps({"schemaVersion": "1", "workspace": workspace}))

    def write_env_file(self, workspace: dict) -> Path:
        lines = [f"AIBOX_WORKSPACE__{k.upper()}={v}" for k, v in workspace.items()]
        p = self.root / "settings.env"
        write(p, "\n".join(lines) + "\n")
        self.extra_env["AIBOX_ENV_FILE"] = str(p)
        return p

    def reset_layers(self) -> None:
        """A render input stands alone: the layers, the env file and the choice of an earlier input must not leak into it."""
        for k in [k for k in self.extra_env if k.startswith("AIBOX_WORKSPACE__") or k == "AIBOX_ENV_FILE"]:
            del self.extra_env[k]
        gone = [self.user_settings, self.root / "settings.env"]
        if getattr(self, "_input_choice", False):  # only a choice file that an earlier input wrote; a journey's own write_choice stays
            gone.append(self.choice_path)
            self._input_choice = False
        for p in gone:
            if p.exists():
                p.unlink()

    def listen_server_socket(self) -> Path:
        """A process that accepts connections on `$HOME/.tmux/aibox.sock` (TW-004), as a running tmux server does. `aibox-theme status`
        learns that a server runs by connecting to this socket (READINGS TH-R20); a file at that path without a listener is a stale socket."""
        import socket
        import threading
        path = self.home / ".tmux" / "aibox.sock"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(path))
        srv.listen(8)
        self._server_socket = srv

        def accept() -> None:
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                conn.close()
        threading.Thread(target=accept, daemon=True).start()
        return path

    def stale_server_socket(self) -> Path:
        """A socket file that nothing listens on (the tmux server was killed)."""
        import socket
        path = self.home / ".tmux" / "aibox.sock"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.unlink(missing_ok=True)
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.bind(str(path))
        s.close()  # the file stays, nobody listens
        return path

    # -- a render input of fixtures/render --------------------------------------------------------------------------
    def apply_input(self, inp: dict, *, features: dict | None = None) -> None:
        """Set up the definition, the settings layer, the recorded signals and the choice file of one render input."""
        self.reset_layers()
        sig = inp.get("signals") or {}
        self.write_signals(sig.get("colorfgbg"), bool(sig.get("noColor", False)), sig.get("italic"))
        layer = inp.get("themeLayer", "project")
        ws, layered = intent_of(inp, layer=layer)
        self.definition(theme_def(ws, features=features))
        if layered:
            if layer == "user":
                self.write_user_settings(layered)
            elif layer == "env_file":
                self.write_env_file(layered)
            elif layer == "environment":
                for k, v in layered.items():
                    self.extra_env[f"AIBOX_WORKSPACE__{k.upper()}"] = v
            else:
                raise MissingInput(f"the settings layer {layer}", "the suite can write the layers project, user, env_file and environment (the system layer is /etc)")
        if inp.get("choice"):
            v = th_variant(self.t, inp["choice"])
            self.write_choice(v["family"], v["mode"], v.get("variant"))
            self._input_choice = True

    def theme_files(self, gid: str | None = None) -> dict[str, bytes]:
        """The files of generation.themePart.files of the current generation (absent ones are left out)."""
        g = self.generation_dir(gid)
        out = {}
        for rel in self.t.tools.theme_contract.interfaces["generation"]["themePart"]["files"]:
            p = g / rel
            if p.is_file():
                out[rel] = p.read_bytes()
        return out

    def theme_cli(self, args: list[str], **kw) -> Result:
        extra = dict(kw.pop("extra_env", None) or {})
        extra.setdefault(BIN_DIR, str(self.theme_bin))
        return self.run([self.exe("aibox-theme"), *args], extra_env=extra, **kw)


def th_variant(t: T, vid: str) -> dict:
    return th(t).variant(vid)


# ------------------------------------------------------------------------------------------------ small helpers

def expect_files(case_dir: Path) -> dict[str, bytes]:
    root = case_dir / "files"
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def refusal(doc: dict | None, r: Result) -> tuple[bool, str]:
    """(is a refusal with invalid_input, the message) of a refresh result or an error reply. A value that a settings layer rejects
    (CFG-021) ends the CLI before any operation result exists: exit 2 and `aibox: invalid_input: ...` on stderr (READINGS TH-R18)."""
    if doc is None:
        return r.exit == 2 and "invalid_input" in r.err and not r.out.strip(), r.err[-4000:]
    err = doc.get("error") or {}
    return err.get("code") == "invalid_input" and doc.get("outcome") in ("refused", "failed"), json.dumps(err)[:300]


def is_hex_color(v: str) -> bool:
    return bool(re.fullmatch(r"#[0-9A-F]{6}", v))
