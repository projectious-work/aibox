"""Build, in a test world, the credential and doctor states of fixtures/credentials/cases.json and fixtures/doctor/cases.json."""

from __future__ import annotations

import json
import os
import socket
from pathlib import Path

from .gitutil import git
from .lib import Rv, T, write

FILES = {"gh_hosts_file": ".config/gh/hosts.yml", "ssh_key_file": ".ssh/id_ed25519", "netrc_file": ".netrc", "git_credentials_file": ".git-credentials"}
NOTE_VARS = {"EXAMPLE_FIXTURE_NOTE"}


class Planted:
    """What a state put into the world, so that a journey can scan for it and clean up."""

    def __init__(self):
        self.sockets: list[socket.socket] = []
        self.values: list[str] = []

    def close(self):
        for s in self.sockets:
            s.close()


def apply_credentials(rv: Rv, st: dict, canary: str, repo: Path | None) -> Planted:
    """env names set to a canary-bearing value, credential files created (mode 0000), a socket, helpers and an askpass in the global
    git configuration, remotes in the repository. The product is never given a value it should print."""
    pl = Planted()
    for name in st.get("env", []):
        rv.env_extra[name] = "note" if name in NOTE_VARS else f"{canary}-{name}"
    for kind in st.get("files", []):
        p = rv.home / FILES[kind]
        write(p, f"token: {canary}\n", 0o600)
        os.chmod(p, 0o000)
    if st.get("socket"):
        sp = rv.base / "agent.sock"
        s = socket.socket(socket.AF_UNIX)
        s.bind(str(sp))
        s.listen(1)
        pl.sockets.append(s)
        rv.env_extra["SSH_AUTH_SOCK"] = str(sp)
    gc = rv.home / ".gitconfig"
    for h in st.get("helpers", []):
        git(rv.home, "config", "--file", str(gc), "--add", "credential.helper", h)
    if st.get("askpassConfig"):
        git(rv.home, "config", "--file", str(gc), "core.askPass", "/bin/true")
    if repo is not None:
        for i, url in enumerate(st.get("remotes", [])):
            git(repo, "config", f"remote.cred{i}.url", url)
    return pl


def apply_doctor_state(t: T, rv: Rv, st: dict, canary: str):
    """Returns (cwd, Planted). Fake tools are installed by the caller from st['tools'] (see make_world)."""
    work = rv.work
    if st["repo"]["isRepo"]:
        repo = rv.repo("basic", dest="doc-repo")
        if st["repo"]["remoteUrl"]:
            git(repo, "config", "remote.origin.url", st["repo"]["remoteUrl"])
        cwd = repo
    else:
        repo = None
        cwd = work / "not-a-repo"
        cwd.mkdir(exist_ok=True)
    pl = apply_credentials(rv, st["credentials"], canary, repo)
    for name, present in st["nativeOverrides"].items():
        if present:
            path = {"gitconfig": rv.home / ".config/git/config", "lazygit": rv.config / "lazygit/config.yml", "gh-dash": rv.config / "gh-dash/config.yml"}[name]
            write(path, "# native file\n" if name != "gitconfig" else "[user]\n\tname = Native\n")
    if st["themeId"] and not st["themeUnknown"]:
        pass
    return cwd, pl


def make_world(t: T, st: dict, label: str = "doc") -> Rv:
    tools = st["tools"]
    rv = Rv(t, delta=bool(tools["delta"]), gh=bool(tools["gh"]), gh_dash=bool(tools["gh-dash"]), lazygit=bool(tools["lazygit"]), vim=st["vimPresent"],
            git_real=False, label=label)
    # git: real git behind a wrapper that reports the version of the state
    if tools["git"]:
        rv.fakes.install("usr/bin/git", "git", exec=rv.tools.real_git, version=f"git version {tools['git']}")
    for name, rel, fmt in (("delta", "usr/local/bin/delta", "delta {}"), ("lazygit", "usr/local/bin/lazygit", "lazygit version={}, build source=binaryRelease"),
                           ("gh", "usr/bin/gh", "gh version {} (2026-01-01)"), ("gh-dash", "usr/local/lib/aibox/review/gh-dash", "gh-dash version {}")):
        if tools[name]:
            rv.fakes.configure(name, version=fmt.format(tools[name]))
    hosts = " ".join(st["githubHosts"]) if not st["hostsDefault"] else ""
    rv.fakes.configure("tmux", tmux_hosts=hosts)
    aliases = ",".join(f"{a}={h}" for a, h in st["sshAliases"].items())
    rv.write_marker(ssh_aliases=aliases)
    exp = st["expected"]
    pins = {"schemaVersion": "aibox.review-pins/v1", "items": [
        {"name": "delta", "kind": "release-archive", "source": "test", "version": exp["delta"], "status": "verified" if exp["delta"] else "unverified",
         "sha256": {"amd64": "0" * 64 if exp["delta"] else None, "arm64": "0" * 64 if exp["delta"] else None}, "check": "test"},
        {"name": "gh-dash", "kind": "release-archive", "source": "test", "version": exp["gh-dash"], "status": "verified" if exp["gh-dash"] else "unverified",
         "sha256": {"amd64": None, "arm64": None}, "check": "test"}]}
    write(rv.root / "usr/local/share/aibox/review/pins.json", json.dumps(pins, indent=2) + "\n")
    rv.system_gitconfig("/home/other/.config/aibox/review/current/gitconfig" if st["includePathMismatch"] else "~/.config/aibox/review/current/gitconfig")
    return rv


def finish_doctor_state(t: T, rv: Rv, st: dict) -> None:
    """After the credentials and native files exist: theme record, render (through the product), staleness, LG_CONFIG_FILE."""
    if st["themeId"]:
        if st["themeUnknown"]:
            rv.write_selection(theme_id=st["themeId"])
        else:
            rv.write_selection(theme_id=st["themeId"], family=st["themeId"].split("-")[0], mode="dark")
    if st["renderPresent"]:
        rv.run(["render", "--format", "json"])
    if st["stale"] and st["themeId"]:
        p = rv.config / "aibox/generated/current/theme/selection.json"
        p.write_text(p.read_text() + "\n")
    if st["lazygitConfigApplied"]:
        rv.env_extra["LG_CONFIG_FILE"] = f"{rv.home}/.config/aibox/review/current/lazygit.yml,{rv.config}/lazygit/config.yml"
    else:
        rv.env_extra.pop("LG_CONFIG_FILE", None)
