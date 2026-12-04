"""Regression tests for the independent verification round 1 (H-1 to H-9, W-1, W-2, T-A, T-B, T-N2)."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from . import support
from .test_host import FakeRunner, make_run, make_t
from v107 import host_collect as hc, host_journeys as hj, host_modes as hm, host_run as hr, journeys_docs as jd, docs
from v107.contract import CONTRACT

SUITE = Path(__file__).resolve().parent.parent


class H1Sockets(unittest.TestCase):
    def test_file_state_does_not_open_a_socket(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "agent.sock")
            srv = socket.socket(socket.AF_UNIX)
            srv.bind(path)
            srv.listen(1)
            try:
                st = hm.file_state(path)
            finally:
                srv.close()
            self.assertEqual(st["kind"], "socket")
            self.assertNotIn("sha256", st)

    def test_regular_files_still_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f")
            Path(p).write_text("x")
            self.assertEqual(hm.file_state(p)["kind"], "file")
            self.assertIn("sha256", hm.file_state(p))


class H2ExpectedSources(unittest.TestCase):
    def test_intended_changes_are_the_expected_state(self):
        run, _ = make_run()
        try:
            with tempfile.TemporaryDirectory() as d:
                a, b = os.path.join(d, "env"), os.path.join(d, "plain")
                Path(a).write_text("TOKEN=v\n")
                Path(b).write_text("plaintext")
                run.keep_container(object(), "env-var", [a])
                run.keep_container(object(), "sops-age", [b])
                Path(a).write_text("")                       # emptied on purpose
                os.unlink(b)                                  # deleted on purpose
                stale = [p for item in run.kept for p, st in item["sources"].items() if st != hm.file_state(p)]
                self.assertEqual(sorted(stale), sorted([a, b]))
                run.expect_source(a)
                run.expect_source(b)
                stale = [p for item in run.kept for p, st in item["sources"].items() if st != hm.file_state(p)]
                self.assertEqual(stale, [])
                Path(a).write_text("changed again")           # an unintended change is still caught
                self.assertTrue([p for item in run.kept for p, st in item["sources"].items() if st != hm.file_state(p)])
        finally:
            run.cleanup()


class H3Windows(unittest.TestCase):
    def test_argv_is_scoped_to_the_window(self):
        run, _ = make_run()
        try:
            c1, c2 = run.canaries.new_string(), run.canaries.new_string()
            run.docker(["run", "-e", f"A={c1.value}", "img"])
            run.mark_window()
            run.docker(["run", "img2"])
            hc.collect_host_dirs(run)
            data = Path(run.artifacts.files["host_process_args"][-1]).read_bytes()
            self.assertNotIn(c1.value.encode(), data)
            self.assertIn(b"img2", data)
            table = hr.scan_table(run.artifacts, run.scanner, [])
            self.assertEqual(table["host_process_args"]["state"], "clean")
        finally:
            run.cleanup()

    def test_cli_cache_files_older_than_the_window_are_not_scanned(self):
        with tempfile.TemporaryDirectory() as d:
            old, new = os.path.join(d, "old"), os.path.join(d, "new")
            Path(old).write_text("x")
            os.utime(old, (1, 1))
            Path(new).write_text("y")
            self.assertEqual(hc.changed_files(d, os.path.getmtime(new) - 1), [new])
            self.assertEqual(hc.changed_files(old, 5), [])


class H4BuildkitEnv(unittest.TestCase):
    """v2: host_process_env is allowed for the buildkit mode, for the build process only."""

    def scan(self, mode, env_extra):
        run, _ = make_run()
        try:
            with tempfile.TemporaryDirectory() as ws:
                s = hm.Session(run, ws, {})
                t = make_t(run)
                hj.finish_scan(t, run, "J-CT-23", mode, s, run.env(env_extra))
                return t.failures
        finally:
            run.cleanup()

    def test_the_contract_allows_it_for_buildkit_only(self):
        self.assertIn("host_process_env", CONTRACT.allowed_locations("buildkit"))
        self.assertNotIn("host_process_env", CONTRACT.allowed_locations("file-bind"))
        self.assertIn("allowedLocationConditions", CONTRACT.modes["buildkit"])

    def test_the_build_environment_is_allowed_and_other_modes_are_not(self):
        run, _ = make_run()
        try:
            c = run.canaries.new_string()
            with tempfile.TemporaryDirectory() as ws:
                s = hm.Session(run, ws, {})
                for mode, ok in (("buildkit", True), ("file-bind", False)):
                    t = make_t(run)
                    run.artifacts = hr.Artifacts(os.path.join(run.rundir, f"a-{mode}"))
                    hj.finish_scan(t, run, "J-CT-23", mode, s, {"PATH": "/bin", "EXAMPLE_FIXTURE_TOKEN": c.value})
                    self.assertEqual(not t.failures, ok, mode)
        finally:
            run.cleanup()

    def test_the_journey_keeps_the_secret_out_of_up_and_exec(self):
        text = Path(hj.__file__).read_text()
        self.assertIn("build_env = run.env(s.env_extra)\n    s.env_extra = {}", text)
        self.assertIn("the environment of up and exec does not hold the secret", text)
        self.assertIn("finish_scan(t, run, jid, \"buildkit\", s, build_env", text)


class H6H7Containers(unittest.TestCase):
    def test_gateway_script_is_posix(self):
        with tempfile.TemporaryDirectory() as d:
            route = os.path.join(d, "route")
            Path(route).write_text("Iface\tDestination\tGateway\neth0\t00000000\t0100A8C0\t0003\n")
            script = hj.gateway_script(route)
            for shell in ("/bin/sh", shutil.which("dash"), shutil.which("busybox")):
                if not shell:
                    continue
                argv = [shell, "-c", script] if "busybox" not in shell else [shell, "sh", "-c", script]
                res = subprocess.run(argv, capture_output=True, text=True, timeout=10)
                self.assertEqual(res.stdout.strip(), "192.168.0.1", (shell, res.stderr))
            self.assertNotIn("${gw:", script)

    def test_own_mounts_are_not_leaks_but_others_are(self):
        run, _ = make_run()
        try:
            ws = os.path.join(run.proj, "w")
            mountinfo = (f"1 2 0:3 {ws} /workspaces/w rw - ext4 /dev/x rw\n"
                         f"4 5 0:6 {run.secrets}/src-1/credential /run/secrets/example-credential ro - ext4 /dev/x rw\n").encode()
            self.assertEqual(hj.host_path_leaks(mountinfo, run, [ws, os.path.join(run.secrets, "src-1", "credential")]), [])
            leaky = mountinfo + f"7 8 0:9 {run.home}/.ssh /x rw - ext4 /dev/x rw\n".encode()
            self.assertEqual(hj.host_path_leaks(leaky, run, [ws]), ["home", "runRoot"])
            self.assertEqual(hj.host_path_leaks(b"FOO=" + run.home.encode(), run, [ws]), ["home", "runRoot"])
        finally:
            run.cleanup()


class H9NoCache(unittest.TestCase):
    def test_builds_and_ups_carry_the_no_cache_flags(self):
        run, runner = make_run()
        try:
            with tempfile.TemporaryDirectory() as ws:
                s = hm.Session(run, ws, {})
                s.build("tag")
                s.up()
            argvs = [c["argv"] for c in runner.calls]
            self.assertTrue(any("build" in a and "--no-cache" in a for a in argvs))
            self.assertTrue(any("up" in a and "--build-no-cache" in a for a in argvs))
        finally:
            run.cleanup()

    def test_branch_b_direct_builds_use_no_cache(self):
        text = Path(hj.__file__).read_text()
        self.assertEqual(text.count('"buildx", "build", "--no-cache", "--secret"'), 2)


class W1Prerequisites(unittest.TestCase):
    def repo(self, tmp):
        return support.build_repo(Path(tmp) / "repo")

    def test_the_recipe_check_is_extracted_and_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(tmp)
            runner = FakeRunner(lambda argv, env: (1, b"", b"") if argv[:2] == ["/bin/sh", "-c"] else None)
            from v107.canary import CanarySet
            from v107.evidence import EvidenceWriter
            cs = CanarySet()
            run = hr.HostRun(runner, cs, EvidenceWriter(cs), "/bin/true", ["/dc"], repo=repo)
            runner.shim, runner.log = run.shim, run.recorder_log
            try:
                cmds = hj.recipe_prereq_commands(run, "agent-socket")
                self.assertTrue(any("ssh-add" in c for c in cmds), cmds)
                t = make_t(run, "J-CT-21")
                out = hj.run_prereq_check(t, run, "agent-socket", ["ssh-add", "ssh-agent"], {"ssh-add"})
                self.assertEqual((out["failed"], out["named"]), (True, True))
                self.assertEqual(t.failures, [])
                self.assertTrue([c for c in runner.calls if c["argv"][:2] == ["/bin/sh", "-c"]])   # really executed
                # a check that passes although the tool is unavailable is a failure, not a pass
                passing = FakeRunner()
                run.runner = passing
                t2 = make_t(run, "J-CT-21")
                out2 = hj.run_prereq_check(t2, run, "agent-socket", ["ssh-add"], {"ssh-add"})
                self.assertFalse(out2["failed"])
                self.assertTrue(t2.failures)
            finally:
                run.cleanup()

    def test_a_recipe_without_a_check_is_a_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.repo(tmp)
            page = repo / CONTRACT.modes["agent-socket"]["recipePath"]
            page.write_text(page.read_text().replace("check with command -v ssh-add", "install them"))
            runner = FakeRunner()
            from v107.canary import CanarySet
            from v107.evidence import EvidenceWriter
            cs = CanarySet()
            run = hr.HostRun(runner, cs, EvidenceWriter(cs), "/bin/true", ["/dc"], repo=repo)
            try:
                t = make_t(run, "J-CT-21")
                hj.run_prereq_check(t, run, "agent-socket", ["ssh-add"], {"ssh-add"})
                self.assertTrue(t.failures)
            finally:
                run.cleanup()

    def test_nothing_is_hard_coded_true(self):
        text = Path(hj.__file__).read_text()
        self.assertNotIn(" or True", text)
        self.assertNotIn('"prerequisiteMissingNamed": True', text)
        self.assertNotIn('ev["precheckDirectoryRefused"] = True', text)


class W2Precheck(unittest.TestCase):
    def test_refusals_are_observed(self):
        with tempfile.TemporaryDirectory() as d:
            project = os.path.join(d, "p")
            os.makedirs(project)
            wide = os.path.join(d, "wide")
            os.mkdir(wide)
            os.chmod(wide, 0o755)
            r = hm.precheck_private_dir(wide, project)
            self.assertFalse(r["ok"])
            self.assertFalse(r["mode0700"])
            inside = os.path.join(project, "out")
            os.mkdir(inside, 0o700)
            r = hm.precheck_private_dir(inside, project)
            self.assertFalse(r["ok"] or r["outsideProject"])


class NewOneBranchA(unittest.TestCase):
    def test_up_runs_the_built_image_and_the_unset_build_keeps_its_build_config(self):
        import json as _json
        up_json = _json.dumps({"outcome": "success", "containerId": "cid1"}).encode()
        run, runner = make_run(lambda argv, env: (0, up_json) if "up" in argv else None)
        try:
            t = make_t(run, "J-CT-23")
            hj.buildkit_common(t, run, "J-CT-23", "A")
            ups = [c["argv"] for c in runner.calls if "up" in c["argv"] and "--workspace-folder" in c["argv"]]
            builds = [c["argv"] for c in runner.calls if "build" in c["argv"] and "--workspace-folder" in c["argv"]]
            self.assertEqual(len(ups), 1)
            up_ws = ups[0][ups[0].index("--workspace-folder") + 1]
            cfg = _json.loads(Path(up_ws, ".devcontainer", "devcontainer.json").read_text())
            self.assertNotIn("build", cfg)
            self.assertEqual(cfg["image"], run.image_tag("bka"))
            self.assertEqual(len(builds), 2)                                  # with and without the secret
            build_ws = {b[b.index("--workspace-folder") + 1] for b in builds}
            self.assertNotIn(up_ws, build_ws)
            cfg_build = _json.loads(Path(next(iter(build_ws)), ".devcontainer", "devcontainer.json").read_text())
            self.assertIn("build", cfg_build)
        finally:
            run.cleanup()


class DerivedImage(unittest.TestCase):
    def test_the_layer_is_appended_to_a_copy_only(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "starter"
            (src / ".devcontainer").mkdir(parents=True)
            (src / ".devcontainer" / "Dockerfile").write_text("FROM x\nARG USERNAME=aibox\nUSER ${USERNAME}\n")
            before = hj.dir_hash(src)
            copy = Path(d) / "copy"
            shutil.copytree(src, copy)
            hj.add_openssh_client(copy)
            text = (copy / ".devcontainer" / "Dockerfile").read_text()
            self.assertIn(f"openssh-client={hj.OPENSSH_CLIENT_VERSION}", text)
            self.assertTrue(text.rstrip().endswith('CMD ["sleep", "infinity"]'))
            self.assertIn("USER root", text)
            self.assertEqual(hj.dir_hash(src), before)
            self.assertNotEqual(hj.dir_hash(copy), before)


class DocsTests(unittest.TestCase):
    def test_a_branch_a_card_cell_is_not_a_selection(self):
        page = docs.parse("# t\n\n## Review card\n\n| Field | Value |\n|---|---|\n| `mode` | buildkit (branch A) |\n\n## Risk\n\nBuild-time.\n")
        self.assertIsNone(jd.selected_branch(page))
        page = docs.parse("# t\n\n## Review card\n\n| a | (branch A) |\n\n## Risk\n\nThe selected branch is B.\n")
        self.assertEqual(jd.selected_branch(page), "B")
        page = docs.parse("# t\n\n## Risk\n\nSelected branch: A.\n")
        self.assertEqual(jd.selected_branch(page), "A")

    def test_env_var_status_follows_the_page_and_the_index(self):
        self.assertEqual(jd.env_var_page_status("", "Status: qualified."), "qualified")
        self.assertEqual(jd.env_var_page_status("", "This recipe is a manual native workflow."), "manual")
        self.assertEqual(jd.env_var_page_status("| `env-var` | qualified | x |", "no statement"), "qualified")
        self.assertEqual(jd.env_var_page_status("| `env-var` | manual |", "The status is qualified here."), "qualified")
        self.assertIsNone(jd.env_var_page_status("", "nothing"))

    def test_the_exemption_is_narrow(self):
        self.assertFalse(jd.claims_empty_store("The message holds no credential value."))
        self.assertFalse(jd.claims_empty_store("This recipe holds no secret literal in the image."))
        self.assertTrue(jd.claims_empty_store("This recipe holds no secret literal, but the home volume holds no secrets."))
        self.assertTrue(jd.claims_empty_store("The message is logged and the container contains no credentials."))


class RunHostScript(unittest.TestCase):
    script = SUITE / "run-host.sh"

    def run_sh(self, *args):
        return subprocess.run(["sh", str(self.script), *args], capture_output=True, text=True, timeout=30)

    def test_syntax_and_pins(self):
        self.assertEqual(subprocess.run(["sh", "-n", str(self.script)]).returncode, 0)
        text = self.script.read_text()
        for pin in ("49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b",
                    "4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1", "0.89.0", "20.19.5"):
            self.assertIn(pin, text)
        for tool in ("openssh-client", "age", "zstd", "python3", "docker-buildx", "sops", "--confirm-disposable"):
            self.assertIn(tool, text)

    def test_sops_is_the_pinned_release_with_an_override(self):
        text = self.script.read_text()
        self.assertIn("https://github.com/getsops/sops/releases/download/v3.13.3/sops-v3.13.3.linux.amd64", text)
        self.assertIn("e5bec3346a873ae91d871550f3e698c1aad962aff462a080e40f25fde17fef6b", text)
        self.assertIn("AIBOX_SOPS_URL", text)
        self.assertIn("AIBOX_SOPS_SHA256", text)
        self.assertNotIn("apt-cache", text)

    def test_the_pins_equal_the_v1_04_pins(self):
        v104 = (SUITE.parent.parent.parent / "scripts" / "verify-v1-04-host.py").read_text()
        for pin in ("49c7d71d40058f89e1fd8b019a193ed4215b7fc773c0f6273f7032a46cd33f4b",
                    "4eba5fbe1fb10753bc06e42f001a91c5cec16798b7764a3e9257adc59af47fe1"):
            self.assertIn(pin, v104)

    def test_arguments_are_refused_before_anything_is_installed(self):
        self.assertEqual(self.run_sh().returncode, 2)
        self.assertEqual(self.run_sh("macos").returncode, 2)
        res = self.run_sh("debian-13-amd64", "--output", "relative/dir")
        self.assertNotEqual(res.returncode, 0)

    def test_snapshot_packages_are_pinned_with_downgrades_and_the_rest_is_recorded(self):
        text = self.script.read_text()
        for pin in ("docker.io=26.1.5+dfsg1-9+deb13u1", "docker-buildx=0.13.1+ds1-3", "openssh-client=1:10.0p1-7+deb13u4",
                    "age=1.2.1-1+b5", "zstd=1.5.7+dfsg-1", "libzstd1=1.5.7+dfsg-1"):
            self.assertIn(pin, text)
        self.assertIn("--allow-downgrades", text)
        self.assertIn("live-mirror (not pinned)", text)

    def test_the_host_script_writes_its_own_log_and_keeps_the_terminal(self):
        text = self.script.read_text()
        self.assertIn("run-host.log", text)
        self.assertIn("[ -t 0 ]", text)

    def test_the_interactive_wrapper_keeps_the_terminal_and_salvages_evidence(self):
        w = (SUITE.parent / "run-orbstack-amd64.sh").read_text()
        self.assertLess(w.index("exec 3>&1 4>&2"), w.index('exec > >(tee -a "$log")'))
        self.assertIn("</dev/tty >&3 2>&4", w)
        self.assertIn("test -t 0 && test -t 1", w)                       # the preflight
        self.assertLess(w.index("test -t 0 && test -t 1"), w.index('orb -m "$machine" sh -c "$run_cmd" </dev/tty'))
        cleanup = w[w.index("cleanup() {"):w.index("trap cleanup EXIT")]
        self.assertLess(cleanup.index("salvage_evidence"), cleanup.index("orb delete"))
        self.assertIn("trap 'exit 130' INT TERM", w)

    def test_the_wrapper_has_an_interactive_mode(self):
        wrapper = (SUITE.parent / "run-orbstack-amd64.sh").read_text()
        self.assertIn("--interactive", wrapper)
        self.assertEqual(subprocess.run(["bash", "-n", str(SUITE.parent / "run-orbstack-amd64.sh")]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
