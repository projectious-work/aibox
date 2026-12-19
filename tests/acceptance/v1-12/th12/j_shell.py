"""J-TH-14 (the shell init), J-TH-13 (the Feature) and J-TH-18 (security and bounds)."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import subprocess
import time
from pathlib import Path

from tw11.core import T, run, sha256_bytes, tree_files, write

from . import installer
from .lib import FEAT, THEME, ThemeHome, journey, th, theme_def

FSRC = "features/src/workspace/theme"


def feature_files(t: T, name: str) -> list[Path]:
    root = t.tools.repo / FSRC
    return sorted(root.rglob(name)) if root.is_dir() else []


def pty_bash(args: list[str], env: dict, script: str, *, wait: float = 2.0) -> str:
    """Run bash on a pseudo-terminal, feed `script` line by line, return what was printed."""
    # bash takes its long options (--norc, --rcfile FILE, --login) before the single-letter ones, or it prints its usage and exits.
    long_opts: list[str] = []
    short_opts: list[str] = []
    it = iter(args)
    for a in it:
        if a == "--rcfile":
            long_opts += [a, next(it)]
        elif a.startswith("--"):
            long_opts.append(a)
        else:
            short_opts.append(a)
    master, slave = pty.openpty()
    p = subprocess.Popen(["bash", *long_opts, *short_opts], env=env, stdin=slave, stdout=slave, stderr=slave, close_fds=True,
                         preexec_fn=lambda: (os.setsid(), __import__("fcntl").ioctl(0, __import__("termios").TIOCSCTTY, 0)))
    os.close(slave)
    buf = b""

    def pump(sec):
        nonlocal buf
        end = time.monotonic() + sec
        while time.monotonic() < end:
            if select.select([master], [], [], 0.05)[0]:
                try:
                    d = os.read(master, 65536)
                except OSError:
                    return
                if not d:
                    return
                buf += d
    pump(wait)
    for line in script.splitlines():
        os.write(master, line.encode() + b"\n")
        pump(0.6)
    os.write(master, b"exit\n")
    pump(0.6)
    try:
        p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        p.kill()
    os.close(master)
    return buf.decode("utf-8", "replace")


FAKE_STARSHIP = "#!/bin/sh\necho \"$@\" >> \"$STARSHIP_LOG\"\nif [ \"$1\" = init ]; then echo 'STARSHIP_INIT_DONE=1'; fi\nexit 0\n"


def shell_home(t: T, theme: str = "nord") -> ThemeHome:
    h = ThemeHome(t)
    h.apply_input({"theme": theme, "mode": "dark", "signals": {"italic": True}})
    h.refresh_json("--scope", "tmux")
    write(h.bin / "starship", FAKE_STARSHIP, 0o755)
    return h


@journey("J-TH-14", "offline", ["TH-036", "TH-054", "TH-072", "TH-081", "TH-103"])
def j14(t: T) -> None:
    c = th(t)
    init = next((p for p in feature_files(t, "init.sh")), None)
    if not init:
        t.missing(f"{FSRC}/**/init.sh", "the shipped profile.d script and the init it sources", reqs=["TH-072", "TH-103"])
        return
    def env_of(h: ThemeHome, **extra):
        e = {"PATH": f"{h.bin}:/usr/bin:/bin", "HOME": str(h.home), "XDG_CONFIG_HOME": str(h.config), "XDG_STATE_HOME": str(h.state), "TERM": "xterm", "LANG": "C",
             "STARSHIP_LOG": str(h.root / "starship.log"), "AIBOX_THEME_INIT": str(init), "PS1": "$ ", **extra}
        return {k: v for k, v in e.items() if v is not None}
    def calls(h):
        p = h.root / "starship.log"
        return p.read_text().splitlines() if p.exists() else []
    # The profile.d script is the one the installer writes (the path of the init is substituted at install time, @INIT@ in the source);
    # its init path is pointed at the shipped init.sh, which the installed path /usr/local/share/aibox/... cannot be in a test (READINGS TH-R8, TH-R21).
    pkg = installer.stage(t, "shell")
    if pkg is None:
        t.missing("node", "J-TH-14 sources the profile script that the installer writes (the package is staged with node)", reqs=["TH-072", "TH-103"])
        return
    real = json.loads((t.tools.repo / FSRC / "pins.json").read_text())
    k = installer.Container(t, "shell", "amd64", real)
    r = k.run(t, pkg, pins_file=installer.test_pins(t, "shell", real, k.sha))
    t.check(r.exit == 0, "the installer writes the shell init", reqs="TH-103", result=r)
    installed = (k.root / "etc/profile.d/aibox-theme.sh").read_text() if r.exit == 0 else ""
    prof = t.tmp("profile") / "aibox-theme.sh"
    write(prof, re.sub(r"/usr/local/share/aibox/[0-9.]+/theme/init\.sh", str(init), installed))
    t.check("@INIT@" not in installed and str(init) in prof.read_text(), "the installed profile script names the init by its installed path", reqs="TH-103")
    src = f". {prof}"
    m = re.search(r"(^# >>> .*aibox.*theme.* >>>$.*?^# <<< .*aibox.*theme.* <<<$)", (k.root / "etc/bash.bashrc").read_text(), re.M | re.S) if r.exit == 0 else None
    t.check(bool(m), "the installer writes one marked block into /etc/bash.bashrc", reqs="TH-103")
    pane_rc = t.tmp("pane-rc") / "bash.bashrc"
    write(pane_rc, re.sub(r"/usr/local/share/aibox/[0-9.]+/theme/init\.sh", str(init), m.group(1) if m else "") + "\n")
    with t.case("interactive login shell"):
        h = shell_home(t)
        out = pty_bash(["--login", "--noprofile", "--norc", "-i"], env_of(h), f"{src}\necho SC=$STARSHIP_CONFIG\necho FN=$(type -t __aibox_theme_sync) LNAV=$(type -t lnav)\nenv | grep -c AIBOX_THEME_INIT_DONE\necho PC=$PROMPT_COMMAND")
        gen = h.generation_dir()
        t.check(f"SC={gen}" in out.replace(str(h.config / "aibox/generated/current"), str(gen)) or "SC=" + str(h.config / "aibox" / "generated" / "current" / "theme" / "starship.toml") in out or str(gen / "theme" / "starship.toml") in out, "STARSHIP_CONFIG points at the current generation", reqs="TH-072", actual=out[-400:])
        t.eq(calls(h).count("init bash"), 1, "starship init bash runs once", reqs="TH-072", actual=calls(h))
        # the answer of `type -t`, not the echoed input line, shows that both functions exist (minor 6 of the V1-12 verification)
        t.check("FN=function LNAV=function" in out, "__aibox_theme_sync and lnav are defined as functions", reqs=["TH-072", "TH-036"], actual=out[-300:])
        t.check(re.search(r"(?:^|[\r\n])0\s*$", out, re.M) is not None, "the guard variable is not exported to children", reqs="TH-103", actual=out[-200:])
        t.check(out.count("__aibox_theme_sync") >= 1 and out.split("PC=")[-1].count("__aibox_theme_sync") == 1, "__aibox_theme_sync is in PROMPT_COMMAND exactly once", reqs="TH-072", actual=out[-200:])
        # a second sourcing does nothing more
        out2 = pty_bash(["--login", "--noprofile", "--norc", "-i"], env_of(h), f"{src}\n{src}\n")
        t.eq(calls(h).count("init bash"), 2, "a second sourcing in the same shell does not run starship again (one run per shell)", reqs="TH-103", actual=calls(h))
    with t.case("generation change is picked up at the next prompt"):
        h = shell_home(t, "nord")
        first = h.generation_dir()
        h.apply_input({"theme": "dracula", "mode": "dark", "signals": {"italic": True}})
        h.refresh_json("--scope", "tmux")
        second = h.generation_dir()
        t.check(second != first, "a second generation exists", reqs="TH-072")
        link = h.generated / "current"
        link.unlink()
        link.symlink_to(first.name)  # the shell starts on the first generation
        envv = env_of(h)
        out = pty_bash(["--login", "--noprofile", "--norc", "-i"], envv,
                       f"{src}\necho E1=[$AIBOX_THEME_ID]\nln -sfn {second.name} {link}\necho E2=[$AIBOX_THEME_ID]\n")
        t.check("E1=[nord" in out and "E2=[dracula" in out, "the next prompt sources env.sh of the new generation (AIBOX_THEME_ID changes)", reqs="TH-072", actual=out[-300:])
        # a rc file that sets a value after the init keeps it when the generation changes (TH-081)
        h2 = shell_home(t, "nord")
        envv = env_of(h2)
        other = h2.root / "other-gen"
        out = pty_bash(["--login", "--noprofile", "--norc", "-i"], envv,
                       f"{src}\nexport EZA_COLORS=rc-value\nexport FZF_DEFAULT_OPTS=rc-fzf\nmv {h2.generated}/current {h2.generated}/cur-old\nmkdir -p {other}/theme\ncp {h2.generated}/cur-old/theme/*.* {other}/theme/ 2>/dev/null\nsed -i 's/nord/changed/' {other}/theme/env.sh 2>/dev/null\nln -s {other} {h2.generated}/current\n\necho EZA=$EZA_COLORS FZF=$FZF_DEFAULT_OPTS\nrm {h2.generated}/current\n\necho AFTER_RM=$STARSHIP_CONFIG\n")
        t.check("EZA=rc-value FZF=rc-fzf" in out, "values that the rc file set are still in place after the generation changed", reqs=["TH-081", "TH-072"], actual=out[-400:])
        t.check("Traceback" not in out and "No such file" not in out.split("AFTER_RM")[0][-300:], "a removed or dangling link prints nothing", reqs="TH-072", actual=out[-300:])
    with t.case("non-interactive and non-login without TMUX do nothing"):
        h = shell_home(t)
        r = subprocess.run(["bash", "--norc", "-c", f"{src}; echo SC=${{STARSHIP_CONFIG-UNSET}}"], env=env_of(h), capture_output=True, text=True, timeout=20)
        t.eq(r.stdout.strip(), "SC=UNSET", "the non-interactive shell prints and sets nothing", reqs="TH-072", actual=r.stdout + r.stderr)
        # The recovery shell of `aibox attach` is an interactive non-login bash outside tmux: it reads no profile.d, and the bashrc block
        # does nothing there (TMUX unset). It is started with the block the installer wrote as its rc file.
        out = pty_bash(["-i", "--rcfile", str(pane_rc)], env_of(h, TMUX=None), "echo SC=${STARSHIP_CONFIG-UNSET}\n")
        t.check("SC=UNSET" in out, "the non-login shell with TMUX unset (the recovery shell) sets nothing", reqs=["TH-072", "TH-103"], actual=out[-200:])
        t.eq(calls(h), [], "and runs no starship", reqs="TH-072", actual=calls(h))
    with t.case("opt-out and native starship.toml"):
        h = shell_home(t)
        out = pty_bash(["--login", "--noprofile", "--norc", "-i"], env_of(h, AIBOX_THEME_AUTOLOAD="0"), f"{src}\necho SC=${{STARSHIP_CONFIG-UNSET}}\n")
        t.check("SC=UNSET" in out and calls(h) == [], "AIBOX_THEME_AUTOLOAD=0 changes nothing and runs no starship", reqs="TH-072", actual=out[-200:])
        write(h.config / "starship.toml", "# mine\n")
        h.refresh_json("--scope", "tmux")
        out = pty_bash(["--login", "--noprofile", "--norc", "-i"], env_of(h), f"{src}\necho SC=${{STARSHIP_CONFIG-UNSET}} Y=${{YAZI_CONFIG_HOME-UNSET}}\n")
        t.check("SC=UNSET" in out, "a native starship.toml leaves STARSHIP_CONFIG unset", reqs=["TH-054", "TH-081"], actual=out[-200:])
        t.check(calls(h).count("init bash") == 1, "starship init still runs once (the native file is read by Starship itself)", reqs="TH-072", actual=calls(h))
    with t.case("pane shell (TMUX set, non-login)"):
        h = shell_home(t)
        out = pty_bash(["-i", "--rcfile", str(pane_rc)], env_of(h, TMUX="/tmp/x,1,0"), "echo SC=${STARSHIP_CONFIG-UNSET}\nenv | grep -c AIBOX_THEME_INIT_DONE\n")
        t.check("SC=UNSET" not in out and "SC=" in out, "the pane shell behaves like the login shell", reqs="TH-103", actual=out[-300:])
        t.check(re.search(r"(?:^|[\r\n])0\s*$", out, re.M) is not None, "the guard variable is not exported to its children", reqs="TH-103", actual=out[-200:])
        t.check(not any("send-keys" in " ".join(x["argv"]) for x in h.calls("tmux")), "no key is sent to any pane", reqs="TH-072")


@journey("J-TH-13", "offline", ["TH-002", "TH-055", "TH-060", "TH-100", "TH-101", "TH-102", "TH-104"])
def j13(t: T) -> None:
    c = th(t)
    repo = t.tools.repo
    src = repo / FSRC
    spec = c.interfaces["delivery"]["feature"]
    if not src.is_dir():
        t.missing(FSRC, "the Feature source of workspace/theme", reqs="TH-100")
        return
    meta_p, ins_p, pins_p = src / "devcontainer-feature.json", src / "install.sh", src / "pins.json"
    for p in (meta_p, ins_p, pins_p):
        t.check(p.is_file(), f"{p.relative_to(repo)} exists", reqs="TH-100")
    if meta_p.is_file():
        m = json.loads(meta_p.read_text())
        forb = ["mounts", "privileged", "capAdd", "securityOpt", "init", "entrypoint", "containerEnv", "onCreateCommand", "updateContentCommand", "postCreateCommand", "postStartCommand", "postAttachCommand", "initializeCommand"]
        t.eq([k for k in forb if k in m], [], "no forbidden metadata", reqs="TH-100")
        t.check(str(m.get("id", "")).endswith("theme"), "the Feature id is theme", reqs="TH-100")
        t.eq(((m.get("options") or {}).get("version") or {}).get("enum"), ["1.0.0"], "option version enum [1.0.0]", reqs="TH-100")
        t.check("workspace/terminal" in json.dumps(m.get("installsAfter", [])), "installsAfter names workspace/terminal", reqs="TH-101")
        t.check(not m.get("dependsOn"), "dependsOn is empty (requires is documented, not enforced)", reqs="TH-101")
    if pins_p.is_file():
        pins = json.loads(pins_p.read_text())
        t.eq(c.validate("pins", pins), [], "pins.json validates", reqs="TH-102")
        t.eq([i["name"] for i in pins.get("items", []) if i.get("status") == "unverified" and not i.get("check")], [], "every unverified entry names its check", reqs="TH-102")
    t.eq(c.validate("pins", c.json("fixtures/delivery/pins.draft.json")), [], "the draft pins fixture validates", reqs="TH-102")
    for rel in sorted((c.spec / "fixtures" / "delivery" / "invalid").glob("*.json")):
        t.check(bool(c.validate("pins", json.loads(rel.read_text()))), f"{rel.name} is rejected", reqs="TH-102")
    if ins_p.is_file():
        lib = repo / "features" / "lib" / "aibox-feature.sh"
        body = "\n".join(ln for ln in ((lib.read_text() if lib.is_file() else "") + "\n" + ins_p.read_text()).splitlines() if not ln.strip().startswith("#"))
        t.check("AIBOX_FEATURE_VERIFICATION_FAILED" in body or "VERIFICATION_FAILED" in body, "the installer fails with AIBOX_FEATURE_VERIFICATION_FAILED", reqs=["TH-102", "TH-060"])
        t.check("0.0.1" not in body and ("version" in body.lower()), "the installer checks the version option", reqs="TH-100")
        t.check(len(re.findall(r"bash\.bashrc", body)) >= 1, "the installer writes the bashrc block", reqs="TH-103")
        allowed = ("/usr/local/bin/aibox-theme", "/usr/local/bin/starship", "/etc/profile.d/aibox-theme.sh", "/usr/local/share/aibox/", "/etc/bash.bashrc", "$", "/tmp/", "/etc/os-release", "/dev/null", "/proc", "/var/lib/apt", "/var/cache", "/usr/bin/", "/bin/", "/usr/local/lib")
        bad = [m.group(1) for m in re.finditer(r"(?:install(?: -[A-Za-z]+(?: \S+)?)*|cp(?: -\S+)*|ln(?: -\S+)*|mv|mkdir(?: -\S+)*|chmod|tee)\s+[^\n|;&]*?(/[A-Za-z0-9_./-]+)\s*(?:$|[;&|])", body, re.M) if not m.group(1).startswith(allowed)]
        t.eq(bad[:5], [], "the installer installs only the paths of delivery.feature.installs", reqs="TH-100")
    with t.case("the terminal Feature at 1.1.0 and runtime unchanged"):
        tm = json.loads((repo / "features/src/workspace/terminal/devcontainer-feature.json").read_text())
        t.eq(((tm.get("options") or {}).get("version") or {}).get("enum"), ["1.1.0"], "workspace/terminal option version is 1.1.0", reqs=["TH-104", "TW-008"])
        t.eq(tm.get("version"), "1.1.0", "workspace/terminal version is 1.1.0", reqs="TH-104")
        base = run(["git", "show", "origin/main:features/src/workspace/runtime/devcontainer-feature.json"], env={"PATH": "/usr/bin:/bin"}, cwd=repo)
        if base.exit != 0:
            t.missing("origin/main", "the byte comparison of workspace/runtime needs the branch main", reqs="TH-104")
        else:
            t.eq(base.stdout, (repo / "features/src/workspace/runtime/devcontainer-feature.json").read_bytes(), "the workspace/runtime manifest is unchanged byte for byte", reqs="TH-104")
    with t.case("the installer against fakes of dpkg, curl and the archive"):
        installer_cases(t, c, repo, src)
    with t.case("reproducible build and corrupted binary"):
        if not t.tools.go:
            t.missing("go", "two builds are compared by SHA-256 (the gate image has Go)", reqs="TH-101")
            return
        env = {"PATH": os.path.dirname(t.tools.go) + ":/usr/bin:/bin", "HOME": str(t.tmp("gh")), "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=readonly -modcacherw", "CGO_ENABLED": "0", "GOOS": "linux",
               "GOMODCACHE": os.environ.get("GOMODCACHE", os.path.expanduser("~/go/pkg/mod"))}
        digs = []
        for i in (1, 2):
            out = t.tmp(f"thb{i}")
            e = dict(env, GOCACHE=str(t.tmp(f"gc{i}")), GOARCH="amd64")
            r = run([t.tools.go, "build", "-trimpath", "-buildvcs=false", "-tags", "thtest", "-ldflags", "-s -w -buildid=", "-o", str(out / "aibox-theme"), "./cmd/aibox-theme"], env=e, cwd=repo, timeout=900)
            t.check(r.exit == 0, f"go build ./cmd/aibox-theme (build {i})", reqs="TH-101", result=r)
            digs.append(sha256_bytes((out / "aibox-theme").read_bytes()) if (out / "aibox-theme").exists() else None)
        t.check(digs[0] is not None and digs[0] == digs[1], "two builds give equal SHA-256", reqs="TH-101", actual=digs)


@journey("J-TH-18", "offline", ["TH-037", "TH-071", "TH-073", "TH-093", "TH-105"])
def j18(t: T) -> None:
    c = th(t)
    meta = ["$(touch PWNED)", "`touch PWNED`", "a\"b", "a'b", "a\nb", "a;b", "#{client_name}", "..", "../x", "a b", "-x", "a\\b", "%(x)"]
    keys = ["theme", "mode", "variant", "prompt"]
    for key in keys:
        for val in meta:
            with t.case(f"{key}={val!r}"):
                h = ThemeHome(t)
                h.definition(theme_def({key: val}))
                before = tree_files(h.root / "home")
                r, doc, _ = h.refresh_json("--scope", "tmux")
                t.check(r.exit != 0 or (doc or {}).get("outcome") != "succeeded", "the value is refused", reqs="TH-037", result=r)
                t.check(h.current_id() is None, "no generation is written", reqs="TH-037")
                t.check(not (h.project / "PWNED").exists() and not (h.root / "PWNED").exists() and not any(p.name == "PWNED" for p in h.root.rglob("PWNED")), "nothing was executed", reqs="TH-037")
    for field in ("themes", "prefix-key"):
        for val in meta:
            with t.case(f"theme_switch.{field}={val!r}"):
                h = ThemeHome(t)
                ts = {"themes": [val]} if field == "themes" else {"prefix-key": val}
                h.definition(theme_def({"theme": "nord", "tmux": {"theme_switch": ts}}))
                r, doc, _ = h.refresh_json("--scope", "tmux")
                t.check(r.exit != 0 or (doc or {}).get("outcome") != "succeeded", "the value is refused before any change", reqs="TH-037", result=r)
                t.check(h.current_id() is None and not any(p.name == "PWNED" for p in h.root.rglob("PWNED")), "no generation, nothing executed", reqs="TH-037")
    with t.case("unlisted environment variables change nothing"):
        a, b = ThemeHome(t), ThemeHome(t)
        for h in (a, b):
            h.apply_input({"theme": "nord", "mode": "dark", "signals": {"italic": True}})
        a.refresh_json("--scope", "tmux")
        link = b.root / "outside"
        link.mkdir()
        junk = {"AIBOX_THEME_DIR": str(b.root / "x"), "AIBOX_HOST_THEME_MODE": "light", "AIBOX_THEME": "dracula"}
        rb, _, _ = b.refresh_json("--scope", "tmux", extra_env=junk)
        # READINGS TH-R19: the settings loader of aibox refuses an unregistered AIBOX_ name (CFG-040, reason unknown_environment_name) and
        # changes nothing; a build that ignored the names would give the bytes of `a`. Either way the generation never depends on them.
        if rb.exit == 0:
            t.eq({k: sha256_bytes(v) for k, v in a.theme_files().items()}, {k: sha256_bytes(v) for k, v in b.theme_files().items()}, "AIBOX_THEME_DIR, AIBOX_HOST_THEME_MODE and AIBOX_THEME do not change the generation", reqs=["TH-037", "TH-093"])
        else:
            t.check("unknown_environment_name" in rb.err and not b.theme_files() and b.current_id() is None, "aibox refuses the unlisted names (CFG-040) and writes nothing", reqs=["TH-037", "TH-093"], result=rb)
        # aibox-theme honours no override from the environment (TH-105): its output does not depend on the names.
        for args in (["status", "--format", "json"], ["list", "--format", "json"], ["show", "starship"]):
            plain, withjunk = a.theme_cli(args), a.theme_cli(args, extra_env=junk)
            t.check(plain.exit == withjunk.exit and plain.out == withjunk.out, f"aibox-theme {args[0]} ignores AIBOX_THEME_DIR, AIBOX_HOST_THEME_MODE and AIBOX_THEME", reqs=["TH-105", "TH-037"], result=withjunk)
    with t.case("aibox-theme writes only the choice file and makes no connection"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord", "mode": "dark"})
        h.refresh_json("--scope", "tmux")
        # The recorder of the wrappers (bin/calls.jsonl) is the suite's own log of the call, not a file of the product.
        skip = lambda k: k.startswith("bin/calls.jsonl")
        before = tree_files(h.root)
        for args in (["status", "--format", "json"], ["list", "--format", "json"], ["show", "starship"], ["--version"]):
            r = h.theme_cli(args)
        after = tree_files(h.root)
        t.eq({k for k in after if (k not in before or after[k] != before.get(k)) and not skip(k)}, set(), "status, list, show and --version change no file", reqs=["TH-071", "TH-105"])
        t.check(not any("send-keys" in " ".join(x["argv"]) for x in h.calls("tmux")), "no send-keys is issued", reqs="TH-073")
        t.eq([x for x in h.calls() if x.get("tool") in ("curl", "wget", "nc", "ssh", "git")], [], "no network-capable tool is run", reqs="TH-105")
    with t.case("a native override of 50 MiB is read by stat only"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord", "mode": "dark"})
        h.refresh_json("--scope", "tmux")
        big = h.config / "starship.toml"
        with open(big, "wb") as f:
            f.truncate(50 * 1024 * 1024)
        t0 = time.monotonic()
        r = h.theme_cli(["status", "--format", "json"])
        t.check(r.exit == 0 and time.monotonic() - t0 < 5, "status answers quickly with exit 0", reqs=["TH-105", "TH-071"], result=r)
        try:
            t.eq(r.json()["surfaces"]["starship"]["source"], "native", "the 50 MiB file counts as native", reqs="TH-071")
        except Exception:  # noqa: BLE001
            t.check(False, "status prints JSON", reqs="TH-071", result=r)
    with t.case("a symbolic XDG_CONFIG_HOME"):
        h = ThemeHome(t)
        h.apply_input({"theme": "nord", "mode": "dark"})
        out = h.root / "elsewhere"
        out.mkdir()
        link = h.root / "cfglink"
        link.symlink_to(out)
        out.chmod(0o700)
        h.seam_env["XDG_CONFIG_HOME"] = str(link)
        r, doc, _ = h.refresh_json("--scope", "tmux", extra_env={"XDG_CONFIG_HOME": str(link)})
        t.check(r.exit == 0 and (doc or {}).get("outcome") == "succeeded", "a symbolic XDG_CONFIG_HOME to an own, private directory is accepted (TW-014)", reqs="TH-037", result=r)
        t.check("symlinked_parent" in ((doc or {}).get("warnings") or []) or "symlinked_parent" in json.dumps(doc or {}), "and the result carries symlinked_parent", reqs="TH-037", actual=(doc or {}).get("warnings"))
        t.check((out / "aibox" / "generated" / "current" / "theme" / "selection.json").is_file(), "the theme part is written below the link target", reqs="TH-037")


def installer_cases(t: T, c, repo: Path, src: Path) -> None:
    """J-TH-13 step "run the installer against fakes of dpkg, curl and the archive" and its expected results (TH-100 to TH-104)."""
    real = json.loads((src / "pins.json").read_text())
    pkg = installer.stage(t, "a")
    if pkg is None:
        t.missing("node", "the Feature package is staged by scripts/v1-05-features.mjs (the gate image has node)", reqs=["TH-101", "TH-102"])
        return
    pkg2 = installer.stage(t, "b")
    t.eq((pkg / "SHA256SUMS").read_bytes(), (pkg2 / "SHA256SUMS").read_bytes(), "two stagings of the package give equal SHA256SUMS", reqs="TH-101")
    sums = {ln.split()[1]: ln.split()[0] for ln in (pkg / "SHA256SUMS").read_text().splitlines() if ln.strip()}
    t.check(all(sha256_bytes((pkg / f).read_bytes()) == d for f, d in sums.items()), "SHA256SUMS covers the files of the package", reqs="TH-101")
    t.check({"bin/aibox-theme-linux-amd64", "bin/aibox-theme-linux-arm64", "pins.json", "init/init.sh", "profile.d/aibox-theme.sh"} <= set(sums), "SHA256SUMS lists both executables, pins.json and the init files", reqs="TH-101")
    version = json.loads((pkg / "devcontainer-feature.json").read_text())["version"]
    for arch in ("amd64", "arm64"):
        with t.case(f"install on {arch}"):
            k = installer.Container(t, f"i-{arch}", arch, real)
            pins = installer.test_pins(t, f"i-{arch}", real, k.sha)
            before = k.tree()
            r = k.run(t, pkg, pins_file=pins)
            t.eq(r.exit, 0, "the installer exits 0", reqs="TH-100", result=r)
            after = k.tree()
            changed = sorted(f for f, v in after.items() if before.get(f) != v and v != "dir")
            t.eq(changed, sorted(["etc/bash.bashrc", "etc/profile.d/aibox-theme.sh", "usr/local/bin/aibox-theme", "usr/local/bin/starship",
                                  f"usr/local/share/aibox/{version}/theme/init.sh", "usr/local/share/aibox/theme/feature.json", "var/lib/aibox-features/workspace/theme/version"]),
                 "exactly the items of delivery.feature.installs are written (and the repeat marker of the Feature library)", reqs="TH-100")
            mode = lambda rel: (k.root / rel).stat().st_mode & 0o777
            t.eq((mode("usr/local/bin/aibox-theme"), mode("usr/local/bin/starship")), (0o755, 0o755), "the executables are 0755", reqs="TH-100")
            t.eq((mode("etc/profile.d/aibox-theme.sh"), mode(f"usr/local/share/aibox/{version}/theme/init.sh"), mode("usr/local/share/aibox/theme/feature.json")), (0o644, 0o644, 0o644), "the init files and the marker are 0644", reqs="TH-100")
            t.check(f"aibox-theme 1.0.0 {arch}" in (k.root / "usr/local/bin/aibox-theme").read_text(), f"the executable of {arch} is installed", reqs="TH-100")
            rc = (k.root / "etc/bash.bashrc").read_text()
            begins = re.findall(r"^# >>> .*aibox.*theme.* >>>$", rc, re.M)
            t.eq(len(begins), 1, "one marked block is appended to /etc/bash.bashrc", reqs="TH-103")
            t.check(rc.startswith(installer.BASHRC) and rc[len(installer.BASHRC):].strip().startswith("# >>>"), "the rest of /etc/bash.bashrc is byte-equal", reqs="TH-103")
            marker = json.loads((k.root / "usr/local/share/aibox/theme/feature.json").read_text())
            t.eq(sorted(marker), sorted(c.interfaces["delivery"]["feature"]["marker"]["members"]), "the marker has the members of delivery.feature.marker", reqs="TH-104")
            t.check(all(sorted(i) == ["kind", "name", "sha256", "value"] for i in marker["items"]), "every marker item is {name, kind, value, sha256}", reqs="TH-104")
            t.eq((marker["featureVersion"], marker["assetRoot"]), (version, f"/usr/local/share/aibox/{version}/theme/"), "the marker names the version and the asset root", reqs="TH-104")
            starship = next(i for i in marker["items"] if i["name"] == "starship")
            pinned = next(i for i in real["items"] if i["name"] == "starship")
            t.eq((starship["value"], starship["sha256"]), (pinned["version"], k.sha), "the marker copies the item of pins.json (version and digest of the archive)", reqs=["TH-102", "TH-104"])
            tool = next(i for i in marker["items"] if i["name"] == "aibox-theme")
            t.eq(tool["sha256"], sums[f"bin/aibox-theme-linux-{arch}"], "the marker carries the digest of the packaged executable", reqs="TH-104")
            # the block is the bashrc of a pane: extract it as installed and run it where TMUX is set
            r2 = k.run(t, pkg, pins_file=pins)
            t.check(r2.exit == 0 and k.tree() == after, "a second run changes nothing (the block is appended once)", reqs="TH-103", result=r2)
            if arch == "amd64":
                block = re.search(r"(^# >>> .*aibox.*theme.* >>>$.*?^# <<< .*aibox.*theme.* <<<$)", rc, re.M | re.S)
                t.check(bool(block), "the installed bashrc block is bounded by marker lines", reqs="TH-103")
                if block:
                    init = next(iter(feature_files(t, "init.sh")))
                    pane_rc = t.tmp("pane-rc") / "bash.bashrc"
                    write(pane_rc, block.group(1).replace(f"/usr/local/share/aibox/{version}/theme/init.sh", str(init)) + "\n")
                    t.check(f". \"{init}\"" in pane_rc.read_text(), "the block sources the installed init", reqs="TH-103")
                    t.check("TMUX" in block.group(1), "the block acts only where TMUX is set", reqs="TH-103")
    with t.case("the corrupted binary"):
        bad = installer.stage(t, "corrupt")
        k = installer.Container(t, "corrupt", "amd64", real)
        pins = installer.test_pins(t, "corrupt", real, k.sha)
        (bad / "bin" / "aibox-theme-linux-amd64").write_text("#!/bin/sh\necho tampered\n")
        before = k.tree()
        r = k.run(t, bad, pins_file=pins)
        t.check(r.exit != 0 and "AIBOX_FEATURE_VERIFICATION_FAILED" in r.err and "aibox-theme-linux-amd64" in r.err, "a corrupted packaged binary fails with AIBOX_FEATURE_VERIFICATION_FAILED naming the file", reqs=["TH-101", "TH-060"], result=r)
        t.eq(k.tree(), before, "and nothing is installed", reqs="TH-101")
    with t.case("the version option 0.0.1"):
        k = installer.Container(t, "v001", "amd64", real)
        pins = installer.test_pins(t, "v001", real, k.sha)
        before = k.tree()
        r = k.run(t, pkg, version="0.0.1", pins_file=pins)
        t.check(r.exit != 0 and "UNSUPPORTED_VERSION" in r.err and "0.0.1" in r.err, "version 0.0.1 is refused with AIBOX_FEATURE_UNSUPPORTED_VERSION", reqs="TH-100", result=r)
        t.eq(k.tree(), before, "and nothing is installed", reqs="TH-100")
    with t.case("an unverified pin"):
        for label, kw in (("status unverified", {"status": "unverified"}), ("null digest", {}), ("null version", {"version": None})):
            k = installer.Container(t, f"u-{label}", "amd64", real)
            pins = installer.test_pins(t, f"u-{label}", real, k.sha, **kw)
            if label == "null digest":
                d = json.loads(pins.read_text())
                d["items"][0]["sha256"]["amd64"] = None
                pins.write_text(json.dumps(d, indent=2) + "\n")
            before = k.tree()
            r = k.run(t, pkg, pins_file=pins)
            t.check(r.exit != 0 and "VERIFICATION_FAILED" in r.err and "starship" in r.err, f"an unverified pin ({label}) fails the build with VERIFICATION_FAILED", reqs="TH-102", result=r)
            t.eq(k.tree(), before, f"and changes nothing ({label})", reqs="TH-102")
        draft = c.json("fixtures/delivery/pins.draft.json")
        k = installer.Container(t, "draft", "amd64", real)
        pf = t.tmp("draft-pins") / "pins.json"
        write(pf, json.dumps(draft, indent=2) + "\n")
        before = k.tree()
        r = k.run(t, pkg, pins_file=pf)
        t.check(r.exit != 0 and "VERIFICATION_FAILED" in r.err, "the draft pins file is refused by the installer", reqs="TH-102", result=r)
        t.eq(k.tree(), before, "and changes nothing (draft)", reqs="TH-102")
    with t.case("a changed archive"):
        k = installer.Container(t, "swap", "amd64", real)
        pins = installer.test_pins(t, "swap", real, "0" * 64)
        before = k.tree()
        r = k.run(t, pkg, pins_file=pins)
        t.check(r.exit != 0 and "VERIFICATION_FAILED" in r.err and "starship.tar.gz" in r.err, "an archive that differs from its pinned digest fails with VERIFICATION_FAILED", reqs="TH-102", result=r)
        t.eq(k.tree(), before, "and changes nothing (archive)", reqs="TH-102")
