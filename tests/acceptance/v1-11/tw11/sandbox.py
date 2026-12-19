"""A temporary home (`H`), a project (`P`), the per-home bin directory with the executables under test, the
fakes and the marker root. One Home per case; nothing is shared between homes."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

from . import fakes, seams
from .core import MissingInput, Result, T, Tools, run, sha256_file, write

SYSTEM_TOOLS = ["sh", "bash", "git", "env", "cat", "sleep", "less", "true", "false", "dirname", "basename", "sed", "grep",
                "uname", "id", "stty", "tty", "mkdir", "rm", "ls", "head", "tail", "touch", "chmod", "printf", "date", "tr",
                "python3", "cp", "mv", "find", "script", "setsid", "kill", "sort", "wc", "readlink", "stat", "sha256sum", "infocmp", "ln", "dd", "cut"]
PLUGINS = ["powerkit", "vim-tmux-navigator", "tmux-sensible", "tmux-yank"]
PLUGIN_DIRS = {"powerkit": "tmux-powerkit", "vim-tmux-navigator": "vim-tmux-navigator", "tmux-sensible": "tmux-sensible", "tmux-yank": "tmux-yank"}
VERSION_RE = re.compile(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]*")


def which_system(name: str) -> str | None:
    for d in ("/usr/bin", "/bin", "/usr/local/bin"):
        p = os.path.join(d, name)
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


class Home:
    def __init__(self, t: T, *, project_name: str = "workspace", tmux: str = "fake", with_marker: bool = True,
                 harnesses: tuple[str, ...] = (), tmux_on_path: bool = True):
        self.t = t
        self.tools: Tools = t.tools
        self.root = t.tmp("home")
        self.home = self.root / "home"
        self.config = self.home / ".config"
        self.state = self.home / ".local" / "state"
        self.bin = self.root / "bin"
        self.sysbin = self.root / "sysbin"
        self.marker_root = self.root / "marker"
        self.project = self.root / project_name
        self._n = 0
        self.seam_env: dict[str, str] = {}
        self.extra_env: dict[str, str] = {}
        self.tmux_on_path = tmux_on_path
        for d in (self.home, self.config, self.state, self.bin, self.sysbin, self.project):
            d.mkdir(parents=True, exist_ok=True)
        for name in SYSTEM_TOOLS:
            p = which_system(name)
            if p and not (self.sysbin / name).exists():
                (self.sysbin / name).symlink_to(p)
        self.install_products()
        self.fake_tmux = fakes.FakeTmux(self.bin)
        self.tmux_kind = tmux
        if tmux == "fake":
            self.use_fake_tmux()
        elif tmux == "real":
            self.use_real_tmux()
        for h in harnesses:
            fakes.install(self.bin / h, fakes.FAKE_HARNESS)
        self.version: str | None = None
        if with_marker:
            self.write_marker()

    # ------------------------------------------------------------------ products and fakes
    def install_products(self) -> None:
        tools = self.tools
        for name, path in (("aibox", tools.aibox), ("aibox-tmux", tools.aibox_tmux), ("aibox-agent-signal", tools.aibox_agent_signal),
                           ("aibox-status", tools.aibox_status), ("aibox-harness", tools.aibox_harness)):
            if not path:
                continue
            fakes.install(self.bin / name, fakes.WRAPPER)
            (self.bin / f"real-{name}").write_text(path)

    def use_fake_tmux(self) -> None:
        fakes.install(self.bin / "tmux", fakes.FAKE_TMUX)
        fakes.install(self.bin / "devcontainer", fakes.FAKE_DEVCONTAINER)
        self.tmux_kind = "fake"

    def use_real_tmux(self) -> None:
        real = self.tools.tmux
        if not real:
            raise MissingInput("tmux 3.5a", "an offline-tmux journey needs a real tmux of the version targets.tmuxVersion on PATH (or --tmux)")
        (self.bin / "tmux").unlink(missing_ok=True)
        (self.bin / "tmux").symlink_to(real)
        fakes.install(self.bin / "devcontainer", fakes.FAKE_DEVCONTAINER)
        self.tmux_kind = "real"

    def remove_tmux(self) -> None:
        (self.bin / "tmux").unlink(missing_ok=True)
        self.tmux_on_path = False

    @property
    def path(self) -> str:
        return f"{self.bin}:{self.sysbin}"

    def env(self, extra: dict[str, str] | None = None, seams_on: bool = True) -> dict[str, str]:
        e = {"PATH": self.path, "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.config), "XDG_STATE_HOME": str(self.state),
             "LANG": "C", "TERM": "xterm-256color", "SHELL": "/bin/bash"}
        if seams_on:
            e[seams.MARKER_ROOT] = str(self.marker_root)
            e.update(self.seam_env)
        e.update(self.extra_env)
        for k, v in (extra or {}).items():
            if v is None:        # None removes the variable (TW-283: TERM unset)
                e.pop(k, None)
            else:
                e[k] = v
        return e

    # ------------------------------------------------------------------ marker (the Feature's installed state)
    def exe_version(self) -> str:
        if self.version:
            return self.version
        tools = self.tools
        if not tools.aibox:
            raise MissingInput("--aibox", "the aibox executable under test")
        r = run([tools.aibox, "--version"], env={"PATH": "/usr/bin:/bin", "HOME": str(self.home)}, cwd=self.root)
        m = VERSION_RE.search(r.out)
        self.version = m.group(0) if m else "1.0.0"
        return self.version

    def write_marker(self, *, config_path: str = "", version: str | None = None, items: list[dict] | None = None,
                     omit: bool = False, install_observables: bool = True) -> dict:
        """The marker of the Feature `workspace/terminal` below the marker root seam, plus the observable state that
        refresh compares to it (TW-020): dpkg-query, yazi and lnav on PATH, `.aibox-pin` of each plugin."""
        ver = version or self.exe_version()
        asset = self.marker_root / ver / "terminal"
        values = {"tmux": "3.5a-3", "yazi": "25.5.31", "lnav": "0.12.4", "powerkit": "a" * 40, "vim-tmux-navigator": "b" * 40,
                  "tmux-sensible": "c" * 40, "tmux-yank": "d" * 40}
        kinds = {"tmux": "executable", "yazi": "executable", "lnav": "executable"}
        out_items = []
        for name, val in values.items():
            out_items.append({"name": name, "kind": kinds.get(name, "plugin"), "value": val, "sha256": "e" * 64})
        for name, path in (("aibox", self.tools.aibox), ("aibox-tmux", self.tools.aibox_tmux),
                           ("aibox-agent-signal", self.tools.aibox_agent_signal), ("aibox-status", self.tools.aibox_status)):
            out_items.append({"name": name, "kind": "executable", "value": ver, "sha256": sha256_file(path) if path else "f" * 64})
        marker = {"featureVersion": ver, "configPath": config_path, "assetRoot": f"/usr/local/share/aibox/{ver}/terminal/",
                  "items": items if items is not None else out_items}
        self.marker = marker
        if install_observables:
            for plugin in PLUGINS:
                d = asset / "tmux" / "plugins" / PLUGIN_DIRS[plugin]
                d.mkdir(parents=True, exist_ok=True)
                (d / ".aibox-pin").write_text(values[plugin])
            fakes.install(self.bin / "dpkg-query", fakes.SHEBANG + f"print({values['tmux']!r}, end='')\n")
            fakes.install(self.bin / "yazi", fakes.SHEBANG + f"print({values['yazi']!r})\n")
            fakes.install(self.bin / "lnav", fakes.SHEBANG + f"print({values['lnav']!r})\n")
        if not omit:
            write(self.marker_root / "terminal" / "feature.json", json.dumps(marker, indent=1))
        return marker

    THEME_STATES = {"compatible": "1.0.0", "incompatible": "2.0.0"}

    def write_theme_marker(self, state: str = "compatible", version: str | None = None) -> None:
        """The marker of the Feature `workspace/theme` below the marker root seam (terminal-workspace@v3 delivery.feature.testSeams):
        absent, compatible (major 1) or incompatible (major 2)."""
        p = self.marker_root / "theme" / "feature.json"
        p.unlink(missing_ok=True)
        self.theme_marker_state = state
        if state == "absent":
            return
        ver = version or self.THEME_STATES[state]
        items = [{"name": "starship", "kind": "executable", "value": "1.23.0", "sha256": "a" * 64},
                 {"name": "aibox-theme", "kind": "executable", "value": ver, "sha256": "b" * 64}]
        write(p, json.dumps({"featureVersion": ver, "assetRoot": f"/usr/local/share/aibox/{ver}/theme/", "items": items}, indent=1))

    @property
    def signals_path(self) -> Path:
        return self.state / "aibox" / "terminal-signals.json"

    def write_signals(self, colorfgbg: str | None = None, no_color: bool = False, italic: bool | None = None) -> None:
        """The recorded terminal signals (terminal-workspace TW-283), as `aibox-tmux session` writes them."""
        write(self.signals_path, json.dumps({"colorfgbg": colorfgbg, "noColor": no_color, "italic": italic}), 0o600)

    PREVIEW_ENV = "AIBOX_TEST_TW_PREVIEW_MARKER_ROOT"
    PREVIEW_FILES = {"init.lua": b"-- preview init\n", "keymap.toml": b"[mgr]\nprepend_keymap = []\n", "yazi.toml": b"[mgr]\nratio = [1, 4, 3]\n", "plugins/x.yazi/main.lua": b"return {}\n"}

    def write_preview_marker(self, kind: str = "compatible", *, pin: str | None = "25.5.31", version: str = "1.0.0") -> Path:
        """The marker and the assets of the preview Feature below the seam root AIBOX_TEST_TW_PREVIEW_MARKER_ROOT (terminal-workspace@v3
        delivery.feature.testSeams): `<root>/preview/feature.json` and `<root>/<featureVersion>/preview/{SHA256SUMS,yazi/**}`. `kind` is the
        `marker` of fixtures/refresh/preview-cases.json."""
        import hashlib
        root = self.root / "preview-marker"
        self.seam_env[self.PREVIEW_ENV] = str(root)
        shutil.rmtree(root, ignore_errors=True)
        if kind == "absent":
            return root
        assets = root / version / "preview"
        files = dict(self.PREVIEW_FILES)
        if kind == "collision":
            files["theme.toml"] = b"# not yours\n"
        if kind == "asset_too_large":
            files["big.bin"] = b"x" * (1024 * 1024 + 1)
        if kind == "asset_too_many":
            files.update({f"many/f{i:03d}.txt": b"x" for i in range(260)})
        sums = {}
        for rel, data in files.items():
            write(assets / "yazi" / rel, data, 0o644)
            sums[rel] = hashlib.sha256(data).hexdigest()
        if kind == "asset_symlink":
            (assets / "yazi" / "init.lua").unlink()
            (assets / "yazi" / "init.lua").symlink_to("yazi.toml")
        if kind == "yazi_file_unlisted":
            write(assets / "yazi" / "extra.lua", b"x\n", 0o644)
        if kind == "yazi_file_missing":
            sums["gone.lua"] = "0" * 64
        if kind == "sums_outside_entries":
            sums["../other/readme.txt"] = "1" * 64
        lines = [f"{h}  yazi/{rel}" for rel, h in sums.items()]
        if kind == "sums_outside_entries":
            lines = [ln.replace("yazi/../other/", "other/") for ln in lines]
        write(assets / "SHA256SUMS", "\n".join(lines) + "\n", 0o644)
        if kind == "assets_unverified":
            (assets / "yazi" / "init.lua").write_bytes(b"-- altered\n")
        asset_root = f"/usr/local/share/aibox/{version}/preview/"
        if kind == "asset_root_mismatch":
            asset_root = "/usr/local/share/aibox/9.9.9/preview/"
        marker = {"featureVersion": version, "assetRoot": asset_root, "yaziPin": None if kind == "yazi_pin_null" else ("25.5.30" if kind == "yazi_pin_mismatch" else pin),
                  "items": [{"name": "anything", "kind": "whatever", "value": {"n": 1}}]}
        write(root / "preview" / "feature.json", json.dumps(marker, indent=1))
        return root

    def set_pin(self, plugin: str, value: str) -> None:
        ver = self.marker["featureVersion"]
        (self.marker_root / ver / "terminal" / "tmux" / "plugins" / PLUGIN_DIRS[plugin] / ".aibox-pin").write_text(value)

    # ------------------------------------------------------------------ project
    def definition(self, definition: dict, *, project_root_name: str | None = None) -> Path:
        """Write a definition (devcontainer.json as JSON) as .devcontainer/devcontainer.json of the project."""
        p = self.project / ".devcontainer" / "devcontainer.json"
        write(p, json.dumps(definition, indent=1))
        return p

    def copy_example(self, name: str = "customized") -> None:
        src = self.tools.repo / "examples" / name
        if not src.is_dir():
            raise MissingInput(f"examples/{name}")
        shutil.rmtree(self.project)
        shutil.copytree(src, self.project)

    def set_aibox_customization(self, aibox: dict, features: dict | None = None, name: str | None = None) -> None:
        """Replace the `customizations.aibox` of the project definition, written as plain JSON."""
        d = {"name": name or "demo", "image": "debian:13", "features": features or {}, "customizations": {"aibox": aibox}}
        self.definition(d)

    # ------------------------------------------------------------------ running
    def rid(self, prefix: str = "r") -> str:
        self._n += 1
        return f"{prefix}-{uuid.uuid4().hex[:8]}-{self._n}"

    unprivileged = False

    def drop_privileges(self) -> None:
        """Run the following commands as uid and gid 65534 where the suite runs as root (permission steps, HS-127 style).
        Without root the current user already honours the mode bits. Needs util-linux setpriv as root."""
        if os.geteuid() != 0:
            return
        sp = which_system("setpriv")
        if not sp:
            raise MissingInput("setpriv", "permission steps run as uid 65534 through setpriv where the suite runs as root")
        for dirpath, dirs, files in os.walk(self.root):
            for n in dirs + files:
                try:
                    os.lchown(os.path.join(dirpath, n), 65534, 65534)
                except OSError:
                    pass
        os.chown(self.root, 65534, 65534)
        self.unprivileged = True
        self._setpriv = sp

    def run(self, argv: list[str], *, extra_env: dict[str, str] | None = None, cwd=None, stdin: bytes | None = None,
            timeout: float = 60, seams_on: bool = True) -> Result:
        if self.unprivileged:
            argv = [self._setpriv, "--reuid=65534", "--regid=65534", "--clear-groups", *argv]
        return run(argv, env=self.env(extra_env, seams_on), cwd=cwd or self.project, stdin=stdin, timeout=timeout)

    def aibox(self, args: list[str], **kw) -> Result:
        return self.run([self._exe("aibox"), *args], **kw)

    def exe(self, name: str) -> str:
        return self._exe(name)

    def _exe(self, name: str) -> str:
        p = self.bin / name
        if not p.exists():
            raise MissingInput(f"--{name}", f"the {name} executable under test")
        return str(p)

    def cli(self, command: list[str], *, request_id: str | None = None, config: str | None = None, extra: list[str] | None = None,
            **kw) -> tuple[Result, str]:
        """`aibox <command> --project P --format json --request-id ID` (the common setup of journeys.md)."""
        rid = request_id or self.rid()
        argv = [*command, "--project", str(self.project), "--format", "json", "--request-id", rid, *(extra or [])]
        if config:
            argv += ["--config", config]
        return self.aibox(argv, **kw), rid

    def refresh(self, *extra: str, request_id: str | None = None, **kw) -> tuple[Result, str]:
        return self.cli(["refresh", *extra], request_id=request_id, **kw)

    def refresh_json(self, *extra: str, **kw) -> tuple[Result, dict | None, str]:
        r, rid = self.refresh(*extra, **kw)
        try:
            return r, r.json(), rid
        except ValueError:
            return r, None, rid

    # ------------------------------------------------------------------ places
    @property
    def generated(self) -> Path:
        return self.config / "aibox" / "generated"

    @property
    def current(self) -> Path:
        return self.generated / "current"

    def current_id(self) -> str | None:
        try:
            return os.path.basename(os.readlink(self.current))
        except OSError:
            return None

    def generation_dir(self, gid: str | None = None) -> Path:
        return self.generated / (gid or self.current_id() or "none")

    @property
    def local_store(self) -> Path:
        return self.state / "aibox" / "local-operations"

    @property
    def operator_store(self) -> Path:
        return self.state / "aibox" / "operations"

    @property
    def session_log(self) -> Path:
        return self.state / "aibox" / "logs" / "session.log"

    def calls(self, name: str | None = None) -> list[dict]:
        return fakes.calls(self.bin, name)

    def digest_inputs(self) -> dict:
        """Everything a refusal must leave unchanged: config tree, store tree, project tree."""
        from .core import tree_files
        return {"config": tree_files(self.config), "store": tree_files(self.state), "project": tree_files(self.project)}


def normalise(value, home: Home, ids: dict | None = None):
    """Replace the placeholders of the fixtures' counterparts: the project root becomes /ROOT, volatile members go."""
    from .core import subst
    return subst(value, {str(home.project): "/ROOT"})
