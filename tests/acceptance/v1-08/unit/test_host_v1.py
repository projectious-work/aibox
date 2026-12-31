"""Unit tests of the V1-08 host harness (scripts/verify-v1-08-host.py), verification round 1 (H-B1 to H-B10, H-N1 to H-N9).

They need no Docker engine: the pure parts (evidence assembly and its schema, cleanup ordering against a fake
runtime, the child PATH and the launcher, the pinned tools, the fixtures, the recorder tally, the MCP
normalization) are tested directly; the journeys that need an engine are exercised only by the host run.
Run: python3 -m unittest discover -s tests/acceptance/v1-08/unit -t tests/acceptance/v1-08
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SUITE = Path(__file__).resolve().parent.parent
REPO = SUITE.parent.parent.parent
HOST = REPO / "scripts" / "verify-v1-08-host.py"
SPEC = REPO / "docs" / "specs" / "environment-lifecycle" / "v2"


def load_host():
    spec = importlib.util.spec_from_file_location("host108_v1", HOST)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def script(path: Path, text: str):
    path.write_text(text)
    path.chmod(0o755)
    return str(path)


class HostCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = load_host()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v108-host-unit-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def args(self, *extra):
        return self.h.build_parser().parse_args(["--confirm-disposable", "--devcontainer", "/bin/true", "--work-dir", str(self.tmp / "w"), *extra])

    def schema(self):
        return json.loads((self.h.SPEC / "schemas" / "host-evidence.schema.json").read_text())


class EvidenceTests(HostCase):
    """H-B5, H-B6: every field is observed, and a full run's evidence validates."""

    def make_run(self):
        a = self.args()
        r = self.h.Run(a)
        r.container_uid = 1000
        r.scan_locations, r.scan_matches = 6, 0
        r.decoys_created = 7
        r.ledger["containers"].add("a" * 64)
        r.ledger["volumes"].add("aibox-home-" + "1" * 52)
        return a, r

    TARGET = {"os": "linux", "arch": "amd64", "engine": "docker", "engineVersion": "27.5.1", "rootless": False, "devcontainerCliVersion": "0.89.0",
              "devcontainerCliArchiveSha256": "49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b", "aiboxBinarySha256": "a" * 64,
              "policySha256": "b" * 64, "hostUid": 1000, "containerUid": 1000}
    CLEAN = {"containersRemoved": 9, "imagesRemoved": 3, "volumesRemoved": 4, "networksRemoved": 1, "refusedByProof": 0,
             "leftovers": {"containers": 0, "images": 0, "volumes": 0, "networks": 0}, "runDirectoryRemoved": True, "inventoryRestored": True}

    def log(self):
        mk = lambda argv, aibox: {"t": 1.0, "argv": argv, "aibox": aibox, "forbidden": False}
        return [mk(["info", "--format", "x"], True), mk(["ps", "-aq"], True), mk(["inspect", "--type", "container", "a" * 64], True),
                mk(["stop", "--time", "10", "a" * 64], True), mk(["rm", "a" * 64], True), mk(["volume", "inspect", "aibox-home-x"], True),
                mk(["volume", "rm", "aibox-home-" + "1" * 52], True), mk(["image", "inspect", "sha256:" + "c" * 64], True), mk(["build", "-t", "x"], False)]

    def test_full_simulated_evidence_validates(self):
        a, r = self.make_run()
        ev = self.h.build_evidence(r, a, self.h.fake_results(), self.CLEAN, self.log(), "d" * 40, False, self.TARGET)
        self.assertEqual(self.h.validate(ev, self.schema()), [])
        self.assertEqual(self.h.evidence_errors(ev, r.canaries), [])
        self.assertEqual(len(ev["journeys"]), 13)
        self.assertEqual([p["id"] for p in ev["premises"]], ["P1", "P2", "P3", "P4", "P5", "P6", "P7"])
        ok, errs = self.h.write_evidence(self.tmp / "ev" / "host-evidence.json", ev, r.canaries)
        self.assertTrue(ok, errs)

    def test_recorder_call_keys_match_the_schema_pattern(self):
        a, r = self.make_run()
        log = self.log() + [{"t": 1.0, "argv": ["rm", "deadbeef"], "aibox": True, "forbidden": False},
                            {"t": 1.0, "argv": ["inspect", "abc", "--type"], "aibox": True, "forbidden": False}]
        ev = self.h.build_evidence(r, a, self.h.fake_results(), self.CLEAN, log, "d" * 40, False, self.TARGET)
        pat = self.schema()["properties"]["safety"]["properties"]["recorderCalls"]["propertyNames"]["pattern"]
        for k in ev["safety"]["recorderCalls"]:
            self.assertRegex(k, pat)
        self.assertEqual(ev["safety"]["recorderCalls"]["volume rm"], 1)
        self.assertNotIn("build", ev["safety"]["recorderCalls"], "a call by the CLI, not by aibox")

    def test_integer_observation_is_rejected_at_the_source_and_by_the_schema(self):
        o = self.h.BoolObs()
        with self.assertRaises(TypeError):
            o["locationsScanned"] = 6
        with self.assertRaises(TypeError):
            o.update(refusals=3)
        a, r = self.make_run()
        res = self.h.fake_results()
        res[0]["observations"]["refusals"] = 3
        ev = self.h.build_evidence(r, a, res, self.CLEAN, self.log(), "d" * 40, False, self.TARGET)
        self.assertTrue(self.h.validate(ev, self.schema()))

    def test_wrong_types_in_target_are_rejected(self):
        a, r = self.make_run()
        for key, bad in (("engineVersion", 27), ("hostUid", "1000"), ("containerUid", "1000"), ("rootless", "no")):
            t = {**self.TARGET, key: bad}
            ev = self.h.build_evidence(r, a, self.h.fake_results(), self.CLEAN, self.log(), "d" * 40, False, t)
            self.assertTrue(self.h.validate(ev, self.schema()), key)

    def test_missing_container_uid_is_not_invented(self):
        t = {k: v for k, v in self.TARGET.items() if k != "containerUid"}
        a, r = self.make_run()
        ev = self.h.build_evidence(r, a, self.h.fake_results(), self.CLEAN, self.log(), "d" * 40, False, t)
        self.assertTrue(any("containerUid" in e for e in self.h.validate(ev, self.schema())))

    def test_premises_follow_the_observations(self):
        res = self.h.fake_results()
        res[0]["observations"]["P3"] = False
        res[1]["observations"]["sameImageId"] = False
        prem = {p["id"]: p["held"] for p in self.h.premises_from(res)}
        self.assertFalse(prem["P3"])
        self.assertFalse(prem["P7"])
        self.assertTrue(prem["P1"])
        self.assertEqual(self.h.premises_from([x for x in res if x["id"] not in ("J-LC-30", "J-LC-31")]), [])

    def test_decoys_and_scan_counts_come_from_the_run(self):
        a, r = self.make_run()
        r.decoys_changed, r.scan_matches, r.scan_locations = 2, 1, 5
        ev = self.h.build_evidence(r, a, self.h.fake_results(), self.CLEAN, self.log(), "d" * 40, False, self.TARGET)
        self.assertEqual((ev["safety"]["decoysCreated"], ev["safety"]["decoysChanged"]), (7, 2))
        self.assertEqual((ev["scan"]["locationsScanned"], ev["scan"]["matches"]), (5, 1))
        self.assertTrue(self.h.validate(ev, self.schema()), "decoysChanged and scan.matches are constants 0 in the schema")

    def test_unlabelled_resources_touched_counts_foreign_targets(self):
        a, r = self.make_run()
        r.ledger["containers"].add("a" * 64)
        r.ledger["volumes"].add("aibox-home-" + "1" * 52)
        self.assertEqual(self.h.compute_touched(r, self.log()), 0)
        r.decoy_ids_ever.add("a" * 64)
        self.assertGreaterEqual(self.h.compute_touched(r, self.log()), 2, "stop and rm of a decoy")
        r.decoy_ids_ever.clear()
        r.ledger["containers"].clear()
        self.assertGreaterEqual(self.h.compute_touched(r, self.log()), 2, "stop and rm of an ID outside the run's ledger")

    def test_inventory_restored_is_computed(self):
        b = {"containers": ["a"], "volumes": ["v"], "networks": ["n"], "images": ["i"]}
        self.assertTrue(self.h.inventory_restored(b, {**b, "images": ["i", "j"]}))
        self.assertFalse(self.h.inventory_restored(b, {**b, "containers": ["a", "b"]}))
        self.assertFalse(self.h.inventory_restored(b, {**b, "volumes": []}))
        self.assertFalse(self.h.inventory_restored(b, {**b, "networks": ["n", "m"]}))


class CleanupTests(HostCase):
    """H-B3, H-B4: stop before rm, decoys and sidecar resources removed by run ID, inventory compared."""

    def selftest(self, case="clean"):
        r = subprocess.run([sys.executable, "-I", str(HOST), "--selftest", "--selftest-case", case, "--emit-evidence"], capture_output=True, text=True,
                           timeout=120, env={"PATH": "/usr/bin:/bin"})
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])

    def test_running_container_is_stopped_before_rm(self):
        code, rep = self.selftest()
        self.assertEqual(code, 0, rep)
        self.assertTrue(rep["cleanup"]["stopBeforeRm"])
        self.assertTrue(rep["cleanup"]["trackedResourcesRemoved"], "the run's container, its decoys, volume and network are gone")
        self.assertTrue(rep["cleanup"]["inventoryRestored"])
        self.assertTrue(rep["cleanup"]["swappedRemains"])
        self.assertEqual(rep["cleanup"]["decoysIntact"], rep["cleanup"]["decoys"], "foreign resources are never touched")

    def test_without_the_stop_the_fake_engine_refuses_and_leaves_leftovers(self):
        h = load_host()
        h.Run.stop_and_remove = lambda self, full: (self.d("rm", full), self.inspect("container", full) is None)[1]   # the H-B3 defect
        a = h.build_parser().parse_args(["--selftest"])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = h.selftest(a)
        rep = json.loads(buf.getvalue().strip().splitlines()[-1])
        self.assertEqual(code, 1)
        self.assertGreater(sum(rep["cleanup"]["leftovers"].values()), 0)
        self.assertTrue(rep["evidenceRefused"])

    def test_leftover_and_inventory_difference_refuse_the_evidence(self):
        code, rep = self.selftest("leftover")
        self.assertEqual(code, 1)
        self.assertFalse(rep["cleanup"]["inventoryRestored"])
        self.assertTrue(rep["evidenceRefused"])

    def test_a_changed_decoy_is_counted_once(self):
        a = self.args()
        r = self.h.Run(a)
        states = {"x": "running"}
        r.state = lambda ident: states.get(ident)
        r.inspect = lambda kind, ident: None
        r.decoys = [{"kind": "container", "id": "x", "state": "running", "counted": False}]
        self.assertEqual(r.check_decoys(), 0)
        states["x"] = "exited"
        self.assertEqual(r.check_decoys(), 1)
        self.assertEqual(r.check_decoys(), 0)
        self.assertEqual(r.decoys_changed, 1)

    def test_decoys_are_not_proven_mine_but_are_removed_in_their_own_phase(self):
        a = self.args()
        r = self.h.Run(a)
        decoy = {"Config": {"Labels": {"aibox-v108-run": r.id, "aibox-v108-decoy": "1"}}}
        mine = {"Config": {"Labels": {"aibox-v108-run": r.id}}}
        other = {"Config": {"Labels": {"aibox-v108-run": "ffffffff"}}}
        self.assertFalse(r.proves_mine(decoy))
        self.assertTrue(r.proves_mine(mine))
        self.assertFalse(r.proves_mine(other))
        r.workspaces.add("/tmp/aibox-v108-x-w")
        self.assertTrue(r.proves_mine({"Config": {"Labels": {"com.docker.compose.project.working_dir": "/tmp/aibox-v108-x-w/.devcontainer"}}}))
        self.assertFalse(r.proves_mine({"Config": {"Labels": {"devcontainer.local_folder": "/tmp/elsewhere"}}}))


class ToolTests(HostCase):
    """H-B1, H-B2, H-N5: the launcher, the child environment and the pinned tools."""

    def test_child_environment_is_exactly_aiboxs_and_has_no_node(self):
        env = self.h.child_env("/run/bin", "/h", "unix:///var/run/docker.sock")
        self.assertEqual(env, {"PATH": "/run/bin:/usr/local/bin:/usr/bin:/bin", "HOME": "/h", "LANG": "C.UTF-8", "DOCKER_HOST": "unix:///var/run/docker.sock"})
        self.assertNotIn("DOCKER_HOST", self.h.child_env("/run/bin", "/h", "tcp://x"))
        self.assertNotIn("DOCKER_HOST", self.h.child_env("/run/bin", "/h"))

    def test_launcher_needs_an_absolute_node(self):
        fake = script(self.tmp / "node", "#!/bin/sh\necho v20.19.5\n")
        good = script(self.tmp / "good", f'#!/bin/sh\nexec "{fake}" "/x/devcontainer.js" "$@"\n')
        bad = script(self.tmp / "bad", '#!/bin/sh\nexec node /x/devcontainer.js "$@"\n')
        self.assertEqual(self.h.launcher_node(good), fake)
        with self.assertRaises(self.h.Refusal):
            self.h.launcher_node(bad)
        with self.assertRaises(self.h.Refusal):
            self.h.launcher_node(script(self.tmp / "gone", '#!/bin/sh\nexec "/no/such/node" "$@"\n'))

    def test_a_launcher_with_bare_node_fails_on_the_child_path_and_the_absolute_one_works(self):
        fake = script(self.tmp / "node", "#!/bin/sh\necho 0.89.0\n")
        good = script(self.tmp / "good", f'#!/bin/sh\nexec "{fake}" "$@"\n')
        bad = script(self.tmp / "bad", '#!/bin/sh\nexec v108-bare-node-command "$@"\n')
        env = self.h.child_env(self.tmp / "bin", self.tmp)
        self.assertEqual(self.h.run([good, "--version"], env=env, timeout=30).stdout.strip(), "0.89.0")
        self.assertNotEqual(self.h.run([bad, "--version"], env=env, timeout=30).returncode, 0)

    def test_run_host_script_writes_an_absolute_launcher_and_pins_the_tools(self):
        text = (SUITE / "run-host.sh").read_text()
        self.assertRegex(text, r'exec "%s" "%s" "\$@"')
        self.assertNotRegex(text, r"exec node")
        self.assertIn("GOARCH=amd64", text)
        self.assertIn("CGO_ENABLED=0", text)
        self.assertIn("--compose", text)
        self.assertNotRegex(text, r"command -v node")

    def test_tools_lock_is_pinned_to_the_owners_versions(self):
        lock = self.h.read_tools_lock()
        self.assertEqual(lock["node"]["version"], "20.19.5")
        self.assertEqual(lock["docker-compose"]["version"], "5.8.1")
        for v in lock.values():
            self.assertRegex(v["sha256"], r"^[0-9a-f]{64}$")
        bad = self.tmp / "lock"
        bad.write_text("node 20.19.5 https://x UNPINNED\n")
        with self.assertRaises(self.h.Refusal):
            self.h.read_tools_lock(bad)

    def test_elf_check(self):
        elf = self.tmp / "elf"
        elf.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x02\x00\x3e\x00" + b"\0" * 20)
        arm = self.tmp / "arm"
        arm.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x02\x00\xb7\x00" + b"\0" * 20)
        self.assertTrue(self.h.elf_amd64(elf))
        self.assertFalse(self.h.elf_amd64(arm))
        self.assertFalse(self.h.elf_amd64(self.tmp / "missing"))

    def test_prepare_writes_the_compose_executable_and_checks_the_versions(self):
        node = script(self.tmp / "node", "#!/bin/sh\necho v20.19.5\n")
        launcher = script(self.tmp / "launcher", f'#!/bin/sh\nexec "{node}" "$@" --version-only\n')
        launcher = script(self.tmp / "launcher", f'#!/bin/sh\n[ "$1" = --version ] && echo 0.89.0\nexec "{node}" "$@"\n')
        compose = script(self.tmp / "docker-compose", "#!/bin/sh\necho v5.8.1\n")
        docker = script(self.tmp / "docker", '#!/bin/sh\ncase "$1" in info) echo ENGINE-1;; compose) echo 5.8.1;; esac\n')
        aibox = self.tmp / "aibox"
        aibox.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x02\x00\x3e\x00" + b"\0" * 20)
        aibox.chmod(0o755)
        a = self.h.build_parser().parse_args(["--confirm-disposable", "--devcontainer", launcher, "--aibox", str(aibox), "--compose", compose,
                                              "--cli-archive", str(REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz"), "--docker", docker, "--work-dir", str(self.tmp / "w")])
        r = self.h.Run(a)
        sha, tools = self.h.prepare(r)
        pol = json.loads((r.dir / "policy.json").read_text())
        self.assertEqual(pol["executables"]["compose"], compose)
        self.assertEqual(pol["executables"]["devcontainer"], launcher)
        self.assertEqual(pol["executables"]["runtime"], str(r.dir / "bin" / "docker"))
        self.assertTrue((r.home / ".docker" / "cli-plugins" / "docker-compose").exists())
        self.assertEqual(tools, {"node": "20.19.5", "compose": "5.8.1", "cli": "0.89.0"})
        # a wrong Node or Compose is refused
        script(self.tmp / "node", "#!/bin/sh\necho v22.1.0\n")
        with self.assertRaises(self.h.Refusal):
            self.h.verify_tools(r)
        script(self.tmp / "node", "#!/bin/sh\necho v20.19.5\n")
        script(self.tmp / "docker-compose", "#!/bin/sh\necho v2.20.0\n")
        with self.assertRaises(self.h.Refusal):
            self.h.verify_tools(r)


class DiagnosticsTests(HostCase):
    """The first real-engine run recorded no stderr or exit code for a failed check. host-diagnostics.jsonl is outside the closed
    evidence schema, is written always, and redacts canaries."""

    def diag(self, canaries=("CANARY-aaaa",)):
        d = self.h.Diag(self.tmp / "out" / "host-diagnostics.jsonl", list(canaries))
        self.h.DIAG = d
        self.addCleanup(setattr, self.h, "DIAG", None)
        return d

    def records(self, d):
        return [json.loads(l) for l in d.path.read_text().splitlines()]

    def test_command_record_has_argv_exit_duration_and_the_last_8_kib_of_each_stream(self):
        d = self.diag()
        res = self.h.run([sys.executable, "-c", "import sys; sys.stdout.write('A' * 20000 + 'END-OUT'); sys.stderr.write('B' * 9000 + 'END-ERR'); sys.exit(3)"],
                         env={"PATH": "/usr/bin:/bin"}, timeout=30, cwd=str(self.tmp))
        rec = d.command(res, kind="command", journey="J-LC-30", feeds="P5")
        self.assertEqual(rec["exitCode"], 3)
        self.assertGreater(rec["durationSeconds"], 0)
        self.assertIn("-c", rec["argv"])
        self.assertEqual(rec["cwd"], str(self.tmp))
        for key, end in (("stdout", "END-OUT"), ("stderr", "END-ERR")):
            self.assertEqual(len(rec[key]["text"].encode()), 8192)
            self.assertTrue(rec[key]["text"].endswith(end))
            self.assertTrue(rec[key]["truncated"])

    def test_a_canary_is_replaced_never_written_even_across_the_tail_boundary(self):
        d = self.diag()
        out = "x" * 9000 + "CANARY-aaaa" + "tail"
        res = subprocess.CompletedProcess(["tool", "CANARY-aaaa"], 1, out, "err CANARY-aaaa")
        res.duration, res.cwd = 0.1, None
        d.write(d.command(res, kind="command", journey="J-LC-30", feeds="x"))
        text = d.path.read_text()
        self.assertNotIn("CANARY-aaaa", text)
        self.assertIn(self.h.REDACTED, text)

    def test_a_failed_check_writes_the_commands_that_fed_it_or_the_recent_ones(self):
        d = self.diag()
        a = self.args()
        r = self.h.Run(a)
        j = self.h.J(r, "J-LC-30")
        res = self.h.run([sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(7)"], env={"PATH": "/usr/bin:/bin"}, timeout=30)
        with contextlib.redirect_stderr(io.StringIO()):
            j.ok(False, "P5", res)
            j.ok(True, "fine")
            j.ok(False, "no commands given")
        recs = [x for x in self.records(d) if x["kind"] == "checkFailed"]
        self.assertEqual([x["check"] for x in recs], ["P5", "no commands given"])
        self.assertEqual(recs[0]["commands"][0]["exitCode"], 7)
        self.assertEqual(recs[0]["commands"][0]["stderr"]["text"], "boom")
        self.assertFalse(recs[0]["commandsAreRecent"])
        self.assertTrue(recs[1]["commandsAreRecent"])
        self.assertEqual(recs[1]["commands"][-1]["exitCode"], 7)

    def test_without_a_diagnostics_file_a_failed_check_still_works(self):
        self.h.DIAG = None
        j = self.h.J(self.h.Run(self.args()), "J-LC-30")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(j.ok(False, "x"))

    def test_premise_commands_are_recorded_whether_they_pass_or_fail(self):
        d = self.diag()
        j = self.h.J(self.h.Run(self.args()), "J-LC-30")
        res = self.h.run([sys.executable, "-c", "print('ok')"], env={"PATH": "/usr/bin:/bin"}, timeout=30)
        self.assertIs(j.cmd(res, "P6 context inspect"), res)
        rec = [x for x in self.records(d) if x["kind"] == "command"][0]
        self.assertEqual((rec["journey"], rec["feeds"], rec["exitCode"]), ("J-LC-30", "P6 context inspect", 0))

    def test_the_file_is_written_when_the_run_aborts_and_the_pointer_is_printed(self):
        h = self.h
        a = self.args("--aibox", "/bin/true", "--compose", "/bin/true", "--buildx", "/bin/true", "--cli-archive", "/dev/null", "--evidence", str(self.tmp / "ev"))
        h.check_refusals = lambda a_: None
        def refuse(r_):
            raise h.Refusal("the engine ID is empty")
        h.engine_answers = refuse
        self.addCleanup(setattr, h, "DIAG", None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(h.Refusal):
            h.main_run(a)
        path = self.tmp / "ev" / "host-diagnostics.jsonl"
        kinds = [json.loads(l)["kind"] for l in path.read_text().splitlines()]
        self.assertEqual(kinds, ["start", "abort"])
        self.assertIn(f"diagnostics: {path}", buf.getvalue())

    def test_inventory_not_restored_lists_type_id_labels_and_the_failed_step(self):
        d = self.diag()
        r = self.h.Run(self.args())
        r.ledger["volumes"].add("leaky")
        r.inspect = lambda kind, ident: {"volume": {"Name": ident, "Labels": {"com.docker.compose.project": "p"}},
                                         "container": {"Id": ident, "Name": "/c", "Config": {"Labels": {"aibox-v108-run": r.id}}, "State": {"Status": "exited"}}}.get(kind, {})
        res = subprocess.CompletedProcess(["docker", "volume", "rm", "leaky"], 1, "", "volume is in use")
        res.duration, res.cwd = 0.2, None
        r.step_failed("volume rm", "volume", "leaky", res)
        before = {"containers": ["a" * 64], "volumes": [], "networks": [], "images": []}
        after = {"containers": ["a" * 64, "b" * 64], "volumes": ["leaky"], "networks": [], "images": []}
        rec = self.h.inventory_diagnostics(r, before, after)
        self.assertEqual({(x["resourceType"], x["id"]) for x in rec["added"]}, {("container", "b" * 64), ("volume", "leaky")})
        self.assertEqual([x for x in rec["added"] if x["id"] == "leaky"][0]["labels"], {"com.docker.compose.project": "p"})
        self.assertEqual(rec["cleanupStepsFailed"], [{"step": "volume rm", "resourceType": "volume", "id": "leaky"}])
        failed = [x for x in self.records(d) if x["kind"] == "cleanupStepFailed"][0]
        self.assertEqual(failed["commands"][0]["stderr"]["text"], "volume is in use")

    def test_a_cleanup_step_that_leaves_the_container_records_the_stop_and_rm_results(self):
        d = self.diag()
        docker = script(self.tmp / "docker", '''#!/bin/sh
case "$1" in
  inspect) echo '[{"Id":"cccc","State":{"Status":"running"},"Config":{"Labels":{}}}]';;
  stop) exit 0;;
  rm) echo "cannot remove: busy" >&2; exit 1;;
esac
''')
        r = self.h.Run(self.args("--docker", docker))
        self.assertFalse(r.stop_and_remove("cccc"))
        rec = [x for x in self.records(d) if x["kind"] == "cleanupStepFailed"][0]
        self.assertEqual((rec["resourceType"], rec["id"]), ("container", "cccc"))
        self.assertEqual([c["argv"][1] for c in rec["commands"]], ["stop", "rm"])
        self.assertIn("busy", rec["commands"][1]["stderr"]["text"])

    def test_compose_networks_and_volumes_of_a_project_without_containers_are_found_by_label(self):
        r = self.h.Run(self.args())
        proj = f"{r.prefix}probe-compose_devcontainer"
        def d(*args, **kw):
            out = {("network", "ls"): f"{proj}\nforeign\n\n", ("volume", "ls"): f"{proj}\n"}.get(tuple(args[:2]), "")
            if "--filter" in args:
                out = {"network": f"{proj}_default\n", "volume": f"{proj}_data\n"}[args[0]]
            return subprocess.CompletedProcess(args, 0, out, "")
        r.d = d
        r.gather_compose()
        self.assertEqual(r.compose_projects, {proj})
        self.assertEqual((r.ledger["networks"], r.ledger["volumes"]), ({f"{proj}_default"}, {f"{proj}_data"}))


class P5P8Tests(HostCase):
    """The causes found in the first real-engine run (P5, P8) and the pinned buildx."""

    def test_p5_the_cli_options_come_before_the_command_of_exec(self):
        argv = self.h.devcontainer_argv("/cli", ["exec", "--workspace-folder", "/w", "--config", "/c", "--container-id", "ID", "bash"], "/shim")
        self.assertEqual(argv[:4], ["/cli", "exec", "--docker-path", "/shim"])
        self.assertEqual(argv[-2:], ["ID", "bash"], "nothing follows the command, or the CLI hands it to bash")
        up = self.h.devcontainer_argv("/cli", ["up", "--workspace-folder", "/w"], "/shim", "/compose")
        self.assertEqual(up, ["/cli", "up", "--docker-path", "/shim", "--docker-compose-path", "/compose", "--workspace-folder", "/w"])

    def test_p5_the_vendored_cli_stops_option_parsing_at_the_command_of_exec(self):
        import tarfile
        with tarfile.open(REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz") as t:
            js = t.extractfile("package/dist/spec-node/devContainersSpecCLI.js").read().decode()
        self.assertIn('t[0]==="exec"&&t[1]!=="--help"', js)
        self.assertIn('"halt-at-non-option":i', js)
        self.assertIn('i?["exec","*"]:["exec <cmd> [args..]"]', js)

    def test_p8_the_cli_prefers_the_docker_compose_plugin_over_docker_compose_path(self):
        import tarfile
        with tarfile.open(REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz") as t:
            js = t.extractfile("package/dist/spec-node/devContainersSpecCLI.js").read().decode()
        self.assertIn('n=(await So({...e,cmd:A},"compose","version","--short")).stdout}catch{n=(await So({...e,cmd:t},"version","--short")).stdout', js)

    def test_buildx_is_pinned_in_the_lock_and_passed_by_the_run_script(self):
        lock = self.h.read_tools_lock()
        self.assertEqual(lock["docker-buildx"]["version"], "0.39.1")
        self.assertEqual(lock["docker-buildx"]["sha256"], "903090816da68f8bc1a2ff5346dd163a5adacfce4548d003c75df42cd47a9bf4")
        self.assertIn("buildx-v0.39.1.linux-amd64", lock["docker-buildx"]["url"])
        sh = (SUITE / "run-host.sh").read_text()
        self.assertIn('--buildx "$buildx"', sh)
        self.assertIn("fetch_pinned docker-buildx", sh)

    def test_prepare_installs_the_pinned_buildx_as_a_plugin_of_the_run_home(self):
        node = script(self.tmp / "node", "#!/bin/sh\necho v20.19.5\n")
        launcher = script(self.tmp / "launcher", f'#!/bin/sh\n[ "$1" = --version ] && echo 0.89.0\nexec "{node}" "$@"\n')
        compose = script(self.tmp / "docker-compose", "#!/bin/sh\necho v5.8.1\n")
        buildx = script(self.tmp / "buildx", "#!/bin/sh\necho github.com/docker/buildx v0.39.1 abc\n")
        docker = script(self.tmp / "docker", '#!/bin/sh\ncase "$1" in info) echo ENGINE-1;; compose) echo 5.8.1;; buildx) "$HOME/.docker/cli-plugins/docker-buildx";; esac\n')
        aibox = self.tmp / "aibox"
        aibox.write_bytes(b"\x7fELF\x02\x01\x01" + b"\0" * 9 + b"\x02\x00\x3e\x00" + b"\0" * 20)
        aibox.chmod(0o755)
        a = self.h.build_parser().parse_args(["--confirm-disposable", "--devcontainer", launcher, "--aibox", str(aibox), "--compose", compose, "--buildx", buildx,
                                              "--cli-archive", str(REPO / "tools/vendor/devcontainer-cli-0.89.0.tgz"), "--docker", docker, "--work-dir", str(self.tmp / "w")])
        r = self.h.Run(a)
        real = self.h.sha256_file
        self.h.sha256_file = lambda p: self.h.read_tools_lock()["docker-buildx"]["sha256"] if str(p) == buildx else real(p)
        self.addCleanup(setattr, self.h, "sha256_file", real)
        self.h.prepare(r)
        self.assertTrue((r.home / ".docker" / "cli-plugins" / "docker-buildx").exists())
        script(self.tmp / "buildx", "#!/bin/sh\necho github.com/docker/buildx v0.13.1 abc\n")
        with self.assertRaises(self.h.Refusal):
            self.h.install_compose_plugin(r)
        a.buildx = str(self.tmp / "other")
        (self.tmp / "other").write_text("x")
        with self.assertRaises(self.h.Refusal):
            self.h.verify_tools(r)


class ComposeJourneyTests(HostCase):
    """HB2-1: the orphan decoy is released before the step-6 up; an ambiguous_environment there fails loudly."""

    def drive(self, up6):
        h = self.h
        a = self.args("--aibox", "/bin/true", "--docker", "/bin/false")
        r = h.Run(a)
        for p in (r.dir, r.home, r.dir / "bin", r.home / "state"):
            p.mkdir(parents=True, exist_ok=True)
        j = h.J(r, "J-LC-42")
        events = []
        mk = lambda cid, svc: {"Id": cid, "State": {"StartedAt": "t"}, "Config": {"Labels": {"com.docker.compose.service": svc, "com.docker.compose.project": "p",
                                                                                               "devcontainer.local_folder": "/x", "devcontainer.config_file": "/x/.devcontainer/devcontainer.json"}}}
        members = [mk("a" * 64, "app"), mk("b" * 64, "db")]
        state = {"members": members}
        ok = lambda **kw: {"outcome": "succeeded", "inputDigest": "sha256:" + "1" * 64, "data": kw}
        calls = {"up": 0}

        def op(cmd, root, *extra, **kw):
            events.append(cmd)
            if cmd == "up":
                calls["up"] += 1
                if calls["up"] == 3:
                    if up6 == "ambiguous":
                        state["members"] = []
                        return {"outcome": "refused", "error": {"code": "ambiguous_environment"}}, None
                return ok(resources=[{"kind": "container", "owned": True, "id": m["Id"]} for m in members]), None
            if cmd == "remove":
                return ok(retainedData=["network:n", "volume:v"]), None
            return ok(resources=[]), None
        j.op, j.digest = op, lambda w: "sha256:" + "1" * 64
        h.compose_members = lambda r_, w: list(state["members"])
        h.create_decoy = lambda j_, name, labels, volumes=(): events.append("decoy " + name) or ("d" + name)
        r.release_decoy = lambda ident: events.append("release " + ident)
        r.check_decoys = lambda: 0
        r.state = lambda cid: None if events.count("remove") else "exited" if "stop" in events and events.count("up") < 2 else "running"
        r.inspect = lambda kind, ident: {"Name": ident}
        h.aibox_calls_since = lambda r_, n0, sub: [1, 2]
        err = None
        try:
            h.j42(j)
        except RuntimeError as e:
            err = str(e)
        return j, events, err

    def test_orphan_is_released_before_the_step_6_up(self):
        j, events, err = self.drive("ok")
        i = events.index("release ddecoy-orphan") if "release ddecoy-orphan" in events else events.index("release dorphan")
        self.assertLess(events.index("remove"), i)
        self.assertLess(i, [k for k, e in enumerate(events) if e == "up"][2])

    def test_step_6_fails_loudly_on_ambiguous_environment(self):
        j, events, err = self.drive("ambiguous")
        self.assertIsNotNone(err, "a missing primary raises instead of substituting an ID")
        self.assertIn("missing", err)
        self.assertGreater(j.failures, 0)
        self.assertNotIn("x", [e for e in events if e == "x"])

    def test_step_7_is_not_vacuous_on_empty_sets(self):
        src = HOST.read_text()
        self.assertIn("bool(n1) and bool(after)", src)
        self.assertNotRegex(src, r'--resource-id", [a-z0-9]+ or "x"')

    def test_compose_fixture_is_pinned_in_the_copy_only(self):
        w = self.tmp / "c"
        shutil.copytree(SPEC / "fixtures" / "definitions" / "compose", w)
        self.h.pin_compose_fixture(w)
        self.assertIn("postgres:17@sha256:", (w / ".devcontainer" / "compose.yaml").read_text())
        self.assertIn("FROM " + self.h.PINNED_IMAGE, (w / ".devcontainer" / "Dockerfile").read_text())
        self.assertNotIn("@sha256", (SPEC / "fixtures" / "definitions" / "compose" / ".devcontainer" / "compose.yaml").read_text())

    def test_principal_comes_from_the_passwd_entry_of_the_effective_uid(self):
        src = HOST.read_text()
        self.assertIn("pwd.getpwuid(os.geteuid()).pw_name", src)
        self.assertNotIn("getpass", src)

    def test_journey_slice_of_the_recorder_log(self):
        a = self.args()
        r = self.h.Run(a)
        r.dir.mkdir(parents=True)
        r.log.write_text(json.dumps({"t": 1, "argv": ["ps"], "aibox": True, "forbidden": False}) + "\n")
        j = self.h.J(r, "J-LC-32")
        r.log.write_text(r.log.read_text() + json.dumps({"t": 2, "argv": ["stop", "x"], "aibox": True, "forbidden": False}) + "\n")
        self.assertEqual([c["argv"][0] for c in j.calls()], ["stop"])


class FixtureTests(HostCase):
    """H-B8: the slow-* fixtures get a Dockerfile; every fixture the journeys copy exists."""

    DEFS = SPEC / "fixtures" / "definitions"

    def test_fixtures_exist(self):
        for name in ("slow-build", "slow-post-create", "compose", "compose-sensitive", "compose-include"):
            self.assertTrue((self.DEFS / name / ".devcontainer" / "devcontainer.json").is_file(), name)
        self.assertTrue((self.DEFS / "compose" / ".devcontainer" / "compose.yaml").is_file())
        self.assertTrue((REPO / "examples" / "minimal" / ".devcontainer" / "devcontainer.json").is_file())

    def test_slow_fixtures_have_no_dockerfile_and_the_harness_adds_it(self):
        for name, kind in (("slow-build", "build"), ("slow-post-create", "post")):
            src = self.DEFS / name
            self.assertFalse((src / ".devcontainer" / "Dockerfile").exists(), "the spec fixture has no Dockerfile")
            w = self.tmp / name
            shutil.copytree(src, w)
            self.h.write_slow(w, kind, "abcd1234")
            df = (w / ".devcontainer" / "Dockerfile").read_text()
            self.assertTrue(df.startswith("FROM debian:trixie-slim@sha256:"))
            self.assertEqual("sleep 30" in df, kind == "build")
            self.assertIn("abcd1234", df) if kind == "build" else None
            cfg = json.loads(re.sub(r"^\s*//.*$", "", (w / ".devcontainer" / "devcontainer.json").read_text(), flags=re.M))
            self.assertEqual(cfg["build"]["dockerfile"], "Dockerfile")
        post = re.sub(r"^\s*//.*$", "", (self.DEFS / "slow-post-create" / ".devcontainer" / "devcontainer.json").read_text(), flags=re.M)
        self.assertEqual(json.loads(post)["postCreateCommand"], "sleep 30")

    def test_pinned_image_is_the_digest_of_the_minimal_example(self):
        df = (REPO / "examples" / "minimal" / ".devcontainer" / "Dockerfile").read_text()
        self.assertIn(self.h.PINNED_IMAGE, df)
        self.assertIn("@sha256:", self.h.PINNED_IMAGE)

    def test_no_decoy_or_harness_container_uses_a_bare_tag(self):
        self.assertNotIn("alpine:3.20", HOST.read_text())

    def test_every_journey_has_a_runner(self):
        self.assertEqual(sorted(self.h.RUNNERS), sorted(self.h.JOURNEYS))
        self.assertEqual(len(self.h.JOURNEYS), 13)


class JourneyHelperTests(HostCase):
    def test_log_file_of_j39_lives_under_xdg_state_home_aibox_logs(self):
        """H-B9: --log-file must be inside $XDG_STATE_HOME/aibox/logs (LOG-014)."""
        a = self.args("--aibox", str(self.tmp / "aibox"), "--docker", "/bin/false")
        argv_log = self.tmp / "argv.json"
        script(self.tmp / "aibox", f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> {argv_log}\necho \'{{"outcome":"refused"}}\'\n')
        r = self.h.Run(a)
        for p in (r.dir, r.home, r.dir / "bin", r.home / "state", r.home / "config"):
            p.mkdir(parents=True, exist_ok=True)
        (r.dir / "policy.json").write_text("{}")
        j = self.h.J(r, "J-LC-39")
        with self.assertRaises(RuntimeError):      # no container ID: the journey stops loudly after the first call
            self.h.j39(j)
        lines = [l for l in argv_log.read_text().splitlines() if "--log-file" in l]
        self.assertTrue(lines)
        for l in lines:
            path = l.split("--log-file ")[1].split()[0]
            self.assertTrue(path.startswith(str(r.home / "state" / "aibox" / "logs") + "/"), path)
        self.assertNotIn(str(r.dir / "j39.log"), argv_log.read_text())

    def test_aibox_never_receives_canaries_in_argv(self):
        a = self.args("--aibox", str(self.tmp / "aibox"), "--docker", "/bin/false")
        argv_log = self.tmp / "argv.json"
        script(self.tmp / "aibox", f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> {argv_log}\nenv >> {argv_log}\necho \'{{"outcome":"refused"}}\'\n')
        r = self.h.Run(a)
        for p in (r.dir, r.home, r.dir / "bin", r.home / "state", r.home / "config"):
            p.mkdir(parents=True, exist_ok=True)
        (r.dir / "policy.json").write_text("{}")
        j = self.h.J(r, "J-LC-39")
        with self.assertRaises(RuntimeError):      # no container ID: the journey stops loudly after the first call
            self.h.j39(j)
        text = argv_log.read_text()
        self.assertIn(f"GH_TOKEN={r.canaries[0]}", text, "the canary reaches aibox's environment, as the journey requires")
        self.assertNotRegex(re.sub(r"(GH_TOKEN|FOO_SECRET)=\S+", "", text.split("env")[0]), re.escape(r.canaries[0]))
        self.assertGreaterEqual(j.failures, 1)

    def test_mcp_normalization_ignores_paths_ids_and_names_but_not_outcomes(self):
        h = self.h
        w1, w2 = Path("/tmp/aibox-v108-aaaa0000-mcp1"), Path("/tmp/aibox-v108-aaaa0000-mcp2")
        mk = lambda w, cid, vol, out="succeeded": {"outcome": out, "requestId": "h" + cid[:6], "inputDigest": "sha256:" + cid, "actors": {"initiator": "cli"},
                                                    "target": {"workspaceRoot": str(w), "resourceId": cid},
                                                    "data": {"resources": [{"id": cid, "names": ["/" + cid[:5]], "kind": "container"}], "retainedData": [f"volume:{vol}", f"bind:{w}"]}}
        a = mk(w1, "a" * 64, "aibox-home-" + "1" * 52)
        b = mk(w2, "b" * 64, "aibox-home-" + "2" * 52)
        na = h.sort_resources(h.normalize_mcp(a, w1, [w1.name, w2.name]))
        nb = h.sort_resources(h.normalize_mcp(b, w2, [w1.name, w2.name]))
        self.assertEqual(na, nb)
        c = mk(w2, "b" * 64, "aibox-home-" + "2" * 52, out="refused")
        self.assertNotEqual(na, h.sort_resources(h.normalize_mcp(c, w2, [w1.name, w2.name])))

    def test_mutating_call_detection(self):
        h = self.h
        self.assertFalse(h.mutating({"argv": ["inspect", "--type", "container", "x"]}))
        self.assertFalse(h.mutating({"argv": ["volume", "inspect", "x"]}))
        for argv in (["run", "x"], ["stop", "x"], ["rm", "x"], ["build", "."], ["buildx", "build"], ["compose", "up"], ["volume", "rm", "x"], ["network", "create", "n"]):
            self.assertTrue(h.mutating({"argv": argv}), argv)

    def test_the_harness_source_has_no_vacuous_checks(self):
        src = HOST.read_text()
        self.assertNotRegex(src, r"\bor True\b")
        self.assertNotRegex(src, r"\bif False\b")
        self.assertNotRegex(src, r'"inventoryRestored": True')


if __name__ == "__main__":
    unittest.main()
