"""J-TW-10 (attention lifecycle) and J-TW-11 (hook wiring and integration levels)."""

from __future__ import annotations

import json
import os
import pty
import re
import select
import subprocess
import time
from pathlib import Path

from . import fakes, seams
from .core import MissingInput, T, canon, journey, run, write
from .j_generation import aibox_def
from .sandbox import Home

BASE = 1_800_000_000
OSC9 = re.compile(rb"\x1b\]9;([^\x07\x1b]*)(?:\x07|\x1b\\)")


class Pty:
    """A pseudo-terminal whose slave path stands in for the tty of an attached client."""

    def __init__(self):
        self.master, self.slave = pty.openpty()
        self.path = os.ttyname(self.slave)
        os.set_blocking(self.master, False)

    def read(self) -> bytes:
        out = b""
        while select.select([self.master], [], [], 0.05)[0]:
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        return out

    def close(self):
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass


def parse_notification(data: bytes) -> dict | None:
    m = OSC9.search(data)
    if m:
        return {"protocol": "osc-9", "text": m.group(1).decode("utf-8", "replace")}
    if b"\x07" in data:
        return {"protocol": "bell", "text": ""}
    return None


def global_options(cfg: dict, project: str = "demo") -> dict:
    n = cfg.get("notifications", {})
    g = {"@aibox_done_ttl_seconds": str(cfg.get("done-ttl-seconds", 10)), "@aibox_title_message_max_length": str(cfg.get("message-max-length", 32)),
         "@aibox_title_agent_style": cfg.get("agent-style", "basename"), "@aibox_title_repository_style": cfg.get("repository-style", "basename"),
         "@aibox_title_project": project, "@aibox_title_state_unknown": "? ",
         "@aibox_notifications_enabled": "1" if n.get("enabled") else "0", "@aibox_notifications_protocol": n.get("protocol", "osc-9"),
         "@aibox_notifications_include_message": "1" if n.get("include-message", True) else "0",
         "@aibox_notification_states": ",".join(n.get("states", ["question", "error"]))}
    for s, sym in cfg.get("states", {}).items():
        g[f"@aibox_title_state_{s}"] = sym
    return g


def signal_argv(h: Home, sig: dict) -> list[str]:
    a = [h.exe("aibox-agent-signal"), sig["state"]]
    for key, flag in (("harness", "--harness"), ("agent", "--agent"), ("effort", "--effort"), ("task", "--task"), ("message", "--message")):
        if key in sig:
            a += [flag, sig[key].replace("\x00", "")]  # R-ARGV: an argument cannot carry NUL; TW-135 strips Cc anyway
    return a


def tmux_env(h: Home, pane: str) -> dict:
    return {"TMUX": f"{h.home}/.tmux/aibox.sock,1,0", "TMUX_PANE": pane}


def window_view(h: Home) -> dict:
    o = h.fake_tmux.window_opts("@1")
    return {"state": o.get("@aibox_attention_state", ""), "symbol": o.get("@aibox_attention_symbol", ""), "harness": o.get("@aibox_attention_harness", ""),
            "agent": o.get("@aibox_attention_agent", ""), "task": o.get("@aibox_attention_task", ""), "message": o.get("@aibox_attention_message", "")}


def replay(t: T, case: dict) -> None:
    h = Home(t)
    tty = Pty()
    try:
        h.fake_tmux.start_server(session="demo", panes=tuple(case["panes"]), clients=[tty.path], path=str(h.project),
                                 global_options=global_options(case["config"]))
        for step in case["steps"]:
            h.seam_env = seams.env(now=BASE + step["at"])
            tty.read()
            if step.get("tick"):
                r = h.run([h.exe("aibox-agent-signal"), "refresh", "--window", "@1"], extra_env=tmux_env(h, case["panes"][0]))
            else:
                r = h.run(signal_argv(h, step["signal"]), extra_env=tmux_env(h, step["pane"]))
            want = next((e for e in case["expected"] if e["at"] == step["at"]), None)
            with t.case(f"at {step['at']}"):
                t.check(r.exit == 0, "the helper exits 0", reqs="TW-130", result=r)
                if want:
                    got = window_view(h)
                    t.eq(got, want["window"], "window options equal expected", reqs=["TW-131", "TW-132", "TW-133", "TW-135", "TW-163"], result=r)
                    note = parse_notification(tty.read())
                    t.eq(note, want["notification"], "the notification equals expected (once per enabled transition)", reqs=["TW-167", "TW-134"], result=r)
        t.check(len([c for c in h.calls("tmux") if c["argv"] and "refresh-client" in c["argv"]]) >= 1, "attached clients are refreshed after a change", reqs="TW-134")
    finally:
        tty.close()


def git_repo(path: Path, remotes: dict[str, str], branch: str = "main", detach: bool = False) -> None:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(path.parent), "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    def g(*a):
        subprocess.run(["git", *a], cwd=path, env=env, capture_output=True, check=True)
    path.mkdir(parents=True, exist_ok=True)
    g("init", "-q", "-b", branch)
    (path / "f").write_text("x")
    g("add", "f")
    g("commit", "-q", "-m", "c")
    for name, url in remotes.items():
        g("remote", "add", name, url)
    if detach:
        g("checkout", "-q", "--detach")


@journey("J-TW-10", "offline", ["TW-130", "TW-131", "TW-132", "TW-133", "TW-134", "TW-135", "TW-136", "TW-140", "TW-141", "TW-163", "TW-167", "TW-300", "TW-301"])
def j10(t: T) -> None:
    """J-TW-10: TW-130 to TW-136, TW-140, TW-141, TW-163, TW-167.

    Replays each case of fixtures/attention/cases.json through `aibox-agent-signal` against the fake tmux (records
    options) with the injected clock; then usage, bounds, repository and branch derivation, hook input, done TTL
    timer and the Codex question watch."""
    for case in t.c.fixture("attention/cases.json"):
        with t.case(case["id"]):
            replay(t, case)
    cfg = {"done-ttl-seconds": 10, "message-max-length": 32, "agent-style": "basename", "states": {}, "notifications": {"enabled": False}}
    with t.case("usage and no-tmux behaviour"):
        h = Home(t)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options(cfg))
        before = h.fake_tmux.load()
        r = h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"])  # TMUX unset
        t.check(r.exit == 0 and r.out == "" , "an unset TMUX exits 0 and writes nothing", reqs="TW-130", result=r)
        t.eq({k: before.get(k) for k in ("windows", "panes", "global")}, {k: h.fake_tmux.load().get(k) for k in ("windows", "panes", "global")}, "and changes nothing", reqs="TW-130")
        r = h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env=tmux_env(h, "%99"))
        t.check(r.exit == 0 and r.out == "", "an unknown pane exits 0 and writes nothing", reqs="TW-130", result=r)
        for bad in (["bogus"], ["working", "--no-such-flag"], ["bogus-subcommand", "--window", "@1"], ["refresh"], ["watch-codex-question", "--pane"]):
            r = h.run([h.exe("aibox-agent-signal"), *bad], extra_env=tmux_env(h, "%1"))
            t.check(r.exit == 2 and r.err.strip() != "", f"`{' '.join(bad)}` exits 2 with a usage line on stderr", reqs="TW-130", result=r)
        t.eq(window_view(h)["state"], "", "a usage error changes nothing", reqs="TW-130")
        dropped = [row for row in t.c.interfaces["v0Mapping"]["inventory"] if row["id"].startswith("F23") and row["disposition"] == "dropped"]
        t.note(f"{len(dropped)} dropped v0 rows of F23 are listed in v0Mapping; their option names are free text, so only an unknown option is exercised")
    with t.case("repository and branch"):
        for label, remotes, style, detach, want_repo, want_branch in (
                ("origin https", {"origin": "https://github.com/acme/widgets.git"}, "basename", False, "widgets", "main"),
                ("origin ssh full", {"origin": "git@github.com:acme/widgets.git"}, "full", False, "acme/widgets", "main"),
                ("first remote without origin", {"upstream": "https://example.org/team/tools.git"}, "basename", False, "tools", "main"),
                ("no remote: the root directory name", {}, "basename", False, "repo-root", "main"),
                ("detached head: short commit", {"origin": "https://github.com/acme/widgets.git"}, "basename", True, "widgets", None)):
            with t.case(label):
                h = Home(t)
                repo = h.root / "repo-root"
                git_repo(repo, remotes, detach=detach)
                h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(repo), global_options=global_options({**cfg, "repository-style": style}))
                r = h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env=tmux_env(h, "%1"))
                o = h.fake_tmux.window_opts("@1")
                t.eq(o.get("@aibox_attention_repository"), want_repo, "the repository is derived from the remote (else the root directory name)", reqs="TW-136", result=r)
                if want_branch:
                    t.eq(o.get("@aibox_attention_branch"), want_branch, "the branch is the current branch", reqs="TW-136")
                else:
                    t.check(re.fullmatch(r"[0-9a-f]{7,12}", o.get("@aibox_attention_branch", "")) is not None, "a detached head shows the short commit", reqs="TW-136", actual=o.get("@aibox_attention_branch"))
        h = Home(t)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options(cfg))
        h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude"], extra_env=tmux_env(h, "%1"))
        t.eq(h.fake_tmux.window_opts("@1").get("@aibox_attention_repository"), "demo", "outside any repository the repository is the project name", reqs="TW-136")
    with t.case("bounds"):
        h = Home(t)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options({**cfg, "message-max-length": 20}))
        big = "é" * 400
        h.run([h.exe("aibox-agent-signal"), "question", "--harness", "h" * 300, "--agent", "a" * 300, "--effort", "e" * 100, "--task", "t" * 300,
               "--message", "m" * 100 + "\x85\x9b"], extra_env=tmux_env(h, "%1"))
        po = h.fake_tmux.pane_opts("%1")
        t.eq(len(po.get("@aibox_attention_harness", "")), 160, "harness is cut at 160", reqs="TW-135")
        t.eq(len(po.get("@aibox_attention_task", "")), 160, "task is cut at 160", reqs="TW-135")
        t.eq(len(po.get("@aibox_attention_message", "")), 20, "message is cut at title.message-max-length", reqs="TW-135")
        t.eq(len(po.get("@aibox_attention_agent_effort", "")), 32, "effort is cut at 32", reqs="TW-135")
        t.check(len(po.get("@aibox_attention_agent_model", "")) == 160, "agent is cut at 160", reqs="TW-135")
        t.check(not any(ord(c) < 32 or 0x7f <= ord(c) <= 0x9f for v in po.values() for c in v), "no Cc character is stored (C0, DEL, C1)", reqs="TW-135")
    with t.case("hook input and inferred question"):
        h = Home(t)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options(cfg))
        payload = json.dumps({"model": "opus-4", "effort": "high", "prompt": "SECRET-PROMPT", "transcript_path": "/x", "prompt_response": "Shall I continue?"})
        r = h.run([h.exe("aibox-agent-signal"), "done", "--harness", "claude", "--hook-input", "--infer-question"], extra_env=tmux_env(h, "%1"), stdin=payload.encode())
        po = h.fake_tmux.pane_opts("%1")
        t.eq(po.get("@aibox_attention_state"), "question", "--infer-question turns done into question where the response ends with ?", reqs="TW-141", result=r)
        t.eq(po.get("@aibox_attention_message", ""), "", "with an empty message", reqs="TW-141")
        t.eq(po.get("@aibox_attention_agent_model"), "opus-4", "--hook-input takes model", reqs="TW-141")
        t.eq(po.get("@aibox_attention_agent_effort"), "high", "--hook-input takes effort", reqs="TW-141")
        t.check("SECRET-PROMPT" not in json.dumps(h.fake_tmux.load()), "no other member of the hook input is stored", reqs=["TW-141", "TW-135"])
        for label, body in (("malformed", b"{not json"), ("fullwidth question mark", json.dumps({"prompt_response": "好吗？"}).encode()),
                            ("statement", json.dumps({"prompt_response": "Done."}).encode())):
            h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options(cfg))
            r = h.run([h.exe("aibox-agent-signal"), "done", "--harness", "claude", "--hook-input", "--infer-question"], extra_env=tmux_env(h, "%1"), stdin=body)
            t.check(r.exit == 0, f"{label}: no failure", reqs="TW-141", result=r)
            st = h.fake_tmux.pane_opts("%1").get("@aibox_attention_state")
            t.eq(st, "question" if label == "fullwidth question mark" else "done", f"{label}: state", reqs="TW-141")
        big = b'{"model":"m","pad":"' + b"x" * (2 * 1024 * 1024) + b'"}'
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options(cfg))
        t0 = time.monotonic()
        r = h.run([h.exe("aibox-agent-signal"), "working", "--harness", "claude", "--hook-input"], extra_env=tmux_env(h, "%1"), stdin=big, timeout=30)
        t.check(r.exit == 0 and not r.timed_out and time.monotonic() - t0 < 10, "a 2 MiB hook payload is read at most 1 MiB and does not hang or fail", reqs="TW-141", result=r)
    with t.case("done timer"):
        # A loaded machine can need longer than the TTL between the signal and the reading (R-DONE-TTL): such a reading
        # proves nothing, so it is repeated with a longer TTL. A reading inside the TTL is final, whatever it shows.
        for ttl in (2, 8, 30):
            h = Home(t)
            h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options({**cfg, "done-ttl-seconds": ttl}))
            t0 = time.monotonic()
            h.run([h.exe("aibox-agent-signal"), "done", "--harness", "claude"], extra_env=tmux_env(h, "%1"))
            state = window_view(h)["state"]
            if time.monotonic() - t0 < ttl - 1:
                break
        t.eq(state, "done", "the state is done right after the signal", reqs="TW-133")
        timers = [c for c in h.calls("tmux") if c["argv"] and "run-shell" in c["argv"] and "refresh" in " ".join(c["argv"])]
        time.sleep(ttl + 1.2)
        if timers:
            cmd = timers[-1]["argv"][-1]
            h.run(["sh", "-c", cmd], extra_env=tmux_env(h, "%1"))
        else:
            h.run([h.exe("aibox-agent-signal"), "refresh", "--window", "@1"], extra_env=tmux_env(h, "%1")) if False else None
        t.eq(window_view(h)["state"], "idle", "after done-ttl-seconds a timer (or its scheduled refresh) turns done into idle without another signal", reqs="TW-133")
    with t.case("codex question watch"):
        h = Home(t)
        h.fake_tmux.start_server(session="demo", panes=("%1",), path=str(h.project), global_options=global_options(cfg))
        transcript = h.root / "transcript.jsonl"
        write(transcript, '{"type":"question"}\n')
        h.run([h.exe("aibox-agent-signal"), "question", "--harness", "codex", "--message", "ok?"], extra_env=tmux_env(h, "%1"))
        upd = h.fake_tmux.pane_opts("%1").get("@aibox_attention_updated", "0")
        p = subprocess.Popen([h.exe("aibox-agent-signal"), "watch-codex-question", "--pane", "%1", "--transcript", str(transcript), "--updated", upd],
                             env=h.env(tmux_env(h, "%1")), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=h.project, start_new_session=True)
        try:
            time.sleep(1.5)
            with open(transcript, "a") as fh:
                fh.write('{"type":"response","text":"yes"}\n')
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and h.fake_tmux.pane_opts("%1").get("@aibox_attention_state") != "working":
                time.sleep(0.3)
            t.eq(h.fake_tmux.pane_opts("%1").get("@aibox_attention_state"), "working", "a response record appended after the question makes the pane working again", reqs="TW-140")
        finally:
            p.kill()
            p.wait()
        h.run([h.exe("aibox-agent-signal"), "question", "--harness", "codex", "--message", "again?"], extra_env=tmux_env(h, "%1"))
        p = subprocess.Popen([h.exe("aibox-agent-signal"), "watch-codex-question", "--pane", "%1", "--transcript", str(transcript), "--updated", "1"],
                             env=h.env(tmux_env(h, "%1")), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=h.project, start_new_session=True)
        try:
            time.sleep(1.2)
            with open(transcript, "a") as fh:
                fh.write('{"type":"response","text":"later"}\n')
            time.sleep(3)
            t.eq(h.fake_tmux.pane_opts("%1").get("@aibox_attention_state"), "question", "a watch whose --updated no longer matches changes nothing", reqs="TW-140")
        finally:
            p.kill()
            p.wait()
    replay_hook_cases(t)
    background_mark_outlasts_ttl(t)


def background_mark_outlasts_ttl(t: T) -> None:
    """TW-133, TW-300, TW-301 (the report of the owner): the mark of background work stays after the done TTL, also when an older done timer
    fires and when the other pane of the window signals. Pane %1 finishes its turn with a running background task; pane %2 finishes an
    ordinary turn first, so a done timer of %2 is older than the background mark of %1."""
    cfg = {"done-ttl-seconds": 10, "message-max-length": 32, "agent-style": "basename", "states": {"working": "● ", "done": "✓ "}, "notifications": {"enabled": False}}
    stop = json.dumps({"hook_event_name": "Stop", "background_tasks": [{"id": "x", "type": "shell", "status": "running", "description": "d", "command": "c"}], "session_crons": []})
    with t.case("the background mark stays after the done TTL and after an older done timer fires"):
        h = Home(t)
        h.fake_tmux.start_server(session="demo", panes=("%1", "%2"), path=str(h.project), global_options=global_options(cfg))

        def at(seconds: int, argv: list[str], pane: str = "%1", stdin: bytes | None = None):
            h.seam_env = seams.env(now=BASE + seconds)
            return h.run(argv, extra_env=tmux_env(h, pane), stdin=stdin)

        def mark(label: str, state: str, symbol_set: bool = True) -> None:
            view = window_view(h)
            t.eq(view["state"], state, f"{label}: the window is {state}", reqs=["TW-133", "TW-300"])
            t.eq(h.fake_tmux.pane_opts("%1").get("@aibox_attention_background") == "1", state == "working", f"{label}: the background option of %1", reqs="TW-301")

        sig = h.exe("aibox-agent-signal")
        at(10, [sig, "working", "--harness", "claude"], "%2")
        at(20, [sig, "done", "--harness", "claude"], "%2")           # an ordinary done: the TTL of %2 ends at 30
        at(25, [sig, "done", "--harness", "claude", "--hook-input"], "%1", stop.encode())
        mark("background done", "working")
        at(31, [sig, "refresh", "--window", "@1"])                    # the older done timer of %2 fires
        mark("after the older done timer", "working")
        at(200, [sig, "refresh", "--window", "@1"])                   # far beyond the TTL of the background pane
        mark("far past the TTL", "working")
        t.check(window_view(h)["symbol"] != "", "the window keeps its working symbol past the TTL", reqs="TW-300", actual=window_view(h))
        at(210, [sig, "working", "--harness", "claude"], "%2")        # a signal from the second pane
        at(220, [sig, "done", "--harness", "claude"], "%2")
        at(300, [sig, "refresh", "--window", "@1"])
        mark("after a signal from the second pane and its TTL", "working")


def replay_hook_cases(t: T) -> None:
    """TW-300 and TW-301: every case of fixtures/attention/hook-input-cases.json, step by step, through `aibox-agent-signal STATE
    --harness H --hook-input`. `background` is the pane option @aibox_attention_background (`1` or unset); `stored` is false where the
    helper must change no option, send no notification and exit 0. No content of an entry (the canary CANARY-TASK) may appear in any
    option, tmux argument, output or log."""
    cfg = {"done-ttl-seconds": 10, "message-max-length": 32, "agent-style": "basename", "states": {}, "notifications": {"enabled": True, "states": ["working", "question", "error", "done"]}}
    for case in t.c.fixture("attention/hook-input-cases.json"):
        with t.case(f"hook input: {case['id']}"):
            h = Home(t)
            tty = Pty()
            try:
                h.fake_tmux.start_server(session="demo", panes=("%1",), clients=[tty.path], path=str(h.project), global_options=global_options(cfg))
                for n, step in enumerate(case["steps"], 1):
                    h.seam_env = seams.env(now=BASE + n * 20)
                    before = json.dumps(h.fake_tmux.load(), sort_keys=True)
                    tty.read()
                    r = h.run([h.exe("aibox-agent-signal"), step["state"], "--harness", case["harness"], "--hook-input"], extra_env=tmux_env(h, "%1"),
                              stdin=step["stdin"].encode())
                    want = step["expected"]
                    t.check(r.exit == 0, f"step {n} {step['state']}: the helper exits 0", reqs=["TW-300", "TW-301"], result=r)
                    after = json.dumps(h.fake_tmux.load(), sort_keys=True)
                    got_state = window_view(h)["state"]
                    t.eq(got_state, want["state"], f"step {n} {step['state']}: the stored state is {want['state']}", reqs=["TW-300", "TW-301"], result=r)
                    t.eq(h.fake_tmux.pane_opts("%1").get("@aibox_attention_background") == "1", want["background"], f"step {n}: @aibox_attention_background is {'1' if want['background'] else 'unset'}", reqs="TW-301")
                    if not want["stored"]:
                        t.eq(after, before, f"step {n}: the helper changes no option", reqs="TW-301")
                        t.eq(parse_notification(tty.read()), None, f"step {n}: and sends no notification", reqs="TW-301")
                    if want["state"] == "working" and step["state"] == "done":
                        t.check("@aibox_done_deadline" not in json.dumps(h.fake_tmux.window_opts("@1")) and not [c for c in h.calls("tmux") if "run-shell" in " ".join(c["argv"]) and "refresh" in " ".join(c["argv"])],
                                f"step {n}: no done timer is started for a done turned into working", reqs=["TW-300", "TW-133"])
                leaked = json.dumps(h.fake_tmux.load()) + json.dumps(h.calls("tmux")) + json.dumps([c for c in h.calls()])
                # the session log is read as well (TW-300: no log line holds the canary); it must exist, or this reads nothing
                log = h.session_log.read_text(errors="replace") if h.session_log.exists() else None
                t.check(log is not None and "attention.changed" in log, "the session log exists and holds the attention events", reqs=["TW-300", "TW-250"], actual=log)
                leaked += log or ""
                t.check("CANARY-TASK" not in leaked, "no content of a background entry is stored, logged or passed to tmux", reqs=["TW-300"])
            finally:
                tty.close()


@journey("J-TW-11", "offline", ["TW-056", "TW-132", "TW-137", "TW-138", "TW-139", "TW-141"])
def j11(t: T) -> None:
    """J-TW-11: TW-056, TW-132, TW-137 to TW-139, TW-141.

    The managed-entries document, `aibox-harness merge --source` in a fake home, refresh never merges, and the
    pane lifecycle (a fake harness that exits 0, 1 and is missing)."""
    c = t.c
    doc = c.fixture("managed/aibox-attention.entries.json")
    schema_path = t.tools.repo / "docs/specs/harness-state/v2/schemas/managed-entries.schema.json"
    from . import schema as js
    t.eq(js.validate(doc, json.loads(schema_path.read_text()), t.tools.repo)[:3], [], "the document validates against harness-state@v2 managed-entries", reqs="TW-138")
    integ = c.interfaces["attention"]["integrations"]
    want = {(h, e) for h, v in integ.items() if h != "others" for e in v["events"]}
    have = {(harness, hk["event"]) for hk in doc["hooks"] for harness in hk["harnesses"]}
    t.eq(sorted(have), sorted(want), "the document holds one command per event of attention.integrations", reqs="TW-138")
    t.check(all("\n" not in hk["command"] for hk in doc["hooks"]), "no command has a line break", reqs="TW-138")
    unsupported = c.interfaces["attention"]["hookWiring"]["unsupportedByHarnessState"]
    hproc = t.tools.aibox_harness
    if not hproc:
        t.missing("--aibox-harness", "J-TW-11 runs `aibox-harness merge --source` (the shipped aibox-harness of V1-10)", reqs="TW-138")
    else:
        h = Home(t)
        h.definition(aibox_def(None, features={"ghcr.io/projectious-work/aibox-features/workspace/runtime:1": {}}, harnesses=("claude", "codex", "gemini", "cursor")))
        src = h.root / "aibox-attention.entries.json"
        write(src, json.dumps(doc))
        proj_before = {p.name for p in h.project.iterdir()}
        r, rj, _ = h.refresh_json()
        t.eq({p.name for p in h.project.iterdir()} - {".devcontainer"} - proj_before, set(), "refresh never merges (no hook file appears in the project)", reqs="TW-138")
        r = h.run([h.exe("aibox-harness"), "merge", "--kind", "hooks", "--source", str(src), "--project", str(h.project), "--format", "json"])
        try:
            res = r.json()
        except ValueError:
            t.check(False, "the merge prints JSON", reqs="TW-138", result=r)
            res = None
        if res:
            t.eq(js.validate(res, json.loads((t.tools.repo / "docs/specs/harness-state/v2/schemas/merge-result.schema.json").read_text())), [], "the merge result validates", reqs="TW-139")
            by_name = {hk["name"]: hk for hk in doc["hooks"]}
            skipped: dict[str, set] = {}
            added: dict[str, set] = {}
            for f in res["files"]:
                for e in f.get("entries", []):
                    hk = by_name.get(e["name"])
                    if not hk:
                        continue
                    (skipped if e["action"] == "skipped" and e["reason"] == "unsupported_event" else added).setdefault(f["harness"], set()).add(hk["event"])
            t.eq({k: sorted(v) for k, v in skipped.items()}, {k: sorted(v) for k, v in unsupported.items()}, "the events outside the merge are reported as skipped, equal to attention.hookWiring", reqs="TW-139")
            want_added = {hn: sorted(set(v["events"]) - set(unsupported.get(hn, []))) for hn, v in integ.items() if hn != "others" and set(v["events"]) - set(unsupported.get(hn, []))}
            t.eq({k: sorted(v) for k, v in added.items() if v}, want_added, "the supported events of each harness are applied (attention.integrations minus the unsupported ones)", reqs="TW-139")
            cmds = []
            for p in h.project.rglob("*.json"):
                if p.parent.name.startswith("."):
                    cmds += re.findall(r'"command":\s*"([^"]*aibox-agent-signal[^"]*)"', p.read_text())
            t.check(len(cmds) >= 1, "the merge wrote hook commands into the project-scope files", reqs="TW-138")
            for cmd in cmds[:12]:
                cmd = json.loads(f'"{cmd}"')
                rr = run(["sh", "-c", cmd.split(" # aibox-managed")[0]], env={"PATH": str(h.sysbin), "HOME": str(h.home)}, cwd=h.project)
                t.check(rr.exit == 0 and rr.out == "" and rr.err == "", "a written command runs harmlessly where aibox-agent-signal is absent", reqs="TW-138", result=rr)
    # pane lifecycle
    for label, rc in (("exit 0", 0), ("exit 1", 1), ("missing binary (127)", 127)):
        with t.case(f"pane {label}"):
            h = Home(t, harnesses=("aibox-harness",))
            (h.bin / "real-aibox-harness").unlink(missing_ok=True)
            fakes.install(h.bin / "aibox-harness", fakes.FAKE_HARNESS)
            (h.bin / "exit-aibox-harness").write_text(str(rc))
            h.definition(aibox_def())
            h.run([h.exe("aibox-tmux"), "pane", "claude"], stdin=b"exit\n", extra_env={"TERM": "dumb"}, timeout=30)
            calls = h.calls()
            sig = [c for c in calls if c["name"] == "aibox-agent-signal"]
            launch = [c for c in calls if c["name"] == "aibox-harness"]
            t.check(bool(sig) and sig[0]["argv"][:1] == ["unknown"] and "claude" in sig[0]["argv"], "the pane signals unknown first", reqs=["TW-056", "TW-132"], actual=[s["argv"] for s in sig])
            t.check(bool(launch) and launch[0]["argv"][:2] == ["launch", "claude"], "then runs aibox-harness launch claude", reqs="TW-056", actual=[x["argv"] for x in launch])
            t.check(len(sig) >= 2 and sig[-1]["argv"][0] == ("done" if rc == 0 else "error"), f"and signals {'done' if rc == 0 else 'error'} at its end", reqs="TW-056", actual=[s["argv"] for s in sig])
            if sig and launch:
                t.check(sig[0]["t"] <= launch[0]["t"] <= sig[-1]["t"], "in that order", reqs="TW-056")
    with t.case("aibox-harness absent"):
        h = Home(t)
        (h.bin / "aibox-harness").unlink(missing_ok=True)
        h.definition(aibox_def())
        r = h.run([h.exe("aibox-tmux"), "pane", "claude"], stdin=b"exit\n", extra_env={"TERM": "dumb"}, timeout=30)
        sig = [c["argv"][0] for c in h.calls("aibox-agent-signal")]
        # R-PANE-ABSENT (READINGS.md): `aibox-tmux pane` is TW-056 ("a missing binary included" signals error); the plain
        # shell, the single notice and `unknown` of TW-023 belong to `aibox-tmux session` (J-TW-13 checks them there).
        t.eq(sig, ["unknown", "error"], "without aibox-harness the pane signals unknown, then error (TW-056: a missing binary included)", reqs=["TW-023", "TW-056"], result=r)
