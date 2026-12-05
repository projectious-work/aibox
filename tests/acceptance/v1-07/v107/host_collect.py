"""Collecting the scan locations of interfaces.json for one container and image.

Each function stores captured bytes in the run's Artifacts under the name of the
location. Nothing is printed. A command that fails marks the location as not
readable instead of passing silently.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from .host_run import T_DOCKER, T_EXEC, T_SAVE, HostRun

PROC_ARGS = "for f in /proc/[0-9]*/cmdline; do tr '\\0' ' ' < \"$f\" 2>/dev/null; echo; done"
PROC_ENV = "for f in /proc/[0-9]*/environ; do cat \"$f\" 2>/dev/null; echo; done"


def container_inspect(run: HostRun, cid: str) -> dict | None:
    import json
    res = run.docker(["inspect", cid], capture=None)
    if not res.ok:
        return None
    try:
        return json.loads(res.out)[0]
    except (ValueError, IndexError):
        return None


def collect_container(run: HostRun, cid: str, *, exclude: list[str] | None = None, shell: bool = True) -> None:
    """container_logs, runtime_inspect_env and _labels of the container, container_fs (docker
    export, minus the delivered target), and the argv and environ of its processes."""
    res = run.docker(["logs", cid], capture="container_logs")
    if not res.ok:
        run.artifacts.mark_unreadable("container_logs")
    info = run.docker(["inspect", "--format", "{{json .Config.Env}}", cid], capture="runtime_inspect_env")
    if not info.ok:
        run.artifacts.mark_unreadable("runtime_inspect_env")
    lab = run.docker(["inspect", "--format", "{{json .Config.Labels}}", cid], capture="runtime_inspect_labels")
    if not lab.ok:
        run.artifacts.mark_unreadable("runtime_inspect_labels")
    export_to = os.path.join(run.rundir, f"export-{cid[:12]}.tar")
    res = run.docker(["export", "-o", export_to, cid], capture=None, timeout=T_SAVE)
    if res.ok and os.path.exists(export_to):
        run.artifacts.add_path("container_fs", prune_export(export_to, exclude or [], run))
    else:
        run.artifacts.mark_unreadable("container_fs")
    if shell:
        for loc, script in (("container_process_args", PROC_ARGS), ("container_process_env", PROC_ENV)):
            res = run.docker(["exec", cid, "sh", "-c", script], capture=loc, timeout=T_EXEC)
            if not res.ok:
                run.artifacts.mark_unreadable(loc)


def prune_export(path: str, exclude: list[str], run: HostRun) -> str:
    """The export tar without the delivered target (container_fs is scanned except for it)."""
    if not exclude:
        return path
    import tarfile
    out = path + ".pruned"
    skip = {e.lstrip("/") for e in exclude}
    with tarfile.open(path) as src, tarfile.open(out, "w") as dst:
        for m in src:
            if m.name.lstrip("./") in skip:
                continue
            dst.addfile(m, src.extractfile(m) if m.isfile() else None)
    os.unlink(path)
    return out


def collect_image(run: HostRun, image: str) -> None:
    """image_layers (docker save, with config and history), image_labels, runtime_inspect_*."""
    save_to = os.path.join(run.rundir, f"save-{abs(hash(image)) % 10**8}.tar")
    res = run.docker(["save", "-o", save_to, image], capture=None, timeout=T_SAVE)
    if res.ok and os.path.exists(save_to):
        run.artifacts.add_path("image_layers", save_to)
    else:
        run.artifacts.mark_unreadable("image_layers")
    hist = run.docker(["history", "--no-trunc", "--format", "{{.CreatedBy}}", image], capture="image_layers")
    if not hist.ok:
        run.artifacts.mark_unreadable("image_layers")
    for loc, fmt in (("image_labels", "{{json .Config.Labels}}"), ("runtime_inspect_labels", "{{json .Config.Labels}}"),
                     ("runtime_inspect_env", "{{json .Config.Env}}")):
        res = run.docker(["image", "inspect", "--format", fmt, image], capture=loc)
        if not res.ok:
            run.artifacts.mark_unreadable(loc)


def collect_volume(run: HostRun, volume: str, image: str, location: str = "home_volume") -> None:
    """The named volume's content, through a throwaway read-only container of the run's image."""
    out = os.path.join(run.rundir, f"volume-{abs(hash(volume)) % 10**8}.tar")
    res = run.docker(["run", "--rm", "-v", f"{volume}:/v:ro", "--entrypoint", "tar", image, "-C", "/v", "-cf", "-", "."],
                     capture=None, timeout=T_SAVE)
    if res.ok:
        with open(os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fh:
            fh.write(res.stdout)
        run.artifacts.add_path(location, out)
    else:
        run.artifacts.mark_unreadable(location)


def collect_host_dirs(run: HostRun, project: str | None = None) -> None:
    """generated_files, devcontainer_cli_cache, git, host_process_env and host_process_args."""
    if project:
        run.artifacts.add_path("generated_files", project)
    roots = [run.tmp] + [os.path.join(run.home, sub) for sub in (".devcontainer", ".cache", ".npm", ".docker")]
    for root in roots:
        for path in changed_files(root, run.window_start):
            run.artifacts.add_path("devcontainer_cli_cache", path)
    run.artifacts.add("host_process_args", "\n".join(" ".join(c.argv) for c in run.window_calls()).encode())


def changed_files(root: str, since: float) -> list[str]:
    """Files under root changed at or after `since`: what the current journey (or variant) produced."""
    out: list[str] = []
    if os.path.isfile(root) and not os.path.islink(root):
        return [root] if os.path.getmtime(root) >= since else []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(dirpath, name)
            try:
                if os.path.getmtime(p) >= since:
                    out.append(p)
            except OSError:
                pass
    return out


def collect_host_env(run: HostRun, env: dict[str, str]) -> None:
    run.artifacts.add("host_process_env", "\n".join(f"{k}={v}" for k, v in env.items()).encode())


def collect_git(run: HostRun, project: str) -> None:
    """Every object of the disposable project's repository, decompressed, plus the index."""
    env = run.env()
    res = run.sh(["git", "-C", project, "cat-file", "--batch-all-objects", "--batch"], env, None, T_DOCKER, capture="git")
    if not res.ok:
        run.artifacts.mark_unreadable("git")
    res = run.sh(["git", "-C", project, "ls-files", "-s"], env, None, T_DOCKER, capture="git")


def collect_buildx_history(run: HostRun) -> None:
    res = run.docker(["buildx", "history", "ls", "--format", "json"], capture="buildx_history")
    if not res.ok:
        run.artifacts.mark_unreadable("buildx_history")
        return
    import json
    for line in res.out.splitlines():
        try:
            ref = json.loads(line).get("ref") or json.loads(line).get("Ref")
        except ValueError:
            continue
        if ref:
            run.docker(["buildx", "history", "inspect", ref], capture="buildx_history")


def collect_journal(run: HostRun, since: float) -> None:
    """The engine journal for the run window, when the operator may read it."""
    stamp = __import__("time").strftime("%Y-%m-%d %H:%M:%S", __import__("time").localtime(since))
    res = run.sh(["journalctl", "--no-pager", "-u", "docker", "--since", stamp], run.env(), None, T_DOCKER,
                 capture="daemon_journal")
    if not res.ok:
        run.artifacts.mark_unreadable("daemon_journal")


def collect_files(run: HostRun, location: str, paths: list[str]) -> None:
    for p in paths:
        if os.path.exists(p):
            run.artifacts.add_path(location, p)


def collect_docs(run: HostRun) -> None:
    for sub in ("docs", "docs-site/content"):
        p = run.repo / sub
        if p.exists():
            run.artifacts.add_path("documentation", str(p))
