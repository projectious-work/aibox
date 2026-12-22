"""Integration cases that close the gaps READINGS.md names (SB-005, SB-007, SB-047, SB-066, SB-078) and attack the priorities of the owner's
request: hostile text from panes, the environment the sidebar creates, the marker that install.sh writes. They are called from the
journeys that cover those requirements."""
from __future__ import annotations

import json
import os
import re
import signal
import time
import unicodedata
from pathlib import Path

from .lib import FEATURE_VERSION, process_overhead, I, Box, Pty, T, fx, row, run, write

OLD = "2020-01-01T00:00:00Z"


def _frame_box(t: T, rows, **kw) -> Box:
    b = Box(t, now=None, **kw)
    b.enable()
    b.set_listing(rows)
    return b


def _pane_env(b: Box) -> dict:
    return {k: v for k, v in b.env({"TMUX": "/tmp/sb-nosock,4242,0", "TMUX_PANE": "%0"}).items() if v is not None}


def terminal_modes_case(t: T) -> None:
    """SB-078: SIGTERM, SIGHUP and SIGINT end the pane process within the limit and leave the terminal as it was."""
    for name, sig in (("SIGTERM", signal.SIGTERM), ("SIGHUP", signal.SIGHUP), ("SIGINT", signal.SIGINT)):
        with t.case(f"the pane process on {name} restores the terminal"):
            b = _frame_box(t, [row(), row(pane="%0", role="sidebar", harness="", command="aibox-sidebar", state="", updated="")])
            p = Pty([b.exe, "run", "--window", "@1", "--config", str(b.definition)], _pane_env(b), b.project, rows=24, cols=60)
            shown = p.wait_for(lambda q: bool(q.frames()), 20)
            t.check(shown, "the pane draws a frame", reqs="SB-078")
            t0 = time.monotonic()
            code = p.stop(sig, wait=6)
            took = time.monotonic() - t0
            p.pump(0.5)
            t.check(code is not None, f"the process exits on {name}", reqs="SB-078", actual=code)
            t.check(took - process_overhead() <= 1.3, "within the 1 second of the contract (measured less the load of the machine)", reqs="SB-078", actual=round(took, 2))
            t.check(p.modes_unchanged(), "the terminal attributes are those of the start (raw mode left)", reqs="SB-078")
            out = p.buf.decode("utf-8", "replace")
            for on, off, what in (("\x1b[?1049h", "\x1b[?1049l", "the alternate screen"), ("\x1b[?25l", "\x1b[?25h", "the cursor"), ("\x1b[?7l", "\x1b[?7h", "line wrap"),
                                  ("\x1b[?1h", "\x1b[?1l", "application keys"), ("\x1b[?1000h", "\x1b[?1000l", "mouse reporting"), ("\x1b[?2004h", "\x1b[?2004l", "bracketed paste")):
                if on in out:
                    t.check(out.rfind(off) > out.rfind(on), f"{what} is given back before the exit", reqs="SB-078")
            p.close()


def forced_refresh_case(t: T) -> None:
    """SB-066: the key r collects at most once per forcedRefreshMinimumMilliseconds; the regular collection is once per period."""
    with t.case("r is limited"):
        b = _frame_box(t, [row(), row(pane="%0", role="sidebar", harness="", command="aibox-sidebar", state="", updated="")])
        p = Pty([b.exe, "run", "--window", "@1", "--config", str(b.definition)], _pane_env(b), b.project, rows=24, cols=60)
        p.wait_for(lambda q: bool(q.frames()), 20)
        t0 = time.time()
        for _ in range(25):
            p.send(b"r")
            p.pump(0.04)
        p.pump(2.5)
        p.close()
        stamps = []
        for ln in (b.stubdir / "calls.jsonl").read_text().splitlines():
            c = json.loads(ln)
            if "list-panes" in c["argv"] and c["t"] >= t0 - 0.2:
                stamps.append(c["t"])
        gaps = [round(b_ - a, 2) for a, b_ in zip(stamps, stamps[1:])]
        floor = I["cadence"]["forcedRefreshMinimumMilliseconds"] / 1000 * 0.8
        t.check(bool(gaps) and min(gaps) >= floor, "no two collections are closer than the forced minimum (25 presses of r in one second)", reqs="SB-066", actual=gaps)
        t.check(len(stamps) <= 6, "at most 6 collections in about 3.5 seconds", reqs="SB-066", actual=len(stamps))


def env_inputs_case(t: T) -> None:
    """SB-007: nothing but executables.inputsFromEnvironment is honoured (no directory, socket, tmux binary, threshold or interval override), and the
    helper acts as the container user (no change of user or owner)."""
    with t.case("only the listed environment inputs are honoured"):
        b = _frame_box(t, [row(state="question", message="m")])
        tmp = t.tmp("envmoves")
        hostile = {"AIBOX_SIDEBAR_WIDTH": "55", "AIBOX_SIDEBAR_STATE_DIR": str(tmp / "s"), "AIBOX_SIDEBAR_SOCKET": str(tmp / "sock"), "AIBOX_SIDEBAR_INTERVAL_MS": "10",
                   "AIBOX_SIDEBAR_STALE_SECONDS": "1", "AIBOX_SIDEBAR_TMUX": "/bin/false", "AIBOX_TMUX": "/bin/false", "AIBOX_STATE_DIR": str(tmp / "a"),
                   "AIBOX_LOG_PATH": str(tmp / "log"), "AIBOX_LOG_LEVEL": "debug", "TMUX_TMPDIR": str(tmp), "XDG_RUNTIME_DIR": str(tmp), "SIDEBAR_WIDTH": "55",
                   "ANTHROPIC_API_KEY": "cnr-env", "CLAUDE_CONFIG_DIR": str(tmp / "c"), "TZ": "Pacific/Auckland", "LANG": "xx_XX.bogus", "LD_PRELOAD": "",
                   "AIBOX_THEME_ID": "x"}
        stamp = lambda r_: re.findall(r'"generatedAt":"([^"]*)"', r_.out)
        for _ in range(20):  # the ages are whole seconds: only two snapshots of the same second can be equal
            b.clear_calls()
            base = b.run(["once", "--format", "json"])
            calls0 = [c for c in b.calls() if c]
            b.clear_calls()
            moved = b.run(["once", "--format", "json"], extra=hostile)
            calls1 = [c for c in b.calls() if c]
            if stamp(base) == stamp(moved):
                break
        norm = lambda r_: re.sub(r'"generatedAt":"[^"]*"', "", r_.out)
        t.check(base.exit == 0 and moved.exit == 0, "once exits 0 with and without the foreign variables", reqs="SB-007", result=moved)
        t.eq(norm(moved), norm(base), "the snapshot is the same with the foreign variables", reqs="SB-007")
        t.eq([a[-1] if a else "" for a in calls1], [a[-1] if a else "" for a in calls0], "the tmux calls are the same", reqs="SB-007")
        t.eq(sorted(str(p.relative_to(tmp)) for p in tmp.rglob("*")), [], "nothing was created below any directory a variable names", reqs="SB-007")
        t.eq(b.run(["open", "--window", "@1"], extra=hostile).exit, b.run(["open", "--window", "@1"]).exit, "open behaves the same", reqs="SB-007")
    with t.case("the helper runs as the container user"):
        if not t.tools.strace:
            t.missing("strace", "no change of user, group or owner is made", reqs="SB-007")
            return
        b = _frame_box(t, [row()])
        for args, stdin in ((["once", "--format", "json"], None), (["ingest", "--source", "claude-statusline"], b'{"context_window":{"context_window_size":200000}}'),
                            (["open", "--window", "@1"], None)):
            out = b.root / f"ids-{args[0]}.txt"
            cp = run([t.tools.strace, "-f", "-qq", "-e", "trace=setuid,setgid,setreuid,setregid,setresuid,setresgid,setgroups,chown,fchown,fchownat,lchown,setns,unshare,capset",
                      "-o", str(out), "--", b.exe, *args], env=b.env({"TMUX": "/tmp/s,4242,0", "TMUX_PANE": "%1"}), cwd=b.project, stdin=stdin, timeout=60)
            lines = [ln for ln in (out.read_text().splitlines() if out.exists() else []) if " --- " not in ln and not ln.endswith("+++")]
            t.check(not lines, f"{args[0]} changes no user, group, owner or namespace", reqs="SB-007", actual=lines[:3])


def retention_timing_case(t: T) -> None:
    """SB-047: only the expired records of absent panes go, one unlink each, at most one pass per 60 seconds, nothing else."""
    with t.case("retention passes"):
        if not t.tools.strace:
            t.missing("strace", "one unlink per file is counted", reqs="SB-047")
            return
        b = _frame_box(t, [row(pane="%1"), row(pane="%0", role="sidebar", harness="", command="aibox-sidebar", state="", updated="")])
        old = {"schemaVersion": "aibox.sidebar-metrics/v1", "observedAt": OLD}
        for n in (1, 91, 92):
            p = b.put_record(f"session-{n}.json", old)
            os.utime(p, (0, 0))
        iso = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))
        for n, ago in ((94, 600), (95, 3000)):  # younger than 3600 seconds: kept although the pane is absent
            p = b.put_record(f"session-{n}.json", {"schemaVersion": "aibox.sidebar-metrics/v1", "observedAt": iso(ago)})
            os.utime(p, (time.time() - ago, time.time() - ago))
        pa = b.put_record("account-claude.json", {"schemaVersion": "aibox.sidebar-metrics/v1", "observedAt": iso(86400)})  # a day: kept (7 days)
        os.utime(pa, (time.time() - 86400, time.time() - 86400))
        pb = b.put_record("account-codex.json", {"schemaVersion": "aibox.sidebar-metrics/v1", "observedAt": OLD})  # years: deleted
        os.utime(pb, (0, 0))
        write(b.records / "notes.txt", "keep", 0o600)
        write(b.records / "session-x.json", "{}", 0o600)
        write(b.records / "sub" / "session-93.json", "{}", 0o600)
        out = b.root / "unlinks.txt"
        argv = [t.tools.strace, "-f", "-qq", "-e", "trace=unlink,unlinkat,rmdir", "-o", str(out), "--", b.exe, "run", "--window", "@1", "--config", str(b.definition)]
        p = Pty(argv, _pane_env(b), b.project, rows=24, cols=60)
        gone = lambda n: not (b.records / f"session-{n}.json").exists()
        first = None
        end = time.monotonic() + 90
        while time.monotonic() < end:
            p.pump(0.25)
            if gone(91) and gone(92):
                first = time.monotonic()
                break
        t.check(first is not None, "the expired records of absent panes are deleted", reqs="SB-047")
        if first is not None:
            p93 = b.put_record("session-93.json", old)
            os.utime(p93, (0, 0))
            while time.monotonic() - first < 45:
                p.pump(0.25)
            t.check(not gone(93), "a record that expires after a pass waits for the next one (no second pass within 45 seconds)", reqs="SB-047")
            end = time.monotonic() + 100
            while time.monotonic() < end and not gone(93):
                p.pump(0.5)
            t.check(gone(93), "the next pass deletes it (within 100 seconds more)", reqs="SB-047")
        p.close()
        t.check((b.records / "session-1.json").exists(), "the record of a present pane is kept however old", reqs="SB-047")
        t.check((b.records / "session-94.json").exists() and (b.records / "session-95.json").exists(), "a record of an absent pane younger than 3600 seconds is kept", reqs="SB-047")
        t.check((b.records / "account-claude.json").exists() and not (b.records / "account-codex.json").exists(), "an account record is deleted after 7 days and not before", reqs="SB-047")
        t.check((b.records / "notes.txt").exists() and (b.records / "session-x.json").exists() and (b.records / "sub" / "session-93.json").exists(), "no other file or directory is touched", reqs="SB-047")
        names = re.findall(r'unlink(?:at)?\((?:AT_FDCWD, )?"([^"]+)"', out.read_text() if out.exists() else "")
        recs = [n for n in names if "/sidebar/" in n or n.startswith(str(b.records))]
        counts = {}
        for n in recs:
            counts[os.path.basename(n)] = counts.get(os.path.basename(n), 0) + 1
        t.check(all(v == 1 for v in counts.values()) and set(counts) <= {"session-91.json", "session-92.json", "session-93.json", "account-codex.json"}, "one unlink each, of expired records only", reqs="SB-047", actual=counts)


HOSTILE = [
    "\x1b]0;PWNED\x07title", "\x1b[2J\x1b[31mred\x1b[0m", "a\u202eevil\u2066x\u200bz\u200f\ufeff", "#{pane_id}#(touch {box}/pwned1)#[fg=red]#{E:status}", "text;",
    "x\\;", "'\"$(touch {box}/pwned2)`touch {box}/pwned3`;", "\x1b_Gpayload\x1b\\\x1bP1$r\x1b\\\x9b31m\x90q\x9c", "tab\there\r\nnl\x01soh\x7fdel", "\u0085\u2028\u2029line"]


def hostile_real_case(t: T) -> None:
    """Hostile text in the options of a pane, as a harness or a user could set it, through real tmux: it is cut, stripped, never executed and never
    changes another pane, a title or a name."""
    from .j_tmux import Sess, tmux_trace, wait_for
    from .j_offline import ALLOWED_SGR
    with t.case("hostile attention text in real tmux"):
        s = Sess(t, panes=("claude", "codex"), second=False)
        b = s.box
        pane = s.harness_panes()[0]
        s.sb("open", "--window", s.main_win)
        sbp = wait_for(lambda: s.sidebars())
        before = s.attention_fingerprint()
        titles0 = {p["id"]: s.tm("display-message", "-p", "-t", p["id"], "#{pane_title}").strip() for p in s.panes()}
        for i, raw in enumerate(HOSTILE):
            h = raw.replace("{box}", str(b.root))
            s.tm("set-option", "-p", "-t", pane, "@aibox_attention_state", "question")
            s.tm("set-option", "-p", "-t", pane, "@aibox_attention_updated", str(int(time.time())))
            s.tm("set-option", "-p", "-t", pane, "@aibox_attention_message", h)
            s.tm("set-option", "-p", "-t", pane, "@aibox_attention_agent", h)
            r = s.sb("once", "--format", "json", pane=pane)
            try:
                d = json.loads(r.out)
                rows = [x for x in d["harnesses"] if x["paneId"] == pane]
            except ValueError:
                rows = []
            t.check(r.exit == 0 and len(rows) == 1, f"hostile text {i}: once answers with the row", reqs="SB-052", result=r)
            for x in rows:
                for key in ("message", "agent"):
                    v = x[key]
                    t.check(not any(unicodedata.category(c) in ("Cc", "Cf") for c in v) and len(v) <= (64 if key == "message" else 160), f"hostile text {i}: {key} has no control or format character and is cut", reqs="SB-052", actual=repr(v))
            time.sleep(1.2)
            if sbp:
                cap = s.tm("capture-pane", "-e", "-p", "-t", sbp[0]["id"])
                # capture-pane -e re-encodes the cells: tmux's own SGR (colour and reset) is expected; any other sequence came from the text
                bad = re.findall(r"\x1b(?!\[[0-9;]*m|\(B)(?:\[[0-9;?]*[^0-9;?m]|[^\[(])", cap) + re.findall(r"[\x80-\x9f\x07]", cap)
                t.check(not bad and "\x9b" not in cap and "PWNED" not in s.tm("display-message", "-p", "-t", sbp[0]["id"], "#{pane_title}"), f"hostile text {i}: the sidebar pane holds no escape sequence of the text and its title is unchanged", reqs=["SB-052", "SB-084"], actual=bad[:3])
        t.check(not any((b.root / n).exists() for n in ("pwned1", "pwned2", "pwned3")), "no text was executed (no file was created)", reqs=["SB-052", "SB-002"])
        titles1 = {p["id"]: s.tm("display-message", "-p", "-t", p["id"], "#{pane_title}").strip() for p in s.panes()}
        t.eq({k: v for k, v in titles1.items() if k != (sbp[0]["id"] if sbp else "")}, {k: v for k, v in titles0.items() if k != (sbp[0]["id"] if sbp else "")}, "no pane title changed", reqs="SB-002")
        after = s.attention_fingerprint()
        for k, v in before.items():
            if k == pane:
                continue
            t.eq(after.get(k), v, f"pane {k}: options, title and window name unchanged by the hostile text", reqs="SB-002")
        cmds = {c[0] if (c := [x for x in a if not x.startswith("-")]) else "" for a in tmux_trace(b)}
        t.check(s.tm("list-sessions").strip() != "", "the tmux server is still running", reqs="SB-052")


def installed_marker_case(t: T) -> None:
    """The marker that the real install.sh writes is accepted by `aibox refresh`, and the generation is the one without the Feature."""
    from tw11.sandbox import Home
    from .j_static import Root
    with t.case("aibox refresh accepts the marker that install.sh writes"):
        if os.environ.get("SB17_SELFTEST_NO_GENERATION"):
            t.missing("a real aibox", "aibox refresh reads the marker (the self-test has no real aibox: SB17_SELFTEST_NO_GENERATION)", reqs="SB-055")
            return
        if not (t.tools.aibox and t.tools.aibox_tmux and t.tools.aibox_agent_signal and t.tools.tmux):
            t.missing("--aibox, --aibox-tmux, --aibox-agent-signal and tmux", "aibox refresh reads the marker", reqs="SB-055")
            return
        root = Root(t, "marker", "amd64")
        root.build_package(json.dumps(fx("delivery/pins.draft.json")).encode(), False)
        r = root.install()
        t.check(r.exit == 0, "install.sh succeeds", reqs="SB-005", result=r)
        marker = root.root / "usr/local/share/aibox/sidebar/feature.json"
        t.check(marker.exists(), "install.sh wrote the marker", reqs="SB-005")
        if not marker.exists():
            return
        h = Home(t, tmux="real")
        h.set_aibox_customization({"workspace": {"sidebar": {"enabled": True}}})
        r0, d0, _ = h.refresh_json()
        gen0 = {str(p.relative_to(h.generation_dir())): p.read_bytes() for p in h.generation_dir().rglob("*") if p.is_file()} if d0 else {}
        import shutil
        shutil.rmtree(h.generated)
        write(h.marker_root / "sidebar" / "feature.json", marker.read_bytes())
        shutil.copyfile(root.root / "usr/local/share/aibox/sidebar/sidebar.tmux.conf", h.marker_root / "sidebar" / "sidebar.tmux.conf")
        r1, d1, _ = h.refresh_json()
        t.check(d1 is not None and r1.exit == 0 and d1.get("outcome") == "succeeded", "refresh with the installed marker succeeds", reqs=["SB-005", "SB-055"], result=r1)
        gen1 = {str(p.relative_to(h.generation_dir())): p.read_bytes() for p in h.generation_dir().rglob("*") if p.is_file()} if d1 else {}
        t.check(bool(gen0) and gen0 == gen1, "and gives the generation of the run without the Feature", reqs=["SB-054", "SB-055"])


def ownership_case(t: T, root_dir: Path) -> None:
    """SB-005: every installed path is owned by root (the suite runs as root in the gate image; elsewhere the check is skipped and said so)."""
    if os.geteuid() != 0:
        t.note("owner root cannot be observed: the suite does not run as root (SB-005, READINGS.md)")
        return
    bad = []
    for rel in ("usr/local/bin/aibox-sidebar", "usr/local/share/aibox/sidebar/feature.json", "usr/local/share/aibox/sidebar/sidebar.tmux.conf",
                f"usr/local/share/aibox/{FEATURE_VERSION}/sidebar/pins.json", f"usr/local/share/aibox/{FEATURE_VERSION}/sidebar/sidebar.tmux.conf"):
        st = (root_dir / rel).lstat()
        if st.st_uid != 0 or st.st_gid != 0:
            bad.append((rel, st.st_uid, st.st_gid))
    t.check(not bad, "every installed file is owned by root:root", reqs="SB-005", actual=bad)
