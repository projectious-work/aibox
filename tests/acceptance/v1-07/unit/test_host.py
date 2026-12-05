"""Unit tests of the host harness with fake command runners: isolation, the docker recorder,
the scan table, probe and variant selection, cleanup and the human step."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from . import support  # noqa: F401
from v107 import host_cli, host_journeys as hj, host_modes as hm, host_run as hr
from v107.canary import CanarySet, KeyCanary
from v107.contract import CONTRACT
from v107.evidence import EvidenceWriter
from v107.framework import RunContext, T
from v107.scanner import Scanner


class FakeRunner:
    """Answers commands from a handler; records every call. Appends to the recorder log for
    commands that go through the shim, as the real shim does."""

    def __init__(self, handler=None):
        self.handler = handler or (lambda argv, env: None)
        self.calls: list[dict] = []
        self.parent_env: dict[str, str] = {}
        self.shim: str | None = None
        self.log: str | None = None

    def run(self, argv, env, cwd, timeout, stdin=None):
        assert timeout and timeout > 0, "every external command needs a timeout"
        self.calls.append({"argv": list(argv), "env": dict(env), "cwd": cwd, "timeout": timeout})
        if self.shim and argv and argv[0] == self.shim and self.log:
            with open(self.log, "a") as fh:
                fh.write(json.dumps({"t": 1.0, "argv": argv[1:]}) + "\n")
        res = self.handler(argv, env)
        if res is None:
            res = hr.CmdResult(list(argv), 0)
        if isinstance(res, tuple):
            res = hr.CmdResult(list(argv), res[0], res[1] if len(res) > 1 else b"", res[2] if len(res) > 2 else b"")
        res.argv = list(argv)
        return res


def make_run(handler=None, **kw) -> tuple[hr.HostRun, FakeRunner]:
    runner = FakeRunner(handler)
    cs = CanarySet()
    run = hr.HostRun(runner, cs, EvidenceWriter(cs), "/bin/true", ["/opt/devcontainer"], **kw)
    runner.shim, runner.log = run.shim, run.recorder_log
    return run, runner


def make_t(run: hr.HostRun, jid: str = "J-CT-16") -> T:
    return T(RunContext("", run.root, run.canaries, run.writer, CONTRACT.repo), jid)


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.run, self.runner = make_run()

    def tearDown(self):
        self.run.cleanup()

    def test_the_environment_is_exactly_the_allowlist_plus_per_run_variables(self):
        env = self.run.env()
        self.assertEqual(sorted(env), ["HOME", "LANG", "PATH", "TMPDIR"])
        self.assertEqual(env["HOME"], self.run.home)
        self.assertTrue(env["PATH"].startswith(self.run.shim_dir + os.pathsep))
        env = self.run.env({"EXAMPLE_API_TOKEN": "v"})
        self.assertEqual(sorted(env), ["EXAMPLE_API_TOKEN", "HOME", "LANG", "PATH", "TMPDIR"])

    def test_docker_host_only_when_the_run_needs_it(self):
        run, _ = make_run(docker_host="unix:///run/user/1000/docker.sock")
        self.assertEqual(run.env()["DOCKER_HOST"], "unix:///run/user/1000/docker.sock")
        run.cleanup()
        self.assertNotIn("DOCKER_HOST", self.run.env())

    def test_nothing_is_inherited_from_the_operator(self):
        with mock.patch.dict(os.environ, {"SSH_AUTH_SOCK": "/operator/agent", "GH_TOKEN": "x", "AWS_SECRET_ACCESS_KEY": "y",
                                          "DOCKER_CONFIG": "/operator/.docker", "SOPS_AGE_KEY_FILE": "/k"}):
            env = self.run.env()
        for name in ("SSH_AUTH_SOCK", "GH_TOKEN", "AWS_SECRET_ACCESS_KEY", "DOCKER_CONFIG", "SOPS_AGE_KEY_FILE", "SOPS_AGE_KEY"):
            self.assertNotIn(name, env)

    def test_never_inherited_names_and_patterns(self):
        for name in ("SSH_AUTH_SOCK", "SOPS_AGE_KEY", "SOPS_AGE_KEY_FILE", "GH_TOKEN", "AWS_REGION", "AWS_ACCESS_KEY_ID", "DOCKER_CONFIG"):
            self.assertTrue(hr.is_never_inherited(name), name)
        for name in ("PATH", "HOME", "EXAMPLE_API_TOKEN"):
            self.assertFalse(hr.is_never_inherited(name))

    def test_an_inherited_operator_value_is_detected(self):
        env = {"PATH": "/bin", "SSH_AUTH_SOCK": "/operator/agent", "AWS_PROFILE": "p"}
        operator = {"SSH_AUTH_SOCK": "/operator/agent", "AWS_PROFILE": "other"}
        self.assertEqual(hr.HostEnv.inherited(env, operator), ["SSH_AUTH_SOCK"])

    def test_a_per_run_value_for_a_never_inherited_name_is_allowed(self):
        env = self.run.env({"SSH_AUTH_SOCK": "/per/run/agent.sock"})
        self.assertEqual(hr.HostEnv.inherited(env, {"SSH_AUTH_SOCK": "/operator/agent"}), [])

    def test_bad_environment_entries_are_rejected(self):
        for bad in ({"A=B": "x"}, {"": "x"}, {"1A": "x"}):
            with self.assertRaises(ValueError):
                self.run.env(bad)

    def test_path_without_a_tool_removes_its_directory_but_keeps_the_shim(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "sops").write_text("#!/bin/sh\n")
            run, _ = make_run(path_extra=[d])
            try:
                self.assertIn(d, run.env()["PATH"])
                path = run.env(without_tools={"sops"})["PATH"]
                self.assertNotIn(d, path)
                self.assertIn(run.shim_dir, path)
            finally:
                run.cleanup()

    def test_env_i_wrapping_keeps_decoys_out_of_the_command(self):
        inner = FakeRunner()
        iso = hr.IsolatedRunner(inner, {"PATH": "/usr/bin:/bin"})
        iso.parent_env["EXAMPLE_DECOY_API_TOKEN"] = "decoy"
        res = iso.run(["printenv"], {"PATH": "/bin", "HOME": "/h"}, None, 5)
        argv = inner.calls[0]["argv"]
        self.assertEqual(argv[:3], ["/usr/bin/env", "-i", "PATH=/bin"])
        self.assertEqual(res.argv, ["printenv"])
        self.assertNotIn("decoy", " ".join(argv))

    def test_a_real_env_i_run_does_not_see_the_decoys(self):
        iso = hr.IsolatedRunner(hr.SubprocessRunner(), {"PATH": "/usr/bin:/bin"})
        self.run.runner = iso
        self.run.set_decoys({"EXAMPLE_DECOY_API_TOKEN": "decoy-value", "SSH_AUTH_SOCK": "/decoy"})
        res = iso.run(["/usr/bin/printenv"], {"PATH": "/usr/bin:/bin", "HOME": "/h"}, None, 10)
        self.assertEqual(res.exit, 0)
        self.assertNotIn(b"decoy", res.stdout)
        self.assertEqual(sorted(res.out.split()), ["HOME=/h", "PATH=/usr/bin:/bin"])
        self.run.clear_decoys()
        self.assertEqual(iso.parent_env, {"PATH": "/usr/bin:/bin"})


class RunnerTests(unittest.TestCase):
    def test_no_timeout_is_an_error(self):
        for bad in (None, 0, -1):
            with self.assertRaises(ValueError):
                hr.SubprocessRunner().run(["true"], {}, None, bad)

    def test_a_command_that_hangs_is_killed(self):
        res = hr.SubprocessRunner().run(["/bin/sleep", "30"], {"PATH": "/bin"}, None, 0.3)
        self.assertTrue(res.timed_out)
        self.assertIsNone(res.exit)

    def test_a_missing_tool_is_reported_not_raised(self):
        res = hr.SubprocessRunner().run(["/nonexistent/tool"], {}, None, 5)
        self.assertTrue(res.missing_tool)
        self.assertEqual(res.exit, 127)

    def test_output_and_exit_status(self):
        res = hr.SubprocessRunner().run(["/bin/sh", "-c", "echo out; echo err >&2; exit 3"], {"PATH": "/bin"}, None, 5)
        self.assertEqual((res.exit, res.out.strip(), res.err.strip()), (3, "out", "err"))

    def test_every_command_the_harness_issues_has_a_timeout(self):
        run, runner = make_run()
        try:
            run.docker(["info"])
            run.dc(["up"], run.env())
            run.sh(["git", "status"], run.env())
            run.cleanup()
        finally:
            pass
        self.assertTrue(runner.calls)
        self.assertTrue(all(c["timeout"] > 0 for c in runner.calls))


class RecorderTests(unittest.TestCase):
    def test_the_shim_logs_argv_and_runs_the_real_docker(self):
        with tempfile.TemporaryDirectory() as d:
            real = Path(d, "real-docker")
            real.write_text('#!/bin/sh\nprintf "real:%s\\n" "$*"\n')
            real.chmod(0o755)
            log = os.path.join(d, "calls.jsonl")
            shim = hr.install_shim(os.path.join(d, "shim"), log, str(real))
            self.assertEqual(stat.S_IMODE(os.stat(shim).st_mode), 0o700)
            res = hr.SubprocessRunner().run([shim, "run", "--rm", "x y"], {"PATH": "/usr/bin:/bin"}, None, 20)
            self.assertEqual(res.out.strip(), "real:run --rm x y")
            calls = hr.parse_recorder(Path(log).read_text())
            self.assertEqual(calls[0].argv, ["run", "--rm", "x y"])
            self.assertEqual(oct(stat.S_IMODE(os.stat(log).st_mode)), "0o600")

    def test_subcommands_skip_global_flags(self):
        cases = {("run", "--rm", "img"): ("run",), ("--context", "c", "exec", "id", "ls"): ("exec",),
                 ("-H", "unix:///s", "buildx", "build", "."): ("buildx", "build"), ("build", "."): ("build",),
                 ("--config", "/x", "image", "rm", "i"): ("image", "rm"), (): ()}
        for argv, sub in cases.items():
            self.assertEqual(hr.Call(0, list(argv)).sub, sub, argv)

    def test_parse_skips_damaged_lines(self):
        text = '{"t": 1, "argv": ["run"]}\nnot json\n\n{"t": 2}\n{"t": 3, "argv": ["exec", "a"]}\n'
        self.assertEqual([c.sub for c in hr.parse_recorder(text)], [("run",), ("exec",)])

    def test_expected_calls_with_alternatives(self):
        calls = [hr.Call(0, ["buildx", "build", "."]), hr.Call(1, ["run", "x"]), hr.Call(2, ["exec", "i", "ls"])]
        self.assertEqual(hr.expected_calls_seen(calls, [("run", "create"), ("exec",), ("build", "buildx build")]), [])
        self.assertEqual(hr.expected_calls_seen(calls[:1], [("exec",)]), [("exec",)])

    def test_an_empty_log_is_never_a_silent_pass(self):
        run, runner = make_run()
        try:
            t = make_t(run)
            hj.recorder_check(t, run, [("run", "create"), ("exec",)])
            self.assertEqual(len(t.failures), 1)
            self.assertIn("recorder", t.failures[0]["check"])
        finally:
            run.cleanup()

    def test_calls_made_through_the_shim_are_logged_and_satisfy_the_check(self):
        run, runner = make_run()
        try:
            run.docker(["run", "--rm", "img"])
            run.docker(["exec", "c", "ls"])
            t = make_t(run)
            hj.recorder_check(t, run, [("run", "create"), ("exec",)])
            self.assertEqual(t.failures, [])
            hj.recorder_check(t, run, [("buildx build", "build")])
            self.assertEqual(len(t.failures), 1)
        finally:
            run.cleanup()

    def test_argv_is_a_scan_location(self):
        run, _ = make_run()
        try:
            c = run.canaries.new_string()
            run.docker(["run", "-e", f"X={c.value}", "img"])
            from v107 import host_collect as hc
            hc.collect_host_dirs(run)
            table = hr.scan_table(run.artifacts, run.scanner, [])
            self.assertEqual(table["host_process_args"]["state"], "found")
            self.assertIn("host_process_args", hr.violations(table))
        finally:
            run.cleanup()


class ScanTableTests(unittest.TestCase):
    def setUp(self):
        self.cs = CanarySet()
        self.c = self.cs.new_string()
        self.scanner = Scanner(self.cs)
        self.dir = tempfile.TemporaryDirectory()
        self.art = hr.Artifacts(os.path.join(self.dir.name, "a"))

    def tearDown(self):
        self.dir.cleanup()

    def test_every_location_of_the_contract_is_listed(self):
        table = hr.scan_table(self.art, self.scanner, [])
        self.assertEqual(sorted(table), sorted(CONTRACT.scan_locations))

    def test_not_scanned_locations_are_listed_as_such(self):
        table = hr.scan_table(self.art, self.scanner, [])
        for loc in ("build_step_tmpfs", "agent_process", "socket_path", "broker_store"):
            self.assertEqual(table[loc]["state"], "not_scanned")
            self.assertFalse(table[loc]["scanned"])

    def test_found_clean_absent_not_readable(self):
        self.art.add("container_logs", f"log {self.c.value}".encode())
        self.art.add("native_cli_output", b"clean")
        self.art.mark_unreadable("daemon_journal")
        table = hr.scan_table(self.art, self.scanner, [])
        self.assertEqual(table["container_logs"]["state"], "found")
        self.assertEqual(table["native_cli_output"]["state"], "clean")
        self.assertEqual(table["operation_records"]["state"], "absent")
        self.assertEqual(table["daemon_journal"]["state"], "not_readable")
        self.assertEqual(hr.violations(table), ["container_logs"])

    def test_an_allowed_location_is_recorded_without_failing(self):
        self.art.add("container_process_env", f"X={self.c.value}".encode())
        table = hr.scan_table(self.art, self.scanner, CONTRACT.allowed_locations("env-var"))
        self.assertEqual(table["container_process_env"]["state"], "found")
        self.assertTrue(table["container_process_env"]["allowed"])
        self.assertEqual(hr.violations(table), [])

    def test_labels_and_evidence_are_never_allowed(self):
        self.art.add("runtime_inspect_labels", self.c.value.encode())
        table = hr.scan_table(self.art, self.scanner, ["runtime_inspect_labels", "evidence"])
        self.assertFalse(table["runtime_inspect_labels"]["allowed"])
        self.assertEqual(hr.violations(table), ["runtime_inspect_labels"])
        self.assertEqual(CONTRACT.allowed_locations("env-var"), ["host_process_env", "container_process_env", "runtime_inspect_env"])
        self.assertEqual(CONTRACT.allowed_locations("no-secret"), [])

    def test_a_compressed_layer_is_decompressed(self):
        from v107 import scanner as sc, zstdio
        self.art.add("image_layers", zstdio.compress(sc._tar_bytes({"x": self.c.value.encode()})))
        self.assertEqual(hr.violations(hr.scan_table(self.art, self.scanner, [])), ["image_layers"])

    def test_the_table_holds_no_value(self):
        self.art.add("container_logs", self.c.value.encode())
        self.assertNotIn(self.c.value, json.dumps(hr.scan_table(self.art, self.scanner, [])))

    def test_an_unreadable_artifact_is_a_violation_not_a_pass(self):
        self.art.add("image_layers", b"\x1f\x8b" + b"broken")
        self.assertEqual(hr.violations(hr.scan_table(self.art, self.scanner, [])), ["image_layers"])

    def test_found_locations(self):
        self.art.add("build_log", self.c.value.encode())
        self.assertEqual(hr.found_locations(hr.scan_table(self.art, self.scanner, [])), {"build_log"})


class SelectionTests(unittest.TestCase):
    def test_branch_selection_depends_on_outcomes_only(self):
        sel = hm.select_branch
        self.assertEqual(sel(True, 0, 1, False), "A")
        self.assertEqual(sel(True, 0, 0, False), "B")        # the build without the secret succeeded
        self.assertEqual(sel(True, 0, 1, True), "B")         # it failed but produced an image
        self.assertEqual(sel(True, 1, 1, False), "B")        # the first build failed
        self.assertEqual(sel(True, 0, None, False), "B")     # a hang is not a clean failure
        self.assertEqual(sel(False, 0, 1, False), "probe_invalid")
        self.assertEqual(sel(False, None, None, False), "probe_invalid")

    def test_applicability_follows_the_probe_file_alone(self):
        self.assertEqual(hj.applicable("J-CT-23", {"selectedBranch": "A"})[0], True)
        self.assertEqual(hj.applicable("J-CT-24", {"selectedBranch": "A"})[0], False)
        self.assertEqual(hj.applicable("J-CT-24", {"selectedBranch": "B"})[0], True)
        self.assertEqual(hj.applicable("J-CT-23", {"selectedBranch": "probe_invalid"})[0], False)
        self.assertEqual(hj.applicable("J-CT-24", None)[0], False)
        self.assertEqual(hj.applicable("J-CT-10", None)[0], True)

    def test_variant_classification(self):
        allowed = CONTRACT.allowed_locations("env-var")
        ok = hm.classify_variant({"host_process_env", "container_process_env", "runtime_inspect_env"}, allowed, False)
        self.assertEqual((ok["status"], ok["leakLocations"]), ("recommended", []))
        bad = hm.classify_variant({"container_process_env", "image_labels", "runtime_inspect_labels"}, allowed, False)
        self.assertEqual(bad["status"], "not_recommended")
        self.assertEqual(bad["leakLocations"], ["image_labels", "runtime_inspect_labels"])
        argv = hm.classify_variant({"container_process_env"}, allowed, True)
        self.assertEqual((argv["status"], argv["leakLocations"]), ("not_recommended", ["host_process_args"]))

    def test_env_var_status_follows_cr_102(self):
        self.assertEqual(hm.env_var_status({"a": {"status": "not_recommended"}, "b": {"status": "recommended"}}), "qualified")
        self.assertEqual(hm.env_var_status({"a": {"status": "not_recommended"}}), "manual")
        self.assertEqual(hm.env_var_status({}), "manual")

    def test_failing_step_is_the_run_line_only(self):
        out = "#5 [2/2] RUN --mount=type=secret,id=fixture_token,required=true test -s /run/secrets/fixture_token\n#5 ERROR: x"
        self.assertTrue(hj.failing_step(out).startswith("[2/2] RUN --mount=type=secret"))
        self.assertIsNone(hj.failing_step("nothing"))

    def test_parse_up_output(self):
        out = 'log line\n{"outcome":"success","containerId":"abc123"}\n'
        self.assertEqual(hm.parse_up_output(out)["containerId"], "abc123")
        self.assertIsNone(hm.parse_up_output("no json here"))


class PrecheckTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.project = os.path.join(self.d.name, "project")
        os.makedirs(os.path.join(self.project, ".git"))

    def tearDown(self):
        self.d.cleanup()

    def mk(self, path, mode):
        os.makedirs(path, exist_ok=True)
        os.chmod(path, mode)
        return path

    def test_a_0700_directory_outside_the_project_passes(self):
        p = self.mk(os.path.join(self.d.name, "private"), 0o700)
        self.assertEqual(hm.precheck_private_dir(p, self.project)["ok"], True)

    def test_wide_modes_are_refused(self):
        for mode in (0o755, 0o750, 0o770, 0o701):
            p = self.mk(os.path.join(self.d.name, f"m{mode:o}"), mode)
            r = hm.precheck_private_dir(p, self.project)
            self.assertFalse(r["ok"], oct(mode))
            self.assertFalse(r["mode0700"])

    def test_inside_the_project_or_git_is_refused(self):
        inside = self.mk(os.path.join(self.project, "out"), 0o700)
        r = hm.precheck_private_dir(inside, self.project)
        self.assertFalse(r["outsideProject"])
        self.assertFalse(r["ok"])
        repo = os.path.join(self.d.name, "other")
        os.makedirs(os.path.join(repo, ".git"))
        in_git = self.mk(os.path.join(repo, "sub"), 0o700)
        self.assertFalse(hm.precheck_private_dir(in_git, self.project)["outsideGit"])

    def test_wrong_owner_and_missing_directory(self):
        p = self.mk(os.path.join(self.d.name, "private"), 0o700)
        self.assertFalse(hm.precheck_private_dir(p, self.project, uid=os.getuid() + 1)["owned"])
        self.assertFalse(hm.precheck_private_dir(os.path.join(self.d.name, "nope"), self.project)["exists"])

    def test_cleanup_plaintext_removes_the_file_and_checks(self):
        p = self.mk(os.path.join(self.d.name, "private"), 0o700)
        f = os.path.join(p, "example-credential")
        Path(f).write_text("plaintext")
        self.assertTrue(hj.cleanup_plaintext(f, p))
        self.assertFalse(os.path.exists(f))
        self.assertTrue(hj.cleanup_plaintext(f, p))     # already gone is still gone


class FileStateTests(unittest.TestCase):
    def test_state_changes_with_content_and_mode(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f")
            Path(p).write_text("a")
            os.chmod(p, 0o600)
            a = hm.file_state(p)
            os.chmod(p, 0o644)
            self.assertNotEqual(a, hm.file_state(p))
            os.chmod(p, 0o600)
            self.assertEqual(a, hm.file_state(p))
            Path(p).write_text("b")
            self.assertNotEqual(a, hm.file_state(p))
            self.assertIsNone(hm.file_state(p + ".none"))


class CleanupTests(unittest.TestCase):
    def test_exactly_the_registered_resources_are_removed_by_id(self):
        run, runner = make_run(run_id="abc12345")
        run.register("volume", "aibox-home-xyz")
        run.register("image", "sha256:1111")
        run.register("container", "c0ffee")
        run.register("container", "c0ffee")                    # twice: once
        run.cleanup()
        docker_calls = [c["argv"][1:] for c in runner.calls if c["argv"][0] == run.shim]
        removals = [c for c in docker_calls if c[0] in ("rm", "image", "volume") and "rm" in c]
        self.assertEqual(removals, [["rm", "-f", "-v", "c0ffee"], ["image", "rm", "-f", "sha256:1111"],
                                    ["volume", "rm", "-f", "aibox-home-xyz"]])
        self.assertFalse(os.path.exists(run.root))
        for c in docker_calls:
            self.assertNotIn("prune", c)
            self.assertNotIn("-a", [a for a in c if a == "-a" and c[0] != "ps"])

    def test_leftovers_are_reported(self):
        def handler(argv, env):
            if "ps" in argv:
                return (0, b"deadbeef\n")
            return None
        run, _ = make_run(handler)
        report = run.cleanup()
        self.assertEqual(report["leftovers"]["containers"], 1)

    def test_a_failed_removal_is_counted(self):
        run, _ = make_run(lambda argv, env: (1, b"", b"nope") if "rm" in argv else None)
        run.register("container", "c1")
        self.assertEqual(run.cleanup()["failed"], 1)

    def test_names_carry_the_run_id(self):
        run, _ = make_run(run_id="0a1b2c3d")
        try:
            self.assertEqual(run.id_label, "aibox-v107-run=0a1b2c3d")
            self.assertEqual(run.image_tag("min"), "aibox-v107-0a1b2c3d-min")
        finally:
            run.cleanup()

    def test_the_run_directory_is_outside_home_and_private(self):
        run, _ = make_run()
        try:
            self.assertFalse(run.proj.startswith(run.home))
            self.assertEqual(stat.S_IMODE(os.stat(run.root + "/secrets").st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(run.home).st_mode), 0o700)
        finally:
            run.cleanup()


class HumanStepTests(unittest.TestCase):
    def test_without_an_approver_the_card_is_not_approved(self):
        run, _ = make_run()
        try:
            self.assertFalse(run.approve("| Field | Value |")["approved"])
            self.assertFalse(run.approve("")["approved"])
        finally:
            run.cleanup()

    def test_without_a_terminal_the_harness_never_approves_on_its_own(self):
        appr = host_cli.make_approver("alice", input_fn=lambda prompt: "approve", interactive=False)
        self.assertFalse(appr("card")["approved"])

    def test_only_the_word_approve_approves_and_only_a_hash_is_kept(self):
        for answer, expected in (("approve", True), ("yes", False), ("", False), ("APPROVE", False)):
            appr = host_cli.make_approver("alice", input_fn=lambda prompt, a=answer: a, interactive=True)
            with mock.patch("sys.stderr"):
                out = appr("card")
            self.assertEqual(out["approved"], expected, answer)
            self.assertNotIn("alice", json.dumps(out))
            self.assertEqual(out["reviewerSha256"], __import__("hashlib").sha256(b"alice").hexdigest())

    def test_the_approval_record_is_bound_to_the_card_and_marked_before_decrypt(self):
        run, _ = make_run()
        try:
            run.approver = lambda card: {"approved": True, "reviewerSha256": "00"}
            rec = run.approve("| Field | Value |")
            self.assertTrue(rec["approved"] and rec["recordedBeforeDecrypt"])
            self.assertEqual(rec["cardSha256"], __import__("hashlib").sha256(b"| Field | Value |").hexdigest())
        finally:
            run.cleanup()


if __name__ == "__main__":
    unittest.main()
