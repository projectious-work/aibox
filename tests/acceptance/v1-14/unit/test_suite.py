"""Unit tests of the V1-14 suite: stdlib unittest. Run: python3 -m unittest discover -s tests/acceptance/v1-14/unit -t tests/acceptance/v1-14

The suite is checked against test doubles built from the reference model of the specification (unit/fakes). No test
double is the product; a pass here says the journeys run, name their inputs and detect planted faults."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent
REPO = SUITE.parent.parent.parent
sys.path.insert(0, str(SUITE))

from au14 import core, j_diag, j_inspect, j_plan, j_repo, rig as R  # noqa: E402,F401
from au14.core import REGISTRY, Contract  # noqa: E402

TMP: Path
BIN: Path


def make_bin(dst: Path, patches: dict[str, tuple[str, str]] | None = None) -> None:
    """Executables with the interpreter in the shebang (a test run clears PATH for the products)."""
    for name, src in (("aibox-audio", "fake_audio.py"), ("aibox-audio-test", "fake_audio.py"), ("aibox", "fake_aibox.py")):
        text = (HERE / "fakes" / src).read_text().splitlines(keepends=True)[1:]
        body = "".join(text).replace("REPO = Path(__file__).resolve().parents[5]", f"REPO = Path({str(REPO)!r})")
        body = body.replace('REPO = Path("/home/aibox/worktrees/v114-tests-clone")', f"REPO = Path({str(REPO)!r})")
        if patches and name in patches:
            old, new = patches[name]
            assert old in body, old
            body = body.replace(old, new)
        f = dst / name
        f.write_text(f"#!{sys.executable}\n" + body)
        f.chmod(0o755)


def setUpModule():
    global TMP, BIN
    TMP = Path(tempfile.mkdtemp(prefix="v114-unit-"))
    BIN = TMP / "bin"
    BIN.mkdir()
    make_bin(BIN)
    shutil.copy2(HERE / "fakes/strace", BIN / "strace")


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def run_suite(journeys: list[str], *, bin_dir: Path | None = None, products=True, extra_path=True, repo: Path | None = None) -> tuple[int, dict, dict]:
    bin_dir = bin_dir or BIN
    ev = Path(tempfile.mkdtemp(prefix="ev-", dir=TMP))
    shutil.rmtree(ev)
    argv = [str(SUITE / "run.sh"), "--evidence", str(ev)]
    if products:
        argv += ["--aibox", str(bin_dir / "aibox"), "--aibox-audio", str(bin_dir / "aibox-audio"), "--aibox-audio-test", str(bin_dir / "aibox-audio-test")]
    if repo:
        argv += ["--repo", str(repo)]
    for j in journeys:
        argv += ["--journey", j]
    env = {"PATH": f"{BIN}:/usr/local/bin:/usr/bin:/bin", "HOME": str(TMP), "LANG": "C"}
    for k in ("UV_CACHE_DIR", "UV_PYTHON_INSTALL_DIR"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    cp = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=900)
    summary = json.loads((ev / "summary.json").read_text()) if (ev / "summary.json").exists() else {}
    per = {p.stem: json.loads(p.read_text()) for p in (ev / "journeys").glob("*.json")} if (ev / "journeys").exists() else {}
    return cp.returncode, summary, per


def only_missing_inputs(rec: dict) -> bool:
    return all("missing input" in str(f.get("detail", "")) for f in rec["failures"])


class Contract_(unittest.TestCase):
    def test_every_offline_journey_is_implemented_and_cites_what_the_contract_covers(self):
        c = Contract(REPO)
        offline = {j: cov for j, k, cov in c.journeys_table() if k == "offline"}
        self.assertEqual(sorted(offline), sorted(REGISTRY))
        for j, cov in offline.items():
            self.assertEqual(sorted(set(cov)), REGISTRY[j].docstring_reqs, j)

    def test_host_journeys_of_the_contract_are_the_harness_journeys(self):
        c = Contract(REPO)
        host = [j for j, k, _ in c.journeys_table() if k == "host"]
        spec = importlib_load("verify_v1_14_host", REPO / "scripts/verify-v1-14-host.py")
        self.assertEqual(host, spec.ALL_JOURNEYS)
        self.assertEqual(c.interfaces["evidence"]["journeys"], spec.ALL_JOURNEYS)
        self.assertEqual(sorted(c.interfaces["evidence"]["facts"]), sorted(spec.FACTS))

    def test_scanner_finds_every_planted_form(self):
        self.assertEqual(core.scanner_self_test(), [])

    def test_validator_agrees_with_the_index(self):
        c = Contract(REPO)
        for grp in c.fixture("INDEX.json")["validate"]:
            s = c.schema(grp["schema"])
            for f in grp["valid"]:
                d = c.fixture(f)
                d = d[grp["member"]] if "member" in grp else d
                self.assertEqual(core.schema_errors(d, s), [], f)
            for f in grp["invalid"]:
                self.assertTrue(core.schema_errors(c.fixture(f), s), f)


def importlib_load(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    os.environ["AU_SELFTEST"] = "1"
    spec.loader.exec_module(m)
    return m


class Helpers(unittest.TestCase):
    def test_plan_invariants_hold_for_every_fixture_and_catch_planted_faults(self):
        c = Contract(REPO)
        for p in sorted((c.spec / "fixtures/host-plan").glob("T*.json")):
            plan = json.loads(p.read_text())
            port = 4800 if p.stem.endswith("4800") else 4714
            self.assertEqual(j_plan.invariants(plan, p.stem, port), [], p.name)
        plan = json.loads((c.spec / "fixtures/host-plan/T04-pulseaudio-tcp.json").read_text())
        cases = {
            "anonymous": lambda d: d["steps"][1]["file"]["lines"].append("auth-anonymous=1"),
            "no undo": lambda d: d["steps"].__delitem__(-1),
            "executed": lambda d: d["steps"][0].__setitem__("executedByAibox", True),
            "no scope": lambda d: d["steps"][2].__setitem__("scope", "none"),
            "no nofail": lambda d: d["steps"][1]["file"]["lines"].remove(".nofail"),
            "no discover": lambda d: d["steps"].__delitem__(0),
            "two acls": lambda d: d["steps"][1]["file"]["lines"].append("load-module module-native-protocol-tcp auth-ip-acl=127.0.0.1"),
            "broad acl": lambda d: d["steps"][1]["file"]["lines"].__setitem__(2, d["steps"][1]["file"]["lines"][2].replace("<ENGINE_SUBNET>", "0.0.0.0/0")),
        }
        for name, mutate in cases.items():
            import copy
            d = copy.deepcopy(plan)
            mutate(d)
            self.assertTrue(j_plan.invariants(d, name, 4714), name)
        t = json.loads((c.spec / "fixtures/host-plan/T04-pulseaudio-tcp-4800.json").read_text())
        self.assertTrue(j_plan.invariants(t, "x", 4714), "update-definition at the default port")

    def test_forbidden_hits(self):
        f = Contract(REPO).interfaces["bridge"]["forbidden"]
        self.assertEqual(j_repo.forbidden_hits('{"containerEnv": {"PULSE_SERVER": "x"}}', f), [])
        for text in ('{"privileged": true}', '{"capAdd": ["SYS_ADMIN"]}', '{"runArgs": ["--network=host"]}', '"/dev/snd"', "PULSE_COOKIE=1", "auth-anonymous=1", "0.0.0.0/0", "/var/run/docker.sock"):
            self.assertTrue(j_repo.forbidden_hits(text, f), text)

    def test_jsonc_keeps_slashes_in_strings_and_drops_comments(self):
        d = j_repo.read_jsonc('{\n // c\n "a": "http://x", /* b */ "b": [1, 2,],\n}')
        self.assertEqual(d, {"a": "http://x", "b": [1, 2]})

    def test_strace_parser_and_trace_problems(self):
        t = ('100 execve("/x/aibox", ["aibox"], 0x0) = 0\n100 openat(AT_FDCWD, "/lib/x.so", O_RDONLY|O_CLOEXEC) = 3\n'
             '100 openat(AT_FDCWD, "/p/P/.devcontainer/devcontainer.json", O_RDONLY) = 4\n')
        self.assertEqual(j_diag.parse_strace(t)["execs"], ["/x/aibox"])
        log = TMP / "t.log"
        log.write_text(t)
        self.assertEqual(j_inspect.trace_problems(log, Path("/p/P")), [])
        log.write_text(t + '100 openat(AT_FDCWD, "/p/P/other.txt", O_RDONLY) = 5\n100 execve("/bin/sh", ["sh"], 0x0) = 0\n'
                       '100 connect(5, {sa_family=AF_INET, sin_port=htons(80)}, 16) = 0\n100 openat(AT_FDCWD, "/dev/snd/pcmC0D0p", O_RDWR) = -1\n')
        self.assertEqual(len(j_inspect.trace_problems(log, Path("/p/P"))), 4)

    def test_registry_view_is_sorted_and_normalized(self):
        v = j_inspect.registry_view({"result": {"tools": [{"name": "b", "description": "d", "annotations": {}, "inputSchema": {"required": ["y", "x"], "properties": {"x": {}, "y": {}, "z": {}}}}, {"name": "a"}]}})
        self.assertEqual([t["name"] for t in v], ["a", "b"])
        self.assertEqual(v[1]["input"], {"required": ["x", "y"], "optional": ["z"]})

    def test_peak_and_exit_codes(self):
        self.assertEqual([R.exit_for(v) for v in ("ready", "ready_with_warnings", "not_ready", "incomplete")], [0, 0, 1, 3])


class NoProduct(unittest.TestCase):
    def test_every_journey_that_needs_a_product_fails_with_a_missing_input(self):
        code, summary, per = run_suite(["J-AU-02", "J-AU-04", "J-AU-06", "J-AU-07", "J-AU-08", "J-AU-09", "J-AU-10", "J-AU-11", "J-AU-12", "J-AU-15"], products=False)
        self.assertEqual(code, 1)
        self.assertFalse(summary["inputs"]["aibox"])
        for j, rec in per.items():
            self.assertEqual(rec["outcome"], "failed", j)
            self.assertTrue(rec["failures"], j)
            self.assertTrue(any(str(f.get("detail", "")).startswith("missing input:") for f in rec["failures"]), j)
        self.assertTrue((Path(summary and "/") / "").exists())

    def test_list_and_usage(self):
        cp = subprocess.run([str(SUITE / "run.sh"), "--list"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(cp.returncode, 0)
        self.assertIn("J-AU-15 offline implemented", cp.stdout)
        self.assertIn("J-AU-37 host", cp.stdout)
        cp = subprocess.run([str(SUITE / "run.sh")], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(cp.returncode, 2)
        cp = subprocess.run([str(SUITE / "run.sh"), "--evidence", str(TMP / "e9"), "--journey", "J-AU-30"], capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(cp.returncode, 2)
        self.assertIn("host", cp.stderr)


class Recorders(unittest.TestCase):
    """W-1 and W-2: the recorders see the *at forms and connect, and the fakes of a rig are not the product."""

    ALLOWED = ("/t/tmp", "/t/run")

    def test_write_recorder_sees_the_modern_forms(self):
        lines = [
            '10 mkdirat(AT_FDCWD, "/home/u/newdir", 0777) = 0',
            '10 renameat2(AT_FDCWD, "/home/u/a", AT_FDCWD, "/home/u/b", RENAME_NOREPLACE) = 0',
            '10 unlinkat(AT_FDCWD, "/home/u/.bashrc", 0) = 0',
            '10 fchmodat(AT_FDCWD, "/home/u/x", 0600) = 0',
            '10 symlinkat("/etc/passwd", AT_FDCWD, "/home/u/link") = 0',
            '10 linkat(AT_FDCWD, "/home/u/c", AT_FDCWD, "/home/u/d", 0) = 0',
            '10 openat(AT_FDCWD, "/home/u/new", O_WRONLY|O_CREAT|O_TRUNC, 0666) = 3',
            '10 mkdir("/home/u/legacy", 0777) = 0',
        ]
        for ln in lines:
            self.assertTrue(j_diag.parse_writes(ln, self.ALLOWED), ln)
        quiet = [
            '10 unlinkat(AT_FDCWD, "/t/tmp/x", 0) = 0',
            '10 mkdirat(AT_FDCWD, "/t/run/d", 0700) = 0',
            '10 unlinkat(AT_FDCWD, "/home/u/.bashrc", 0) = -1 ENOENT (No such file or directory)',
            '10 openat(AT_FDCWD, "/etc/passwd", O_RDONLY|O_CLOEXEC) = 3',
            '10 openat(AT_FDCWD, "/dev/null", O_RDWR) = 3',
            '10 symlinkat("/home/u/target", AT_FDCWD, "/t/tmp/link") = 0',
        ]
        for ln in quiet:
            self.assertEqual(j_diag.parse_writes(ln, self.ALLOWED), [], ln)
        self.assertEqual(j_diag.parse_writes('10 renameat2(AT_FDCWD, "/t/tmp/a", AT_FDCWD, "/home/u/b", 0) = 0', self.ALLOWED), ["renameat2 /home/u/b"])

    def test_connect_recorder(self):
        inet = '10 connect(3, {sa_family=AF_INET, sin_port=htons(4714), sin_addr=inet_addr("1.2.3.4")}, 16) = 0'
        unix_ok = '10 connect(3, {sa_family=AF_UNIX, sun_path="/t/run/x"}, 110) = 0'
        unix_bad = '10 connect(3, {sa_family=AF_UNIX, sun_path="/run/user/1000/pulse/native"}, 110) = 0'
        self.assertEqual(len(j_diag.foreign_connects([inet, unix_ok, unix_bad], ("/t/run",))), 2)
        self.assertEqual(j_diag.foreign_connects([unix_ok], ("/t/run",)), [])

    def test_a_rig_fake_is_not_judged_as_the_product(self):
        text = ('10 execve("/fake/pactl", [], []) = 0\n10 openat(AT_FDCWD, "/py/lib.so", O_RDONLY) = 3\n10 connect(3, {sa_family=AF_INET}, 16) = 0\n'
                '11 execve("/bin/sh", [], []) = 0\n')
        info = j_diag.parse_strace(text, "/fake")
        self.assertEqual(info["opens"], [])
        self.assertEqual(info["connects"], [])
        self.assertEqual(info["execs"], ["/fake/pactl", "/bin/sh"])

    def _planted(self, extra: str, journey: str, label: str):
        # the fake strace of the PATH (BIN) appends the planted lines to every log it writes
        planted = BIN / "strace-extra.log"
        planted.write_text(extra)
        try:
            code, _, per = run_suite([journey])
        finally:
            planted.unlink()
        self.assertEqual(code, 1)
        self.assertTrue(any(label in f["label"] for f in per[journey]["failures"]), per[journey]["failures"][:3])

    def test_a_planted_write_is_detected_by_the_inspection_recorder(self):
        self._planted('999 unlinkat(AT_FDCWD, "/home/u/.bashrc", 0) = 0\n', "J-AU-11", "no file is created or changed")

    def test_a_planted_connect_is_detected_by_the_host_probe_recorder(self):
        self._planted('999 connect(3, {sa_family=AF_INET, sin_port=htons(4714), sin_addr=inet_addr("10.0.0.1")}, 16) = 0\n', "J-AU-09", "no connection of its own")


class WithFakeAudio(unittest.TestCase):
    def test_diagnostics_journeys_pass_against_the_reference_model(self):
        code, summary, per = run_suite(["J-AU-06", "J-AU-07", "J-AU-08", "J-AU-09", "J-AU-10", "J-AU-12", "J-AU-15"])
        for j in ("J-AU-06", "J-AU-07", "J-AU-08", "J-AU-09", "J-AU-10"):
            self.assertEqual(per[j]["failures"], [], j)
            self.assertEqual(per[j]["outcome"], "passed", j)
        # the only failures left are inputs of the repository that the implementation track delivers
        for j in ("J-AU-12", "J-AU-15"):
            self.assertTrue(only_missing_inputs(per[j]), (j, per[j]["failures"]))

    def test_a_wrong_child_environment_is_detected(self):
        b = TMP / "bin-lc"
        b.mkdir()
        make_bin(b, {"aibox-audio-test": ('"LC_ALL": "C"', '"LC_ALL": "en_US"')})
        shutil.copy2(HERE / "fakes/strace", b / "strace")
        code, _, per = run_suite(["J-AU-06"], bin_dir=b)
        self.assertEqual(code, 1)
        self.assertTrue(any("allowlisted" in f["label"] for f in per["J-AU-06"]["failures"]))

    def test_a_missing_notice_is_detected(self):
        b = TMP / "bin-notice"
        b.mkdir()
        make_bin(b, {"aibox-audio-test": ('print(f"aibox-audio: reading the microphone for {n} seconds; no audio is kept.", file=sys.stderr, flush=True)', "pass")})
        code, _, per = run_suite(["J-AU-07"], bin_dir=b)
        self.assertEqual(code, 1)
        self.assertTrue(any("notice" in f["label"] for f in per["J-AU-07"]["failures"]))

    def test_a_changed_document_is_detected(self):
        b = TMP / "bin-doc"
        b.mkdir()
        make_bin(b, {"aibox-audio-test": ('doc = fn(s)\n', 'doc = fn(s)\n    doc["verdict"] = "ready"\n')})
        code, _, per = run_suite(["J-AU-06"], bin_dir=b)
        self.assertEqual(code, 1)

    def test_the_release_build_that_honours_a_test_flag_is_detected(self):
        b = TMP / "bin-release"
        b.mkdir()
        make_bin(b, {"aibox-audio": ('if MODE != "test":\n                usage("unknown option " + a[i])', "pass")})
        code, _, per = run_suite(["J-AU-12"], bin_dir=b)
        self.assertTrue(any("test-root" in f["label"] or "--test" in f["label"] or "shipped" in f["label"] for f in per["J-AU-12"]["failures"]))


class WithFakeAibox(unittest.TestCase):
    def test_inspection_journeys_pass_against_the_reference_model(self):
        code, summary, per = run_suite(["J-AU-02", "J-AU-04", "J-AU-11"])
        for j in ("J-AU-02", "J-AU-04", "J-AU-11"):
            self.assertTrue(only_missing_inputs(per[j]), (j, per[j]["failures"][:3]))
        self.assertGreater(per["J-AU-04"]["checks"], 150)

    def test_an_always_present_entry_is_detected(self):
        b = TMP / "bin-entry"
        b.mkdir()
        make_bin(b, {"aibox": ("        if e is not None:", "        if True:")})
        shutil.copy2(HERE / "fakes/strace", b / "strace")
        code, _, per = run_suite(["J-AU-04"], bin_dir=b)
        self.assertEqual(code, 1)


class RepoJourneys(unittest.TestCase):
    def test_contract_journeys_pass_on_this_checkout(self):
        code, _, per = run_suite(["J-AU-01", "J-AU-14"])
        for j in ("J-AU-01", "J-AU-14"):
            self.assertEqual(per[j]["failures"], [], j)


class Host(unittest.TestCase):
    def test_selftest(self):
        cp = subprocess.run([sys.executable, str(REPO / "scripts/verify-v1-14-host.py"), "--selftest"], capture_output=True, text=True, timeout=300,
                            env={"PATH": "/usr/bin:/bin", "HOME": str(TMP)})
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("selftest: ok", cp.stdout)

    def test_refusals_from_the_command_line(self):
        for argv in ([], ["--confirm-disposable"], ["--confirm-disposable", "--output", "relative"], ["--output", str(TMP / "o1")], ["--confirm-disposable", "--output", str(TMP / "o2"), "--journey", "J-AU-99"],
                     ["--confirm-disposable", "--output", str(TMP / "o3"), "--journey", "J-AU-37"]):
            cp = subprocess.run([sys.executable, str(REPO / "scripts/verify-v1-14-host.py"), *argv], capture_output=True, text=True, timeout=60, env={"PATH": "/usr/bin:/bin", "HOME": str(TMP)})
            self.assertEqual(cp.returncode, 2, (argv, cp.stderr))

    def test_the_orbstack_script_and_run_host_parse(self):
        for f in (REPO / "tests/acceptance/run-orbstack-amd64.sh", SUITE / "run-host.sh", SUITE / "run.sh"):
            self.assertEqual(subprocess.run(["bash", "-n", str(f)]).returncode, 0, f)
        self.assertIn("V1-14", (REPO / "tests/acceptance/run-orbstack-amd64.sh").read_text())

    def test_example_evidence_validates_and_the_validator_rejects_the_invalid_ones(self):
        m = importlib_load("verify_v1_14_host2", REPO / "scripts/verify-v1-14-host.py")
        c = Contract(REPO)
        schema = c.schema("host-evidence")
        doc = c.fixture("evidence/host-evidence.example.json")
        m.finalize_evidence(doc, schema, [core.audio_marker()])
        bad = json.loads(json.dumps(doc))
        bad["facts"]["canaryFound"] = True
        with self.assertRaises(m.Infrastructure):
            m.finalize_evidence(bad, schema, [core.audio_marker()])
        worse = json.loads(json.dumps(doc))
        worse["journeys"].pop()
        with self.assertRaises(m.Infrastructure):
            m.finalize_evidence(worse, schema, [])
        marker = core.audio_marker()
        leak = json.loads(json.dumps(doc))
        leak["run"]["aiboxVersion"] = core.bytes_forms(marker)["hex"].decode()
        with self.assertRaises(m.Infrastructure):
            m.finalize_evidence(leak, schema, [marker])


class AudioMentions(unittest.TestCase):
    """J-AU-11 (a), AU-084 of audio-bridge@v2: the guide entry is the only mention of audio; any other fails (two negative controls)."""

    GUIDE = j_inspect.expected_guide(REPO)

    def listing(self, tools=(), resources=(), templates=()):
        entry = dict(self.GUIDE, mimeType="text/markdown", size=10)
        return ({"result": {"tools": list(tools)}}, {"result": {"resources": [entry, *resources]}}, {"result": {"resourceTemplates": list(templates)}})

    def problems(self, **kw):
        t, r, p = self.listing(**kw)
        return j_inspect.audio_mention_problems(j_inspect.audio_mentions(t, r, p), self.GUIDE)

    def test_the_guide_entry_alone_is_accepted(self):
        self.assertEqual(self.problems(), [])

    def test_negative_control_an_audio_tool(self):
        got = self.problems(tools=[{"name": "audio_status", "description": "Read the audio state."}])
        self.assertTrue(any("tool audio_status" in x for x in got), got)

    def test_negative_control_a_second_audio_resource(self):
        got = self.problems(resources=[{"uri": "aibox://audio/v1/state", "name": "audio-state", "description": "x"}])
        self.assertTrue(any("aibox://audio/v1/state" in x for x in got), got)

    def test_an_audio_template_and_a_changed_member_of_the_guide_entry_fail(self):
        self.assertTrue(self.problems(templates=[{"uriTemplate": "aibox://audio/{x}"}]))
        t, r, p = self.listing()
        r["result"]["resources"][0]["title"] = "Another title"
        got = j_inspect.audio_mention_problems(j_inspect.audio_mentions(t, r, p), self.GUIDE)
        self.assertTrue(any("title" in x for x in got), got)

    def test_a_finding_code_in_the_result_schema_of_a_tool_is_not_a_mention_but_an_audio_input_is(self):
        schema = {"type": "object", "properties": {"code": {"enum": ["audio.delegated"]}}}
        self.assertEqual(self.problems(tools=[{"name": "check_workspace", "description": "Check.", "outputSchema": schema}]), [])
        got = self.problems(tools=[{"name": "check_workspace", "description": "Check.", "inputSchema": {"properties": {"audioDevice": {"type": "string"}}}}])
        self.assertTrue(got, got)

    def test_a_missing_or_duplicated_guide_entry_fails(self):
        self.assertTrue(j_inspect.audio_mention_problems([], self.GUIDE))
        t, r, p = self.listing()
        r["result"]["resources"].append(dict(r["result"]["resources"][0]))
        self.assertTrue(j_inspect.audio_mention_problems(j_inspect.audio_mentions(t, r, p), self.GUIDE))


if __name__ == "__main__":
    unittest.main()
