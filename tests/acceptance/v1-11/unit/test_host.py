"""Unit tests for scripts/verify-v1-11-host.py: refusals, evidence schema, recorder and call rules, cleanup proof,
the pure analysers (typescript, plan, marker, files) and the whole harness against its fake engine (--selftest)."""
import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("host11", REPO / "scripts/verify-v1-11-host.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
SCHEMA = json.loads((REPO / "docs/specs/terminal-workspace/v3/schemas/host-evidence.schema.json").read_text())
EXAMPLE = json.loads((REPO / "docs/specs/terminal-workspace/v3/fixtures/evidence/host-evidence.example.json").read_text())


def args(**kw):
    d = dict(confirm_disposable=True, allow_root=False, output="/tmp/not-yet-here-v111")
    d.update(kw)
    return argparse.Namespace(**d)


class Refusals(unittest.TestCase):
    def test_each_refusal(self):
        ok = dict(system="Linux", machine="x86_64", euid=1000)
        self.assertEqual(host.refusals(args(), **ok), [])
        self.assertTrue(host.refusals(args(confirm_disposable=False), **ok))
        self.assertTrue(host.refusals(args(), system="Linux", machine="x86_64", euid=0))
        self.assertEqual(host.refusals(args(allow_root=True), system="Linux", machine="x86_64", euid=0), [])
        self.assertTrue(host.refusals(args(), system="Darwin", machine="arm64", euid=1000))
        self.assertTrue(host.refusals(args(), system="Linux", machine="aarch64", euid=1000))
        self.assertTrue(host.refusals(args(output="relative"), **ok))
        self.assertTrue(host.refusals(args(output="/tmp"), **ok))

    def test_cli_exit_2(self):
        cp = subprocess.run([sys.executable, "-I", str(REPO / "scripts/verify-v1-11-host.py"), "--aibox", "/bin/true", "--output", "/tmp/x-v111-none"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)
        self.assertIn("confirm-disposable", cp.stderr)
        cp = subprocess.run([sys.executable, "-I", str(REPO / "scripts/verify-v1-11-host.py"), "--confirm-disposable", "--output", "/tmp/x-v111-none", "--journey", "J-TW-99", "--aibox", "/bin/true"], capture_output=True, text=True)
        self.assertEqual(cp.returncode, 2)


class Evidence(unittest.TestCase):
    def test_example_validates_and_invalid_are_rejected(self):
        self.assertEqual(host.schema_errors(EXAMPLE, SCHEMA), [])
        for f in (REPO / "docs/specs/terminal-workspace/v3/fixtures/evidence/invalid").glob("*.json"):
            self.assertTrue(host.schema_errors(json.loads(f.read_text()), SCHEMA), f.name)

    def test_document_from_checks(self):
        ev = host.Evidence()
        ev.check("J-TW-25", "buildOk", True, addedFiles=12)
        ev.check("J-TW-25", "tmuxVersionIsPinned", False)
        self.assertEqual(ev.journeys["J-TW-25"]["result"], "fail")
        doc = host.evidence_document(ev, "J-TW-25", "a" * 40, "3.5a", None)
        self.assertEqual(host.schema_errors(doc, SCHEMA), [])
        self.assertEqual(doc["results"], {"buildOk": True, "tmuxVersionIsPinned": False})
        self.assertEqual(doc["counts"], {"addedFiles": 12})

    def test_no_check_is_a_failure_not_an_empty_pass(self):
        doc = host.evidence_document(host.Evidence(), "J-TW-26", "a" * 40, None, None)
        self.assertEqual(host.schema_errors(doc, SCHEMA), [])
        self.assertEqual(doc["results"], {"noCheckRan": False})
        run = host.run_document(host.Evidence(), "a" * 40, ["J-TW-26"])
        self.assertEqual([j["result"] for j in run["journeys"]], ["not_run", "not_run", "fail"])

    def test_result_names_follow_the_schema_and_no_duplicates(self):
        ev = host.Evidence()
        with self.assertRaises(ValueError):
            ev.check("J-TW-25", "Bad-Name", True)
        ev.check("J-TW-25", "good", True)
        with self.assertRaises(ValueError):
            ev.check("J-TW-25", "good", True)

    def test_missing_input_fails_and_is_named(self):
        ev = host.Evidence()
        ev.need("J-TW-25", "features/src/workspace/terminal", "featurePresent")
        self.assertEqual(ev.journeys["J-TW-25"]["result"], "fail")
        self.assertIn("features/src/workspace/terminal", ev.missing)

    def test_canary_in_evidence_is_refused_and_free_text_does_not_validate(self):
        cn = host.new_canary()
        doc = json.loads(json.dumps(EXAMPLE))
        doc["results"]["x" + "a" * 3] = True
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(dict(doc, extra=cn), SCHEMA, [cn])
        doc["results"]["not a name"] = True
        with self.assertRaises(host.Infrastructure):
            host.finalize_evidence(doc, SCHEMA, [])

    def test_all_check_ids_of_the_journeys_fit_the_schema(self):
        import re
        src = (REPO / "scripts/verify-v1-11-host.py").read_text()
        ids = set(re.findall(r'ev\.check\(J, "([A-Za-z0-9]+)"', src)) | set(re.findall(r'ev\.check\(J, f"([A-Za-z0-9{}.()]+)"', src))
        for i in ids:
            if "{" not in i:
                self.assertRegex(i, host.RESULT_KEY.pattern)
        self.assertLess(len(ids), 64)

    def test_human_evidence(self):
        d = Path(tempfile.mkdtemp())
        f = d / "h.json"
        good = {"terminals": [{"id": "ghostty", "version": "1.2.0", "titleObserved": True, "titleRestored": True}], "results": {"ghosttyTabTitle": True, "ghosttyRestored": True}}
        f.write_text(json.dumps(good))
        self.assertEqual(host.load_human(str(f), "J-TW-24")[1], [])
        self.assertTrue(host.load_human(None, "J-TW-24")[1])
        bad = json.loads(json.dumps(good))
        bad["results"]["ghosttyTabTitle"] = False
        f.write_text(json.dumps(bad))
        self.assertTrue(host.load_human(str(f), "J-TW-24")[1])
        f.write_text(json.dumps({"results": {"realClaudeWorking": True}, "title": "free text"}))
        self.assertTrue(host.load_human(str(f), "J-TW-26")[1])
        full = {"realClaudeWorking": True, "realClaudeQuestion": True, "realClaudeDone": True, "backgroundShellWorking": True, "backgroundSubagentWorking": True,
                "idleReminderIgnored": True, "doneAfterBackground": True}
        f.write_text(json.dumps({"results": full}))
        self.assertEqual(host.load_human(str(f), "J-TW-26")[1], [])
        # the four results of the background runs are required (TW-300, TW-301): without them the journey needs a human
        f.write_text(json.dumps({"results": {"realClaudeWorking": True, "realClaudeQuestion": True, "realClaudeDone": True}}))
        self.assertEqual(len(host.load_human(str(f), "J-TW-26")[1]), 4)


class CallRules(unittest.TestCase):
    def test_forcing_and_pruning_are_found(self):
        for bad in ("rm -f abc", "rmi -f img", "system prune", "volume prune", "container prune -a", "rm -v abc", "stop --force x", "rmi --force i"):
            self.assertTrue(host.call_problems([bad]), bad)
        for ok in ("rm abc", "rmi img", "stop abc", "volume rm v", "run --rm --entrypoint sh i", "exec", "ps -a -q", "inspect abc"):
            self.assertFalse(host.call_problems([ok]), ok)
        self.assertTrue(host.call_problems(["aibox up"]))

    def test_the_recorder_refuses_a_forcing_call(self):
        w = Path(tempfile.mkdtemp())
        rec = host.Recorder(w, "r1", None, real_docker="/bin/true")
        with self.assertRaises(host.Infrastructure):
            rec.run(["docker", "rm", "-f", "x"])
        with self.assertRaises(host.Infrastructure):
            rec.run(["docker", "system", "prune"])
        self.assertEqual(rec.run(["docker", "exec", "c", "sh", "-c", "rm -f /tmp/x"]).returncode, 0)

    def test_env_allowlist_and_log_has_no_payload(self):
        w = Path(tempfile.mkdtemp())
        rec = host.Recorder(w, "r2", None, real_docker="/bin/true", fixed_env={})
        env = rec.env()
        self.assertEqual(set(env) - {"GOTOOLCHAIN", "GOCACHE", "GOPATH", "GOFLAGS"} - set(host.PROXY_VARS), {"PATH", "HOME", "TMPDIR", "LANG"})
        rec.run(["docker", "exec", "c", "sh", "-c", "echo secret-payload"])
        rec.run(["docker", "ps", "-q"])
        log = rec.calls()
        self.assertEqual(log, ["exec", "ps -q"])
        self.assertEqual(rec.env({"DOCKER_HOST": "x"})["DOCKER_HOST"], "x")

    def test_proxy_only(self):
        self.assertEqual(host.proxy_env({"HTTPS_PROXY": "p", "FOO": "x", "NO_PROXY": ""}), {"HTTPS_PROXY": "p"})


class Cleanup(unittest.TestCase):
    def fake(self, state):
        w = Path(tempfile.mkdtemp())
        shim = w / "fakebin"
        shim.mkdir()
        d = shim / "docker"
        d.write_text(f'#!/bin/sh\nexec {sys.executable} -I {REPO / "scripts/verify-v1-11-host.py"} --fake-engine docker "$@"\n')
        d.chmod(0o755)
        fixed = {"AIBOX_FAKE_STATE": str(w / "s.json"), "AIBOX_FAKE_MUT": ""}
        (w / "s.json").write_text(json.dumps(state))
        rec = host.Recorder(w / "run", "runA", None, real_docker=str(d), fixed_env=fixed)
        return rec, w

    def test_proof_before_remove_and_order(self):
        st = {"n": 5, "containers": {"cmine": {"labels": {"aibox.verify.run": "runA"}, "image": "img1", "running": True},
                                     "cother": {"labels": {"aibox.verify.run": "runB"}, "image": "img2", "running": True}},
              "images": [], "volumes": [], "tags": [], "inner": None, "ts": {}}
        rec, w = self.fake(st)
        ev = host.Evidence()
        led = host.Ledger(w / "l.json", "runA")
        for c in ("cmine", "cother"):
            led.add("containers", c)
        led.add("images", "img1")
        led.add("volumes", "aibox-home-cmine")
        host.Host(rec, led, ev, Path("/bin/true"), args(registry_image="x", human_evidence=None)).cleanup()
        self.assertEqual((ev.cleanup["containersRemoved"], ev.cleanup["refusedForeign"]), (1, 1))
        log = rec.calls()
        self.assertIn("rm cmine", log)
        self.assertNotIn("rm cother", log)
        self.assertNotIn("stop cother", log)
        self.assertFalse(host.call_problems(log))
        self.assertLess(log.index("rm cmine"), log.index("volume rm aibox-home-cmine"))
        self.assertEqual(ev.cleanup["volumesRemoved"], 1)

    def test_a_volume_in_use_is_not_removed(self):
        st = {"n": 5, "containers": {"cmine": {"labels": {"aibox.verify.run": "runA"}, "image": "img1", "running": True}}, "images": [], "volumes": [], "tags": [], "inner": None, "ts": {}}
        rec, w = self.fake(st)
        ev = host.Evidence()
        led = host.Ledger(w / "l.json", "runA")
        led.add("volumes", "aibox-home-cmine")  # ledger names a volume whose container is not in the ledger
        h = host.Host(rec, led, ev, Path("/bin/true"), args(registry_image="x", human_evidence=None))
        h.before = {"containers": set(), "images": {"sha256:preexisting"}, "volumes": {"preexisting-volume"}}  # H-6: leftovers are computed
        h.cleanup()
        self.assertEqual(ev.cleanup["volumesRemoved"], 0)
        self.assertEqual(ev.cleanup["leftover"], 1)  # the container that is not in the ledger (and its volume is not in the fake's inventory)


class CleanupInventory(unittest.TestCase):
    """H-6: leftovers are the inventory after the run minus the inventory before it."""

    def fake(self, st):
        return Cleanup.fake(self, st)

    def test_a_leftover_image_is_computed_not_asserted(self):
        st = {"n": 5, "containers": {}, "images": [], "volumes": [], "tags": [], "inner": None, "ts": {},
              "imgs": {"sha256:preexisting": {"tags": ["preexisting:1"]}, "sha256:pulled": {"tags": ["registry:2", "registry:latest"]}}, "vols": ["preexisting-volume", "anon1"]}
        rec, w = self.fake(st)
        ev = host.Evidence()
        led = host.Ledger(w / "l.json", "runA")
        h = host.Host(rec, led, ev, Path("/bin/true"), args(registry_image="x", human_evidence=None))
        h.before = {"containers": set(), "images": {"sha256:preexisting"}, "volumes": {"preexisting-volume"}}
        h.cleanup()
        # the pulled image is not in the ledger and is found by the inventory; it carries two tags and goes by both
        self.assertEqual(ev.cleanup["imagesRemoved"], 1)
        self.assertEqual(ev.cleanup["leftover"], 1)  # the volume `anon1` is not in the ledger: computed, and reported
        self.assertIn("volume anon1", h.leftovers)


class Analysers(unittest.TestCase):
    def ts(self, titles, push=1, pop=1, notes=(), empty=1):
        b = b"\x1b[22;0t" * push
        for t in titles:
            b += b"\x1b]0;" + t.encode() + b"\x1b\\"
        for n in notes:
            b += b"\x1bPtmux;\x1b\x1b]9;" + n.encode() + b"\x07\x1b\\"
        b += b"\x1b]0;\x1b\\" * empty + b"\x1b[23;0t" * pop
        return b

    def test_typescript(self):
        a = host.analyze_typescript(self.ts(["● app", "❓ app"], notes=["question"]))
        self.assertEqual((a["push"], a["pop"], a["empty"], a["notes"]), (1, 1, 1, ["question"]))
        self.assertTrue(a["pushFirst"] and a["popLast"])
        self.assertEqual(host.title_states(a["titles"]), ["working", "question"])
        self.assertTrue(host.title_stable_prefix(a["titles"]))
        self.assertEqual(host.analyze_typescript(self.ts([], pop=2))["pop"], 2)
        self.assertEqual(host.analyze_typescript(self.ts([], pop=0))["pop"], 0)

    def test_prefix_and_leaks(self):
        self.assertFalse(host.title_stable_prefix(["● app", "✓ other"]))
        self.assertFalse(host.title_stable_prefix([]))
        self.assertTrue(host.titles_leak(["● /home/x/app"], []))
        self.assertTrue(host.titles_leak(["● app AIBOX-CANARY-" + "a" * 32], []))
        self.assertTrue(host.titles_leak(["app c1"], ["c1"]))
        self.assertFalse(host.titles_leak(["● app — opus@claude"], ["zz"]))

    def test_plan_vs_tmux(self):
        plan = {"windows": [{"index": 1, "name": "work", "panes": [1, 2, 3]}, {"index": 2, "name": "shell", "panes": [1]}], "focusWindow": "work"}
        wins = [("1", "work", "1"), ("2", "shell", "0")]
        panes = [("1", "10", "bash")] * 3 + [("2", "11", "bash")]
        self.assertEqual(host.plan_vs_tmux(plan, wins, panes), [])
        self.assertTrue(host.plan_vs_tmux(plan, wins[:1], panes))
        self.assertTrue(host.plan_vs_tmux(plan, [("1", "work", "0"), ("2", "shell", "1")], panes))
        self.assertTrue(host.plan_vs_tmux(plan, wins, panes[1:]))

    def test_unexpected_files(self):
        installs = json.loads((REPO / "docs/specs/terminal-workspace/v3/interfaces.json").read_text())["delivery"]["feature"]["installs"]
        root = "/usr/local/share/aibox/1.0.0/terminal"
        added = ["/usr/local/bin/aibox-tmux", "/etc/profile.d/aibox-tmux.sh", root + "/tmux/tmux.conf", "/usr/bin/tmux", "/usr/lib/x/libevent.so", "/var/lib/dpkg/info/tmux.list", "/usr/local/lib/stray"]
        self.assertEqual(host.unexpected_files(added, {"/usr/bin/tmux", "/usr/lib/x/libevent.so"}, installs, root), ["/usr/local/lib/stray"])

    def test_marker_problems(self):
        shas = {n: host.sha(n.encode()) for n in ("aibox", "aibox-tmux", "aibox-agent-signal", "aibox-status")}
        items = [{"name": n, "value": v, "sha256": s} for n, v, s in (("tmux", "3.5a-3", None), ("yazi", "25.5", "1" * 64), ("lnav", "0.12", "2" * 64), ("powerkit", "a" * 40, "3" * 64),
                                                                      ("vim-tmux-navigator", "b" * 40, "4" * 64), ("tmux-sensible", "c" * 40, "5" * 64), ("tmux-yank", "d" * 40, "6" * 64))]
        items += [{"name": n, "value": "1.0.0", "sha256": s} for n, s in shas.items()]
        marker = {"featureVersion": "1.0.0", "items": items}
        obs = {"tmux": "3.5a-3", "yazi": "Yazi 25.5", "lnav": "lnav 0.12", "powerkit": "a" * 40, "vim-tmux-navigator": "b" * 40, "tmux-sensible": "c" * 40, "tmux-yank": "d" * 40,
               **{n: "aibox 1.0.0" for n in shas}}
        self.assertEqual(host.marker_problems(marker, None, obs, "1.0.0", shas), [])
        bad = dict(obs, tmux="3.4-1")
        self.assertTrue(host.marker_problems(marker, None, bad, "1.0.0", shas))
        self.assertTrue(host.marker_problems(marker, None, obs, "1.0.0", dict(shas, aibox="0" * 64)))
        pins = {"items": [{"name": "yazi", "kind": "release-archive", "version": "25.5", "status": "unverified", "sha256": {"amd64": "1" * 64}}]}
        self.assertTrue(any("unverified" in p for p in host.marker_problems(marker, pins, obs, "1.0.0", shas)))

    def test_corrupt_pins(self):
        draft = (REPO / "docs/specs/terminal-workspace/v3/fixtures/delivery/pins.draft.json").read_text()
        c = json.loads(host.corrupt_pins(draft, "unverified"))
        self.assertEqual(c["items"][0]["status"], "unverified")
        withsum = json.loads(draft)
        for it in withsum["items"]:
            if it["name"] == "powerkit":
                it["sha256"] = {"any": "ab" * 32}
        out = json.loads(host.corrupt_pins(json.dumps(withsum), "checksum"))
        self.assertNotEqual([i.get("sha256") for i in out["items"]], [i.get("sha256") for i in withsum["items"]])
        with self.assertRaises(host.MissingInput):
            host.corrupt_pins(draft, "checksum")  # the draft holds no checksum to corrupt

    def test_definition_adaptation(self):
        text = (REPO / "examples/customized/.devcontainer/devcontainer.json").read_text()
        doc = json.loads(host.adapt_definition(text, "localhost:5000/f", {"workspace/terminal": {"version": "0.0.1"}}, host.workspace_settings(layout="ai", prefix="C-a", notifications=True)))
        self.assertEqual(doc["features"], {"localhost:5000/f/workspace/terminal:1": {"version": "0.0.1"}})
        t = doc["customizations"]["aibox"]["workspace"]["tmux"]
        self.assertEqual((t["layout"], t["prefix"], t["notifications"]["enabled"]), ("ai", "C-a", True))

    def test_hook_commands(self):
        st = {"hooks": {"Stop": [{"hooks": [{"command": "sh -c 'exec aibox-agent-signal done'"}, {"command": "echo user"}]}]}}
        self.assertEqual(len(host.hook_commands(st, "Stop")), 1)
        self.assertEqual(host.hook_commands(st, "Notification"), [])


class SelfTest(unittest.TestCase):
    def test_selftest_runs_green(self):
        cp = subprocess.run([sys.executable, "-I", str(REPO / "scripts/verify-v1-11-host.py"), "--selftest"], capture_output=True, text=True, timeout=900)
        self.assertEqual(cp.returncode, 0, cp.stderr[-3000:])
        self.assertIn("selftest: ok", cp.stdout)

    def test_run_host_script_pins_and_forwards_signals(self):
        t = (REPO / "tests/acceptance/v1-11/run-host.sh").read_text()
        self.assertIn("675c26c449cbb18fc24b74650de1eabbae6e16f64326fd85a283fb3b58280685", t)
        self.assertIn("--confirm-disposable", t)
        self.assertIn("kill -TERM", t)
        self.assertIn("verify-v1-11-host.py", t)
        self.assertEqual(subprocess.run(["bash", "-n", str(REPO / "tests/acceptance/v1-11/run-host.sh")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
