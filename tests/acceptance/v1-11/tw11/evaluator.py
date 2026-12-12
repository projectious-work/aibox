"""The option evaluator of `render.optionEvaluation`: set-option, set-hook and bind-key lines of a tmux.conf
evaluated in order (later lines replace earlier ones, append lines append). Pure Python, stdlib only.

With a real tmux of the pinned version the journeys additionally run `tmux -f conf` on a private socket and compare
(`real_options`); the reference evaluator of the specification tooling is not used: this one is written from
`interfaces.json` `render.optionEvaluation`."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field


def tokenize(line: str) -> list[str]:
    """tmux-style word splitting: whitespace separated, 'single' and "double" quotes (with backslash in double),
    a leading # starts a comment. Returns the words with quotes removed."""
    out: list[str] = []
    cur, have, i, n = "", False, 0, len(line)
    while i < n:
        ch = line[i]
        if ch in " \t":
            if have:
                out.append(cur)
                cur, have = "", False
            i += 1
        elif ch == "#" and not have:
            break
        elif ch == "'":
            j = line.find("'", i + 1)
            j = n if j < 0 else j
            cur += line[i + 1:j]
            have = True
            i = j + 1
        elif ch == '"':
            i += 1
            while i < n and line[i] != '"':
                if line[i] == "\\" and i + 1 < n and line[i + 1] in '"\\$':
                    cur += line[i + 1]
                    i += 2
                else:
                    cur += line[i]
                    i += 1
            have = True
            i += 1
        elif ch == "\\" and i + 1 < n:
            cur += line[i + 1]
            have = True
            i += 2
        else:
            cur += ch
            have = True
            i += 1
    if have:
        out.append(cur)
    return out


def logical_lines(text: str) -> list[str]:
    out, buf = [], ""
    for raw in text.splitlines():
        if raw.rstrip().endswith("\\") and not raw.rstrip().endswith("\\\\"):
            buf += raw.rstrip()[:-1] + " "
            continue
        out.append(buf + raw)
        buf = ""
    if buf:
        out.append(buf)
    return out


def parse_flags(args: list[str], valued: str) -> tuple[dict, list[str]]:
    flags: dict = {}
    rest: list[str] = []
    k = 0
    while k < len(args):
        a = args[k]
        if a == "--":
            rest += args[k + 1:]
            break
        if a.startswith("-") and len(a) > 1 and not rest:
            j = 1
            while j < len(a):
                f = a[j]
                if f in valued:
                    v = a[j + 1:]
                    if not v:
                        k += 1
                        v = args[k] if k < len(args) else ""
                    flags[f] = v
                    break
                flags[f] = True
                j += 1
        else:
            rest.append(a)
        k += 1
    return flags, rest


@dataclass
class Evaluated:
    options: dict[str, str] = field(default_factory=dict)
    hooks: dict[str, str] = field(default_factory=dict)
    bindings: list[tuple[str, str, list[str]]] = field(default_factory=list)   # (table, key, command tokens)
    unbound: list[tuple[str, str]] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    def binding_map(self) -> dict[tuple[str, str], list[str]]:
        return {(t, k): c for t, k, c in self.bindings}


def evaluate(text: str) -> Evaluated:
    ev = Evaluated()
    for line in logical_lines(text):
        toks = tokenize(line)
        if not toks:
            continue
        cmd, args = toks[0], toks[1:]
        if cmd in ("set-option", "set", "set-window-option", "setw", "set-hook"):
            flags, rest = parse_flags(args, "t")
            if not rest:
                continue
            name = rest[0]
            val = rest[1] if len(rest) > 1 else ""
            hook = cmd == "set-hook" or name.startswith(("pane-died", "after-", "client-"))
            dst = ev.hooks if hook else ev.options
            if hook and "[" not in name:
                pass
            if flags.get("u"):
                dst.pop(name, None)
            elif flags.get("a"):
                dst[name] = dst.get(name, "") + val
            elif flags.get("o") and name in dst:
                pass
            else:
                dst[name] = val
            if hook:
                ev.options[name] = dst[name] if name in dst else ev.options.get(name, "")
        elif cmd in ("bind-key", "bind"):
            flags, rest = parse_flags(args, "TNt")
            if not rest:
                continue
            table = flags.get("T") or ("root" if flags.get("n") else "prefix")
            key, command = rest[0], rest[1:]
            ev.bindings = [b for b in ev.bindings if (b[0], b[1]) != (table, key)]
            ev.bindings.append((table, key, command))
            ev.unbound = [u for u in ev.unbound if u != (table, key)]
        elif cmd in ("unbind-key", "unbind"):
            flags, rest = parse_flags(args, "T")
            table = flags.get("T") or ("root" if flags.get("n") else "prefix")
            if flags.get("a"):
                ev.bindings = [b for b in ev.bindings if b[0] != table]
            elif rest:
                ev.bindings = [b for b in ev.bindings if (b[0], b[1]) != (table, rest[0])]
                ev.unbound.append((table, rest[0]))
        elif cmd in ("run-shell", "run"):
            ev.runs.append(" ".join(a for a in args if not a.startswith("-")))
        elif cmd == "source-file":
            ev.sources.append(args[-1] if args else "")
    return ev


NOCOLOUR = re.compile(r"#[0-9a-fA-F]{6}\b|\bcolou?r\d+\b|\b(fg|bg|fill)=(?!default\b|terminal\b)[A-Za-z0-9#]+|\b(red|green|blue|yellow|magenta|cyan|white|black)\b")


def colour_literals(text: str) -> list[str]:
    """Colour literals outside comments (TW-018). `#[reverse]` and similar attributes are not colours."""
    out = []
    for line in logical_lines(text):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        out += NOCOLOUR.findall(s) and [m.group(0) for m in NOCOLOUR.finditer(s)]
    return out


ARRAY_JOIN = {"update-environment": " ", "terminal-features": ",", "terminal-overrides": ","}


def real_options(tmux: str, conf: str, workdir: str, names: list[str], env: dict) -> dict[str, str] | None:
    """Start a private server with `-f conf` and read each name with show-options -gv (hooks with show-hooks -g)."""
    sock = os.path.join(workdir, "eval.sock")
    base = [tmux, "-u", "-S", sock]  # -u: no locale in the sandbox; without it tmux shows non-ASCII as "_" (R-REAL-TMUX)
    try:
        subprocess.run([*base, "-f", conf, "new-session", "-d", "-s", "eval", "sleep 30"], env=env, capture_output=True, timeout=20, check=False)
        out = {}
        for n in names:
            if n.startswith("pane-died"):
                cp = subprocess.run([*base, "show-hooks", "-g"], env=env, capture_output=True, text=True, timeout=10)
                m = re.search(rf"^{re.escape(n)} (.*)$", cp.stdout, re.M)
                if m:
                    out[n] = m.group(1)
                continue
            cp = subprocess.run([*base, "show-options", "-gqv", n], env=env, capture_output=True, text=True, timeout=10)
            if cp.returncode == 0 and cp.stdout != "":
                out[n] = cp.stdout.rstrip("\n")
                if n in ARRAY_JOIN:  # array options are shown one entry per line (R-REAL-TMUX)
                    out[n] = ARRAY_JOIN[n].join(out[n].split("\n"))
        return out
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        subprocess.run([*base, "kill-server"], env=env, capture_output=True, timeout=10, check=False)
