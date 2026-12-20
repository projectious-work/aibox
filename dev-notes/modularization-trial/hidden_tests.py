#!/usr/bin/env python3
"""Hidden tests of the modularization trial (issue #575). They drive the aibox program only.

usage: hidden_tests.py <aibox program> <addons folder> [T1 T2 T3 T4]

A check marked `guard` covers behaviour that exists today and must stay; all others must fail before the task is done.
"""
import json, os, pathlib, re, subprocess, sys, tempfile, tomllib

BIN, ADDONS = (str(pathlib.Path(a).resolve()) for a in sys.argv[1:3])
TASKS = sys.argv[3:] or ["T1", "T2", "T3", "T4"]
RESULTS = []
ALL = ("claude", "codex", "cursor", "gemini", "continue")


def check(task, name, ok, guard=False, info=""):
    RESULTS.append({"task": task, "name": name, "ok": bool(ok), "guard": guard, "info": "" if ok else str(info)[:300]})


class Project:
    def __init__(self, harnesses=ALL):
        self.tmp = tempfile.TemporaryDirectory(prefix="aibox-trial-")
        base = pathlib.Path(self.tmp.name)
        self.dir, self.home = base / "p", base / "home"
        self.dir.mkdir(); self.home.mkdir()
        args = ["init", "demo", "--base", "debian", "--context-mode", "harness-only", "--no-container"]
        for h in harnesses:
            args += ["--harness", h]
        r = self.run(*args)
        assert r.returncode == 0, r.stderr

    def run(self, *args):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home), "AIBOX_ADDONS_DIR": ADDONS, "NO_COLOR": "1", "LANG": "C.UTF-8"}
        r = subprocess.run([BIN, *args], cwd=self.dir, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        r.all = re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)
        return r

    def apply(self, *args):
        return self.run("apply", "--no-container", *args)

    @property
    def toml(self):
        return (self.dir / "aibox.toml").read_text()

    def write(self, text):
        (self.dir / "aibox.toml").write_text(text)

    def append(self, text, name="aibox.toml"):
        p = self.dir / name
        p.write_text((p.read_text() if p.exists() else "") + "\n" + text)

    def set(self, table, key, value):
        """Replace `key` inside `[table]`, or add it there."""
        out, inside, done = [], False, False
        for line in self.toml.splitlines():
            if line.startswith("["):
                if inside and not done:
                    out.append(f"{key} = {value}"); done = True
                inside = line.split("#")[0].strip() == f"[{table}]"
            elif inside and re.match(rf"{re.escape(key)}\s*=", line):
                line, done = f"{key} = {value}", True
            out.append(line)
        if inside and not done:
            out.append(f"{key} = {value}"); done = True
        assert done, f"table [{table}] not found"
        self.write("\n".join(out) + "\n")

    def root(self, key, value):
        self.write(re.sub(rf"(?m)^{key}\s*=.*$", f"{key} = {value}", self.toml, count=1))

    def json(self, name):
        try:
            return json.loads((self.dir / name).read_text())
        except (OSError, ValueError):
            return {}

    def load(self, name="aibox.toml"):
        try:
            return tomllib.loads((self.dir / name).read_text())
        except (OSError, tomllib.TOMLDecodeError) as e:
            return {"unreadable": str(e)}


def at(d, *path):
    for p in path:
        d = d.get(p) if isinstance(d, dict) else None
    return d


def t1():
    single = [("customization.tmux.title", "directory-style", '"sideways"', "customization.tmux.title.directory-style 'sideways' is unsupported; expected basename, abbreviated, or full"),
              ("customization.tmux.title", "max-length", "0", "customization.tmux.title.max-length must be between 1 and 240 characters"),
              ("customization.tmux.notifications", "protocol", '"pigeon"', "customization.tmux.notifications.protocol 'pigeon' is unsupported; expected osc-9 or bell"),
              ("customization.tmux.status.refresh", "interval-seconds", "0", "customization.tmux.status.refresh.interval-seconds must be between 1 and 3600 seconds"),
              ("container", "name", '"bad name"', "container.name 'bad name' contains invalid characters"),
              ("container", "hostname", '"bad host"', "container.hostname 'bad host' contains invalid characters")]
    for table, key, value, text in single:
        p = Project(("codex",)); p.set(table, key, value); r = p.apply()
        check("T1", f"one problem keeps its message: {table}.{key}", r.returncode != 0 and text in r.all, guard=True, info=r.all[-300:])
    p = Project(("codex",))
    for table, key, value, _ in single:
        p.set(table, key, value)
    for cmd in (("apply", "--no-container"), ("get", "runtime")):
        r = p.run(*cmd)
        missing = [t for *_, t in single if t not in r.all]
        check("T1", f"all six problems are reported by `{cmd[0]}`", r.returncode != 0 and not missing, info=missing)
        check("T1", f"each problem is reported once by `{cmd[0]}`", not missing and all(r.all.count(t) == 1 for *_, t in single), info=r.all[-300:])
        lines = r.all.splitlines()
        check("T1", f"one line for each problem in `{cmd[0]}`", not missing and all(sum(t in l for *_, t in single) <= 1 for l in lines), info=r.all[-300:])
    p = Project(("codex",)); p.set("customization.tmux.title", "directory-style", '"a"'); p.set("customization.tmux.title", "repository-style", '"b"'); p.set("customization.tmux.title", "agent-style", '"c"')
    r = p.apply()
    check("T1", "problems inside one section are all reported", all(f"customization.tmux.title.{k}-style '{v}'" in r.all for k, v in (("directory", "a"), ("repository", "b"), ("agent", "c"))), info=r.all[-300:])
    p = Project(("codex",)); p.set("customization.tmux.notifications", "states", '["nope1", "done", "nope2"]'); r = p.apply()
    check("T1", "several wrong entries of one list are all reported", "'nope1'" in r.all and "'nope2'" in r.all, info=r.all[-300:])
    p = Project(("codex",)); p.root("kind", '"Nonsense"'); p.set("customization.tmux.title", "max-length", "0"); r = p.apply()
    check("T1", "a wrong kind does not hide other problems", "kind 'Nonsense' is not supported" in r.all and "title.max-length" in r.all, info=r.all[-300:])
    p = Project(("codex",)); r = p.apply()
    check("T1", "a valid file is applied", r.returncode == 0, guard=True, info=r.all[-300:])


URL = "https://mcp.example.test/v1"


def remote(name="docs", url=URL, headers='{ Authorization = "Bearer ${DOCS_TOKEN}" }'):
    return f'[[ai.mcp.servers]]\nname = "{name}"\nurl = "{url}"\n' + (f"headers = {headers}\n" if headers else "")


def t2():
    p = Project(); p.append(remote()); r = p.apply(); accepted = r.returncode == 0; H = {"Authorization": "Bearer ${DOCS_TOKEN}"}
    check("T2", "a remote server is accepted", r.returncode == 0, info=r.all[-300:])
    check("T2", ".mcp.json", at(p.json(".mcp.json"), "mcpServers", "docs") == {"type": "http", "url": URL, "headers": H}, info=p.json(".mcp.json"))
    check("T2", "Cursor", at(p.json(".cursor/mcp.json"), "mcpServers", "docs") == {"url": URL, "headers": H}, info=p.json(".cursor/mcp.json"))
    check("T2", "Gemini", at(p.json(".gemini/settings.json"), "mcpServers", "docs") == {"httpUrl": URL, "headers": H}, info=at(p.json(".gemini/settings.json"), "mcpServers"))
    check("T2", "Gemini keeps its hooks", at(p.json(".gemini/settings.json"), "hooks", "BeforeAgent"), guard=True)
    check("T2", "Codex", at(p.load(".codex/config.toml"), "mcp_servers", "docs") == {"url": URL, "http_headers": H}, info=p.load(".codex/config.toml"))
    check("T2", "Continue", p.json(".continue/mcpServers/docs.json") == {"name": "docs", "type": "streamable-http", "url": URL, "headers": H}, info=p.json(".continue/mcpServers/docs.json"))
    check("T2", "Claude enables it", "docs" in (p.json(".claude/settings.local.json").get("enabledMcpjsonServers") or []))
    s = [x for x in at(p.load(), "ai", "mcp", "servers") or [] if x.get("name") == "docs"]
    check("T2", "the settings file keeps the server after apply", accepted and s == [{"name": "docs", "url": URL, "headers": H}], info=s)
    r = p.apply("--standardize-config"); s = [x for x in at(p.load(), "ai", "mcp", "servers") or [] if x.get("name") == "docs"]
    check("T2", "and after --standardize-config", r.returncode == 0 and s == [{"name": "docs", "url": URL, "headers": H}], info=s)
    p = Project(("claude",)); p.append(remote(headers=None)); p.apply()
    check("T2", "no headers: no empty table", at(p.json(".mcp.json"), "mcpServers", "docs") == {"type": "http", "url": URL}, info=p.json(".mcp.json"))
    p = Project(("claude", "codex")); p.append('[[mcp.servers]]\nname = "mine"\nurl = "http://localhost:9/x"\n', ".aibox-local.toml"); r = p.apply()
    check("T2", "a personal remote server works", at(p.json(".mcp.json"), "mcpServers", "mine") == {"type": "http", "url": "http://localhost:9/x"}, info=r.all[-300:])
    check("T2", "and is not written to aibox.toml", "localhost:9" not in p.toml and at(p.load(".codex/config.toml"), "mcp_servers", "mine", "url") == "http://localhost:9/x")
    p = Project(); p.append('[[ai.mcp.servers]]\nname = "db"\ncommand = "npx"\nargs = ["x"]\nenv = { A = "b" }\n'); r = p.apply()
    check("T2", "a command server looks as before", at(p.json(".mcp.json"), "mcpServers", "db") == {"command": "npx", "args": ["x"], "env": {"A": "b"}} and at(p.load(".codex/config.toml"), "mcp_servers", "db", "command") == "npx", guard=True, info=p.json(".mcp.json"))
    for label, text, words in (("both command and url", f'[[ai.mcp.servers]]\nname = "docs"\ncommand = "npx"\nurl = "{URL}"\n', ("docs", "command", "url")),
                               ("neither command nor url", '[[ai.mcp.servers]]\nname = "docs"\n', ("docs", "command", "url")),
                               ("another scheme", '[[ai.mcp.servers]]\nname = "docs"\nurl = "ftp://x.test/"\n', ("docs", "http")),
                               ("headers without url", '[[ai.mcp.servers]]\nname = "docs"\ncommand = "npx"\nheaders = { A = "b" }\n', ("docs", "headers"))):
        for name in ("aibox.toml", ".aibox-local.toml"):
            p = Project(("claude",)); p.append(text.replace("ai.mcp", "mcp") if name != "aibox.toml" else text, name); r = p.apply()
            err = "\n".join(l for l in r.all.splitlines() if "docs" in l)
            check("T2", f"{label} is refused in {name}", r.returncode != 0 and all(w in err for w in words) and "docs" not in (at(p.json(".mcp.json"), "mcpServers") or {}), info=r.all[-300:])


HOOKS = {"claude": ".claude/settings.json", "codex": ".codex/hooks.json", "cursor": ".cursor/hooks.json", "gemini": ".gemini/settings.json"}


def has_signal(p, h):
    f = p.dir / HOOKS[h]
    return f.exists() and "aibox-agent-signal" in f.read_text()


def t3():
    p = Project(tuple(HOOKS)); p.apply()
    check("T3", "without the setting every harness has the hooks", all(has_signal(p, h) for h in HOOKS), guard=True)
    own = {"matcher": "", "hooks": [{"type": "command", "command": "my-own-tool"}]}
    for h in ("claude", "gemini"):
        d = p.json(HOOKS[h]); d["hooks"].setdefault("SessionEnd", []).append(own); d["mine"] = 1; (p.dir / HOOKS[h]).write_text(json.dumps(d))
    d = p.json(HOOKS["codex"]); d["hooks"].setdefault("Stop", []).append({"hooks": [{"type": "command", "command": "my-own-tool"}]}); (p.dir / HOOKS["codex"]).write_text(json.dumps(d))
    d = p.json(HOOKS["cursor"]); d["hooks"].setdefault("stop", []).append({"command": "my-own-tool"}); (p.dir / HOOKS["cursor"]).write_text(json.dumps(d))
    p.set("customization.tmux.notifications", "attention-harnesses", '["claude", "cursor"]'); r = p.apply()
    # today an unknown setting is ignored, so each check also needs the effect of the list
    done = r.returncode == 0 and not has_signal(p, "codex") and not has_signal(p, "gemini")
    check("T3", "listed harnesses keep the hooks", done and has_signal(p, "claude") and has_signal(p, "cursor"))
    for h in ("codex", "gemini"):
        check("T3", f"the hooks are removed from {h}", r.returncode == 0 and not has_signal(p, h))
    check("T3", "own hooks stay", done and all("my-own-tool" in (p.dir / f).read_text() for f in HOOKS.values()) and p.json(HOOKS["gemini"]).get("mine") == 1)
    check("T3", "no empty event stays behind", done and all(v for h in ("codex", "gemini") for v in (p.json(HOOKS[h]).get("hooks") or {"x": 1}).values()))
    check("T3", "the setting survives apply", done and at(p.load(), "customization", "tmux", "notifications", "attention-harnesses") == ["claude", "cursor"])
    r = p.apply("--standardize-config")
    check("T3", "and --standardize-config", r.returncode == 0 and at(p.load(), "customization", "tmux", "notifications", "attention-harnesses") == ["claude", "cursor"], info=r.all[-300:])
    before = {h: (p.dir / f).read_text() for h, f in HOOKS.items()}; r = p.apply()
    check("T3", "a second apply changes nothing", r.returncode == 0 and before == {h: (p.dir / f).read_text() for h, f in HOOKS.items()} and not has_signal(p, "codex"))
    p.set("customization.tmux.notifications", "attention-harnesses", "[]"); r = p.apply()
    check("T3", "an empty list removes all of them", r.returncode == 0 and not any(has_signal(p, h) for h in HOOKS) and all("my-own-tool" in (p.dir / f).read_text() for f in HOOKS.values()), info=r.all[-300:])
    check("T3", "the empty list survives apply", not any(has_signal(p, h) for h in HOOKS) and at(p.load(), "customization", "tmux", "notifications", "attention-harnesses") == [])
    p.write("\n".join(l for l in p.toml.splitlines() if not l.startswith("attention-harnesses")) + "\n"); gone = not any(has_signal(p, h) for h in HOOKS); r = p.apply()
    check("T3", "removing the setting brings the hooks back", gone and r.returncode == 0 and all(has_signal(p, h) for h in HOOKS))
    p = Project(("codex",)); p.set("customization.tmux.notifications", "attention-harnesses", '["codex", "cobol"]'); r = p.apply()
    check("T3", "an unknown name is refused", r.returncode != 0 and any("attention-harnesses" in l and "cobol" in l for l in r.all.splitlines()), info=r.all[-300:])
    p = Project(("codex",)); p.set("customization.tmux.notifications", "attention-harnesses", '["codex", "codex"]'); r = p.apply()
    check("T3", "a duplicate is refused", r.returncode != 0 and any("attention-harnesses" in l and "duplicate" in l for l in r.all.splitlines()), info=r.all[-300:])
    p = Project(("claude",)); p.set("customization.tmux.notifications", "attention-harnesses", '["codex"]'); r = p.apply()
    check("T3", "a known harness that is not enabled is allowed and writes no file", r.returncode == 0 and not has_signal(p, "claude") and not (p.dir / HOOKS["codex"]).exists(), info=r.all[-300:])


def server(name, table="ai.mcp.servers"):
    return f'[[{table}]]\nname = "{name}"\ncommand = "npx"\nargs = ["{name}"]\n'


def places(p, name):
    """The places below the project that still name the server `name`."""
    found = {k: name in (at(p.json(f), "mcpServers") or {}) for k, f in (("claude", ".mcp.json"), ("cursor", ".cursor/mcp.json"), ("gemini", ".gemini/settings.json"))}
    found["codex"] = name in (at(p.load(".codex/config.toml"), "mcp_servers") or {})
    found["continue"] = (p.dir / f".continue/mcpServers/{name}.json").exists()
    found["claude enabled"] = name in (p.json(".claude/settings.local.json").get("enabledMcpjsonServers") or [])
    return found


def t4():
    def drop(p, name, text="", file="aibox.toml"):
        """Remove the entry `name` the way a user does (aibox may have rewritten the file) and put `text` in its place."""
        f = p.dir / file; old = f.read_text()
        new = re.sub(rf'(?m)^\[\[[a-z.]*servers\]\]\nname\s*=\s*"{name}"\n(?:[a-z_]+\s*=.*\n)*', text, old)
        assert new != old, f"{name} is not in {file}"
        f.write_text(new)
    everywhere = lambda p, *names: all(all(places(p, n).values()) for n in names)
    nowhere = lambda p, name: not any(places(p, name).values())
    # One of two servers is removed.
    p = Project(); p.append(server("stays") + "\n" + server("gone")); p.apply(); assert everywhere(p, "stays", "gone"), places(p, "gone")
    drop(p, "gone"); r = p.apply(); left = places(p, "gone")
    for k in ("claude", "cursor", "gemini", "codex", "continue"):
        check("T4", f"one of two servers removed: {k}", r.returncode == 0 and not left[k], info=left)
    check("T4", "the other server stays everywhere", everywhere(p, "stays"), guard=True, info=places(p, "stays"))
    check("T4", "Gemini and Codex keep their other settings", at(p.json(".gemini/settings.json"), "hooks", "BeforeAgent") and p.load(".codex/config.toml").keys() - {"mcp_servers", "unreadable"}, guard=True)
    # The last server is removed.
    p = Project(); p.append(server("gone")); p.apply(); assert everywhere(p, "gone"), places(p, "gone")
    drop(p, "gone"); r = p.apply(); left = places(p, "gone")
    check("T4", "the last server removed: the files of all harnesses", r.returncode == 0 and not any(v for k, v in left.items() if k != "claude enabled"), info=left)
    check("T4", "the last server removed: Claude no longer enables it", r.returncode == 0 and not left["claude enabled"], info=left)
    # A personal server, a renamed server, several applies between.
    p = Project(); p.append(server("mine", "mcp.servers"), ".aibox-local.toml"); p.append(server("stays")); p.apply(); assert everywhere(p, "mine"), places(p, "mine")
    drop(p, "mine", file=".aibox-local.toml"); r = p.apply()
    check("T4", "a personal server removed", r.returncode == 0 and nowhere(p, "mine"), info=places(p, "mine"))
    p = Project(); p.append(server("old")); p.apply(); drop(p, "old", server("new")); r = p.apply()
    check("T4", "a renamed server leaves nothing of the old name", r.returncode == 0 and nowhere(p, "old") and everywhere(p, "new"), info=(places(p, "old"), places(p, "new")))
    p = Project(); p.append(server("a1") + "\n" + server("b1") + "\n" + server("c1")); p.apply(); p.apply(); drop(p, "a1"); p.apply(); p.apply(); drop(p, "b1"); r = p.apply()
    check("T4", "two servers removed one after the other", r.returncode == 0 and nowhere(p, "a1") and nowhere(p, "b1") and everywhere(p, "c1"), info=(places(p, "a1"), places(p, "b1"), places(p, "c1")))
    # Servers that the user wrote into the files of the harnesses.
    def by_hand(p, name):
        for f in (".mcp.json", ".cursor/mcp.json", ".gemini/settings.json"):
            d = p.json(f); d.setdefault("mcpServers", {})[name] = {"command": "own"}; (p.dir / f).write_text(json.dumps(d))
        p.append(f'[mcp_servers.{name}]\ncommand = "own"\n', ".codex/config.toml")
        (p.dir / f".continue/mcpServers/{name}.json").write_text(json.dumps({"name": name, "type": "stdio", "command": "own"}))
    def own(p, name):
        return all(at(p.json(f), "mcpServers", name) == {"command": "own"} for f in (".mcp.json", ".cursor/mcp.json", ".gemini/settings.json")) and at(p.load(".codex/config.toml"), "mcp_servers", name, "command") == "own" and p.json(f".continue/mcpServers/{name}.json").get("command") == "own"
    p = Project(); p.append(server("gone")); p.apply(); by_hand(p, "handmade"); drop(p, "gone"); r = p.apply(); kept = own(p, "handmade")
    check("T4", "a server added by hand survives the removal of another one", kept, guard=True, info=places(p, "handmade"))
    files = lambda: {k: v for k, v in places(p, "gone").items() if k != "claude enabled"}
    clean = not any(files().values()); p.apply()
    check("T4", "only the removed one goes", clean and own(p, "handmade"), info=files())
    if clean:
        by_hand(p, "gone")
    p.apply(); p.apply()
    check("T4", "a removed name that the user adds by hand later is the user's", clean and own(p, "gone"), info=files())


if __name__ == "__main__":
    for name in TASKS:
        try:
            {"T1": t1, "T2": t2, "T3": t3, "T4": t4}[name]()
        except Exception as e:  # a crash of one task must not hide the others
            check(name, "the test ran to its end", False, info=repr(e))
    for r in RESULTS:
        print(("ok  " if r["ok"] else "FAIL"), r["task"], "[guard]" if r["guard"] else "", r["name"], r["info"])
    for t in TASKS:
        new = [r for r in RESULTS if r["task"] == t and not r["guard"]]; old = [r for r in RESULTS if r["task"] == t and r["guard"]]
        print(f"{t}: new {sum(r['ok'] for r in new)}/{len(new)}, guards {sum(r['ok'] for r in old)}/{len(old)}")
