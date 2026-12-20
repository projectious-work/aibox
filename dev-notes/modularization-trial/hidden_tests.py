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


ODD = {"quote": 'say "hi"', "backslash": "C:\\new\\table", "both": 'a\\"b', "tab": "a\tb", "hash": "a # b"}


def t4():
    def survives(label, build, path, want, guard=False):
        p = Project(("claude", "codex")); build(p); start = p.load(); got0 = path(start)
        assert got0 == want, (label, start.get("unreadable"), got0)
        ok, info = True, ""
        for args in ((), (), ("--standardize-config",), ()):
            r = p.apply(*args); got = path(p.load())
            if r.returncode != 0 or got != want:
                ok, info = False, (args, r.all[-200:], p.load().get("unreadable"), got); break
        check("T4", label, ok, guard=guard, info=info)
    server = lambda d: (at(d, "ai", "mcp", "servers") or [{}])[0]
    for k, v in ODD.items():
        j = json.dumps(v)
        survives(f"server env: {k}", lambda p: p.append(f'[[ai.mcp.servers]]\nname = "db"\ncommand = "npx"\nargs = []\nenv = {{ A = {j} }}\n'), lambda d: at(server(d), "env", "A"), v, guard=k in ("hash", "tab"))
    v = ODD["both"]; j = json.dumps(v)
    survives("server command", lambda p: p.append(f'[[ai.mcp.servers]]\nname = "db"\ncommand = {j}\nargs = []\n'), lambda d: server(d).get("command"), v)
    survives("server args", lambda p: p.append(f'[[ai.mcp.servers]]\nname = "db"\ncommand = "npx"\nargs = [{j}]\n'), lambda d: server(d).get("args"), [v])
    survives("server env name with a dot", lambda p: p.append('[[ai.mcp.servers]]\nname = "db"\ncommand = "npx"\nargs = []\nenv = { "a.b" = "c" }\n'), lambda d: server(d).get("env"), {"a.b": "c"})
    survives("post_create_command", lambda p: p.set("container.lifecycle", "post_create_command", j), lambda d: at(d, "container", "lifecycle", "post_create_command"), v)
    survives("project_name", lambda p: p.set("aibox", "project_name", j), lambda d: at(d, "aibox", "project_name"), v)
    survives("container environment", lambda p: p.append(f"[container.environment]\nGREETING = {j}\n"), lambda d: at(d, "container", "environment", "GREETING"), v)
    survives("permission patterns", lambda p: p.append(f'[ai.mcp.permissions]\ndefault_mode = "ask"\nallow_patterns = [{j}]\ndeny_patterns = []\n'), lambda d: at(d, "ai", "mcp", "permissions", "allow_patterns"), [v])
    survives("volume source", lambda p: p.append('[[container.extra_volumes]]\nsource = "~/a \\"b\\""\ntarget = "/data"\n'), lambda d: (at(d, "container", "extra_volumes") or [{}])[0].get("source"), '~/a "b"')
    survives("a title symbol with a quote", lambda p: p.set("customization.tmux.title.states", "working", '"\\" "'), lambda d: at(d, "customization", "tmux", "title", "states", "working"), '" ', guard=True)
    p = Project(("claude",)); p.append(f'[[ai.mcp.servers]]\nname = "db"\ncommand = "npx"\nargs = []\nenv = {{ A = {j} }}\n'); p.apply()
    check("T4", "the harness file has the exact value", at(p.json(".mcp.json"), "mcpServers", "db", "env", "A") == v, info=p.json(".mcp.json"))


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
