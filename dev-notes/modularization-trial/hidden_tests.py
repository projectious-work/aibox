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
    form = re.compile(r"unknown setting `([^`]+)` in (\S*?aibox(?:-local)?\.toml)(?:, did you mean `([^`]+)`)?")
    def seen(r):
        return [(m[1], m[2].rsplit("/", 1)[-1], m[3]) for l in r.all.splitlines() for m in [form.search(l)] if m]
    A, L, TYPO = "aibox.toml", ".aibox-local.toml", ("customization.tmux.title.max-lenght", "aibox.toml", "max-length")
    def project(edit=None):
        p = Project(("claude", "codex")); p.set("customization.tmux.title", "max-lenght", "50")
        if edit: edit(p)
        return p
    p = project(); r = p.apply()
    check("T1", "a misspelled setting is named, with a suggestion", seen(r) == [TYPO], info=(seen(r), r.all[-200:]))
    check("T1", "the exit status stays 0", seen(r) and r.returncode == 0)
    r = project().run("get", "runtime")
    check("T1", "`get` reports it too, once", seen(r) == [TYPO] and TYPO[0] not in r.stdout, info=(seen(r), r.all[-200:]))
    def only(label, edit, *expected):
        r = project(edit).apply(); got = seen(r)
        check("T1", label, r.returncode == 0 and sorted(map(str, got)) == sorted(map(str, (TYPO, *expected))), info=(r.returncode, got, r.all[-160:]))
    only("an unknown table at the top, without a suggestion", lambda p: p.append("[zzqqxx]\na = 1\n"), ("zzqqxx", A, None))
    only("a misspelled table is reported as one setting", lambda p: p.append("[custmization]\nmode = 'dark'\ntheme = 'nord'\n"), ("custmization", A, "customization"))
    only("directly in [customization]", lambda p: p.set("customization", "emphsis", '"auto"'), ("customization.emphsis", A, "emphasis"))
    only("inside an entry of a list", lambda p: p.append(server("a") + "\n" + server("b") + 'arg = ["x"]\n'), ("ai.mcp.servers[1].arg", A, "args"))
    only("inside a tool of an add-on", lambda p: p.append('[addons.go.tools]\ngo = { versoin = "1.27.5" }\n'), ("addons.go.tools.go.versoin", A, "version"))
    only("inside the settings of one harness", lambda p: p.append('[ai.harness.claude]\ninstal = true\n'), ("ai.harness.claude.instal", A, "install"))
    only("in the personal file", lambda p: p.append('[container]\nenviroment = { A = "b" }\n', L), ("container.enviroment", L, "environment"))
    only("in a server of the personal file", lambda p: p.append(server("mine", "mcp.servers") + "comand = 'x'\n", L), ("mcp.servers[0].comand", L, "command"))
    # Everything that aibox accepts today must stay silent.
    only("free names: environment variables", lambda p: p.append('[container.environment]\nenviroment = "x"\nFOO = "y"\n'))
    only("free names: variables of a server", lambda p: p.append(server("db") + 'env = { nmae = "x" }\n'))
    only("free names: personal variables", lambda p: p.append('[container.environment]\nTOKEN = "x"\n', L))
    only("groups inside an add-on", lambda p: p.append('[addons.go.supply-chain.tools]\ngrype = {}\n'))
    only("other names of a setting: root tables", lambda p: p.append('[mcp]\n' + server("db", "mcp.servers") + '\n[agents]\n'))
    p = Project(("claude", "codex")); p.write(p.toml.replace("[customization]\n", "[appearance]\n").replace("[customization.", "[appearance.")); p.set("aibox", "profil", '"human-dev"'); r = p.apply()
    check("T1", "other names of a setting: [appearance]", r.returncode == 0 and seen(r) == [("aibox.profil", A, "profile")], info=(seen(r), r.all[-160:]))
    only("other names of a setting: skills", lambda p: p.write(re.sub(r"(?ms)^\[skills\]\n.*?(?=^\[|\Z)", "", p.toml)) or p.append('[skills]\nenabled = []\ndisabled = []\n'))
    only("older settings of [container]", lambda p: p.set("container", "keepalive", "true"))
    only("older settings of [aibox]", lambda p: p.set("aibox", "config_schema", '"1.0.0"') or p.set("aibox", "base", '"debian"'))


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


def server(name, table="ai.mcp.servers"):
    return f'[[{table}]]\nname = "{name}"\ncommand = "npx"\nargs = ["{name}"]\n'


def places(p, name):
    """The places below the project that still name the server `name`."""
    found = {k: name in (at(p.json(f), "mcpServers") or {}) for k, f in (("claude", ".mcp.json"), ("cursor", ".cursor/mcp.json"), ("gemini", ".gemini/settings.json"))}
    found["codex"] = name in (at(p.load(".codex/config.toml"), "mcp_servers") or {})
    found["continue"] = (p.dir / f".continue/mcpServers/{name}.json").exists()
    found["claude enabled"] = name in (p.json(".claude/settings.local.json").get("enabledMcpjsonServers") or [])
    return found


def t3():
    NOTE = {"A": "before a table", "B": "behind a setting", "C": "before a setting", "D": "behind a setting without a comment", "E": "before a list entry", "F": "behind a setting of a list entry",
            "G": "inside a list of values", "H": "at the end of the file", "I": "a setting that is commented out", "J": "above an older table name"}
    def noted():
        p = Project(("claude", "codex")); p.apply(); t = p.toml
        for old, new in (("\n[container]\n", "\n# MY-A\n[container]\n"), ('user     = "aibox" ', 'user     = "aibox" # MY-B '), ('\nmode   = "auto"\n', '\n# MY-C\nmode   = "auto" # MY-D\n'),
                         ("\nport = 8765 ", "\n# MY-I port = 9999\nport = 8765 ")):
            assert t.count(old) == 1, old
            t = t.replace(old, new)
        p.write(t + '\n# MY-E\n[[ai.mcp.servers]]\nname = "db" # MY-F\ncommand = "npx"\nargs = [\n  "x", # MY-G\n  "y",\n]\n\n# MY-J\n[agents]\n\n# MY-H\n')
        return p
    count = lambda p: {k: p.toml.count("MY-" + k) for k in NOTE}
    p = noted(); values = p.load(); r = p.apply(); first = p.toml; n = count(p); lines = [l.strip() for l in first.splitlines()]
    rewritten = r.returncode == 0
    for k, label in NOTE.items():
        check("T3", f"`apply` keeps a comment {label}" if k not in "I" else f"`apply` keeps {label}", rewritten and n[k] == 1, info=(k, n))
    def nxt(mark):
        i = next((i for i, l in enumerate(lines) if mark in l), None)
        return next((l for l in lines[i + 1:] if l and not l.startswith("#")), "") if i is not None else ""
    def line(mark):
        return next((l for l in lines if mark in l), "")
    check("T3", "comments stay in front of what they describe", nxt("MY-A") == "[container]" and nxt("MY-C").startswith("mode") and nxt("MY-E") == "[[ai.mcp.servers]]" and nxt("MY-I").startswith("port"), info=[nxt("MY-" + k) for k in "ACEI"])
    check("T3", "comments stay behind their setting", line("MY-B").startswith("user") and line("MY-D").startswith("mode") and line("MY-F").startswith("name") and line("MY-G").startswith('"x"'), info=[line("MY-" + k) for k in "BDFG"])
    check("T3", "the settings keep their values", rewritten and n["A"] == 1 and all(at(p.load(), *k) == at(values, *k) for k in (("ai", "mcp", "servers"), ("container", "user"), ("customization", "mode"))))
    own = ("# Options: auto | light | dark", "# [container] — runtime and build configuration", "# single source of truth", "# Extra team-shared MCP servers.")
    check("T3", "aibox does not repeat its own comments", n["A"] == 1 and all(first.count(o) <= 1 for o in own), info=[first.count(o) for o in own])
    p.apply(); second = p.toml; p.apply("--standardize-config")
    check("T3", "a second `apply` changes nothing", n["A"] == 1 and second == first)
    check("T3", "`--standardize-config` keeps all of them once", all(v == 1 for v in count(p).values()), info=count(p))
    p.set("customization", "mode", '"dark"'); p.apply(); c = count(p)
    check("T3", "a changed value keeps the comments of its setting", at(p.load(), "customization", "mode") == "dark" and c["C"] == c["A"] == 1, info=c)
    p = noted(); p.apply(); t = p.toml; cut = re.sub(r"(?ms)^\[\[ai\.mcp\.servers\]\]\n.*?(?=^\[|^# MY-|\Z)", "", t); p.write(cut); r = p.apply()
    check("T3", "the other comments stay when a server is removed", cut != t and r.returncode == 0 and all(count(p)[k] == 1 for k in "ABCDHI"), info=count(p))
    p = Project(("claude",)); p.apply(); before = p.toml; p.apply("--standardize-config")
    check("T3", "a file without own comments looks as before", p.toml == before, guard=True)


def t4():
    def entry(name, extra="", table="ai.mcp.servers"):
        return server(name, table) + extra + "\n"
    KEYS = ("claude", "cursor", "gemini", "codex", "continue")
    def where(p, name):
        f = places(p, name)
        return {k for k in KEYS if f[k]} | ({"claude enabled"} if f["claude enabled"] else set())
    EVERY = set(KEYS) | {"claude enabled"}
    p = Project(); p.append(entry("stays") + entry("part", 'harnesses = ["claude", "codex"]\n') + entry("off", "enabled = false\n")); r = p.apply()
    check("T4", "without the new settings a server goes everywhere", where(p, "stays") == EVERY, guard=True, info=(where(p, "stays"), r.all[-200:]))
    check("T4", "`harnesses` limits a server", r.returncode == 0 and where(p, "part") == {"claude", "claude enabled", "codex"}, info=where(p, "part"))
    check("T4", "a disabled server goes nowhere", r.returncode == 0 and not where(p, "off"), info=where(p, "off"))
    kept = {x.get("name"): x for x in at(p.load(), "ai", "mcp", "servers") or []}
    check("T4", "both settings survive `apply`", at(kept, "part", "harnesses") == ["claude", "codex"] and at(kept, "off", "enabled") is False and "enabled" not in kept.get("stays", {"enabled": 1}) and "harnesses" not in kept.get("stays", {"harnesses": 1}), info=kept)
    r = p.apply("--standardize-config"); kept = {x.get("name"): x for x in at(p.load(), "ai", "mcp", "servers") or []}
    check("T4", "and `--standardize-config`", r.returncode == 0 and at(kept, "part", "harnesses") == ["claude", "codex"] and at(kept, "off", "enabled") is False, info=kept)
    # The user's own entries, then changes of the settings.
    def own(p):
        for f in (".mcp.json", ".cursor/mcp.json", ".gemini/settings.json"):
            d = p.json(f); d.setdefault("mcpServers", {})["own"] = {"command": "mine"}; (p.dir / f).write_text(json.dumps(d))
        f = p.dir / ".codex/config.toml"; f.write_text(f.read_text() + '\n[mcp_servers.own]\ncommand = "mine"\n')
        f = p.dir / ".claude/settings.local.json"; d = p.json(".claude/settings.local.json"); d.setdefault("enabledMcpjsonServers", []).append("own"); d["mine"] = 1; f.write_text(json.dumps(d))
        (p.dir / ".continue/mcpServers/own.json").write_text('{"name": "own", "command": "mine"}')
    p = Project(); p.append(entry("a1") + entry("b1")); p.apply(); own(p); base = where(p, "a1") == EVERY
    p.write(p.toml.replace('args = ["a1"]\n', 'args = ["a1"]\nharnesses = ["cursor"]\n')); r = p.apply()
    check("T4", "a server that is limited later leaves the other harnesses", base and r.returncode == 0 and where(p, "a1") == {"cursor"}, info=where(p, "a1"))
    check("T4", "servers written by hand stay", where(p, "a1") == {"cursor"} and where(p, "own") == EVERY and p.json(".claude/settings.local.json").get("mine") == 1, info=where(p, "own"))
    p.write(p.toml.replace('args = ["b1"]\n', 'args = ["b1"]\nenabled = false\n')); r = p.apply()
    check("T4", "a server that is disabled later disappears", r.returncode == 0 and not where(p, "b1") and where(p, "own") == EVERY, info=where(p, "b1"))
    back = re.sub(r'(?ms)(^name = "b1"\n(?:(?!^\[).)*?^enabled\s*=\s*)false$', r"\1true", p.toml, count=1); p.write(back); r = p.apply()
    check("T4", "and comes back when it is enabled again", r.returncode == 0 and where(p, "b1") == EVERY and where(p, "a1") == {"cursor"}, info=where(p, "b1"))
    p.write(re.sub(r'(?m)^\[\[ai\.mcp\.servers\]\]\n(?:[a-z_]+\s*=.*\n)*', "", p.toml)); r = p.apply()
    check("T4", "removing the last servers leaves only the own ones", r.returncode == 0 and not where(p, "a1") and not where(p, "b1") and where(p, "own") == EVERY, info=(where(p, "a1"), where(p, "b1"), where(p, "own")))
    p = Project(); p.append(entry("mine", 'harnesses = ["gemini", "continue"]\n', "mcp.servers"), ".aibox-local.toml"); r = p.apply()
    check("T4", "a personal server with `harnesses`", r.returncode == 0 and where(p, "mine") == {"gemini", "continue"} and "mine" not in p.toml, info=where(p, "mine"))
    (p.dir / ".aibox-local.toml").write_text(entry("mine", "enabled = false\n", "mcp.servers")); r = p.apply()
    check("T4", "a personal server that is disabled later", r.returncode == 0 and not where(p, "mine"), info=where(p, "mine"))
    p = Project(); p.append(entry("db")); p.apply(); f = p.dir / "aibox.toml"; had = where(p, "db") == EVERY
    f.write_text(re.sub(r'(?m)^( *(?:"|\{ *harness = ")cursor".*\n)', "", f.read_text())); r = p.apply()
    check("T4", "the other harnesses keep a server when one harness is switched off", r.returncode == 0 and had and where(p, "db") >= EVERY - {"cursor"}, guard=True, info=where(p, "db"))
    p = Project(("claude",)); p.append(entry("db", 'harnesses = ["codex"]\n')); r = p.apply()
    check("T4", "a harness that is not enabled is allowed and gets no file", r.returncode == 0 and not where(p, "db") and not (p.dir / ".codex/config.toml").exists(), info=r.all[-200:])
    for label, extra, words in (("an unknown harness", 'harnesses = ["claude", "cobol"]\n', ("cobol",)), ("a duplicate harness", 'harnesses = ["claude", "claude"]\n', ("duplicate", "twice", "more than once", "repeat")), ("an empty list", "harnesses = []\n", ("empty", "at least one", "no harness"))):
        for name, table in (("aibox.toml", "ai.mcp.servers"), (".aibox-local.toml", "mcp.servers")):
            p = Project(("claude",)); p.append(entry("db", extra, table), name); r = p.apply()
            check("T4", f"{label} is refused in {name}", r.returncode != 0 and any("db" in l and "harnesses" in l and any(w in l for w in words) for l in r.all.splitlines()), info=r.all[-200:])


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
